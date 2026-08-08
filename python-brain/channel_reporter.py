"""
channel_reporter.py — Telegram Channel Reporting
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Sends real-time trading updates to the reports Telegram channel
using the same Telethon client (TELEGRAM_STRING_SESSION).

Channel is read from TEST_CHANNEL_ID env var.
"""

import os
import logging
import re
from datetime import datetime, timezone
from typing import Optional, Dict, Any, Iterable

logger = logging.getLogger('reporter')


class ChannelReporter:
    """Reports trading events to the Telegram reports channel."""

    def __init__(self):
        self.client = None
        raw = os.environ.get("TEST_CHANNEL_ID", "")
        try:
            self.channel_id = int(raw)
        except (ValueError, TypeError):
            self.channel_id = None
            logger.warning("TEST_CHANNEL_ID not set — reports will be skipped")
        self._active_state_message_id: Optional[int] = None
        self._closed_positions: Dict[str, Dict[str, Any]] = {}
        self._lightweight_recovery_done = False
        logger.info(f"ChannelReporter initialized | channel={self.channel_id}")

    def set_client(self, client):
        """Wire the shared Telethon client (string session)."""
        self.client = client

    # ── helpers ────────────────────────────────────────────────────────────

    async def _send(self, msg: str):
        """Send a message; skip silently if client or channel not ready."""
        if not self.client or not self.channel_id:
            return
        try:
            await self.client.send_message(self.channel_id, msg, parse_mode="md")
        except Exception as e:
            logger.error(f"Report send failed: {e}")

    async def _edit(self, message_id: int, msg: str):
        if not self.client or not self.channel_id:
            return
        try:
            await self.client.edit_message(self.channel_id, message_id, msg, parse_mode="md")
        except Exception as e:
            logger.error(f"Report edit failed: {e}")

    async def _latest_bot_state_message(self):
        if not self.client or not self.channel_id:
            return None
        try:
            # Fix (channel_reporter.py:L58): lightweight recovery reads only one latest bot status message (no historical scan).
            latest = await self.client.get_messages(self.channel_id, limit=1)
            if not latest:
                return None
            msg = latest[0]
            text = msg.message or ""
            if "ACTIVE POSITIONS STATE" not in text:
                return None
            return msg
        except Exception as e:
            logger.error(f"Latest state fetch failed: {e}")
            return None

    @staticmethod
    def _parse_state_lines(text: str) -> Dict[str, Dict[str, Any]]:
        rows: Dict[str, Dict[str, Any]] = {}
        for line in (text or "").splitlines():
            m = re.search(r"POS=(?P<pos>[^|]+)\s+\|\s+TG=(?P<tg>[^|]+)\s+\|\s+SIG=(?P<sig>[^|]+)\s+\|\s+STATE=(?P<state>\w+)", line)
            if not m:
                continue
            pos = m.group("pos").strip()
            rows[pos] = {
                "position_id": pos,
                "telegram_chat_id": m.group("tg").strip(),
                "signal_id": m.group("sig").strip(),
                "state": m.group("state").strip().upper(),
            }
        return rows

    @staticmethod
    def _state_line(position_id: str, telegram_chat_id: Any, signal_id: Any, state: str) -> str:
        return f"`POS={position_id} | TG={telegram_chat_id} | SIG={signal_id} | STATE={state}`"

    async def upsert_active_positions_state(
        self,
        positions: Iterable[Any],
        pending_signals: Optional[Iterable[Dict[str, Any]]] = None,
    ):
        if not self.client or not self.channel_id:
            return

        lines = ["📌 **ACTIVE POSITIONS STATE**", f"🕐 {self._now()}"]
        for pos in positions or []:
            lines.append(self._state_line(
                position_id=getattr(pos, "position_id", "?"),
                telegram_chat_id=getattr(pos, "channel_id", "?"),
                signal_id=getattr(pos, "signal_id", "?"),
                state=getattr(pos, "state", "OPEN"),
            ))
        for item in pending_signals or []:
            lines.append(self._state_line(
                position_id=item.get("position_id", f"pending:{item.get('signal_id', '?')}"),
                telegram_chat_id=item.get("telegram_chat_id", "?"),
                signal_id=item.get("signal_id", "?"),
                state="PENDING",
            ))
        for closed in self._closed_positions.values():
            lines.append(self._state_line(
                position_id=closed.get("position_id", "?"),
                telegram_chat_id=closed.get("telegram_chat_id", "?"),
                signal_id=closed.get("signal_id", "?"),
                state="CLOSED",
            ))

        msg = "\n".join(lines)

        if self._active_state_message_id:
            await self._edit(self._active_state_message_id, msg)
            return

        latest = await self._latest_bot_state_message()
        if latest:
            self._active_state_message_id = latest.id
            await self._edit(self._active_state_message_id, msg)
            return

        await self._send(msg)
        latest = await self._latest_bot_state_message()
        if latest:
            self._active_state_message_id = latest.id

    async def report_recovery_closed(self, snapshot: Dict[str, Any]):
        position_id = snapshot.get("position_id", "?")
        signal_id = snapshot.get("signal_id", "?")
        telegram_chat_id = snapshot.get("telegram_chat_id", "?")
        msg = (
            f"🔴 **POSITION CLOSED DURING DOWNTIME**\n"
            f"cTrader Position ID: `{position_id}`\n"
            f"Telegram Channel ID: `{telegram_chat_id}`\n"
            f"Signal ID: `{signal_id}`\n"
            f"الحالة النهائية: `CLOSED`\n"
            f"النتيجة: `ربح/خسارة` (غير متاح من Snapshot فقط)\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)

    async def recover_lightweight_state(self, fix_executor):
        if self._lightweight_recovery_done:
            return
        self._lightweight_recovery_done = True
        if not self.client or not self.channel_id or not fix_executor:
            return

        latest = await self._latest_bot_state_message()
        previous_state = self._parse_state_lines((latest.message if latest else "") if latest else "")
        current_positions = fix_executor.get_positions() if hasattr(fix_executor, "get_positions") else []
        current_ids = {getattr(p, "position_id", "") for p in current_positions}

        for pid, snapshot in previous_state.items():
            if snapshot.get("state") != "OPEN":
                continue
            if pid not in current_ids:
                # Fix (channel_reporter.py:L136): closed during bot downtime is detected by comparing latest status message vs live cTrader open positions.
                snapshot["position_id"] = pid
                self._closed_positions[pid] = snapshot
                await self.report_recovery_closed(snapshot)

        await self.upsert_active_positions_state(current_positions)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).strftime("%H:%M UTC")

    # ── public report methods ───────────────────────────────────────────────

    async def report_position_opened(self, position):
        direction = "BUY 📈" if position.buy else "SELL 📉"
        msg = (
            f"🟢 **POSITION OPENED**\n"
            f"cTrader Position ID: `{position.position_id}`\n"
            f"Telegram Channel ID: `{getattr(position, 'channel_id', '?')}`\n"
            f"Signal ID: `{getattr(position, 'signal_id', '?')}`\n"
            f"الحالة: `OPEN`\n"
            f"Symbol: `{position.symbol}`\n"
            f"Direction: {direction}\n"
            f"Entry: `${position.entry_price:.5f}`\n"
            f"Volume: `{position.volume}L`\n"
            f"SL: `${position.stop_loss:.5f}`\n"
            f"TP: `${position.take_profit:.5f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        await self.upsert_active_positions_state([position])
        logger.info("✓ Reported position open")

    async def report_position_closed(self, position, close_price: float, pnl: float):
        icon = "🟢" if pnl >= 0 else "🔴"
        msg = (
            f"{icon} **POSITION CLOSED**\n"
            f"Symbol: `{position.symbol}`\n"
            f"Close: `${close_price:.5f}`\n"
            f"P&L: `${pnl:+.2f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info("✓ Reported position close")

    async def report_breakeven(self, position):
        msg = (
            f"🔵 **BREAKEVEN ACTIVATED**\n"
            f"cTrader Position ID: `{position.position_id}`\n"
            f"Telegram Channel ID: `{getattr(position, 'channel_id', '?')}`\n"
            f"Signal ID: `{getattr(position, 'signal_id', '?')}`\n"
            f"الحالة: `OPEN`\n"
            f"Symbol: `{position.symbol}`\n"
            f"SL moved to entry: `${position.entry_price:.5f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info("✓ Reported breakeven")

    async def report_partial_close(self, position, closed_volume):
        msg = (
            f"🟡 **PARTIAL CLOSE**\n"
            f"Symbol: `{position.symbol}`\n"
            f"Closed: `{closed_volume}L` (50%)\n"
            f"Remaining: `{position.volume}L`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info("✓ Reported partial close")

    async def report_tp_hit(self, position, tp_num: int, closed_volume: float):
        icon = "🎯"
        msg = (
            f"{icon} **TP{tp_num} مضروب**\n"
            f"Symbol: `{position.symbol}`\n"
            f"أُغلق جزئياً: `{closed_volume}L`\n"
            f"SL انتقل لنقطة الدخول: `${position.entry_price:.5f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info(f"✓ Reported TP{tp_num} hit")

    async def report_trade_rejected(self, signal: dict, reason: str,
                                   filter_name: str = ""):
        """
        تقرير فوري عند رفض أي إشارة تجارية — مع سبب الرفض الدقيق.
        يُرسَل للمالك فور اكتشاف أي فلتر.
        """
        source_chat   = signal.get("telegram_chat_id", "؟")
        source_name   = signal.get("source_channel_name", f"chat:{source_chat}")
        raw_text      = signal.get("raw_message", "")[:300]
        symbol        = signal.get("symbol", "؟")
        side          = "BUY 📈" if signal.get("buy") else "SELL 📉"

        msg = (
            f"🚫 **توصية مرفوضة**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📢 **المصدر:** `{source_name}`\n"
            f"📝 **نص الرسالة:**\n```\n{raw_text}\n```\n"
            f"📊 **الزوج:** `{symbol}` | الاتجاه: {side}\n"
            f"❌ **حالة التوصية:** تم الرفض\n"
            f"⚠️ **سبب الرفض:** {reason}\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info(f"✓ Rejection report sent | filter={filter_name} | reason={reason}")

    async def report_bypass_executed(self, signal: dict):
        """
        تأكيد تنفيذ إشارة قادمة من قناة الاختبار — تجاوزت جميع الفلاتر.
        يُرسَل للقناة فور إحالة الإشارة لقائمة التنفيذ مباشرةً.
        """
        symbol   = signal.get("symbol", "؟")
        side     = "BUY 📈" if signal.get("buy") else "SELL 📉"
        entry    = signal.get("entry_price", 0)
        sl       = signal.get("stop_loss",   0)
        tp       = signal.get("take_profit", 0)
        msg = (
            f"🟣 **تنفيذ فوري — بدون قيود**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 **الزوج:** `{symbol}` | {side}\n"
            f"💰 **الدخول:** `{entry:.5g}` | SL: `{sl:.5g}` | TP: `{tp:.5g}`\n"
            f"✅ الإشارة من قناة الاختبار — تجاوزت الفلاتر مباشرةً\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info("✓ Bypass execution confirmation sent")

    async def report_heartbeat(self, balance: float, equity: float):
        msg = (
            f"💓 **Heartbeat**\n"
            f"Balance: `${balance:,.2f}`\n"
            f"Equity:  `${equity:,.2f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
