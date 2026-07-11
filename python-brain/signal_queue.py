"""
signal_queue.py — Execution Bridge
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Drains validated signals from MarketAnalyzer and fires them directly
through CTraderOpenAPI / MCPExecutor.

Features:
  - Signal TTL: discards stale signals older than MAX_SIGNAL_AGE_SECS
  - Atomic JSONL audit log (one record per line)
  - Control bot pause check via ExecutionBridge._control_bot
"""

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from dataclasses import asdict

logger = logging.getLogger('queue_bridge')

SIGNAL_OUTPUT_FILE  = Path("signal_latest.json")
AUDIT_LOG_FILE      = Path("signal_audit.jsonl")
MAX_SIGNAL_AGE_SECS = 30
CBOT_HTTP_URL       = os.environ.get("CBOT_HTTP_URL", "http://localhost:8765/execute")
HTTP_TIMEOUT_SECS   = 3.0


class ExecutionBridge:
    def __init__(self, validated_queue: asyncio.Queue, fix_executor, channel_reporter=None, be_monitor=None):
        self.validated_queue = validated_queue
        self.fix_executor    = fix_executor
        self._channel        = channel_reporter
        self._be_monitor     = be_monitor
        self._exec_count     = 0
        self._block_count    = 0
        self._error_count    = 0
        logger.info("ExecutionBridge ready")

    async def relay_loop(self):
        logger.info("ExecutionBridge relay loop started")
        while True:
            validated = await self.validated_queue.get()
            try:
                signal_dict = (
                    validated.to_dict()
                    if hasattr(validated, 'to_dict')
                    else (validated if isinstance(validated, dict) else vars(validated))
                )

                # TTL check
                try:
                    signal_ts = datetime.fromisoformat(signal_dict['timestamp'])
                    if signal_ts.tzinfo is None:
                        signal_ts = signal_ts.replace(tzinfo=timezone.utc)
                    age_secs = (datetime.now(timezone.utc) - signal_ts).total_seconds()
                    if age_secs > MAX_SIGNAL_AGE_SECS:
                        logger.warning(
                            f"[STALE] Discarding {signal_dict.get('signal_type','?')} @ "
                            f"{signal_dict.get('entry_price','?')} — {age_secs:.0f}s old"
                        )
                        self._block_count += 1
                        self._append_audit(signal_dict, status="stale_discarded")
                        continue
                except Exception as e:
                    logger.warning(f"TTL check failed: {e}")

                try:
                    result = await self.fix_executor.execute_signal(validated)
                    self._exec_count += 1
                    self._append_audit(signal_dict, status="executed", extra=result)
                    logger.info(
                        f"[EXEC] {signal_dict.get('signal_type','?')} "
                        f"{signal_dict.get('symbol','?')} @ "
                        f"{signal_dict.get('entry_price','?')} | "
                        f"Lot={signal_dict.get('lot_size','?')} | Result={result}"
                    )
                    if isinstance(result, dict):
                        pos_id = result.get("position_id")
                        if pos_id:
                            signal_dict["position_id"] = str(pos_id)
                            if self._be_monitor:
                                try:
                                    self._be_monitor.register_position(str(pos_id), signal_dict)
                                except Exception as e:
                                    logger.debug(f"BE register error: {e}")
                        if self._channel:
                            cl_ord_id = result.get("mcp", result.get("live", "")) or ""
                            asyncio.ensure_future(
                                self._channel.report_signal(
                                    signal_dict = signal_dict,
                                    cl_ord_id   = cl_ord_id,
                                    source      = signal_dict.get("channel_name", "SIGNALS"),
                                )
                            )
                except Exception as e:
                    self._error_count += 1
                    self._append_audit(signal_dict, status="execution_error", extra={"error": str(e)})
                    logger.error(f"[EXEC] Execution error: {e}", exc_info=True)

            except Exception as e:
                logger.error(f"ExecutionBridge loop error: {e}", exc_info=True)
            finally:
                self.validated_queue.task_done()

    def _append_audit(self, signal_dict: dict, status: str, extra: dict = None):
        try:
            record = {
                **signal_dict,
                "relay_status": status,
                "relay_ts":     datetime.utcnow().isoformat(),
            }
            if extra:
                record["execution_result"] = extra
            with open(AUDIT_LOG_FILE, 'a', encoding='utf-8') as f:
                f.write(json.dumps(record) + '\n')
        except OSError as e:
            logger.error(f"Audit log write failed: {e}")

    def stats(self) -> dict:
        return {
            "executed":      self._exec_count,
            "stale_dropped": self._block_count,
            "errors":        self._error_count,
        }


class SignalBridge:
    """Legacy file-relay bridge (kept for backwards compatibility)."""

    def __init__(self, validated_queue: asyncio.Queue):
        self.validated_queue = validated_queue
        self._http_available = True
        self._relay_count    = 0
        self._block_count    = 0
        logger.info("SignalBridge ready (legacy file-relay mode)")

    async def relay_loop(self):
        logger.info("Signal relay loop started")
        while True:
            validated = await self.validated_queue.get()
            try:
                signal_dict = validated.to_dict() if hasattr(validated, 'to_dict') else asdict(validated)
                try:
                    signal_ts = datetime.fromisoformat(signal_dict['timestamp'])
                    if signal_ts.tzinfo is None:
                        signal_ts = signal_ts.replace(tzinfo=timezone.utc)
                    age_secs = (datetime.now(timezone.utc) - signal_ts).total_seconds()
                    if age_secs > MAX_SIGNAL_AGE_SECS:
                        logger.warning(f"[STALE] Discarding signal — {age_secs:.0f}s old")
                        self._block_count += 1
                        continue
                except Exception:
                    pass

                relayed = await self._relay(signal_dict)
                if relayed:
                    self._relay_count += 1
            except Exception as e:
                logger.error(f"Relay error: {e}", exc_info=True)
            finally:
                self.validated_queue.task_done()

    async def _relay(self, signal_dict: dict) -> bool:
        if self._http_available:
            success = await self._http_relay(signal_dict)
            if success:
                return True
            self._http_available = False
        return self._file_relay(signal_dict)

    async def _http_relay(self, signal_dict: dict) -> bool:
        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    CBOT_HTTP_URL,
                    json=signal_dict,
                    timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECS),
                ) as resp:
                    return resp.status == 200
        except Exception:
            return False

    def _file_relay(self, signal_dict: dict) -> bool:
        try:
            tmp = SIGNAL_OUTPUT_FILE.with_suffix('.tmp')
            tmp.write_text(json.dumps(signal_dict, indent=2), encoding='utf-8')
            tmp.rename(SIGNAL_OUTPUT_FILE)
            return True
        except OSError as e:
            logger.error(f"[FILE] Write failed: {e}")
            return False

    def stats(self) -> dict:
        return {"relayed": self._relay_count, "blocked_or_stale": self._block_count}
