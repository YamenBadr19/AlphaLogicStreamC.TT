"""
telegram_listener.py — Telegram Userbot Signal Listener
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Listens on Telegram channels using a full MTProto userbot (Telethon).
Parses XAUUSD BUY/SELL signals and puts them in signal_queue.

Signal format supported:
  Gold BUY  (or SELL)
  Entry: 2340.50
  SL: 2330.00
  TP: 2355.00

Also includes:
  - BreakEvenMonitor: autonomous Tier1/2 SL management
  - SignalParser: regex-based parser for various broker formats
"""

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional, Dict, List

logger = logging.getLogger('telegram')

TELEGRAM_API_ID         = int(os.environ.get("TELEGRAM_API_ID",   "0"))
TELEGRAM_API_HASH       = os.environ.get("TELEGRAM_API_HASH",     "")
TELEGRAM_PHONE          = os.environ.get("TELEGRAM_PHONE",        "")
TELEGRAM_STRING_SESSION = os.environ.get("TELEGRAM_STRING_SESSION", "")
SESSION_NAME            = os.environ.get("SESSION_NAME", "gold_blueprint_session")
SIGNALS_FOLDER_ID       = int(os.environ.get("SIGNALS_FOLDER_ID", "0"))
NEWS_FOLDER_ID          = int(os.environ.get("NEWS_FOLDER_ID",    "0"))

RECONNECT_BASE   = 15.0
RECONNECT_MAX    = 300.0
BE_CHECK_SECS    = 30.0

TRADING_SYMBOL   = os.environ.get("TRADING_SYMBOL", "XAUUSD")
TRADING_KEYWORDS = (TRADING_SYMBOL.lower(), "xauusd", "gold", "au", "xau/usd", "btc", "btcusd", "bitcoin", "btc/usd")
BUY_KEYWORDS     = ("buy", "long", "bull", "comprar")
SELL_KEYWORDS    = ("sell", "short", "bear", "vender")


@dataclass
class TradingSignal:
    signal_type:      str   = "BUY"
    symbol:           str   = "XAUUSD"
    entry_price:      float = 0.0
    stop_loss:        float = 0.0
    take_profit:      float = 0.0
    lot_size:         float = 0.01
    confidence:       float = 0.0
    confluence_level: int   = 0
    source_channel:   str   = ""      # channel ID or peer id
    channel_name:     str   = ""      # human-readable channel name
    admin_name:       str   = ""      # admin/sender display name
    raw_text:         str   = ""
    timestamp:        str   = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def confidence_score(self) -> float:
        """Backward-compatible alias used by validation tests."""
        return self.confidence

    def to_dict(self) -> Dict:
        return asdict(self)

    def is_valid(self) -> bool:
        if not (
            self.entry_price > 0 and
            self.stop_loss > 0 and
            self.take_profit > 0 and
            self.entry_price != self.stop_loss and
            self.entry_price != self.take_profit
        ):
            return False

        if self.signal_type == "BUY":
            return self.stop_loss < self.entry_price < self.take_profit
        if self.signal_type == "SELL":
            return self.take_profit < self.entry_price < self.stop_loss
        return False

    def rr_ratio(self) -> float:
        profit_dist = abs(self.take_profit - self.entry_price)
        loss_dist = abs(self.entry_price - self.stop_loss)
        return round(profit_dist / loss_dist, 2) if loss_dist > 0 else 0.0


class SignalParser:
    """Regex-based parser for XAUUSD trading signals."""

    _PRICE = r"[\$:]?\s*([\d]+(?:[.,]\d+)?)"
    _PATTERNS = {
        "entry":  re.compile(r"(?:entry|enter|@|price|ep|entry\s*price|at)" + _PRICE, re.I),
        "sl":     re.compile(r"(?:s[.]?l[.]?|stop[-\s]?loss|stoploss)" + _PRICE, re.I),
        "tp":     re.compile(r"(?:t[.]?p[.]?\s*(?:1|:|)|take[-\s]?profit\s*(?:1)?)" + _PRICE, re.I),
    }

    @classmethod
    def _detect_symbol(cls, text: str) -> str:
        t = text.lower()
        if any(kw in t for kw in ("btc", "btcusd", "bitcoin", "btc/usd")):
            return "BTCUSD"
        if any(kw in t for kw in ("xauusd", "gold", "au", "xau/usd", "gc=f")):
            return "XAUUSD"
        return "XAUUSD"

    @classmethod
    def parse(cls, text: str, source_channel: str = "") -> Optional[TradingSignal]:
        t = text.lower()
        symbol = cls._detect_symbol(text)
        if not any(kw in t for kw in TRADING_KEYWORDS):
            return None

        direction: Optional[str] = None
        if any(kw in t for kw in BUY_KEYWORDS):
            direction = "BUY"
        elif any(kw in t for kw in SELL_KEYWORDS):
            direction = "SELL"
        if direction is None:
            return None

        def _extract(pattern) -> Optional[float]:
            m = pattern.search(text)
            if not m:
                return None
            try:
                return float(m.group(1).replace(",", ""))
            except ValueError:
                return None

        entry = _extract(cls._PATTERNS["entry"])
        sl    = _extract(cls._PATTERNS["sl"])
        tp    = _extract(cls._PATTERNS["tp"])

        if entry is None:
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            for i, line in enumerate(lines):
                if re.search(r"xauusd|gold|btc|btcusd|bitcoin", line, re.I) and i + 1 < len(lines):
                    try:
                        entry = float(re.sub(r"[^\d.]", "", lines[i + 1]))
                    except ValueError:
                        pass

        if not (entry and sl and tp):
            return None

        sig = TradingSignal(
            signal_type    = direction,
            symbol         = symbol,
            entry_price    = entry,
            stop_loss      = sl,
            take_profit    = tp,
            confidence     = cls._confidence(direction, entry, sl, tp),
            source_channel = source_channel,
            raw_text       = text[:500],
        )
        return sig if sig.is_valid() else None

    @classmethod
    def parse_signal(cls, text: str, source_channel: str = "") -> Optional[TradingSignal]:
        """Backward-compatible wrapper for older callers/tests."""
        return cls.parse(text, source_channel=source_channel)

    @staticmethod
    def _confidence(direction: str, entry: float, sl: float, tp: float) -> float:
        risk = abs(entry - sl)
        reward = abs(tp - entry)
        if risk <= 0:
            return 0.0

        rr = reward / risk
        base = min(rr / 3.0, 1.0)

        if direction == "BUY" and sl < entry < tp:
            return base
        if direction == "SELL" and tp < entry < sl:
            return base
        return 0.0


class BreakEvenMonitor:
    """
    Autonomous Break-Even & Trailing Stop Manager.
    Runs every BE_CHECK_SECS seconds.
    Tier 1: when price reaches 50% of TP distance → SL → Entry
    Tier 2: when price reaches 80% of TP distance → SL → 50%
    """

    def __init__(self, market_feed, fix_executor, channel_reporter=None):
        self._feed       = market_feed
        self._executor   = fix_executor
        self._reporter   = channel_reporter
        self._positions: Dict[str, dict] = {}
        self._tiers:     Dict[str, set]  = {}
        logger.info("BreakEvenMonitor initialized")

    def register_position(self, pos_id: str, signal_dict: dict):
        self._positions[pos_id] = signal_dict.copy()
        self._tiers[pos_id]     = set()
        logger.info(f"[BE] Registered position {pos_id} ({signal_dict.get('symbol', 'XAUUSD')})")

    def unregister_position(self, pos_id: str):
        self._positions.pop(pos_id, None)
        self._tiers.pop(pos_id, None)

    async def _check_position(self, pos_id: str, sig: dict, current_price: float):
        direction  = sig.get("signal_type", "BUY")
        symbol     = sig.get("symbol", "XAUUSD")
        entry      = float(sig.get("entry_price", 0))
        sl         = float(sig.get("stop_loss",   0))
        tp1        = float(sig.get("take_profit", 0))
        tiers_hit  = self._tiers.get(pos_id, set())

        full_dist = abs(tp1 - entry)
        if full_dist <= 0:
            return

        if direction == "BUY":
            progress = (current_price - entry) / full_dist
        else:
            progress = (entry - current_price) / full_dist

        if progress >= 0.5 and "T1" not in tiers_hit:
            tiers_hit.add("T1")
            new_sl = entry
            logger.info(f"[BE] T1 triggered on {pos_id} | SL → Entry {new_sl:.2f}")
            await self._executor.modify_position_sl({
                "positionId": pos_id, "stop_loss": new_sl, "take_profit": tp1,
            })
            if self._reporter:
                await self._reporter.update_tp1(pos_id, current_price)

        if progress >= 0.8 and "T2" not in tiers_hit:
            tiers_hit.add("T2")
            tier1_price = entry + (full_dist * 0.5) * (1 if direction == "BUY" else -1)
            logger.info(f"[BE] T2 triggered on {pos_id} | SL → 50% {tier1_price:.2f}")
            await self._executor.modify_position_sl({
                "positionId": pos_id, "stop_loss": tier1_price, "take_profit": tp1,
            })
            if self._reporter:
                await self._reporter.update_tp2(pos_id, current_price)

    async def run_forever(self):
        logger.info(f"BreakEvenMonitor running (check every {BE_CHECK_SECS}s)")
        while True:
            await asyncio.sleep(BE_CHECK_SECS)
            if not self._positions:
                continue
            for pos_id, sig in list(self._positions.items()):
                try:
                    symbol = sig.get("symbol", "XAUUSD")
                    snap = self._feed.snapshot_for(symbol)
                    current_price = snap.current_price
                    if not current_price:
                        continue
                    await self._check_position(pos_id, sig, current_price)
                except Exception as e:
                    logger.error(f"[BE] Error checking {pos_id}: {e}")


class TelegramListener:
    def __init__(
        self,
        signal_queue: asyncio.Queue,
        news_queue:   asyncio.Queue,
        market_feed,
        be_monitor:   BreakEvenMonitor,
    ):
        self.signal_queue = signal_queue
        self.news_queue   = news_queue
        self.market_feed  = market_feed
        self.be_monitor   = be_monitor
        self._running           = False
        self._client            = None
        self._msg_count         = 0
        self._sig_count         = 0
        self._signal_peer_ids:  set = set()   # IDs للقنوات في مجلد الإشارات
        self._news_peer_ids:    set = set()   # IDs للقنوات في مجلد الأخبار
        logger.info("TelegramListener initialized")
        self._init_client()

    def _init_client(self):
        try:
            from telethon import TelegramClient
            from telethon.sessions import StringSession

            if TELEGRAM_STRING_SESSION:
                self._client = TelegramClient(
                    StringSession(TELEGRAM_STRING_SESSION),
                    TELEGRAM_API_ID,
                    TELEGRAM_API_HASH,
                )
                logger.info("Telethon: using StringSession (silent mode)")
            else:
                self._client = TelegramClient(
                    SESSION_NAME,
                    TELEGRAM_API_ID,
                    TELEGRAM_API_HASH,
                )
                logger.info(f"Telethon: using file session '{SESSION_NAME}'")
        except Exception as e:
            logger.error(f"Telethon init failed: {e}")

    @property
    def client(self):
        return self._client

    async def _load_folder_peers(self):
        """
        يحمّل معرفات القنوات من مجلدَي Signals وNews عبر GetDialogFiltersRequest.
        إذا لم تكن المجلدات محددة → يستمع لجميع القنوات.
        """
        if not (SIGNALS_FOLDER_ID or NEWS_FOLDER_ID):
            logger.info("لم يُحدَّد SIGNALS_FOLDER_ID/NEWS_FOLDER_ID → الاستماع لجميع القنوات")
            return

        try:
            from telethon.tl.functions.messages import GetDialogFiltersRequest
            result = await self._client(GetDialogFiltersRequest())
            filters = result.filters if hasattr(result, 'filters') else result

            for f in filters:
                fid = getattr(f, 'id', None)
                peers = getattr(f, 'include_peers', [])
                if fid is None or not peers:
                    continue

                peer_ids = set()
                for peer in peers:
                    pid = (
                        getattr(peer, 'channel_id', None)
                        or getattr(peer, 'chat_id', None)
                        or getattr(peer, 'user_id', None)
                    )
                    if pid:
                        # Telethon يُعيد معرفات القنوات بدون البادئة -100
                        peer_ids.add(int(pid))
                        peer_ids.add(-int(f"100{pid}"))  # الشكل المكتمل

                if SIGNALS_FOLDER_ID and fid == SIGNALS_FOLDER_ID:
                    self._signal_peer_ids = peer_ids
                    logger.info(f"📂 مجلد Signals (ID={fid}): {len(peer_ids)//2} قناة")

                if NEWS_FOLDER_ID and fid == NEWS_FOLDER_ID:
                    self._news_peer_ids = peer_ids
                    logger.info(f"📂 مجلد News (ID={fid}): {len(peer_ids)//2} قناة")

        except Exception as e:
            logger.warning(f"فشل تحميل فلاتر المجلدات: {e} — سيتم الاستماع لجميع القنوات")

    def _peer_id_from_event(self, event) -> int:
        """استخراج معرف القناة/المحادثة من الحدث."""
        peer = event.message.peer_id
        if hasattr(peer, 'channel_id'):
            return int(peer.channel_id)
        if hasattr(peer, 'chat_id'):
            return int(peer.chat_id)
        if hasattr(peer, 'user_id'):
            return int(peer.user_id)
        return 0

    async def _on_message(self, event):
        self._msg_count += 1
        text = event.message.text or ""
        if not text:
            return

        peer_id = self._peer_id_from_event(event)

        # ── فلترة مجلد الإشارات ───────────────────────────────────────────
        if self._signal_peer_ids:
            in_signals = (
                peer_id in self._signal_peer_ids
                or -int(f"100{peer_id}") in self._signal_peer_ids
            )
            if not in_signals:
                return  # رسالة من قناة غير مُدرجة في مجلد Signals

        # ── جلب اسم القناة واسم المشرف/المرسل ──────────────────────────────
        channel_name = ""
        admin_name   = ""
        try:
            chat = await event.get_chat()
            if chat:
                channel_name = getattr(chat, "title", "") or getattr(chat, "username", "") or str(peer_id)
            sender = await event.get_sender()
            if sender:
                first = getattr(sender, "first_name", "") or ""
                last  = getattr(sender, "last_name", "") or ""
                uname = getattr(sender, "username", "") or ""
                admin_name = f"{first} {last}".strip() or uname or str(getattr(sender, "id", ""))
        except Exception:
            pass

        src = str(peer_id)
        sig = SignalParser.parse(text, source_channel=src)
        if sig:
            sig.channel_name = channel_name
            sig.admin_name   = admin_name
            self._sig_count += 1
            logger.info(
                f"✉️ إشارة #{self._sig_count} | {sig.signal_type} {sig.symbol} @ {sig.entry_price:.2f} "
                f"| SL={sig.stop_loss:.2f} | TP={sig.take_profit:.2f} | "
                f"قناة={channel_name} ({src}) | مشرف={admin_name}"
            )
            try:
                self.signal_queue.put_nowait(sig)
            except asyncio.QueueFull:
                logger.warning("signal_queue ممتلئ — تم تجاهل الإشارة")

    async def _start_client(self) -> bool:
        if not TELEGRAM_API_ID or not TELEGRAM_API_HASH:
            logger.error("TELEGRAM_API_ID / TELEGRAM_API_HASH غير محددان")
            return False
        try:
            from telethon import events
            if TELEGRAM_STRING_SESSION:
                await self._client.start()
            else:
                await self._client.start(phone=TELEGRAM_PHONE)
            me = await self._client.get_me()
            logger.info(f"✅ Telethon متصل كـ: {me.first_name} (ID={me.id})")

            # تحميل قنوات المجلدات
            await self._load_folder_peers()

            self._client.add_event_handler(self._on_message, events.NewMessage)
            return True
        except Exception as e:
            logger.error(f"Telethon start failed: {e}")
            return False

    async def run_with_reconnect(self):
        self._running = True
        delay = RECONNECT_BASE
        while self._running:
            try:
                ok = await self._start_client()
                if ok:
                    delay = RECONNECT_BASE
                    sig_label = f"مجلد Signals (ID={SIGNALS_FOLDER_ID})" if SIGNALS_FOLDER_ID else "جميع القنوات"
                    logger.info(f"Telethon يستمع على: {sig_label}")
                    await self._client.run_until_disconnected()
                    logger.warning("Telethon انقطع الاتصال — إعادة المحاولة")
                else:
                    logger.warning(f"Telethon فشل — إعادة المحاولة خلال {delay}s")
            except Exception as e:
                logger.error(f"Telethon error: {e}")
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, RECONNECT_MAX)

    async def stop(self):
        self._running = False
        if self._client and self._client.is_connected():
            await self._client.disconnect()
