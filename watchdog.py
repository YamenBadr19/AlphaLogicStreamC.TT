"""
watchdog.py — Gold Blueprint Brain Supervisor
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Monitors python-brain/main.py and restarts it automatically on crash
or hang. Sends a Telegram message whenever a restart occurs.

USAGE:
  python watchdog.py          ← run this in production (not main.py directly)

Crash loop guard: >{MAX_CRASHES_BEFORE_PAUSE} crashes in {CRASH_WINDOW_SECS}s
  → pauses {PAUSE_AFTER_CRASH_LOOP_MINS} min before resuming
"""

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger('watchdog')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] watchdog: %(message)s',
    handlers=[
        logging.FileHandler('watchdog.log'),
        logging.StreamHandler(sys.stdout),
    ],
)

BRAIN_SCRIPT                 = str(Path(__file__).parent / "python-brain" / "main.py")
HEARTBEAT_FILE               = Path("/tmp/gold_blueprint_heartbeat")
POLL_INTERVAL_SECS           = 30
HEARTBEAT_STALE_SECS         = 120
RESTART_BACKOFF_BASE         = 5.0
RESTART_BACKOFF_MAX          = 120.0
MAX_CRASHES_BEFORE_PAUSE     = 5
CRASH_WINDOW_SECS            = 600
PAUSE_AFTER_CRASH_LOOP_MINS  = 10
WATCHDOG_AUDIT_LOG           = Path("watchdog_audit.jsonl")
SIGNAL_AUDIT_LOG             = Path("signal_audit.jsonl")

TELEGRAM_API_ID         = os.environ.get("TELEGRAM_API_ID", "")
TELEGRAM_API_HASH       = os.environ.get("TELEGRAM_API_HASH", "")
TELEGRAM_STRING_SESSION = os.environ.get("TELEGRAM_STRING_SESSION", "")


async def send_telegram_alert(text: str):
    if not (TELEGRAM_API_ID and TELEGRAM_API_HASH and TELEGRAM_STRING_SESSION):
        logger.warning("Telegram credentials not set — alert not sent")
        return
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        async with TelegramClient(
            StringSession(TELEGRAM_STRING_SESSION),
            int(TELEGRAM_API_ID),
            TELEGRAM_API_HASH,
        ) as client:
            await client.send_message("me", text)
            logger.info("Telegram alert sent to Saved Messages")
    except Exception as e:
        logger.error(f"Telegram alert failed: {e}")


def _append_watchdog_audit(event: str, reason: str, restart_count: int) -> None:
    try:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "reason": reason,
            "restart_count": restart_count,
        }
        with WATCHDOG_AUDIT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _alert_text(event: str, restart_count: int, reason: str, uptime_secs: float) -> str:
    now      = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    uptime_h = int(uptime_secs // 3600)
    uptime_m = int((uptime_secs % 3600) // 60)
    return (
        f"🤖 Gold Blueprint Watchdog\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Event:    {event}\n"
        f"Reason:   {reason}\n"
        f"Restarts: #{restart_count}\n"
        f"Uptime:   {uptime_h}h {uptime_m}m\n"
        f"Time:     {now}"
    )


class BrainProcess:
    def __init__(self):
        self._proc:       subprocess.Popen | None = None
        self._started_at: float = 0.0

    def start(self):
        if HEARTBEAT_FILE.exists():
            HEARTBEAT_FILE.unlink()
        self._proc = subprocess.Popen(
            [sys.executable, BRAIN_SCRIPT],
            stdout    = subprocess.PIPE,
            stderr    = subprocess.STDOUT,
            bufsize   = 1,
            universal_newlines = True,
        )
        self._started_at = time.monotonic()
        logger.info(f"Brain started (PID {self._proc.pid})")

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def exit_code(self) -> int | None:
        return self._proc.poll() if self._proc else None

    def uptime_secs(self) -> float:
        return time.monotonic() - self._started_at if self._started_at else 0.0

    def is_heartbeat_stale(self) -> bool:
        if not HEARTBEAT_FILE.exists():
            return self.uptime_secs() > HEARTBEAT_STALE_SECS * 2
        age = time.time() - HEARTBEAT_FILE.stat().st_mtime
        return age > HEARTBEAT_STALE_SECS

    def terminate(self):
        if self._proc and self.is_alive():
            logger.info(f"Sending SIGTERM to brain (PID {self._proc.pid})")
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                logger.warning("Brain did not exit cleanly — SIGKILL")
                self._proc.kill()
                self._proc.wait()
        self._proc = None


class Watchdog:
    def __init__(self):
        self._brain         = BrainProcess()
        self._restart_count = 0
        self._backoff       = RESTART_BACKOFF_BASE
        self._crash_times:  deque = deque()
        self._running       = True
        self._total_start   = time.monotonic()

        signal.signal(signal.SIGINT,  self._handle_shutdown)
        signal.signal(signal.SIGTERM, self._handle_shutdown)

    def _handle_shutdown(self, signum, frame):
        logger.info(f"Watchdog received signal {signum} — shutting down")
        self._running = False
        self._brain.terminate()
        sys.exit(0)

    def _record_crash(self):
        now = time.monotonic()
        self._crash_times.append(now)
        while self._crash_times and now - self._crash_times[0] > CRASH_WINDOW_SECS:
            self._crash_times.popleft()

    def _is_crash_loop(self) -> bool:
        return len(self._crash_times) >= MAX_CRASHES_BEFORE_PAUSE

    def _inspect_signal_recovery_state(self):
        if not SIGNAL_AUDIT_LOG.exists():
            return
        counts = {"pending": 0, "partial_fill": 0, "retry_scheduled": 0}
        try:
            with SIGNAL_AUDIT_LOG.open("r", encoding="utf-8") as fh:
                for raw in fh:
                    try:
                        rec = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    status = rec.get("relay_status")
                    if status in counts:
                        counts[status] += 1
        except Exception as e:
            logger.error(f"Recovery state inspect failed: {e}")
            return
        # Fix (watchdog.py:L183): inspect persisted signal state before (re)start so recovery is aware of pending/partial entries.
        logger.info(
            "Signal recovery state | pending=%d | partial=%d | retry=%d",
            counts["pending"],
            counts["partial_fill"],
            counts["retry_scheduled"],
        )

    async def _restart(self, reason: str):
        self._record_crash()
        self._restart_count += 1
        uptime = self._brain.uptime_secs()
        _append_watchdog_audit("restart", reason, self._restart_count)

        logger.warning(
            f"Brain restart #{self._restart_count} | Reason: {reason} | "
            f"Uptime: {uptime:.0f}s | Backoff: {self._backoff:.0f}s"
        )

        asyncio.create_task(send_telegram_alert(_alert_text(
            event         = f"⚠️ RESTARTED (#{self._restart_count})",
            restart_count = self._restart_count,
            reason        = reason,
            uptime_secs   = uptime,
        )))

        if self._is_crash_loop():
            pause_secs = PAUSE_AFTER_CRASH_LOOP_MINS * 60
            logger.error(
                f"CRASH LOOP — {len(self._crash_times)} crashes in "
                f"{CRASH_WINDOW_SECS}s. Pausing {PAUSE_AFTER_CRASH_LOOP_MINS} min."
            )
            await send_telegram_alert(
                _alert_text(
                    event         = "🚨 CRASH LOOP — Brain paused",
                    restart_count = self._restart_count,
                    reason        = f"{len(self._crash_times)} crashes in {CRASH_WINDOW_SECS}s",
                    uptime_secs   = uptime,
                ) + f"\n\nResuming in {PAUSE_AFTER_CRASH_LOOP_MINS} minutes."
            )
            await asyncio.sleep(pause_secs)
            self._crash_times.clear()
            self._backoff = RESTART_BACKOFF_BASE

        self._brain.terminate()
        await asyncio.sleep(self._backoff)
        self._backoff = min(self._backoff * 2, RESTART_BACKOFF_MAX)
        self._inspect_signal_recovery_state()
        self._brain.start()

    async def run(self):
        logger.info("=" * 58)
        logger.info("  GOLD BLUEPRINT — WATCHDOG SUPERVISOR v4.0")
        logger.info(f"  Brain: {BRAIN_SCRIPT}")
        logger.info(f"  Poll:  every {POLL_INTERVAL_SECS}s")
        logger.info(f"  Heartbeat stale: {HEARTBEAT_STALE_SECS}s")
        logger.info("=" * 58)

        self._inspect_signal_recovery_state()
        self._brain.start()
        asyncio.create_task(send_telegram_alert(
            "✅ Gold Blueprint Brain started\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Version: v4.0.0\n"
            f"Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
            "Watchdog: active"
        ))

        while self._running:
            try:
                await asyncio.sleep(POLL_INTERVAL_SECS)

                if not self._brain.is_alive():
                    code = self._brain.exit_code()
                    await self._restart(f"Process exited (code={code})")
                    continue

                if self._brain.is_heartbeat_stale():
                    await self._restart(
                        f"Heartbeat stale >{HEARTBEAT_STALE_SECS}s — brain appears hung"
                    )
                    continue

                if self._backoff > RESTART_BACKOFF_BASE:
                    self._backoff = max(RESTART_BACKOFF_BASE, self._backoff / 1.5)

                uptime = self._brain.uptime_secs()
                logger.info(
                    f"Brain healthy | PID={self._brain._proc.pid} | "
                    f"Uptime={uptime:.0f}s | Restarts={self._restart_count}"
                )
            except Exception as e:
                # Fix (watchdog.py:L253): audit watchdog exceptions and retry loop with exponential backoff.
                logger.error(f"Watchdog loop exception: {e}", exc_info=True)
                _append_watchdog_audit("watchdog_exception", str(e), self._restart_count)
                await asyncio.sleep(self._backoff)
                self._backoff = min(self._backoff * 2, RESTART_BACKOFF_MAX)


async def _main():
    watchdog = Watchdog()
    await watchdog.run()


if __name__ == "__main__":
    asyncio.run(_main())
