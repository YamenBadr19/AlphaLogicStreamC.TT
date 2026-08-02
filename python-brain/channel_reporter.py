"""
channel_reporter.py — Telegram Channel Reporting
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Sends real-time trading updates to the reports Telegram channel
using the same Telethon client (TELEGRAM_STRING_SESSION).

Channel is read from TEST_CHANNEL_ID env var.
"""

import os
import logging
from datetime import datetime, timezone
from typing import Optional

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

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).strftime("%H:%M UTC")

    # ── public report methods ───────────────────────────────────────────────

    async def report_position_opened(self, position):
        direction = "BUY 📈" if position.buy else "SELL 📉"
        msg = (
            f"🟢 **POSITION OPENED**\n"
            f"Symbol: `{position.symbol}`\n"
            f"Direction: {direction}\n"
            f"Entry: `${position.entry_price:.5f}`\n"
            f"Volume: `{position.volume}L`\n"
            f"SL: `${position.stop_loss:.5f}`\n"
            f"TP: `${position.take_profit:.5f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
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

    async def report_raw_signal(self, signal: dict):
        """
        Forward every parsed signal to the test channel WITHOUT any filters.
        Called immediately after parsing in TelegramListener so that all
        incoming signals are visible regardless of filter outcome.
        """
        source_name = signal.get("source_channel_name",
                                 f"chat:{signal.get('telegram_chat_id', '؟')}")
        symbol      = signal.get("symbol", "؟")
        side        = "BUY 📈" if signal.get("buy") else "SELL 📉"
        entry       = signal.get("entry_price", 0)
        sl          = signal.get("stop_loss",   0)
        tp          = signal.get("take_profit", 0)
        raw_text    = signal.get("raw_message", "")[:300]
        fmt         = signal.get("format_type", "")

        msg = (
            f"📡 **إشارة واردة (بدون فلاتر)**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📢 **المصدر:** `{source_name}`\n"
            f"📊 **الزوج:** `{symbol}` | {side}\n"
            f"💰 **الدخول:** `{entry:.5g}` | SL: `{sl:.5g}` | TP: `{tp:.5g}`\n"
            f"🗂 **الصيغة:** `{fmt}`\n"
            f"📝 **النص:**\n```\n{raw_text}\n```\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
        logger.info("✓ Raw signal forwarded to test channel")

    async def report_heartbeat(self, balance: float, equity: float):
        msg = (
            f"💓 **Heartbeat**\n"
            f"Balance: `${balance:,.2f}`\n"
            f"Equity:  `${equity:,.2f}`\n"
            f"🕐 {self._now()}"
        )
        await self._send(msg)
