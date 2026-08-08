"""
Gold Blueprint Trading System — Python Brain
Full Stack Entry Point
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Signal flow:
  Telegram → [signal_queue] → MarketAnalyzer (5 filters + dynamic lot size)
           → [validated_queue] → ExecutionBridge (TTL check + audit)
           → MCPExecutor.execute_signal()
           → cTrader Local MCP Server (http://127.0.0.1:9876/mcp/)

Coroutines running in parallel (11 total):
  1.  MarketDataFeed.run_forever()          yfinance Gold data, 60s
  2.  ForexNewsFeed.run_forever()           ForexFactory calendar, 5 min
  3.  TelegramListener.run_with_reconnect() Telegram userbot
  4.  MarketAnalyzer.run()                  5-filter pipeline
  5.  MCPExecutor.run_forever()             MCP keepalive + health check
  6.  ExecutionBridge.relay_loop()          Execution relay + audit
  7.  BreakEvenMonitor.run_forever()        Tier1/2 SL + trailing stop
  8.  BalanceManager.run_forever()          MCP balance polling (30s)
  9.  ControlBot.run_forever()              Telegram control commands
  10. _heartbeat_loop()                     Watchdog liveness signal
  11. _market_data_sync_loop()              Market data → analyzer (5s)
"""

import asyncio
import json
import logging
import logging.handlers
import queue
import sys
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPO_ROOT / ".env")

log_level = os.environ.get("LOG_LEVEL", "INFO").upper()

# ── Non-blocking logging setup ──────────────────────────────────────────────
# Standard FileHandler and StreamHandler write synchronously, which can block
# the asyncio event loop when many coroutines log at high frequency.
#
# Solution: use logging.handlers.QueueHandler to push records into an in-memory
# queue immediately (non-blocking), and a QueueListener running on a dedicated
# background thread to perform the actual I/O.
_log_queue: queue.Queue = queue.Queue(maxsize=10_000)
_queue_handler = logging.handlers.QueueHandler(_log_queue)

_file_handler   = logging.FileHandler('gold_blueprint.log')
_stream_handler = logging.StreamHandler(sys.stdout)
_formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(name)-16s: %(message)s')
_file_handler.setFormatter(_formatter)
_stream_handler.setFormatter(_formatter)

logging.basicConfig(
    level=getattr(logging, log_level, logging.INFO),
    handlers=[_queue_handler],
)

_queue_listener = logging.handlers.QueueListener(
    _log_queue,
    _file_handler,
    _stream_handler,
    respect_handler_level=True,
)
_queue_listener.start()

logger = logging.getLogger('main')

from market_data_feed  import MarketDataFeed
from news_feed         import NewsFeed
from telegram_listener import TelegramListener, BreakEvenMonitor
from market_analyzer   import MarketAnalyzer
from fix_executor      import MCPExecutor
from signal_queue      import ExecutionBridge
from balance_manager   import BalanceManager
from channel_reporter  import ChannelReporter
from control_bot       import ControlBot
from risk_manager      import RiskManager
from pause_manager     import pause_manager

# استخدم cTrader Open API مباشرة إذا كان ACCESS_TOKEN موجوداً
_USE_OPEN_API = bool(os.environ.get("CTRADER_ACCESS_TOKEN", "").strip())
if _USE_OPEN_API:
    from ctrader_api import CTraderOpenAPI

# Heartbeat file — watchdog checks this to detect hung brain
HEARTBEAT_FILE     = Path(tempfile.gettempdir()) / "gold_blueprint_heartbeat"
HEARTBEAT_INTERVAL = 30   # seconds
MAIN_AUDIT_LOG     = Path("brain_audit.jsonl")
MAIN_RETRY_BASE    = 5.0
MAIN_RETRY_MAX     = 60.0


def _append_main_audit(event: str, error: str, attempt: int) -> None:
    try:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "error": error,
            "attempt": attempt,
        }
        with MAIN_AUDIT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


async def _market_data_sync_loop(market_feed, analyzer):
    """
    Every 5 seconds, push the latest MarketDataFeed snapshot into
    MarketAnalyzer so its filters have current price, RSI, ATR, and pivots.
    """
    while True:
        snap = market_feed.snapshot
        if snap is not None:
            analyzer.update_market_data({
                'high':          snap.prev_high,
                'low':           snap.prev_low,
                'close':         snap.prev_close,
                'current_price': snap.current_price,
                'rsi_14':        snap.rsi_14,
                'atr_14':        snap.atr_14,
                'ema_50':        snap.ema_50,
                'close_history': getattr(snap, 'close_history', []),
            })
        await asyncio.sleep(5)


async def _heartbeat_loop():
    """
    Writes a Unix timestamp to HEARTBEAT_FILE every HEARTBEAT_INTERVAL seconds.
    watchdog.py reads this file — if it goes stale the watchdog restarts the brain.
    """
    logger.info(f"Heartbeat loop started → {HEARTBEAT_FILE} (every {HEARTBEAT_INTERVAL}s)")
    while True:
        try:
            HEARTBEAT_FILE.write_text(str(time.time()))
        except OSError as e:
            logger.warning(f"Heartbeat write failed: {e}")
        await asyncio.sleep(HEARTBEAT_INTERVAL)


async def main():
    # ── Queues ─────────────────────────────────────────
    signal_queue:    asyncio.Queue = asyncio.Queue(maxsize=100)
    news_queue:      asyncio.Queue = asyncio.Queue(maxsize=200)
    validated_queue: asyncio.Queue = asyncio.Queue(maxsize=50)

    # ── Core components ────────────────────────────────
    market_feed     = MarketDataFeed()
    news_feed       = NewsFeed()
    news_feed.start()   # runs in background thread — no await needed
    balance_manager = BalanceManager()
    channel_reporter = ChannelReporter()

    if _USE_OPEN_API:
        mcp_executor = CTraderOpenAPI(balance_manager=balance_manager)
        logger.info("  Executor:  cTrader Open API (مباشر — بدون ngrok)")
    else:
        mcp_executor = MCPExecutor(
            balance_manager  = balance_manager,
            channel_reporter = channel_reporter,
        )
        logger.info("  Executor:  MCP Local Server")

    be_monitor = BreakEvenMonitor(
        market_feed      = market_feed,
        fix_executor     = mcp_executor,
        channel_reporter = channel_reporter,
    )

    listener = TelegramListener(
        signal_queue     = signal_queue,
        news_queue       = news_queue,
        market_feed      = market_feed,
        be_monitor       = be_monitor,
        fix_executor     = mcp_executor,
        channel_reporter = channel_reporter,   # client wired after connect
    )

    analyzer = MarketAnalyzer(
        signal_queue     = signal_queue,
        news_queue       = news_queue,
        validated_queue  = validated_queue,
        balance_manager  = balance_manager,
        news_feed        = news_feed,        # فلتر الأخبار الاقتصادية
        channel_reporter = channel_reporter, # إرسال تقارير الرفض
        market_feed      = market_feed,      # بيانات RSI/ATR اللحظية
    )

    bridge = ExecutionBridge(
        validated_queue  = validated_queue,
        fix_executor     = mcp_executor,
        channel_reporter = channel_reporter,
    )
    # Fix (main.py:L200): load full persisted signal state before execution loop starts.
    await bridge.bootstrap_recovery()

    risk_manager = RiskManager(
        executor         = mcp_executor,
        channel_reporter = channel_reporter,
    )

    control_bot = ControlBot(
        balance_manager  = balance_manager,
        fix_executor     = mcp_executor,
        news_feed        = news_feed,
        market_feed      = market_feed,
        channel_reporter = channel_reporter,
    )

    broker_label = "cTrader Open API → demo.ctraderapi.com:5035" if _USE_OPEN_API else "cTrader MCP @ http://127.0.0.1:9876/mcp/"
    logger.info("=" * 65)
    logger.info("  GOLD BLUEPRINT TRADING SYSTEM v3.0")
    logger.info("  Python Brain — Fully Autonomous Production Stack")
    logger.info("=" * 65)
    logger.info("  Coroutines: MarketData | NewsCalendar | Telegram")
    logger.info("             5-Filter Analyzer | Open API Executor")
    logger.info("             ExecutionBridge | RiskManager | BreakEvenMonitor")
    logger.info("             BalanceManager | ControlBot | Heartbeat")
    logger.info(f"  Broker:    {broker_label}")
    logger.info("  Weekend gold fallback: XAUUSD/GOLD → PAXGUSD on Sat/Sun")
    logger.info(f"  Account:   {os.environ.get('CTRADER_ACCOUNT_ID','?')} (Demo)")
    logger.info("=" * 65)

    retry_delay = MAIN_RETRY_BASE
    retry_attempt = 0
    running = True
    try:
        while running:
            try:
                await asyncio.gather(
                    market_feed.run_forever(),                       # 1.  Live XAUUSD data
                    listener.run_with_reconnect(),                   # 2.  Telegram userbot
                    analyzer.run(),                                  # 3.  5-filter pipeline
                    mcp_executor.run_forever(),                      # 4.  cTrader API keepalive
                    bridge.relay_loop(),                             # 5.  Execution relay
                    be_monitor.run_forever(),                        # 6.  Breakeven monitor
                    risk_manager.run_forever(),                      # 7.  TP1/TP2 + Early BE
                    balance_manager.run_forever(),                   # 8.  Balance polling
                    control_bot.run_forever(),                       # 9.  Status reports
                    _heartbeat_loop(),                               # 10. Watchdog liveness
                    _market_data_sync_loop(market_feed, analyzer),  # 11. Market data → analyzer
                )
            except KeyboardInterrupt:
                logger.info("Shutdown requested")
                running = False
            except Exception as e:
                retry_attempt += 1
                # Fix (main.py:L236): audit fatal exceptions then retry with exponential backoff instead of abrupt exit.
                logger.critical(f"Fatal runtime error: {e}", exc_info=True)
                _append_main_audit("main_runtime_exception", str(e), retry_attempt)
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, MAIN_RETRY_MAX)
    finally:
        news_feed.stop()
        await listener.stop()
        try:
            HEARTBEAT_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        stats = bridge.stats()
        logger.info(f"Session stats: {stats}")
        logger.info("Gold Blueprint Brain — shutdown complete")
        _queue_listener.stop()


if __name__ == "__main__":
    asyncio.run(main())
