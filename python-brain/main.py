"""
Gold Blueprint Trading System — Python Brain
Full Stack Entry Point  (v4.0.0)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Signal flow:
  Telegram channels → [signal_queue] → MarketAnalyzer (5 filters + dynamic lot)
                    → [validated_queue] → ExecutionBridge (TTL check + audit)
                    → CTraderOpenAPI.execute_signal()
                    → cTrader TCP+TLS (demo.ctraderapi.com:5035)

Coroutines running in parallel (11 total):
  1.  MarketDataFeed.run_forever()          yfinance XAUUSD data, 60s
  2.  ForexNewsFeed.run_forever()           ForexFactory calendar, 5 min
  3.  TelegramListener.run_with_reconnect() Telegram userbot
  4.  MarketAnalyzer.run()                  5-filter pipeline
  5.  CTraderOpenAPI.run_forever()          cTrader TCP+TLS executor
  6.  ExecutionBridge.relay_loop()          Execution relay + audit
  7.  BreakEvenMonitor.run_forever()        Tier1/2 SL + trailing stop
  8.  BalanceManager.run_forever()          Balance polling (30s)
  9.  ControlBot.run_forever()              Telegram control commands
  10. _heartbeat_loop()                     Watchdog liveness signal
  11. _market_data_sync_loop()              Market data → analyzer (5s)
"""

import asyncio
import logging
import sys
import os
import time
from pathlib import Path

log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, log_level, logging.INFO),
    format='%(asctime)s [%(levelname)s] %(name)-16s: %(message)s',
    handlers=[
        logging.FileHandler('gold_blueprint.log'),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger('main')

from market_data_feed  import MarketDataFeed
from news_feed         import ForexNewsFeed
from telegram_listener import TelegramListener, BreakEvenMonitor
from market_analyzer   import MarketAnalyzer
from fix_executor      import MCPExecutor
from signal_queue      import ExecutionBridge
from balance_manager   import BalanceManager
from channel_reporter  import ChannelReporter
from control_bot       import ControlBot
from ctrader_api       import CTraderOpenAPI

_USE_OPEN_API = bool(os.environ.get("CTRADER_ACCESS_TOKEN", "").strip())

HEARTBEAT_FILE     = Path("/tmp/gold_blueprint_heartbeat")
HEARTBEAT_INTERVAL = 30


async def _market_data_sync_loop(market_feed, analyzer):
    while True:
        # Push per-symbol snapshots into the analyzer's market data map
        for symbol, snap in market_feed.all_snapshots().items():
            analyzer.update_market_data({
                symbol: {
                    'high':          snap.prev_high,
                    'low':           snap.prev_low,
                    'close':         snap.prev_close,
                    'current_price': snap.current_price,
                    'rsi_14':        snap.rsi_14,
                    'atr_14':        snap.atr_14,
                    'ema_50':        snap.ema_50,
                    'close_history': snap.close_history,
                }
            })
        await asyncio.sleep(5)


async def _heartbeat_loop():
    logger.info(f"Heartbeat loop started → {HEARTBEAT_FILE} (every {HEARTBEAT_INTERVAL}s)")
    while True:
        try:
            HEARTBEAT_FILE.write_text(str(time.time()))
        except OSError as e:
            logger.warning(f"Heartbeat write failed: {e}")
        await asyncio.sleep(HEARTBEAT_INTERVAL)


async def main():
    signal_queue:    asyncio.Queue = asyncio.Queue(maxsize=100)
    news_queue:      asyncio.Queue = asyncio.Queue(maxsize=200)
    validated_queue: asyncio.Queue = asyncio.Queue(maxsize=50)

    market_feed      = MarketDataFeed()
    news_feed        = ForexNewsFeed()
    balance_manager  = BalanceManager()
    channel_reporter = ChannelReporter()

    if _USE_OPEN_API:
        mcp_executor = CTraderOpenAPI(
            balance_manager  = balance_manager,
            channel_reporter = channel_reporter,
        )
        executor_label = "cTrader Open API → demo.ctraderapi.com:5035"
    else:
        mcp_executor = MCPExecutor(
            balance_manager  = balance_manager,
            channel_reporter = channel_reporter,
        )
        executor_label = "MCP Local Server @ http://127.0.0.1:9876/mcp/"

    be_monitor = BreakEvenMonitor(
        market_feed      = market_feed,
        fix_executor     = mcp_executor,
        channel_reporter = channel_reporter,
    )

    listener = TelegramListener(
        signal_queue = signal_queue,
        news_queue   = news_queue,
        market_feed  = market_feed,
        be_monitor   = be_monitor,
    )

    channel_reporter.set_client(listener.client)

    analyzer = MarketAnalyzer(
        signal_queue    = signal_queue,
        news_queue      = news_queue,
        validated_queue = validated_queue,
        balance_manager = balance_manager,
    )

    bridge = ExecutionBridge(
        validated_queue  = validated_queue,
        fix_executor     = mcp_executor,
        channel_reporter = channel_reporter,
        be_monitor       = be_monitor,
    )

    control_bot = ControlBot(
        balance_manager = balance_manager,
        fix_executor    = mcp_executor,
        news_feed       = news_feed,
        market_feed     = market_feed,
    )

    logger.info("=" * 65)
    logger.info("  GOLD BLUEPRINT TRADING SYSTEM v4.0.0")
    logger.info("  Python Brain — Fully Autonomous Production Stack")
    logger.info("=" * 65)
    logger.info(f"  Executor:  {executor_label}")
    logger.info(f"  Account:   {os.environ.get('CTRADER_ACCOUNT_ID','?')} ({os.environ.get('CTRADER_MODE','demo').upper()})")
    logger.info("  Filters:   5-filter pipeline (News + Pivot + RSI + Risk + Balance)")
    logger.info("=" * 65)

    # coroutine #12: token renewal (فقط مع cTrader Open API)
    extra_coros = []
    if _USE_OPEN_API and hasattr(mcp_executor, "_token_renewal_loop"):
        extra_coros.append(mcp_executor._token_renewal_loop())

    try:
        await asyncio.gather(
            market_feed.run_forever(),
            news_feed.run_forever(),
            listener.run_with_reconnect(),
            analyzer.run(),
            mcp_executor.run_forever(),
            bridge.relay_loop(),
            be_monitor.run_forever(),
            balance_manager.run_forever(),
            control_bot.run_forever(),
            _heartbeat_loop(),
            _market_data_sync_loop(market_feed, analyzer),
            *extra_coros,
        )
    except KeyboardInterrupt:
        logger.info("Shutdown requested")
    except Exception as e:
        logger.critical(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)
    finally:
        await listener.stop()
        try:
            HEARTBEAT_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        stats = bridge.stats()
        logger.info(f"Session stats: {stats}")
        logger.info("Gold Blueprint Brain — shutdown complete")


if __name__ == "__main__":
    asyncio.run(main())
