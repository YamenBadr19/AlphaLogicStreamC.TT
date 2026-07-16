"""
telegram_listener.py — Telegram Signal Listener & Break-Even Monitor v5.0
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
New in v5.0:
  - Multi-format signal parsing (formal/american/arabic/mixed)
  - Reply/Tag system: links Telegram message_id → cTrader position_id
  - Break-even command via reply (أمن / secure / BE)
  - Partial-close + break-even command via reply (أمن وخذ ثاني / close half)
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from asyncio import Queue

from signal_parser import signal_parser, command_parser

logger = logging.getLogger("telegram")


class TelegramListener:
    """
    Listens for trading signals and management commands from Telegram.
    Supports multi-format parsing and reply-based position management.
    """

    def __init__(
        self,
        signal_queue: Queue,
        news_queue: Queue,
        market_feed=None,
        be_monitor=None,
    ):
        self.signal_queue = signal_queue
        self.news_queue = news_queue
        self.market_feed = market_feed
        self.be_monitor = be_monitor
        self.client = None
        self._running = False

        # Maps Telegram message_id → cTrader position_id
        # Persisted in memory; survives reconnects within the same process
        self._position_meta: Dict[int, str] = {}

        logger.info("TelegramListener v5.0 initialized")

    def register_position(self, telegram_message_id: int, position_id: str):
        """
        Called by the execution bridge after a position is opened.
        Links the originating Telegram message to the cTrader position.
        """
        self._position_meta[telegram_message_id] = position_id
        logger.info(f"Registered: msg_id={telegram_message_id} → pos_id={position_id}")

    def get_position_for_message(self, telegram_message_id: int) -> Optional[str]:
        return self._position_meta.get(telegram_message_id)

    async def run_with_reconnect(self):
        self._running = True
        reconnect_delay = 5.0

        while self._running:
            try:
                await self._connect_and_listen()
            except Exception as e:
                logger.error(f"Telegram listener error: {e}")
                await asyncio.sleep(reconnect_delay)
                reconnect_delay = min(reconnect_delay * 1.5, 60.0)

    async def _connect_and_listen(self):
        try:
            from telethon import TelegramClient, events
            from telethon.sessions import StringSession
            import os

            api_id   = int(os.environ.get("TELEGRAM_API_ID", 0))
            api_hash = os.environ.get("TELEGRAM_API_HASH", "")
            session  = os.environ.get("TELEGRAM_STRING_SESSION", "")

            if not all([api_id, api_hash, session]):
                logger.error("Telegram credentials missing — check TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_STRING_SESSION")
                await asyncio.sleep(30)
                return

            signals_folder_id = int(os.environ.get("SIGNALS_FOLDER_ID", 0))
            news_folder_id    = int(os.environ.get("NEWS_FOLDER_ID", 0))

            self.client = TelegramClient(StringSession(session), api_id, api_hash)

            async with self.client:
                me = await self.client.get_me()
                logger.info(f"✓ Connected as: {me.first_name} (@{me.username})")

                @self.client.on(events.NewMessage)
                async def handler(event):
                    try:
                        await self._handle_message(event, signals_folder_id, news_folder_id)
                    except Exception as e:
                        logger.error(f"Message handler error: {e}")

                logger.info("✓ TELEGRAM LISTENER ACTIVE")
                await self.client.run_until_disconnected()

        except Exception as e:
            logger.error(f"Telegram connection failed: {e}")
            raise

    async def _handle_message(self, event, signals_folder_id: int, news_folder_id: int):
        """
        Route incoming messages:
          1. Reply to a known signal → management command (BE, partial close)
          2. Signal channel message  → parse as trading signal
          3. News channel message    → forward to news queue
        """
        msg = event.message
        text = msg.text or msg.message or ""
        if not text.strip():
            return

        chat_id = event.chat_id
        msg_id  = msg.id
        reply_to_id = msg.reply_to_msg_id  # None if not a reply

        # ── 1. Reply-based management command ─────────────────────────────
        if reply_to_id is not None:
            position_id = self.get_position_for_message(reply_to_id)
            if position_id:
                command = command_parser.parse_command(text)
                if command:
                    logger.info(f"Command [{command}] → position {position_id}")
                    await self._dispatch_command(command, position_id)
                    return
                # Not a management command — may still be a new signal
                # Fall through to signal parsing

        # ── 2. Determine folder membership ────────────────────────────────
        # In production, check if chat_id is in the signals or news folder.
        # For simplicity we check against folder IDs directly.
        # Folder IDs from config are dialog filter IDs — the listener
        # subscribes to individual channels inside those folders.
        is_signals = (signals_folder_id == 0 or chat_id == signals_folder_id)
        is_news    = (news_folder_id != 0 and chat_id == news_folder_id)

        if is_news and not is_signals:
            await self.news_queue.put({"text": text, "chat_id": chat_id, "msg_id": msg_id})
            return

        if not is_signals:
            return

        # ── 3. Parse as signal ─────────────────────────────────────────────
        parsed = signal_parser.parse(text, reply_to_id=reply_to_id)
        if not parsed:
            logger.debug(f"No signal found in message: {text[:80]!r}")
            return

        signal_dict = {
            "symbol":              parsed.symbol,
            "buy":                 parsed.side == "BUY",
            "side":                parsed.side,
            "entry_price":         parsed.entry_price,
            "stop_loss":           parsed.stop_loss,
            "take_profit":         parsed.take_profit,
            "format_type":         parsed.format_type,
            "raw_message":         parsed.raw_message,
            "telegram_message_id": msg_id,
            "telegram_chat_id":    chat_id,
            "reply_to_message_id": reply_to_id,
            "received_at":         datetime.now(timezone.utc).isoformat(),
        }

        await self.signal_queue.put(signal_dict)
        logger.info(
            f"→ Queue: {parsed.symbol} {parsed.side} @ {parsed.entry_price} "
            f"[{parsed.format_type}] msg={msg_id}"
        )

    async def _dispatch_command(self, command: str, position_id: str):
        """
        Send position management command to the execution bridge / cTrader API.
        """
        if self.be_monitor:
            if command == "breakeven":
                await self.be_monitor.move_to_breakeven(position_id)
            elif command == "partial_close":
                await self.be_monitor.partial_close_and_breakeven(position_id)

    async def stop(self):
        self._running = False
        if self.client:
            await self.client.disconnect()


class BreakEvenMonitor:
    """
    Monitors open positions and applies smart break-even and trailing stops.
    Also handles manual break-even and partial-close commands from Telegram replies.
    """

    def __init__(self, market_feed=None, fix_executor=None, channel_reporter=None):
        self.market_feed = market_feed
        self.fix_executor = fix_executor
        self.channel_reporter = channel_reporter
        self._running = False
        logger.info("BreakEvenMonitor initialized")

    async def run_forever(self):
        self._running = True
        logger.info("BreakEvenMonitor started")

        while self._running:
            try:
                if self.fix_executor:
                    positions = self.fix_executor.get_positions()
                    for pos in positions:
                        await self._evaluate_position(pos)
                await asyncio.sleep(10)
            except Exception as e:
                logger.error(f"BreakEvenMonitor error: {e}")
                await asyncio.sleep(5)

    async def move_to_breakeven(self, position_id: str):
        """
        Manual break-even: move SL to entry price for a specific position.
        Called when the bot receives an 'أمن / secure' reply command.
        """
        if not self.fix_executor:
            return
        positions = self.fix_executor.get_positions()
        for pos in positions:
            if pos.position_id == position_id:
                if pos.stop_loss != pos.entry_price:
                    await self.fix_executor._modify_stop_loss(position_id, pos.entry_price)
                    logger.info(f"✓ BE applied via command: {position_id} SL→{pos.entry_price}")
                    if self.channel_reporter:
                        await self.channel_reporter.report_breakeven(pos)
                return

    async def partial_close_and_breakeven(self, position_id: str):
        """
        Partial close + break-even: close 50% of volume, move SL to entry on remainder.
        Called when bot receives 'أمن وخذ ثاني / close half' reply command.
        """
        if not self.fix_executor:
            return
        positions = self.fix_executor.get_positions()
        for pos in positions:
            if pos.position_id == position_id:
                half_volume = round(pos.volume / 2, 2)
                # 1. Partial close
                await self.fix_executor.partial_close(position_id, half_volume)
                logger.info(f"✓ Partial close {half_volume}L: {position_id}")
                # 2. Move SL to break-even on remaining
                await self.fix_executor._modify_stop_loss(position_id, pos.entry_price)
                logger.info(f"✓ BE on remainder: {position_id} SL→{pos.entry_price}")
                if self.channel_reporter:
                    await self.channel_reporter.report_partial_close(pos, half_volume)
                return

    async def _evaluate_position(self, position: Any):
        """Automatic break-even at +15 pips profit."""
        try:
            pnl_pips = position.profit_loss_pips()
            if pnl_pips >= 15:
                if position.buy and position.stop_loss < position.entry_price:
                    await self.fix_executor._modify_stop_loss(
                        position.position_id, position.entry_price
                    )
                    logger.info(f"✓ Auto BE: {position.symbol} @ {position.entry_price:.5f}")
                elif not position.buy and position.stop_loss > position.entry_price:
                    await self.fix_executor._modify_stop_loss(
                        position.position_id, position.entry_price
                    )
                    logger.info(f"✓ Auto BE: {position.symbol} @ {position.entry_price:.5f}")
        except Exception as e:
            logger.warning(f"Error evaluating position: {e}")

    async def stop(self):
        self._running = False


# Keep backward-compatible imports
SignalParser = signal_parser.__class__
TradingSignal = None  # replaced by ParsedSignal in signal_parser.py
