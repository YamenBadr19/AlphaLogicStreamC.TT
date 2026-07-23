"""
signal_queue.py — Execution Bridge & Signal Queue Management
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Manages signal validation and execution relay.

USAGE:
  from signal_queue import ExecutionBridge
  bridge = ExecutionBridge(validated_queue=q, ...)
  await bridge.relay_loop()
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger('signal_queue')


class _AsyncAuditWriter:
    """
    Non-blocking audit log writer.

    Uses an asyncio.Queue as an in-memory buffer and a single background
    task to flush entries to disk.  The hot execution path only enqueues
    a dict — no blocking file I/O occurs in the async event loop.

    Usage:
        writer = _AsyncAuditWriter(path)
        await writer.start()        # start background flusher
        await writer.enqueue(entry) # non-blocking put
        await writer.stop()         # flush remaining + cancel task
    """

    def __init__(self, path: Path, maxsize: int = 500) -> None:
        self._path  = path
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        """Start the background writer task."""
        self._task = asyncio.ensure_future(self._writer_loop())

    async def enqueue(self, entry: dict) -> None:
        """
        Put an entry into the write queue.
        If the queue is full, the entry is dropped and a warning is logged
        (prefer losing an audit record over stalling execution).
        """
        try:
            self._queue.put_nowait(entry)
        except asyncio.QueueFull:
            logger.warning("Audit queue full — dropping entry for %s", entry.get("symbol", "?"))

    async def stop(self) -> None:
        """Drain the queue and cancel the writer task."""
        if self._task:
            # Allow remaining entries to flush (up to 2 seconds)
            try:
                await asyncio.wait_for(self._queue.join(), timeout=2.0)
            except asyncio.TimeoutError:
                pass
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _writer_loop(self) -> None:
        """Background coroutine: dequeue and append to audit file."""
        while True:
            try:
                entry = await self._queue.get()
                try:
                    line = json.dumps(entry, default=str) + "\n"
                    # Run the blocking open+write in the default executor so the
                    # event loop stays free.
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(None, self._append_line, line)
                except Exception as exc:
                    logger.error("Audit write error: %s", exc)
                finally:
                    self._queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Audit writer loop error: %s", exc)

    def _append_line(self, line: str) -> None:
        """Blocking helper — called from executor thread."""
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(line)


class ExecutionBridge:
    """
    Relay validated signals to execution engine.
    Maintains audit log of all executions via a non-blocking async writer.
    """

    def __init__(self, validated_queue=None, fix_executor=None, channel_reporter=None):
        self.validated_queue = validated_queue
        self.fix_executor = fix_executor
        self.channel_reporter = channel_reporter
        self._executed = 0
        self._rejected = 0
        self._audit_log = Path("signal_audit.jsonl")
        self._writer = _AsyncAuditWriter(self._audit_log)
        logger.info("ExecutionBridge initialized")

    async def relay_loop(self):
        """
        Relay signals from queue to executor.
        """
        await self._writer.start()
        logger.info("ExecutionBridge relay started")
        while True:
            try:
                signal = await asyncio.wait_for(
                    self.validated_queue.get(),
                    timeout=60.0
                )
                await self._execute_signal(signal)
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                logger.error(f"Relay error: {e}")
                await asyncio.sleep(1)

    async def _execute_signal(self, signal: dict):
        """
        Execute a validated trading signal.
        """
        try:
            if not self.fix_executor.get_account_state().is_healthy():
                logger.warning(f"Account unhealthy — rejected signal")
                self._rejected += 1
                return

            result = await self.fix_executor.open_position(
                symbol=signal.get('symbol'),
                buy=signal.get('buy'),
                volume=signal.get('volume'),
                entry_price=signal.get('entry_price'),
                stop_loss=signal.get('stop_loss'),
                take_profit=signal.get('take_profit'),
                trailing_stop=signal.get('trailing_stop', True),
            )

            if 'position_id' in result:
                self._executed += 1
                signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
                signal['relay_status'] = 'executed'
                await self._writer.enqueue(signal)
                logger.info(f"✓ Signal executed: {result['position_id']}")
            else:
                self._rejected += 1
                logger.warning(f"Execution failed: {result}")
        except Exception as e:
            self._rejected += 1
            logger.error(f"Signal execution error: {e}")

    def stats(self) -> dict:
        """Get execution statistics."""
        return {
            'executed': self._executed,
            'rejected': self._rejected,
        }
