"""
ctrader_api.py — cTrader Open API v2 (Protobuf over TCP, asyncio-native)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Protocol:
  TCP+TLS → demo.ctraderapi.com:5035  (or live.ctraderapi.com:5035)
  Messages framed as: [4-byte big-endian length][ProtoMessage bytes]
  ProtoMessage.payload contains the actual request/response protobuf

Auth flow:
  1. ProtoOAApplicationAuthReq  (clientId + clientSecret)
  2. ProtoOAApplicationAuthRes  (expect payloadType 2101)
  3. ProtoOAAccountAuthReq      (ctidTraderAccountId + accessToken)
  4. ProtoOAAccountAuthRes      (expect payloadType 2103)
  → Ready to trade

OAuth token refresh:
  POST https://connect.spotware.com/apps/token

Updated 2026-06-14:
  - Added support for XAUUSD + BTCUSD symbol caching
  - Improved position tracking with ProtoOAExecutionEvent parsing
  - Token state now reads expiry from OAuth response
  - Added get_account_balance() for BalanceManager integration
"""

import asyncio
import json
import logging
import os
import struct
import time
import ssl
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, List, Any

logger = logging.getLogger('ctrader_api')


def _cfg(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


CTRADER_MODE      = _cfg("CTRADER_MODE", "demo").lower()
ALLOW_LIVE_TRADING = _cfg("ALLOW_LIVE_TRADING", "false").lower() == "true"
DRY_RUN           = _cfg("DRY_RUN", "false").lower() == "true"
TRADING_SYMBOL    = _cfg("TRADING_SYMBOL", "XAUUSD")
CTRADER_HOST      = "live.ctraderapi.com" if CTRADER_MODE == "live" else "demo.ctraderapi.com"
CTRADER_PORT      = 5035
OAUTH_TOKEN_URL   = "https://connect.spotware.com/apps/token"

RECONNECT_BASE    = 5.0
RECONNECT_MAX     = 120.0
HEARTBEAT_EVERY   = 20.0
TOKEN_CHECK_EVERY = 3600
TOKEN_WARN_BEFORE = 3600
REFRESH_WARN_DAYS = 7

# ── Protobuf imports ─────────────────────────────────────────────────────────

try:
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from ctrader_open_api.messages.OpenApiCommonMessages_pb2 import (
            ProtoMessage,
            ProtoHeartbeatEvent,
        )
        from ctrader_open_api.messages.OpenApiMessages_pb2 import (
            ProtoOAApplicationAuthReq,
            ProtoOAApplicationAuthRes,
            ProtoOAAccountAuthReq,
            ProtoOAAccountAuthRes,
            ProtoOANewOrderReq,
            ProtoOAClosePositionReq,
            ProtoOASymbolsListReq,
            ProtoOASymbolsListRes,
            ProtoOASymbolByIdReq,
            ProtoOASymbolByIdRes,
            ProtoOATraderReq,
            ProtoOATraderRes,
            ProtoOAGetAccountListByAccessTokenReq,
            ProtoOAReconcileReq,
            ProtoOAReconcileRes,
            ProtoOAExecutionEvent,
            ProtoOAOrderErrorEvent,
        )
        from ctrader_open_api.messages.OpenApiModelMessages_pb2 import (
            ProtoOAOrderType,
            ProtoOATradeSide,
        )
    _PROTO_AVAILABLE = True
    logger.debug("cTrader protobuf messages loaded OK")
except ImportError as _e:
    _PROTO_AVAILABLE = False
    logger.error(f"ctrader-open-api not installed: {_e}. Run: pip install ctrader-open-api")

PT_APP_AUTH_RES     = 2101
PT_ACCT_AUTH_RES    = 2103
PT_ERROR_RES        = 50
PT_HEARTBEAT        = 51
PT_SYMBOLS_LIST_RES = 2115
PT_SYMBOL_BY_ID_RES = 2117
PT_TRADER_RES       = 2122
PT_ORDER_RES        = 2126   # ProtoOAExecutionEvent (also used for close responses)
PT_ORDER_ERROR_RES  = 2132   # ProtoOAOrderErrorEvent
PT_CLOSE_POSITION_RES = 2126   # ProtoOAExecutionEvent
PT_RECONCILE_RES    = 2125


class TokenState:
    def __init__(self, access_token: str, refresh_token: str,
                 access_expires_at: datetime, refresh_expires_at: datetime):
        self.access_token         = access_token
        self.refresh_token        = refresh_token
        self.access_expires_at    = access_expires_at
        self.refresh_expires_at   = refresh_expires_at

    def is_access_expired(self) -> bool:
        return datetime.now(timezone.utc) >= self.access_expires_at

    def is_access_expiring_soon(self) -> bool:
        secs = (self.access_expires_at - datetime.now(timezone.utc)).total_seconds()
        return 0 < secs < TOKEN_WARN_BEFORE

    def is_refresh_expiring_soon(self) -> bool:
        secs = (self.refresh_expires_at - datetime.now(timezone.utc)).total_seconds()
        return 0 < secs < REFRESH_WARN_DAYS * 86400

    def days_until_refresh_expires(self) -> float:
        return (self.refresh_expires_at - datetime.now(timezone.utc)).total_seconds() / 86400


def _encode_message(proto_msg) -> bytes:
    if isinstance(proto_msg, ProtoMessage):
        payload_bytes = proto_msg.SerializeToString()
    else:
        inner   = proto_msg.SerializeToString()
        wrapper = ProtoMessage(payloadType=proto_msg.payloadType, payload=inner)
        payload_bytes = wrapper.SerializeToString()
    return struct.pack(">I", len(payload_bytes)) + payload_bytes


def _decode_message(data: bytes) -> Optional[Any]:
    try:
        msg = ProtoMessage()
        msg.ParseFromString(data)
        return msg
    except Exception as e:
        logger.debug(f"Decode error: {e}")
        return None


async def _read_message(reader: asyncio.StreamReader) -> Optional[ProtoMessage]:
    try:
        length_bytes = await asyncio.wait_for(reader.readexactly(4), timeout=30)
        length = struct.unpack(">I", length_bytes)[0]
        if length > 15_000_000 or length == 0:
            logger.warning(f"Suspicious message length: {length}")
            return None
        body = await asyncio.wait_for(reader.readexactly(length), timeout=30)
        return _decode_message(body)
    except asyncio.IncompleteReadError:
        return None
    except asyncio.TimeoutError:
        return None


class CTraderOpenAPI:
    """
    Asyncio-native cTrader Open API v2 client.
    Compatible interface with MCPExecutor (stats, execute_signal, run_forever).
    """

    def __init__(self, balance_manager=None, channel_reporter=None):
        self.balance_manager  = balance_manager
        self.channel_reporter = channel_reporter

        self._reader:  Optional[asyncio.StreamReader]  = None
        self._writer:  Optional[asyncio.StreamWriter]  = None
        self._connected       = False
        self._app_authed      = False
        self._acct_authed     = False
        self._running         = False

        self._token:   Optional[TokenState] = None
        self._tasks:   List[asyncio.Task]   = []
        self._symbols: Dict[str, dict]      = {}
        self._positions: Dict[str, dict]    = {}
        self._position_meta: Dict[str, dict] = {}   # positionId -> {channel_id, channel_name, admin_name, signal_id}
        self._executed = 0
        self._rejected = 0
        self._pending: Dict[int, asyncio.Future] = {}
        self._recv_task: Optional[asyncio.Task] = None

        account_id = _cfg("CTRADER_ACCOUNT_ID")
        logger.info(
            f"CTraderOpenAPI initialized | Mode: {CTRADER_MODE.upper()} | "
            f"Host: {CTRADER_HOST}:{CTRADER_PORT} | "
            f"Account: {account_id or '(not set)'} | "
            f"DryRun: {DRY_RUN} | LiveAllowed: {ALLOW_LIVE_TRADING}"
        )
        if CTRADER_MODE == "live" and not ALLOW_LIVE_TRADING:
            logger.warning(
                "LIVE mode requested but ALLOW_LIVE_TRADING is not true. "
                "Orders will be blocked for safety."
            )

    async def _send(self, proto_msg) -> bool:
        if not self._writer or self._writer.is_closing():
            return False
        try:
            data = _encode_message(proto_msg)
            self._writer.write(data)
            await self._writer.drain()
            return True
        except Exception as e:
            logger.warning(f"Send error: {e}")
            return False

    async def _recv_loop(self):
        while self._running and self._reader:
            try:
                msg = await _read_message(self._reader)
                if msg is None:
                    if self._running:
                        logger.warning("Connection closed by server")
                    break
                await self._dispatch(msg)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"Recv loop error: {e}")
                break
        self._connected   = False
        self._app_authed  = False
        self._acct_authed = False

    async def _dispatch(self, msg: ProtoMessage):
        pt = msg.payloadType
        logger.debug(f"← payloadType={pt} payload_len={len(msg.payload)}")

        if pt == PT_HEARTBEAT:
            hb = ProtoHeartbeatEvent()
            await self._send(hb)
            return

        fut = self._pending.get(pt)
        if fut and not fut.done():
            fut.set_result(msg)

        if pt in (PT_ERROR_RES, PT_ORDER_ERROR_RES):
            for key, fut in list(self._pending.items()):
                if not fut.done():
                    fut.set_result(msg)

    async def _wait_for(self, payload_type: int, timeout: float = 10.0) -> Optional[ProtoMessage]:
        loop = asyncio.get_event_loop()
        fut  = loop.create_future()
        self._pending[payload_type] = fut
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning(f"Timeout waiting for payloadType={payload_type}")
            return None
        finally:
            self._pending.pop(payload_type, None)

    async def _connect(self) -> bool:
        if not _PROTO_AVAILABLE:
            logger.error("Cannot connect — ctrader-open-api library not installed")
            return False
        try:
            ssl_ctx = ssl.create_default_context()
            logger.info(f"🔌 Connecting to {CTRADER_HOST}:{CTRADER_PORT}...")
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(CTRADER_HOST, CTRADER_PORT, ssl=ssl_ctx),
                timeout=15.0,
            )
            logger.info("✅ TCP+TLS connected")
            self._connected = True
            self._recv_task = asyncio.create_task(self._recv_loop())
            if not await self._app_auth():
                return False
            if not await self._account_auth():
                return False
            return True
        except asyncio.TimeoutError:
            logger.error("Connection timeout (15s)")
            return False
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            return False

    async def _app_auth(self) -> bool:
        client_id     = _cfg("CTRADER_CLIENT_ID")
        client_secret = _cfg("CTRADER_CLIENT_SECRET")
        if not (client_id and client_secret):
            logger.error("CTRADER_CLIENT_ID / CTRADER_CLIENT_SECRET not set")
            return False

        req = ProtoOAApplicationAuthReq()
        req.clientId     = client_id
        req.clientSecret = client_secret

        logger.info("→ ProtoOAApplicationAuthReq")
        if not await self._send(req):
            return False
        res = await self._wait_for(PT_APP_AUTH_RES, timeout=10.0)
        if res is None or res.payloadType == PT_ERROR_RES:
            payload_info = repr(res.payload) if res else 'timeout'
            logger.error(f"Application auth failed: {payload_info}")
            return False
        logger.info("✅ Application authenticated")
        self._app_authed = True
        return True

    async def _account_auth(self) -> bool:
        access_token = (
            self._token.access_token if self._token
            else _cfg("CTRADER_ACCESS_TOKEN")
        )
        account_id_str = _cfg("CTRADER_ACCOUNT_ID")
        if not (access_token and account_id_str):
            logger.error("CTRADER_ACCESS_TOKEN / CTRADER_ACCOUNT_ID not set")
            return False
        try:
            account_id = int(account_id_str)
        except ValueError:
            logger.error(f"Invalid CTRADER_ACCOUNT_ID: {repr(account_id_str)}")
            return False

        req = ProtoOAAccountAuthReq()
        req.ctidTraderAccountId = account_id
        req.accessToken         = access_token

        logger.info(f"→ ProtoOAAccountAuthReq (account={account_id})")
        if not await self._send(req):
            return False
        res = await self._wait_for(PT_ACCT_AUTH_RES, timeout=10.0)
        if res is None or res.payloadType == PT_ERROR_RES:
            acct_payload_info = repr(res.payload) if res else 'timeout'
            logger.error(f"Account auth failed: {acct_payload_info}")
            return False
        logger.info(f"✅ Account {account_id} authenticated")
        self._acct_authed = True
        return True

    async def _disconnect(self):
        self._connected   = False
        self._app_authed  = False
        self._acct_authed = False
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
            try:
                await self._recv_task
            except asyncio.CancelledError:
                pass
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._reader = self._writer = None

    async def _load_all_symbols(self) -> bool:
        """
        يجلب قائمة جميع الرموز من cTrader مرة واحدة ويملأ self._symbols بالمعرفات فقط.
        التفاصيل الكاملة (lotSize, volume limits) تُجلب لاحقاً عبر _fetch_symbol_details.
        """
        if not self._acct_authed:
            return False
        account_id = int(_cfg("CTRADER_ACCOUNT_ID", "0"))
        req = ProtoOASymbolsListReq()
        req.ctidTraderAccountId    = account_id
        req.includeArchivedSymbols = False
        if not await self._send(req):
            return False
        res = await self._wait_for(PT_SYMBOLS_LIST_RES, timeout=20.0)
        if res is None:
            logger.warning("⏱ Symbol list response timed out")
            return False
        try:
            sym_res = ProtoOASymbolsListRes()
            sym_res.ParseFromString(res.payload)
            for sym in sym_res.symbol:
                self._symbols[sym.symbolName] = {
                    "id": sym.symbolId,
                    # details will be filled on demand by _fetch_symbol_details
                    "lotSize": None,
                    "minVolume": None,
                    "maxVolume": None,
                    "stepVolume": None,
                }
            logger.info(f"✅ رموز محمّلة: {len(self._symbols)} رمز")
            for key_sym in (TRADING_SYMBOL, "BTCUSD", "EURUSD"):
                info = self._symbols.get(key_sym)
                if info:
                    logger.info(f"   {key_sym} → ID {info['id']}")
            return True
        except Exception as e:
            logger.warning(f"Symbol list parse error: {e}")
            return False

    async def _fetch_symbol_details(self, name: str) -> Optional[dict]:
        """Fetch full symbol details (lotSize, min/max/step volume) by symbol ID."""
        cached = self._symbols.get(name)
        if not cached:
            return None
        if cached.get("lotSize") is not None:
            return cached
        if not self._acct_authed:
            return None
        account_id = int(_cfg("CTRADER_ACCOUNT_ID", "0"))
        symbol_id = cached["id"]
        req = ProtoOASymbolByIdReq()
        req.ctidTraderAccountId = account_id
        req.symbolId.append(symbol_id)
        if not await self._send(req):
            return None
        res = await self._wait_for(PT_SYMBOL_BY_ID_RES, timeout=10.0)
        if res is None:
            logger.warning(f"⏱ Symbol details response timed out for {name}")
            return None
        try:
            by_id_res = ProtoOASymbolByIdRes()
            by_id_res.ParseFromString(res.payload)
            for sym in by_id_res.symbol:
                if sym.symbolId == symbol_id:
                    cached.update({
                        "lotSize": sym.lotSize,
                        "minVolume": sym.minVolume,
                        "maxVolume": sym.maxVolume,
                        "stepVolume": sym.stepVolume,
                        "digits": sym.digits,
                    })
                    self._symbols[name] = cached
                    return cached
            return None
        except Exception as e:
            logger.warning(f"Symbol details parse error for {name}: {e}")
            return None

    async def _get_symbol_info(self, name: str = "XAUUSD") -> Optional[dict]:
        """يُعيد معلومات الرمز من الكاش — يُحمّل القائمة إذا كانت فارغة."""
        if name not in self._symbols:
            if not self._acct_authed:
                return None
            await self._load_all_symbols()
        cached = self._symbols.get(name)
        if not cached:
            logger.warning(f"Symbol {repr(name)} not found in symbol list")
            return None
        if cached.get("lotSize") is None:
            await self._fetch_symbol_details(name)
        return self._symbols.get(name)

    async def _get_symbol_id(self, name: str = "XAUUSD") -> Optional[int]:
        """Legacy helper returning only the symbol ID."""
        info = await self._get_symbol_info(name)
        return info.get("id") if info else None

    def _symbol_name_by_id(self, symbol_id: int) -> Optional[str]:
        for name, info in self._symbols.items():
            if info.get("id") == symbol_id:
                return name
        return None

    async def close_position(self, position_id: int, symbol: str = None, volume: int = None) -> bool:
        """Close a specific cTrader position by ID."""
        if not self._acct_authed:
            logger.warning(f"Cannot close position {position_id} — not authenticated")
            return False
        try:
            account_id = int(_cfg("CTRADER_ACCOUNT_ID", "0"))
            if not symbol:
                positions = await self.get_positions()
                for p in positions:
                    if int(p.get("positionId", 0)) == position_id:
                        symbol = p.get("symbol")
                        break
            if not symbol:
                logger.warning(f"Cannot close position {position_id} — unknown symbol")
                return False
            sym_info = await self._get_symbol_info(symbol)
            if not sym_info:
                logger.warning(f"Cannot close position {position_id} — symbol info unknown for {symbol}")
                return False
            if volume is None:
                # Find current volume from position list
                positions = await self.get_positions()
                for p in positions:
                    if int(p.get("positionId", 0)) == position_id:
                        volume = int(p.get("volumeUnits", 0))
                        break
            if not volume:
                logger.warning(f"Cannot close position {position_id} — unknown volume")
                return False

            req = ProtoOAClosePositionReq()
            req.ctidTraderAccountId = account_id
            req.positionId = position_id
            req.volume = volume
            logger.info(f"📤 Close position {position_id} | {symbol} | volume={volume}")
            if not await self._send(req):
                return False
            res = await self._wait_for(PT_CLOSE_POSITION_RES, timeout=15.0)
            if res is None:
                logger.warning(f"⚠️ No close confirmation for position {position_id} within 15s")
                return False
            if res.payloadType in (PT_ERROR_RES, PT_ORDER_ERROR_RES):
                try:
                    err = ProtoOAOrderErrorEvent()
                    err.ParseFromString(res.payload)
                    logger.error(f"❌ Close position {position_id} rejected | errorCode={err.errorCode} | {err.description}")
                except Exception as e:
                    logger.error(f"❌ Close position {position_id} rejected | parse error: {e}")
                return False
            try:
                exe = ProtoOAExecutionEvent()
                exe.ParseFromString(res.payload)
                logger.info(f"✅ Position {position_id} closed | executionType={exe.executionType}")
            except Exception as e:
                logger.info(f"✅ Position {position_id} close response received | payloadType={res.payloadType} | parse error: {e}")
            return True
        except Exception as e:
            logger.error(f"close_position error: {e}", exc_info=True)
            return False

    async def close_positions_by_channel(self, channel_id: str) -> tuple[int, int]:
        """Close all open positions originated from a specific Telegram channel."""
        closed = 0
        failed = 0
        positions = await self.get_positions()
        for p in positions:
            meta = self._position_meta.get(str(p.get("positionId")), {})
            if meta.get("channel_id") == str(channel_id):
                ok = await self.close_position(
                    int(p["positionId"]),
                    symbol=p.get("symbol"),
                    volume=int(p.get("volumeUnits", 0)),
                )
                if ok:
                    closed += 1
                else:
                    failed += 1
        return closed, failed

    async def get_account_balance(self) -> Optional[float]:
        """Fetch live balance via ProtoOATraderReq."""
        if not self._acct_authed:
            return None
        account_id = int(_cfg("CTRADER_ACCOUNT_ID", "0"))
        req = ProtoOATraderReq()
        req.ctidTraderAccountId = account_id
        if not await self._send(req):
            return None
        res = await self._wait_for(PT_TRADER_RES, timeout=10.0)
        if res is None:
            return None
        try:
            trader_res = ProtoOATraderRes()
            trader_res.ParseFromString(res.payload)
            balance = trader_res.trader.balance / 100.0
            if self.balance_manager:
                self.balance_manager.update_from_open_api(balance)
            return balance
        except Exception as e:
            logger.warning(f"Balance fetch error: {e}")
            return None

    async def get_positions(self) -> list:
        """Return open positions list with full SL/TP prices (not divided by 100000)."""
        if not self._acct_authed:
            return []
        try:
            account_id = int(_cfg("CTRADER_ACCOUNT_ID", "0"))
            req = ProtoOAReconcileReq()
            req.ctidTraderAccountId = account_id
            if not await self._send(req):
                return list(self._positions.values())
            res = await self._wait_for(PT_RECONCILE_RES, timeout=10.0)
            if res is None:
                return list(self._positions.values())
            rec = ProtoOAReconcileRes()
            rec.ParseFromString(res.payload)
            positions = []
            for pos in rec.position:
                sym_id = pos.tradeData.symbolId
                sym_name = self._symbol_name_by_id(sym_id) or ""
                positions.append({
                    "positionId":   str(pos.positionId),
                    "symbolId":     sym_id,
                    "symbol":       sym_name,
                    "volume":       pos.tradeData.volume / 100.0,
                    "volumeUnits":  pos.tradeData.volume,
                    "tradeType":    "BUY" if pos.tradeData.tradeSide == 1 else "SELL",
                    "entryPrice":   pos.price,
                    "stopLoss":     pos.stopLoss if pos.stopLoss else 0,
                    "takeProfit":   pos.takeProfit if pos.takeProfit else 0,
                    **self._position_meta.get(str(pos.positionId), {}),
                })
            return positions
        except Exception as e:
            logger.warning(f"get_positions error: {e}")
            return list(self._positions.values())

    async def _heartbeat_loop(self):
        while self._running:
            await asyncio.sleep(HEARTBEAT_EVERY)
            if self._connected and self._writer and not self._writer.is_closing():
                try:
                    hb = ProtoHeartbeatEvent()
                    await self._send(hb)
                except Exception:
                    pass

    async def _token_renewal_loop(self):
        logger.info("🔐 Token renewal monitor started")
        while self._running:
            await asyncio.sleep(TOKEN_CHECK_EVERY)
            if self._token is None:
                continue
            try:
                if self._token.is_access_expiring_soon() or self._token.is_access_expired():
                    logger.warning("⚠️ Access Token expiring — refreshing")
                    ok = await self._refresh_token()
                    if ok and self._acct_authed:
                        await self._account_auth()
                if self._token.is_refresh_expiring_soon():
                    days = self._token.days_until_refresh_expires()
                    logger.warning(f"⚠️ Refresh Token expiring in {days:.1f} days — renew manually!")
            except Exception as e:
                logger.error(f"Token renewal error: {e}")

    async def _refresh_token(self) -> bool:
        import aiohttp
        client_id     = _cfg("CTRADER_CLIENT_ID")
        client_secret = _cfg("CTRADER_CLIENT_SECRET")
        refresh_token = self._token.refresh_token if self._token else _cfg("CTRADER_REFRESH_TOKEN")
        if not (client_id and client_secret and refresh_token):
            logger.error("Cannot refresh: missing OAuth credentials")
            return False
        try:
            payload = {
                "grant_type":    "refresh_token",
                "client_id":     client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
            }
            async with aiohttp.ClientSession() as s:
                async with s.post(OAUTH_TOKEN_URL, data=payload,
                                  timeout=aiohttp.ClientTimeout(total=15)) as r:
                    if r.status != 200:
                        logger.error(f"Token refresh HTTP {r.status}: {await r.text()}")
                        return False
                    data = await r.json()
            new_access  = data.get("access_token", "")
            expires_in  = int(data.get("expires_in", 86400))
            new_refresh = data.get("refresh_token", refresh_token)
            if not new_access:
                logger.error("Token refresh returned empty access_token")
                return False
            expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            if self._token:
                self._token.access_token      = new_access
                self._token.access_expires_at = expiry
                self._token.refresh_token     = new_refresh
            os.environ["CTRADER_ACCESS_TOKEN"]  = new_access
            os.environ["CTRADER_REFRESH_TOKEN"] = new_refresh
            logger.info(f"✅ Access token refreshed | expires in {expires_in}s")
            return True
        except Exception as e:
            logger.error(f"Token refresh exception: {e}")
            return False

    async def _connection_loop(self):
        delay = RECONNECT_BASE
        while self._running:
            await self._disconnect()
            ok = await self._connect()
            if ok:
                delay = RECONNECT_BASE
                asyncio.create_task(self._load_all_symbols())
                asyncio.create_task(self.get_account_balance())
                while self._running and self._connected:
                    await asyncio.sleep(2)
                    if self._recv_task and self._recv_task.done():
                        logger.warning("Recv task ended — reconnecting")
                        break
            else:
                logger.warning(f"Connection failed — retry in {delay}s")
            if not self._running:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def execute_signal(self, signal) -> dict:
        if hasattr(signal, 'to_dict'):
            sd = signal.to_dict()
        else:
            sd = dict(signal)

        direction   = str(sd.get("signal_type", "BUY")).upper()
        symbol      = str(sd.get("symbol", TRADING_SYMBOL)).upper()
        lot_size    = float(sd.get("lot_size",    0.01))
        stop_loss   = float(sd.get("stop_loss",   0.0))
        take_profit = float(sd.get("take_profit", 0.0))

        channel_id   = str(sd.get("source_channel", ""))
        channel_name = str(sd.get("channel_name", ""))
        admin_name   = str(sd.get("admin_name", ""))

        if CTRADER_MODE == "live" and not ALLOW_LIVE_TRADING:
            logger.error(
                "❌ Live order blocked. Set ALLOW_LIVE_TRADING=true only after demo testing is approved."
            )
            self._rejected += 1
            return {"mcp": "LIVE_BLOCKED", "live": "LIVE_BLOCKED", "demo": "OA"}

        if DRY_RUN:
            label = f"DRY-{uuid.uuid4().hex[:8].upper()}"
            logger.warning(
                f"🧪 DRY_RUN order skipped | {direction} {lot_size}L {symbol} | "
                f"SL={stop_loss:.2f} TP={take_profit:.2f} | label={label}"
            )
            self._executed += 1
            return {"mcp": label, "live": label, "demo": "DRY_RUN"}

        if not self._acct_authed:
            logger.error("❌ Cannot execute — account not authenticated")
            self._rejected += 1
            return {"mcp": "NOT_AUTHED", "live": "NOT_AUTHED", "demo": "OA"}

        account_id = int(_cfg("CTRADER_ACCOUNT_ID", "0"))
        sym_info = await self._get_symbol_info(symbol)
        if not sym_info:
            logger.error(f"❌ Cannot execute — {symbol} symbol info unknown")
            self._rejected += 1
            return {"mcp": "SYMBOL_UNKNOWN", "live": "SYMBOL_UNKNOWN", "demo": "OA"}

        symbol_id = sym_info["id"]
        lot_size_units = sym_info.get("lotSize")
        min_volume = sym_info.get("minVolume")
        max_volume = sym_info.get("maxVolume")
        step_volume = sym_info.get("stepVolume") or 1
        digits = sym_info.get("digits", 2)

        if not lot_size_units or min_volume is None or max_volume is None:
            logger.error(
                f"❌ Cannot execute — incomplete symbol details for {symbol} "
                f"(lotSize={lot_size_units} min={min_volume} max={max_volume})"
            )
            self._rejected += 1
            return {"mcp": "SYMBOL_INCOMPLETE", "live": "SYMBOL_INCOMPLETE", "demo": "OA"}

        # cTrader volume is in units = lots * lotSize
        raw_volume = int(round(lot_size * lot_size_units))
        volume = max(min_volume, min(raw_volume, max_volume))
        volume = (volume // step_volume) * step_volume
        if volume < min_volume:
            logger.error(
                f"❌ Cannot execute — calculated volume {volume} below min {min_volume} "
                f"for {symbol}"
            )
            self._rejected += 1
            return {"mcp": "VOLUME_TOO_LOW", "live": "VOLUME_TOO_LOW", "demo": "OA"}

        req = ProtoOANewOrderReq()
        req.ctidTraderAccountId = account_id
        req.symbolId            = symbol_id
        req.orderType           = ProtoOAOrderType.Value("MARKET")
        req.tradeSide           = ProtoOATradeSide.Value(direction)
        req.volume              = volume
        if stop_loss:
            req.stopLoss   = round(stop_loss, digits)
        if take_profit:
            req.takeProfit = round(take_profit, digits)
        req.label = f"GB-{uuid.uuid4().hex[:8].upper()}"

        logger.info(
            f"📤 Order | {direction} {lot_size}L {symbol} | "
            f"volume={volume} lotSize={lot_size_units} digits={digits} | "
            f"SL={stop_loss:.{digits}f} TP={take_profit:.{digits}f} | label={req.label}"
        )

        label = req.label
        if not await self._send(req):
            logger.error("❌ Order send failed")
            self._rejected += 1
            return {"mcp": "SEND_FAILED", "live": "SEND_FAILED", "demo": "OA"}

        res = await self._wait_for(PT_ORDER_RES, timeout=15.0)
        if res is None:
            logger.warning("⚠️ No execution event in 15s — order may have gone through")
            self._executed += 1
            return {"mcp": label, "live": label, "demo": "OA"}

        if res.payloadType in (PT_ERROR_RES, PT_ORDER_ERROR_RES):
            try:
                err = ProtoOAOrderErrorEvent()
                err.ParseFromString(res.payload)
                logger.error(
                    f"❌ Order rejected by server | errorCode={err.errorCode} | "
                    f"description={err.description} | orderId={err.orderId}"
                )
            except Exception as e:
                logger.error(f"❌ Order rejected by server | parse error: {e}")
            self._rejected += 1
            return {"mcp": "REJECTED", "live": "REJECTED", "demo": "OA"}

        pos_id = None
        order_id = None
        deal_id = None
        try:
            exe = ProtoOAExecutionEvent()
            exe.ParseFromString(res.payload)
            if exe.HasField("position"):
                pos_id = exe.position.positionId
            if exe.HasField("order"):
                order_id = exe.order.orderId
            if exe.HasField("deal"):
                deal_id = exe.deal.dealId
            logger.info(
                f"✅ Order executed | executionType={exe.executionType} "
                f"positionId={pos_id} orderId={order_id} dealId={deal_id}"
            )
        except Exception as e:
            logger.info(f"✅ Order executed | payloadType={res.payloadType} | parse error: {e}")

        # Store attribution metadata so scoped close can find this position later
        if pos_id:
            self._position_meta[str(pos_id)] = {
                "signal_id":  label,
                "channel_id": channel_id,
                "channel_name": channel_name,
                "admin_name": admin_name,
                "symbol": symbol,
            }
            if self.channel_reporter:
                try:
                    self.channel_reporter.register_position_id(label, str(pos_id))
                except Exception as e:
                    logger.debug(f"register_position_id error: {e}")

        self._executed += 1
        return {"mcp": label, "live": label, "demo": "OA", "position_id": pos_id}

    def stats(self) -> dict:
        return {
            "mcp_connected":       self._acct_authed,
            "live_logged_in":      self._acct_authed and CTRADER_MODE == "live",
            "demo_logged_in":      self._acct_authed and CTRADER_MODE == "demo",
            "mode":                CTRADER_MODE,
            "dry_run":             DRY_RUN,
            "allow_live_trading":  ALLOW_LIVE_TRADING,
            "executed":            self._executed,
            "rejected":            self._rejected,
            "open_positions":      len(self._positions),
        }

    def is_connected(self) -> bool:
        return self._acct_authed

    async def modify_position_sl(self, modification: dict) -> dict:
        return {"mcp": "unsupported", "live": "unsupported", "demo": "OA"}

    async def run_forever(self):
        self._running = True
        logger.info("CTraderOpenAPI executor started")

        access_token  = _cfg("CTRADER_ACCESS_TOKEN")
        refresh_token = _cfg("CTRADER_REFRESH_TOKEN")
        if access_token:
            self._token = TokenState(
                access_token       = access_token,
                refresh_token      = refresh_token,
                access_expires_at  = datetime.now(timezone.utc) + timedelta(hours=24),
                refresh_expires_at = datetime.now(timezone.utc) + timedelta(days=90),
            )

        self._tasks = [
            asyncio.create_task(self._connection_loop()),
            asyncio.create_task(self._heartbeat_loop()),
            asyncio.create_task(self._token_renewal_loop()),
        ]

        try:
            await asyncio.gather(*self._tasks)
        except asyncio.CancelledError:
            logger.info("CTraderOpenAPI executor cancelled")
        except Exception as e:
            logger.error(f"CTraderOpenAPI executor error: {e}", exc_info=True)
        finally:
            self._running = False
            await self._disconnect()
            for t in self._tasks:
                if not t.done():
                    t.cancel()
            logger.info("CTraderOpenAPI executor stopped")

    def get_token_status(self) -> dict:
        if not self._token:
            return {"status": "not_initialized"}
        return {
            "connected":                   self._acct_authed,
            "access_token_expires_at":     self._token.access_expires_at.isoformat(),
            "refresh_token_expires_at":    self._token.refresh_expires_at.isoformat(),
            "access_token_expired":        self._token.is_access_expired(),
            "access_token_expiring_soon":  self._token.is_access_expiring_soon(),
            "refresh_token_expiring_soon": self._token.is_refresh_expiring_soon(),
            "days_until_refresh_expires":  self._token.days_until_refresh_expires(),
        }
