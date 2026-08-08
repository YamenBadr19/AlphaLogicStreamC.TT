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
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

logger = logging.getLogger('signal_queue')

RELAY_RETRY_BASE_SECS = 1.0
RELAY_RETRY_MAX_SECS  = 30.0
MAX_ALLOWED_SPREAD_PCT = 0.35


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
        self._seen_executed_ids: set[str] = set()
        self._recovery_loaded = False
        logger.info("ExecutionBridge initialized")

    def _make_signal_id(self, signal: dict) -> str:
        base = "|".join([
            str(signal.get("symbol", "")).upper(),
            str(signal.get("side", "BUY" if signal.get("buy") else "SELL")).upper(),
            str(signal.get("entry_price", "")),
            str(signal.get("stop_loss", "")),
            str(signal.get("take_profit", "")),
            str(signal.get("telegram_chat_id", "")),
            str(signal.get("telegram_message_id", "")),
        ])
        return hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]

    def _normalize_signal(self, signal: dict) -> dict:
        normalized = dict(signal or {})
        normalized.setdefault("side", "BUY" if normalized.get("buy") else "SELL")
        normalized.setdefault("signal_id", self._make_signal_id(normalized))
        return normalized

    @staticmethod
    def _to_utc(ts):
        if ts is None:
            return None
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                return ts.replace(tzinfo=timezone.utc)
            return ts.astimezone(timezone.utc)
        if isinstance(ts, str):
            text = ts.strip()
            if not text:
                return None
            text = text.replace("Z", "+00:00")
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError:
                return None
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        return None

    async def bootstrap_recovery(self):
        if self._recovery_loaded:
            return
        self._recovery_loaded = True
        if not self._audit_log.exists():
            return

        latest_by_signal: dict[str, dict] = {}
        latest_ts_by_signal: dict[str, datetime] = {}
        try:
            with self._audit_log.open("r", encoding="utf-8") as fh:
                for raw in fh:
                    try:
                        rec = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    sid = rec.get("signal_id")
                    if sid:
                        # Fix (signal_queue.py:L174): normalize all timestamps to UTC before recovery-state comparisons.
                        ts = self._to_utc(rec.get("relay_ts") or rec.get("received_at")) or datetime.min.replace(tzinfo=timezone.utc)
                        prev_ts = latest_ts_by_signal.get(sid)
                        if prev_ts is None or ts >= prev_ts:
                            latest_ts_by_signal[sid] = ts
                            latest_by_signal[sid] = rec
        except Exception as e:
            logger.error(f"Recovery read error: {e}")
            return

        recovered = 0
        for sid, rec in latest_by_signal.items():
            status = rec.get("relay_status")
            if status == "executed":
                self._seen_executed_ids.add(sid)
                continue
            if status in {"pending", "partial_fill", "retry_scheduled"}:
                signal = self._normalize_signal(rec)
                if self.validated_queue is not None:
                    await self.validated_queue.put(signal)
                    recovered += 1

        # Fix (signal_queue.py:L190): ensure full startup recovery load before processing new queue items.
        logger.info(f"Recovery bootstrap complete | recovered={recovered} | executed={len(self._seen_executed_ids)}")

    async def relay_loop(self):
        """
        Relay signals from queue to executor.
        """
        await self._writer.start()
        await self.bootstrap_recovery()
        logger.info("ExecutionBridge relay started")
        loop_delay = RELAY_RETRY_BASE_SECS
        while True:
            try:
                signal = await asyncio.wait_for(
                    self.validated_queue.get(),
                    timeout=60.0
                )
                signal = self._normalize_signal(signal)
                if signal["signal_id"] in self._seen_executed_ids:
                    logger.info(f"Duplicate recovered signal skipped: {signal['signal_id']}")
                    continue
                await self._execute_signal(signal)
                loop_delay = RELAY_RETRY_BASE_SECS
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                # Fix (signal_queue.py:L211): log relay exceptions to audit and retry with exponential backoff.
                logger.error(f"Relay error: {e}")
                await self._writer.enqueue({
                    "relay_ts": datetime.now(timezone.utc).isoformat(),
                    "relay_status": "relay_exception",
                    "error": str(e),
                })
                await asyncio.sleep(loop_delay)
                loop_delay = min(loop_delay * 2, RELAY_RETRY_MAX_SECS)

    def _spread_ok(self, signal: dict) -> bool:
        entry = float(signal.get("entry_price", 0) or 0)
        live  = float(signal.get("market_price_utc", 0) or 0)
        if entry <= 0 or live <= 0:
            return True
        diff_pct = abs(live - entry) / entry * 100
        return diff_pct <= MAX_ALLOWED_SPREAD_PCT

    async def _submit_order(self, signal: dict) -> dict:
        if hasattr(self.fix_executor, "open_position"):
            return await self.fix_executor.open_position(
                symbol=signal.get('symbol'),
                buy=signal.get('buy'),
                volume=signal.get('volume'),
                entry_price=signal.get('entry_price'),
                stop_loss=signal.get('stop_loss'),
                take_profit=signal.get('take_profit'),
                trailing_stop=signal.get('trailing_stop', True),
            )

        if hasattr(self.fix_executor, "execute_signal"):
            probe = SimpleNamespace(
                symbol=signal.get('symbol'),
                side=signal.get('side', 'BUY' if signal.get('buy') else 'SELL'),
                volume=signal.get('volume', 0.01),
                stop_loss=signal.get('stop_loss'),
                take_profit=signal.get('take_profit'),
                signal_id=signal.get('signal_id'),
                telegram_chat_id=signal.get('telegram_chat_id'),
            )
            ok = await self.fix_executor.execute_signal(probe)
            if ok:
                return {"position_id": signal["signal_id"], "pending": True}
            return {"error": "execute_signal returned false"}

        raise RuntimeError("Executor has no open_position/execute_signal method")

    async def _execute_signal(self, signal: dict):
        """
        Execute a validated trading signal.
        """
        state = self.fix_executor.get_account_state() if hasattr(self.fix_executor, "get_account_state") else None
        if state is not None and hasattr(state, "is_healthy") and not state.is_healthy():
            logger.warning(f"Account unhealthy — rejected signal")
            self._rejected += 1
            signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
            signal['relay_status'] = 'rejected'
            await self._writer.enqueue(signal)
            return

        if not self._spread_ok(signal):
            # Fix (signal_queue.py:L281): block cTrader submission when spread/slippage exceeds safe threshold.
            self._rejected += 1
            signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
            signal['relay_status'] = 'rejected'
            signal['rejection_reason'] = f"spread_above_max_{MAX_ALLOWED_SPREAD_PCT}%"
            await self._writer.enqueue(signal)
            logger.warning(f"Spread guard rejected signal: {signal.get('symbol')}")
            return

        signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
        signal['relay_status'] = 'pending'
        await self._writer.enqueue(signal)

        retry_delay = RELAY_RETRY_BASE_SECS
        while True:
            try:
                result = await self._submit_order(signal)
                if isinstance(result, dict) and result.get('partial_filled'):
                    # Fix (signal_queue.py:L297): persist partial-fill state so restart recovery can complete safely.
                    signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
                    signal['relay_status'] = 'partial_fill'
                    signal['position_id'] = result.get('position_id')
                    await self._writer.enqueue(signal)
                    logger.warning(f"Partial fill detected: {result.get('position_id')}")
                    return

                if isinstance(result, dict) and 'position_id' in result:
                    self._executed += 1
                    if not result.get("pending"):
                        self._seen_executed_ids.add(signal['signal_id'])
                    signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
                    signal['relay_status'] = 'pending' if result.get("pending") else 'executed'
                    signal['position_id'] = result.get('position_id')
                    await self._writer.enqueue(signal)
                    logger.info(f"✓ Signal executed: {result.get('position_id')}")
                    return

                self._rejected += 1
                signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
                signal['relay_status'] = 'rejected'
                signal['rejection_reason'] = str(result)
                await self._writer.enqueue(signal)
                logger.warning(f"Execution failed: {result}")
                return
            except Exception as e:
                # Fix (signal_queue.py:L325): exceptions are audited and retried with exponential backoff for idempotent recovery.
                logger.error(f"Signal execution error: {e}")
                signal['relay_ts'] = datetime.now(timezone.utc).isoformat()
                signal['relay_status'] = 'retry_scheduled'
                signal['error'] = str(e)
                await self._writer.enqueue(signal)
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, RELAY_RETRY_MAX_SECS)

    def stats(self) -> dict:
        """Get execution statistics."""
        return {
            'executed': self._executed,
            'rejected': self._rejected,
        }
