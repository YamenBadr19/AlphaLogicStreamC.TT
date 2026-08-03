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
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from asyncio import Queue

from signal_parser import signal_parser, command_parser

logger = logging.getLogger("telegram")

# Maximum number of telegram_message_id → position_id mappings to keep in memory.
# Oldest entries are evicted when the limit is reached.
_POSITION_META_MAXSIZE = 500

# Maximum number of chat-name entries to cache.
_CHAT_NAME_CACHE_MAXSIZE = 200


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
        fix_executor=None,
        channel_reporter=None,
    ):
        self.signal_queue = signal_queue
        self.news_queue = news_queue
        self.market_feed = market_feed
        self.be_monitor = be_monitor
        self.fix_executor = fix_executor
        self.channel_reporter = channel_reporter
        self.client = None
        self._running = False

        # Maps Telegram message_id → cTrader position_id.
        # Bounded OrderedDict: oldest entries evicted when _POSITION_META_MAXSIZE is exceeded.
        self._position_meta: OrderedDict[int, str] = OrderedDict()

        # Cache for chat/entity names to avoid repeated Telethon lookups.
        self._chat_name_cache: OrderedDict[int, str] = OrderedDict()

        logger.info("TelegramListener v5.0 initialized")

    def register_position(self, telegram_message_id: int, position_id: str):
        """
        Called by the execution bridge after a position is opened.
        Links the originating Telegram message to the cTrader position.
        Evicts the oldest entry when the bounded cache is full.
        """
        self._position_meta[telegram_message_id] = position_id
        self._position_meta.move_to_end(telegram_message_id)
        while len(self._position_meta) > _POSITION_META_MAXSIZE:
            evicted_id, evicted_pos = self._position_meta.popitem(last=False)
            logger.debug("_position_meta: evicted oldest entry msg_id=%d pos_id=%s", evicted_id, evicted_pos)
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

                # Wire the live client into channel_reporter now that it's connected
                if self.channel_reporter:
                    self.channel_reporter.set_client(self.client)
                    # Fix (telegram_listener.py:L118): boot recovery reads only latest bot state message then reconciles with live cTrader positions.
                    try:
                        for _ in range(6):
                            if self.fix_executor and hasattr(self.fix_executor, "_refresh_reconcile"):
                                await self.fix_executor._refresh_reconcile()
                            await asyncio.sleep(1.5)
                            positions = self.fix_executor.get_positions() if self.fix_executor else []
                            if positions or _ >= 2:
                                break
                        await self.channel_reporter.recover_lightweight_state(self.fix_executor)
                    except Exception as e:
                        logger.error(f"Lightweight recovery failed: {e}")

                # Wire client into pause_manager for inline buttons
                from pause_manager import pause_manager as _pm
                _pm.set_dependencies(
                    executor    = self.fix_executor,
                    client      = self.client,
                    notify_chat = int(os.environ.get("TEST_CHANNEL_ID", 0)) or None,
                )

                @self.client.on(events.NewMessage)
                async def handler(event):
                    try:
                        await self._handle_message(event, signals_folder_id, news_folder_id)
                    except Exception as e:
                        logger.error(f"Message handler error: {e}")

                @self.client.on(events.CallbackQuery)
                async def callback_handler(event):
                    try:
                        from pause_manager import pause_manager as _pm2
                        await _pm2.handle_callback(event, self.fix_executor)
                    except Exception as e:
                        logger.error(f"Callback handler error: {e}")

                logger.info("✓ TELEGRAM LISTENER ACTIVE")
                await self.client.run_until_disconnected()

        except Exception as e:
            logger.error(f"Telegram connection failed: {e}")
            raise

    async def _handle_message(self, event, signals_folder_id: int, news_folder_id: int):
        """
        Route incoming messages:
          0. Log every received message (DEBUG MODE)
          1. Control commands (testbuy, pause, resume, close all, BE)
          2. Reply-based commands (close/BE on specific position)
          3. Signal parsing (BUY/SELL/شراء/بيع)
          4. News queue
        """
        msg = event.message
        text = msg.text or msg.message or ""
        if not text.strip():
            return

        chat_id = event.chat_id
        msg_id  = msg.id
        reply_to_id = msg.reply_to_msg_id  # None if not a reply

        # ── 📡 طباعة كل رسالة واردة — مفيد للتشخيص ──────────────────────
        logger.info(
            f"📩 رسالة واردة | chat={chat_id} | msg={msg_id} | "
            f"reply_to={reply_to_id} | text={text[:120]!r}"
        )

        stripped = text.strip().lower()

        # ── وضع Debug: طباعة تفاصيل التحليل لرسائل التداول ──────────────
        _TRADE_KEYWORDS = ("buy", "sell", "شراء", "بيع", "long", "short",
                           "xauusd", "gold", "ذهب")
        _is_trade_msg = any(kw in stripped for kw in _TRADE_KEYWORDS)
        if _is_trade_msg:
            logger.info(
                f"🔍 DEBUG parse | chat={chat_id} | "
                f"signals_folder={signals_folder_id} | "
                f"is_signals_chat={'YES' if (signals_folder_id == 0 or chat_id == signals_folder_id) else 'NO — FILTERED OUT'} | "
                f"text={text[:200]!r}"
            )

        # ── 0. أمر اختباري فوري بدون فلاتر ──────────────────────────────
        if stripped in ("/testbuy", "تجربة شراء", "/test_buy"):
            logger.info(f"🧪 TEST BUY received from chat={chat_id}")
            ok = await self.fix_executor.test_market_buy() if self.fix_executor else False
            reply = ("✅ تم إرسال صفقة اختبار XAUUSD BUY 0.01L إلى cTrader"
                     if ok else "❌ فشل إرسال الصفقة — تحقق من اتصال cTrader")
            await self._reply(chat_id, reply)
            return

        # ── 1. أوامر الإيقاف المؤقت ──────────────────────────────────────
        from pause_manager import pause_manager
        if stripped.startswith("/pause ") or stripped == "/pause":
            arg = stripped.replace("/pause", "").strip() or "infinite"
            msg = await pause_manager.pause(arg, chat_id=chat_id)
            await self._reply(chat_id, msg)
            return

        if stripped in ("ايقاف حتى اشعار اخر", "إيقاف حتى إشعار آخر",
                         "حتى اشعار اخر", "إيقاف نهائي"):
            msg = await pause_manager.pause("infinite", chat_id=chat_id)
            await self._reply(chat_id, msg)
            return

        # ── 2. أوامر استئناف التشغيل ─────────────────────────────────────
        if stripped in ("/resume", "استمر", "تشغيل", "شغّل", "شغل", "استأنف"):
            msg = await pause_manager.resume()
            await self._reply(chat_id, msg)
            return

        # ── 3. إغلاق الكل / إيقاف للجميع ────────────────────────────────
        _is_master = self._is_master_chat(chat_id)
        if stripped in ("إغلاق الكل", "اغلاق الكل", "إيقاف للجميع",
                         "ايقاف للجميع", "close all", "closeall"):
            if self.fix_executor:
                if _is_master:
                    n = await self.fix_executor.close_all()
                    await self._reply(chat_id, f"✅ أُغلقت {n} صفقة (جميع الحساب)")
                else:
                    n = await self.fix_executor.close_by_channel(chat_id)
                    await self._reply(chat_id, f"✅ أُغلقت {n} صفقة لهذه القناة")
            return

        # ── 4. تأمين كل صفقات القناة ─────────────────────────────────────
        if stripped in ("تأمين", "يأمن", "أمّن", "أمن الكل", "secure all"):
            if self.fix_executor:
                n = await self.fix_executor.be_by_channel(
                    None if _is_master else chat_id
                )
                await self._reply(chat_id, f"🔵 تأمين {n} صفقة — SL انتقل لنقطة الدخول")
            return

        # ── 5. أوامر الرد على توصية (reply-based) ───────────────────────
        if reply_to_id is not None:
            position_id = self.get_position_for_message(reply_to_id)
            if position_id:
                command = command_parser.parse_command(text)
                if command:
                    logger.info(f"Command [{command}] → position {position_id}")
                    await self._dispatch_command(command, position_id, chat_id)
                    return

        # ── 6. توجيه قنوات الأخبار ───────────────────────────────────────
        # إذا كانت الرسالة من قناة الأخبار المحددة فقط → أخبار
        is_news = (news_folder_id != 0 and chat_id == news_folder_id)
        if is_news:
            await self.news_queue.put({"text": text, "chat_id": chat_id, "msg_id": msg_id})
            logger.debug(f"→ News queue: chat={chat_id}")
            return

        # ── فلتر القناة الاختياري ─────────────────────────────────────────
        # signals_folder_id == 0  →  اقبل من أي قناة (الوضع الافتراضي والموصى به)
        # signals_folder_id != 0  →  اقبل من القناة المحددة فقط + سجّل الرفض
        if signals_folder_id != 0 and chat_id != signals_folder_id:
            logger.warning(
                f"⚠️ رسالة من قناة غير مُفعَّلة: chat={chat_id} "
                f"(SIGNALS_FOLDER_ID={signals_folder_id}) — "
                f"اضبط SIGNALS_FOLDER_ID=0 لقبول جميع القنوات | "
                f"text={text[:60]!r}"
            )
            return

        # ── 7. تحليل الإشارة التجارية ────────────────────────────────────
        logger.info(f"🔎 محاولة تحليل إشارة | chat={chat_id} | text={text[:100]!r}")
        parsed = signal_parser.parse(text, reply_to_id=reply_to_id)
        if not parsed:
            logger.info(
                f"⚪ لم تُتعرَّف كإشارة | chat={chat_id} | text={text[:100]!r}"
            )
            return

        # حاول الحصول على اسم القناة لإضافته لتقارير الرفض
        source_name = await self._get_chat_name(chat_id)

        signal_dict = {
            "symbol":               parsed.symbol,
            "buy":                  parsed.side == "BUY",
            "side":                 parsed.side,
            "entry_price":          parsed.entry_price,
            "stop_loss":            parsed.stop_loss,
            "take_profit":          parsed.take_profit,
            "format_type":          parsed.format_type,
            "raw_message":          parsed.raw_message,
            "telegram_message_id":  msg_id,
            "telegram_chat_id":     chat_id,
            "source_channel_name":  source_name,   # اسم القناة للتقارير
            "reply_to_message_id":  reply_to_id,
            "received_at":          datetime.now(timezone.utc).isoformat(),
            "bypass_filters":       self._is_test_channel(chat_id),
        }

        await self.signal_queue.put(signal_dict)
        logger.info(
            f"→ Queue: {parsed.symbol} {parsed.side} @ {parsed.entry_price} "
            f"[{parsed.format_type}] msg={msg_id}"
            + (" [BYPASS]" if signal_dict["bypass_filters"] else "")
        )

    async def _dispatch_command(self, command: str, position_id: str,
                               chat_id: int = None):
        """تنفيذ أمر إدارة الصفقة."""
        ex = self.fix_executor
        if command == "close":
            if ex:
                ok = await ex.close_position(position_id)
                await self._reply(chat_id, "✅ تم إغلاق الصفقة" if ok
                                  else "❌ فشل إغلاق الصفقة")
        elif command == "breakeven":
            if self.be_monitor:
                await self.be_monitor.move_to_breakeven(position_id)
            elif ex:
                await ex._modify_stop_loss(position_id,
                    ex.positions[position_id].entry_price
                    if position_id in ex.positions else 0)
        elif command == "partial_close":
            if self.be_monitor:
                await self.be_monitor.partial_close_and_breakeven(position_id)

    async def _get_chat_name(self, chat_id: int) -> str:
        """
        Return the name/username of a chat, caching results to avoid
        repeated Telethon entity lookups on every signal.
        The cache is bounded to _CHAT_NAME_CACHE_MAXSIZE entries (LRU-style eviction).
        """
        # Return cached result if available
        if chat_id in self._chat_name_cache:
            self._chat_name_cache.move_to_end(chat_id)
            return self._chat_name_cache[chat_id]

        if not self.client:
            return f"chat:{chat_id}"

        try:
            entity = await self.client.get_entity(chat_id)
            title  = getattr(entity, 'title', None) or getattr(entity, 'username', None)
            name   = title or f"chat:{chat_id}"
        except Exception:
            name = f"chat:{chat_id}"

        # Store in cache with eviction
        self._chat_name_cache[chat_id] = name
        self._chat_name_cache.move_to_end(chat_id)
        while len(self._chat_name_cache) > _CHAT_NAME_CACHE_MAXSIZE:
            self._chat_name_cache.popitem(last=False)

        return name

    async def _reply(self, chat_id, text: str):
        """إرسال رد — يفشل بصمت إذا تعذّر الإرسال."""
        if self.client and chat_id:
            try:
                await self.client.send_message(chat_id, text)
            except Exception as e:
                logger.warning(f"_reply failed: {e}")

    def _is_test_channel(self, chat_id: int) -> bool:
        """هل هذه رسالة من قناة الاختبار؟ (TEST_CHANNEL_ID)"""
        import os
        test_id = int(os.environ.get("TEST_CHANNEL_ID", "0"))
        return test_id != 0 and chat_id == test_id

    def _is_master_chat(self, chat_id: int) -> bool:
        """
        هل المحادثة مصدر موثوق (دردشة خاصة أو قناة التقارير الرئيسية)؟
        - الدردشات الخاصة: chat_id > 0
        - قناة TEST_CHANNEL_ID (مُعرَّفة في البيئة)
        """
        import os
        master = int(os.environ.get("TEST_CHANNEL_ID", "0"))
        return chat_id > 0 or chat_id == master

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
