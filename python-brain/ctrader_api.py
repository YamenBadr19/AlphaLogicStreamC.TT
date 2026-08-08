"""
ctrader_api.py — cTrader Open API Integration (TCP + Protobuf)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Uses the official cTrader Open API protocol:
  • SSL TCP connection to demo.ctraderapi.com:5035
  • Messages: 4-byte big-endian length prefix + ProtoMessage (protobuf)
  • Auth: ProtoOAApplicationAuthReq → ProtoOAAccountAuthReq
  • Orders: ProtoOANewOrderReq (MARKET, STOP_LOSS, TAKE_PROFIT)
  • Trailing SL: ProtoOAAmendPositionSLTPReq
  • Heartbeat: auto-reply to server pings every 20s
"""

import asyncio
import logging
import os
import struct
import time
from datetime import datetime, timezone
from typing import Optional, Dict, List, Any, Callable
from dataclasses import dataclass

logger = logging.getLogger('ctrader_api')

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CONFIGURATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

CTRADER_HOST        = os.environ.get("CTRADER_HOST", "demo.ctraderapi.com")
CTRADER_PORT        = int(os.environ.get("CTRADER_PORT", "5035"))
CTRADER_CLIENT_ID   = os.environ.get("CTRADER_CLIENT_ID", "")
CTRADER_CLIENT_SECRET = os.environ.get("CTRADER_CLIENT_SECRET", "")
CTRADER_ACCESS_TOKEN = os.environ.get("CTRADER_ACCESS_TOKEN", "")
CTRADER_ACCOUNT_ID  = int(os.environ.get("CTRADER_ACCOUNT_ID", "0"))
CTRADER_MODE        = os.environ.get("CTRADER_MODE", "demo").lower()

if CTRADER_MODE == "live":
    CTRADER_HOST = "live.ctraderapi.com"

RECONNECT_BASE_DELAY = 30.0
RECONNECT_MAX_DELAY  = 60.0
TRAILING_STOP_ATR_MULTIPLIER   = 1.5
TRAILING_STOP_MIN_DISTANCE_PIPS = 10
TRAILING_STOP_UPDATE_INTERVAL  = 5.0

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# PROTOBUF IMPORTS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

from messages.OpenApiCommonMessages_pb2 import ProtoMessage, ProtoHeartbeatEvent
from messages.OpenApiMessages_pb2 import (
    ProtoOAApplicationAuthReq, ProtoOAApplicationAuthRes,
    ProtoOAAccountAuthReq,     ProtoOAAccountAuthRes,
    ProtoOANewOrderReq,        ProtoOAExecutionEvent,
    ProtoOAReconcileReq,       ProtoOAReconcileRes,
    ProtoOATraderReq,          ProtoOATraderRes,
    ProtoOAAmendPositionSLTPReq,
    ProtoOAErrorRes,
)
from messages.OpenApiModelMessages_pb2 import (
    ProtoOATradeSide, ProtoOAOrderType,
)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# DATA CLASSES
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@dataclass
class Position:
    position_id: str
    symbol: str
    buy: bool
    volume: float
    entry_price: float
    current_price: float
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    trailing_stop_active: bool = False
    trailing_stop_price: Optional[float] = None
    timestamp: datetime = None
    channel_id: Optional[int] = None    # معرّف قناة تليجرام التي أرسلت الإشارة
    signal_id: Optional[str] = None
    state: str = "OPEN"

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now(timezone.utc)

    def profit_loss(self) -> float:
        if self.buy:
            return (self.current_price - self.entry_price) * self.volume
        return (self.entry_price - self.current_price) * self.volume

    def profit_loss_pips(self) -> float:
        """P&L in pips. XAUUSD: 1 pip = $0.01 | Forex: 1 pip = 0.0001"""
        pip = 0.01 if 'XAU' in self.symbol or 'BTC' in self.symbol else 0.0001
        if pip == 0:
            return 0.0
        if self.buy:
            return (self.current_price - self.entry_price) / pip
        return (self.entry_price - self.current_price) / pip


@dataclass
class AccountState:
    balance: float
    equity: float
    open_positions: int
    total_pnl: float
    timestamp: datetime = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now(timezone.utc)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# TCP HELPERS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _encode_message(proto_msg) -> bytes:
    """Wrap a protobuf message in a ProtoMessage envelope + 4-byte length prefix."""
    envelope = ProtoMessage(
        payloadType=proto_msg.payloadType,
        payload=proto_msg.SerializeToString(),
    )
    data = envelope.SerializeToString()
    return struct.pack(">I", len(data)) + data


def _encode_heartbeat() -> bytes:
    hb = ProtoHeartbeatEvent()
    envelope = ProtoMessage(
        payloadType=hb.payloadType,
        payload=hb.SerializeToString(),
    )
    data = envelope.SerializeToString()
    return struct.pack(">I", len(data)) + data


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CTRADER OPEN API CLIENT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class CTraderOpenAPI:
    """
    Asyncio TCP client for cTrader Open API.
    Auth flow: App auth → Account auth → ready to trade.
    """

    def __init__(self, balance_manager=None, channel_reporter=None):
        self.balance_manager   = balance_manager
        self.channel_reporter  = channel_reporter

        self._reader: Optional[asyncio.StreamReader]  = None
        self._writer: Optional[asyncio.StreamWriter]  = None
        self._connected    = False
        self._authenticated = False
        self._running      = False
        self._reconnect_attempts = 0
        self._reconnect_delay    = RECONNECT_BASE_DELAY

        self.positions: Dict[str, Position]   = {}
        self.account_state: Optional[AccountState] = None
        self._pending: Dict[str, asyncio.Future] = {}  # clientMsgId → Future
        self._bg_tasks: List[asyncio.Task] = []        # tracked background tasks
        self._pending_open_meta: List[Dict[str, Any]] = []

        # Reconcile rate-limiting: avoid sending multiple reconcile requests
        # within a short window when several execution events arrive in bursts.
        self._last_reconcile_time: float = 0.0
        self._reconcile_min_interval: float = 2.0  # seconds

        logger.info(f"CTraderOpenAPI initialized | Mode: {CTRADER_MODE} | Host: {CTRADER_HOST}")

    # ── public API ────────────────────────────────────────────────

    async def execute_signal(self, signal) -> bool:
        """Place a market order from an incoming trading signal."""
        if not self._authenticated:
            logger.error(
                "❌ cTrader NOT authenticated — لا يمكن إرسال الأمر\n"
                f"  connected={self._connected} | account={CTRADER_ACCOUNT_ID} | host={CTRADER_HOST}"
            )
            if self.channel_reporter:
                try:
                    asyncio.create_task(self.channel_reporter.report_error(
                        f"Live order blocked: cTrader not authenticated | host={CTRADER_HOST} | account={CTRADER_ACCOUNT_ID}"
                    ))
                except Exception:
                    pass
            return False
        try:
            symbol   = getattr(signal, 'symbol', 'XAUUSD')
            side_str = getattr(signal, 'side', 'BUY').upper()
            vol_lots = getattr(signal, 'volume', 0.01)
            sl       = getattr(signal, 'stop_loss', None)
            tp       = getattr(signal, 'take_profit', None)
            signal_id = getattr(signal, 'signal_id', None)
            telegram_chat_id = getattr(signal, 'telegram_chat_id', None)

            symbol_id = self._symbol_id_for(symbol)
            side      = (ProtoOATradeSide.Value('BUY') if side_str == 'BUY'
                         else ProtoOATradeSide.Value('SELL'))
            if symbol.upper() in {'PAXGUSD', 'PAXGUSDT'}:
                vol_lots = max(float(vol_lots), 1.0)
            volume    = int(vol_lots * 100_000)

            logger.info(
                f"▶ إرسال أمر | {symbol} {side_str} {vol_lots:.2f}L "
                f"SL={sl} TP={tp} | symbolId={symbol_id} | account={CTRADER_ACCOUNT_ID}"
            )

            req = ProtoOANewOrderReq()
            req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
            req.symbolId  = symbol_id
            req.orderType = ProtoOAOrderType.Value('MARKET')
            req.tradeSide = side
            req.volume    = volume
            req.isMarketRangeInPips = False

            if sl:
                req.stopLoss         = int(sl * 100_000)
                req.trailingStopLoss = False
            if tp:
                req.takeProfit = int(tp * 100_000)

            await self._send(req)
            self._pending_open_meta.append({
                "symbol": symbol,
                "buy": side_str == "BUY",
                "volume": round(vol_lots, 4),
                "signal_id": signal_id,
                "telegram_chat_id": telegram_chat_id,
                "created_at": datetime.now(timezone.utc),
            })
            if self.channel_reporter:
                # Fix (ctrader_api.py:L222): push/update one active-state message with required IDs immediately after open request.
                await self.channel_reporter.upsert_active_positions_state(
                    self.get_positions(),
                    pending_signals=self._pending_open_meta,
                )
            logger.info(f"✅ أمر أُرسل بنجاح — بانتظار تأكيد execution event")
            return True
        except Exception as e:
            logger.error(
                f"❌ execute_signal FAILED: {e}\n"
                f"  symbol={getattr(signal,'symbol','?')} "
                f"side={getattr(signal,'side','?')} "
                f"authenticated={self._authenticated} connected={self._connected}",
                exc_info=True
            )
            if self.channel_reporter:
                try:
                    asyncio.create_task(self.channel_reporter.report_error(
                        f"Live order failed: {e} | symbol={getattr(signal,'symbol','?')}"
                    ))
                except Exception:
                    pass
            return False

    async def close_position(self, position_id: str) -> bool:
        """إغلاق صفقة بالكامل."""
        if not self._authenticated:
            return False
        pos = self.positions.get(position_id)
        if not pos:
            logger.warning(f"Position {position_id} not found")
            return False
        try:
            from messages.OpenApiMessages_pb2 import ProtoOAClosePositionReq
            req = ProtoOAClosePositionReq()
            req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
            req.positionId = int(position_id)
            req.volume     = int(pos.volume * 100_000)
            await self._send(req)
            logger.info(f"✓ إغلاق صفقة {position_id} أُرسل")
            return True
        except Exception as e:
            logger.error(f"close_position error: {e}")
            return False

    async def partial_close(self, position_id: str, volume: float) -> bool:
        """إغلاق جزئي لصفقة بحجم محدد (بالـ lot)."""
        if not self._authenticated:
            return False
        pos = self.positions.get(position_id)
        if not pos:
            logger.warning(f"partial_close: صفقة {position_id} غير موجودة")
            return False
        try:
            from messages.OpenApiMessages_pb2 import ProtoOAClosePositionReq
            req = ProtoOAClosePositionReq()
            req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
            req.positionId = int(position_id)
            req.volume     = int(volume * 100_000)
            await self._send(req)
            logger.info(f"✓ إغلاق جزئي {volume}L للصفقة {position_id}")
            return True
        except Exception as e:
            logger.error(f"partial_close error: {e}")
            return False

    async def close_all(self) -> int:
        """إغلاق جميع الصفقات المفتوحة. يُرجع عدد الصفقات التي أُغلقت."""
        if not self._authenticated:
            return 0
        positions = list(self.positions.values())
        count = 0
        for pos in positions:
            ok = await self.close_position(pos.position_id)
            if ok:
                count += 1
            await asyncio.sleep(0.1)   # تأخير بسيط بين الأوامر
        logger.info(f"✓ close_all: أُغلق {count}/{len(positions)} صفقة")
        return count

    async def close_by_channel(self, channel_id: int) -> int:
        """
        إغلاق صفقات قناة محددة فقط (عبر معرّف قناة تليجرام).
        لا يمس صفقات القنوات الأخرى.
        """
        if not self._authenticated:
            return 0
        positions = [p for p in self.positions.values()
                     if p.channel_id == channel_id]
        count = 0
        for pos in positions:
            ok = await self.close_position(pos.position_id)
            if ok:
                count += 1
            await asyncio.sleep(0.1)
        logger.info(f"✓ close_by_channel({channel_id}): أُغلق {count} صفقة")
        return count

    async def be_by_channel(self, channel_id: int) -> int:
        """
        تأمين (SL → entry) لجميع صفقات قناة محددة.
        يطبق مبدأ الأفضلية: لا يرجع SL للوراء.
        """
        positions = [p for p in self.positions.values()
                     if p.channel_id == channel_id]
        count = 0
        for pos in positions:
            ok = await self._modify_stop_loss(pos.position_id, pos.entry_price,
                                              best_only=True)
            if ok:
                count += 1
        logger.info(f"✓ be_by_channel({channel_id}): تأمين {count} صفقة")
        return count

    async def _modify_stop_loss(self, position_id: str, new_sl: float,
                                best_only: bool = True) -> bool:
        """
        تعديل Stop Loss لصفقة.
        best_only=True: لا يُعيد SL للوراء (مبدأ الأفضلية).
        """
        if not self._authenticated:
            return False
        pos = self.positions.get(position_id)
        if not pos:
            return False
        # مبدأ الأفضلية
        if best_only and pos.stop_loss is not None:
            if pos.buy and new_sl <= pos.stop_loss:
                return False
            if not pos.buy and new_sl >= pos.stop_loss:
                return False
        try:
            req = ProtoOAAmendPositionSLTPReq()
            req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
            req.positionId = int(position_id)
            req.stopLoss   = int(new_sl * 100_000)
            req.guaranteedStopLoss = False
            if pos.take_profit:
                req.takeProfit = int(pos.take_profit * 100_000)
            await self._send(req)
            pos.stop_loss = new_sl   # تحديث فوري محلي
            logger.info(f"✓ SL معدَّل | {position_id} → {new_sl:.5f}")
            return True
        except Exception as e:
            logger.error(f"_modify_stop_loss error: {e}")
            return False

    def set_position_channel(self, position_id: str, channel_id: int):
        """ربط صفقة بقناة تليجرام — يُستدعى بعد فتح الصفقة."""
        pos = self.positions.get(position_id)
        if pos:
            pos.channel_id = channel_id

    def get_account_state(self) -> Optional[AccountState]:
        return self.account_state

    def get_positions(self) -> List[Position]:
        return list(self.positions.values())

    # ── lifecycle ─────────────────────────────────────────────────

    async def run_forever(self):
        self._running = True
        logger.info("CTraderOpenAPI executor started")
        while self._running:
            ok = await self._connect_and_auth()
            if ok:
                self._reconnect_attempts = 0
                self._reconnect_delay    = RECONNECT_BASE_DELAY
                await self._read_loop()
            else:
                self._reconnect_attempts += 1
                delay = min(self._reconnect_delay * (1.5 ** (self._reconnect_attempts - 1)),
                            RECONNECT_MAX_DELAY)
                logger.warning(f"Reconnection attempt #{self._reconnect_attempts} (delay: {delay:.1f}s)")
                await asyncio.sleep(delay)

    async def stop(self):
        self._running = False
        await self._disconnect()

    # ── connection ────────────────────────────────────────────────

    async def _connect_and_auth(self) -> bool:
        """Open SSL TCP connection and authenticate."""
        import ssl
        try:
            ssl_ctx = ssl.create_default_context()
            logger.info(f"Connecting to {CTRADER_HOST}:{CTRADER_PORT}...")
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(CTRADER_HOST, CTRADER_PORT, ssl=ssl_ctx),
                timeout=15.0
            )
            self._connected = True
            logger.info("TCP connected — authenticating application...")

            # Step 1: App auth
            app_req = ProtoOAApplicationAuthReq()
            app_req.clientId     = CTRADER_CLIENT_ID
            app_req.clientSecret = CTRADER_CLIENT_SECRET
            await self._send(app_req)

            resp = await asyncio.wait_for(self._recv_one(), timeout=10.0)
            if resp is None:
                logger.error("App auth failed (timeout)")
                return False
            if resp.payloadType == ProtoOAErrorRes().payloadType:
                err = ProtoOAErrorRes()
                err.ParseFromString(resp.payload)
                logger.error(f"App auth failed: code={err.errorCode} desc={err.description}")
                return False
            if resp.payloadType != ProtoOAApplicationAuthRes().payloadType:
                err_type = resp.payloadType
                logger.error(f"App auth failed (got payloadType={err_type})")
                return False
            logger.info("✓ Application authorized")

            # Step 2: Account auth
            acc_req = ProtoOAAccountAuthReq()
            acc_req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
            acc_req.accessToken         = CTRADER_ACCESS_TOKEN
            await self._send(acc_req)

            resp2 = await asyncio.wait_for(self._recv_one(), timeout=10.0)
            if resp2 is None:
                logger.error("Account auth failed (timeout)")
                return False
            if resp2.payloadType == ProtoOAErrorRes().payloadType:
                err = ProtoOAErrorRes()
                err.ParseFromString(resp2.payload)
                logger.error(f"Account auth failed: code={err.errorCode} desc={err.description}")
                return False
            if resp2.payloadType != ProtoOAAccountAuthRes().payloadType:
                err_type = resp2.payloadType
                logger.error(f"Account auth failed (got payloadType={err_type})")
                return False
            logger.info(f"✓ Account {CTRADER_ACCOUNT_ID} authorized — READY")
            self._authenticated = True

            # Load initial account state
            await self._refresh_trader_info()
            # Track background tasks so they can be cancelled on disconnect
            self._bg_tasks.append(asyncio.ensure_future(self._heartbeat_loop()))
            self._bg_tasks.append(asyncio.ensure_future(self._trailing_stop_loop()))

            return True

        except asyncio.TimeoutError:
            logger.error("Connection/auth timeout")
            return False
        except Exception as e:
            logger.error(f"Connection error: {e}")
            return False

    async def _disconnect(self):
        self._connected     = False
        self._authenticated = False
        # Cancel all background tasks spawned during this connection
        for task in self._bg_tasks:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._bg_tasks.clear()
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._reader = None
        self._writer = None

    # ── I/O ───────────────────────────────────────────────────────

    async def _send(self, proto_msg):
        """Encode and write a protobuf message with 4-byte length prefix."""
        if not self._writer:
            return
        try:
            data = _encode_message(proto_msg)
            self._writer.write(data)
            await self._writer.drain()
        except Exception as e:
            logger.error(f"Send error: {e}")
            self._connected = False

    async def _recv_one(self) -> Optional[ProtoMessage]:
        """Read exactly one ProtoMessage from the stream."""
        try:
            length_bytes = await self._reader.readexactly(4)
            length = struct.unpack(">I", length_bytes)[0]
            if length == 0 or length > 15_000_000:
                return None
            data = await self._reader.readexactly(length)
            msg = ProtoMessage()
            msg.ParseFromString(data)
            return msg
        except asyncio.IncompleteReadError:
            return None
        except Exception as e:
            logger.debug(f"recv_one error: {e}")
            return None

    async def _read_loop(self):
        """Main receive loop — dispatches incoming messages."""
        logger.info("Read loop started")
        last_msg_time = time.time()
        try:
            while self._connected and self._running:
                try:
                    msg = await asyncio.wait_for(self._recv_one(), timeout=60.0)
                except asyncio.TimeoutError:
                    # No message in 60s — server likely dropped connection
                    if time.time() - last_msg_time > 55:
                        logger.warning("No message for 60s — reconnecting")
                        break
                    continue

                if msg is None:
                    logger.info("Connection closed by server")
                    break

                last_msg_time = time.time()
                await self._dispatch(msg)

        except Exception as e:
            logger.error(f"Read loop error: {e}")
        finally:
            self._connected     = False
            self._authenticated = False
            await self._disconnect()

    async def _dispatch(self, msg: ProtoMessage):
        """Route incoming message to handler."""
        pt = msg.payloadType

        if pt == ProtoHeartbeatEvent().payloadType:
            # Echo heartbeat back
            if self._writer:
                self._writer.write(_encode_heartbeat())
                await self._writer.drain()

        elif pt == ProtoOAExecutionEvent().payloadType:
            await self._on_execution(msg)

        elif pt == ProtoOAReconcileRes().payloadType:
            await self._on_reconcile(msg)

        elif pt == ProtoOATraderRes().payloadType:
            await self._on_trader_info(msg)

        elif pt == ProtoOAErrorRes().payloadType:
            err = ProtoOAErrorRes()
            err.ParseFromString(msg.payload)
            logger.error(f"API error: code={err.errorCode} desc={err.description}")

        else:
            logger.debug(f"Unhandled payloadType={pt}")

    # ── message handlers ─────────────────────────────────────────

    async def _on_execution(self, msg: ProtoMessage):
        ev = ProtoOAExecutionEvent()
        ev.ParseFromString(msg.payload)
        ex_type = ev.executionType
        logger.info(f"Execution event: type={ex_type}")

        # Refresh positions after any execution
        await self._refresh_reconcile()

    async def _on_reconcile(self, msg: ProtoMessage):
        res = ProtoOAReconcileRes()
        res.ParseFromString(msg.payload)
        old_positions = dict(self.positions)
        self.positions.clear()
        for pos in res.position:
            old = old_positions.get(str(pos.positionId))
            p = Position(
                position_id   = str(pos.positionId),
                symbol        = str(pos.tradeData.symbolId),
                buy           = pos.tradeData.tradeSide == ProtoOATradeSide.Value('BUY'),
                volume        = pos.tradeData.volume / 100_000,
                entry_price   = pos.price / 100_000,
                current_price = pos.price / 100_000,
                stop_loss     = pos.stopLoss / 100_000 if pos.stopLoss else None,
                take_profit   = pos.takeProfit / 100_000 if pos.takeProfit else None,
                channel_id    = old.channel_id if old else None,
                signal_id     = old.signal_id if old else None,
                state         = "OPEN",
            )
            self.positions[p.position_id] = p
        self._attach_pending_metadata()

        closed_ids = set(old_positions.keys()) - set(self.positions.keys())
        if self.channel_reporter:
            for pid in closed_ids:
                old = old_positions.get(pid)
                if old:
                    await self.channel_reporter.report_position_closed(
                        old, old.current_price or old.entry_price, old.profit_loss()
                    )
            await self.channel_reporter.upsert_active_positions_state(
                self.get_positions(),
                pending_signals=self._pending_open_meta,
            )
        logger.debug(f"Reconcile: {len(self.positions)} open positions")

    def _attach_pending_metadata(self):
        if not self._pending_open_meta:
            return
        unresolved = []
        matched_ids: set[str] = set()
        for meta in self._pending_open_meta:
            found = None
            for pos in self.positions.values():
                if pos.position_id in matched_ids:
                    continue
                if pos.signal_id:
                    continue
                if str(pos.symbol) != str(self._symbol_id_for(meta.get("symbol", "XAUUSD"))):
                    continue
                if bool(pos.buy) != bool(meta.get("buy", True)):
                    continue
                if abs(float(pos.volume) - float(meta.get("volume", 0.0))) > 0.001:
                    continue
                found = pos
                break
            if found:
                found.channel_id = meta.get("telegram_chat_id")
                found.signal_id = meta.get("signal_id")
                found.state = "OPEN"
                matched_ids.add(found.position_id)
                if self.channel_reporter:
                    asyncio.create_task(self.channel_reporter.report_position_opened(found))
            else:
                unresolved.append(meta)
        self._pending_open_meta = unresolved

    async def _on_trader_info(self, msg: ProtoMessage):
        res = ProtoOATraderRes()
        res.ParseFromString(msg.payload)
        t = res.trader
        balance = t.balance / 100   # cTrader stores in cents
        equity  = t.moneyDigits and t.balance / (10 ** t.moneyDigits) or balance
        self.account_state = AccountState(
            balance        = balance,
            equity         = equity,
            open_positions = len(self.positions),
            total_pnl      = 0.0,
        )
        if self.balance_manager:
            try:
                await self.balance_manager.update_from_api(balance, equity)
            except Exception:
                pass
        logger.info(f"Account balance: {balance:.2f} | equity: {equity:.2f}")

    # ── helpers ───────────────────────────────────────────────────

    async def _refresh_reconcile(self):
        if not self._authenticated:
            return
        # Rate-limit: skip if a reconcile was sent within the minimum interval
        now = time.monotonic()
        if now - self._last_reconcile_time < self._reconcile_min_interval:
            logger.debug("_refresh_reconcile: rate-limited (last=%.1fs ago)", now - self._last_reconcile_time)
            return
        self._last_reconcile_time = now
        req = ProtoOAReconcileReq()
        req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
        await self._send(req)

    async def _refresh_trader_info(self):
        if not self._authenticated:
            return
        req = ProtoOATraderReq()
        req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
        await self._send(req)
        await self._refresh_reconcile()

    async def _heartbeat_loop(self):
        """Send heartbeat every 20 seconds to keep connection alive."""
        while self._connected and self._running:
            await asyncio.sleep(20)
            if self._writer and self._connected:
                try:
                    self._writer.write(_encode_heartbeat())
                    await self._writer.drain()
                    logger.debug("Heartbeat sent")
                except Exception:
                    break

    async def _trailing_stop_loop(self):
        """Update trailing stops on open positions."""
        from market_data_feed import MarketDataFeed  # avoid circular import
        while self._authenticated and self._running:
            await asyncio.sleep(TRAILING_STOP_UPDATE_INTERVAL)
            if not self.positions:
                continue
            for pos in list(self.positions.values()):
                if not pos.trailing_stop_active:
                    continue
                try:
                    # Would need live price — skip if no market feed attached
                    pass
                except Exception as e:
                    logger.debug(f"Trailing stop update error: {e}")

    async def test_market_buy(self) -> bool:
        """
        صفقة اختبارية فورية — 0.01 لوت XAUUSD شراء ماركت بدون فلاتر.
        تُستدعى من أمر /testbuy أو 'تجربة شراء' في تليجرام.
        """
        if not self._authenticated:
            logger.warning("test_market_buy: cTrader غير مصادق — تأكد من الاتصال")
            return False
        try:
            req = ProtoOANewOrderReq()
            req.ctidTraderAccountId = CTRADER_ACCOUNT_ID
            req.symbolId  = 41            # XAUUSD
            req.orderType = ProtoOAOrderType.Value('MARKET')
            req.tradeSide = ProtoOATradeSide.Value('BUY')
            req.volume    = 1_000         # 0.01 لوت = 1000 وحدة
            await self._send(req)
            logger.info(
                f"🧪 TEST BUY ▶ XAUUSD 0.01L | Account={CTRADER_ACCOUNT_ID}"
            )
            return True
        except Exception as e:
            logger.error(f"test_market_buy error: {e}")
            return False

    def _symbol_id_for(self, symbol: str) -> int:
        """Map symbol name to cTrader symbol ID (common IDs)."""
        symbol_map = {
            'XAUUSD': 41,
            'PAXGUSD': 41,
            'PAXGUSDT': 41,
            'BTCUSD': 2714,
            'EURUSD': 1,
            'GBPUSD': 2,
            'USDJPY': 3,
            'USDCHF': 4,
            'AUDUSD': 5,
            'USDCAD': 6,
            'NZDUSD': 7,
            'EURGBP': 8,
        }
        sid = symbol_map.get(symbol.upper())
        if sid is None:
            logger.warning(f"Unknown symbol '{symbol}' — defaulting to XAUUSD (41)")
            sid = 41
        return sid
