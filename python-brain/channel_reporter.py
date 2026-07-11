"""
ChannelReporter — Private Signal Logging & Position Tracking Channel
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Forwards every processed signal to PRIVATE_CHANNEL_ID with:
  - Entry / SL / TP   - Lot size   - Confluence level
  - cTrader Position ID   - Timestamp   - Source

Message lifecycle:
  1. Signal validated    → 🟡 OPEN message sent
  2. Break-even fires    → Edited to 🔵 BE ACTIVE
  3. TP1 hit             → Edited to ✅ TP1 HIT
  4. TP2 hit             → Edited to ✅ TP2 HIT
  5. Closed              → Edited to 🔴 STOPPED / CLOSED
"""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Optional, Dict

logger = logging.getLogger('channel')

PRIVATE_CHANNEL_ID = int(
    os.environ.get("PRIVATE_CHANNEL_ID") or
    os.environ.get("REPORTER_CHAT_ID") or
    os.environ.get("TEST_CHANNEL_ID") or
    "0"
)
REPORTING_ENABLED = PRIVATE_CHANNEL_ID != 0
TRADING_SYMBOL = os.environ.get("TRADING_SYMBOL", "XAUUSD")


class ChannelReporter:
    def __init__(self):
        self._client     = None
        self._msg_map:    Dict[str, int]  = {}
        self._pending:    Dict[str, int]  = {}
        self._signal_map: Dict[str, dict] = {}

        if REPORTING_ENABLED:
            logger.info(f"ChannelReporter ready → PRIVATE_CHANNEL_ID={PRIVATE_CHANNEL_ID}")
        else:
            logger.warning(
                "ChannelReporter: PRIVATE_CHANNEL_ID not set — channel reporting disabled"
            )

    def set_client(self, client):
        self._client = client

    async def report_signal(
        self,
        signal_dict: dict,
        cl_ord_id:   str = "",
        source:      str = "SIGNALS",
    ) -> Optional[int]:
        if not REPORTING_ENABLED or not self._client:
            return None
        try:
            text = self._format_card(signal_dict, position_id="", source=source, status="🟡 OPEN")
            msg  = await self._client.send_message(PRIVATE_CHANNEL_ID, text, parse_mode="md")
            if cl_ord_id:
                self._pending[cl_ord_id]    = msg.id
                self._signal_map[cl_ord_id] = signal_dict
            logger.info(f"[CHANNEL] Signal card sent | ClOrdID={cl_ord_id} | MsgID={msg.id}")
            return msg.id
        except Exception as e:
            logger.error(f"[CHANNEL] report_signal failed: {e}")
            return None

    def register_position_id(self, cl_ord_id: str, position_id: str):
        if cl_ord_id in self._pending:
            msg_id = self._pending.pop(cl_ord_id)
            sig    = self._signal_map.pop(cl_ord_id, {})
            self._msg_map[position_id]    = msg_id
            self._signal_map[position_id] = sig
            logger.info(f"[CHANNEL] Registered PosID={position_id} → MsgID={msg_id}")
            asyncio.ensure_future(
                self._update_card_with_position_id(position_id, sig, msg_id)
            )

    async def _update_card_with_position_id(self, position_id: str, sig: dict, msg_id: int):
        if not REPORTING_ENABLED or not self._client:
            return
        try:
            text = self._format_card(sig, position_id=position_id, source="SIGNALS", status="🟡 OPEN")
            await self._client.edit_message(PRIVATE_CHANNEL_ID, msg_id, text, parse_mode="md")
        except Exception as e:
            logger.debug(f"[CHANNEL] position_id card update: {e}")

    async def update_break_even(self, position_id: str):
        await self._edit_status(position_id, "🔵 BREAK-EVEN — SL moved to Entry")

    async def update_tp1(self, position_id: str, price: float):
        await self._edit_status(position_id, f"✅ TP1 HIT @ {price:.2f} — SL → Entry")

    async def update_tp2(self, position_id: str, price: float):
        await self._edit_status(position_id, f"✅ TP2 HIT @ {price:.2f} — SL → TP1")

    async def update_trailing(self, position_id: str, new_sl: float):
        await self._edit_status(position_id, f"〰️ TRAILING — New SL @ {new_sl:.2f}")

    async def update_closed(self, position_id: str, reason: str, price: float):
        await self._edit_status(position_id, f"🔴 CLOSED — {reason} @ {price:.2f}")
        self._msg_map.pop(position_id, None)
        self._signal_map.pop(position_id, None)

    async def _edit_status(self, position_id: str, status: str):
        if not REPORTING_ENABLED or not self._client:
            return
        msg_id = self._msg_map.get(position_id)
        if not msg_id:
            return
        sig = self._signal_map.get(position_id, {})
        try:
            text = self._format_card(sig, position_id=position_id, source="SIGNALS", status=status)
            await self._client.edit_message(PRIVATE_CHANNEL_ID, msg_id, text, parse_mode="md")
            logger.info(f"[CHANNEL] Updated PosID={position_id} → {status}")
        except Exception as e:
            logger.debug(f"[CHANNEL] _edit_status failed ({position_id}): {e}")

    @staticmethod
    def _format_card(sig: dict, position_id: str, source: str, status: str) -> str:
        direction    = sig.get("signal_type", "?")
        symbol       = sig.get("symbol", TRADING_SYMBOL)
        entry        = float(sig.get("entry_price", 0))
        sl           = float(sig.get("stop_loss",   0))
        tp           = float(sig.get("take_profit", 0))
        lot          = sig.get("lot_size", "?")
        conf         = sig.get("confluence_level", 0)
        channel_name = sig.get("channel_name", "")
        admin_name   = sig.get("admin_name", "")
        channel_id   = sig.get("source_channel", "")
        ts           = sig.get("timestamp", "")[:19].replace("T", " ")
        arrow        = "🟢 BUY" if direction == "BUY" else "🔴 SELL"
        pid_line     = f"\n📌 Position ID: `{position_id}`" if position_id else ""
        source_name  = f"{channel_name} ({channel_id})" if channel_name else source
        admin_line   = f"👤 Admin: {admin_name}\n" if admin_name else ""

        return (
            f"**Gold Blueprint — {arrow} {symbol}**\n"
            f"{'━' * 32}\n"
            f"📥 Source: {source_name}\n"
            f"{admin_line}"
            f"💰 Entry:  `{entry:.2f}`\n"
            f"🛡  SL:    `{sl:.2f}`\n"
            f"🎯 TP:    `{tp:.2f}`\n"
            f"📦 Lot:   `{lot}`   Confluence: `{conf}/3`"
            f"{pid_line}\n"
            f"⏰ {ts} UTC\n"
            f"{'━' * 32}\n"
            f"{status}"
        )

    def get_open_positions(self) -> dict:
        return {
            pid: dict(sig)
            for pid, sig in self._signal_map.items()
            if pid in self._msg_map
        }
