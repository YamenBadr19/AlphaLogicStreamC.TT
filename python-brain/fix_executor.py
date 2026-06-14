"""
fix_executor.py — MCP Execution Engine (cTrader Local MCP Server)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Legacy executor — used when CTRADER_ACCESS_TOKEN is NOT set.
All broker communication goes through the local cTrader MCP server
at http://127.0.0.1:9876/mcp/ (requires cTrader desktop app running).

When CTRADER_ACCESS_TOKEN IS set, main.py uses CTraderOpenAPI instead
(direct TCP+TLS connection, no local server needed).
"""

import asyncio
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any

import aiohttp

logger = logging.getLogger('mcp_executor')

MCP_URL         = os.environ.get("MCP_URL", "http://127.0.0.1:9876/mcp/").strip()
MCP_TIMEOUT     = float(os.environ.get("MCP_TIMEOUT_SECS", "8"))
HEALTH_INTERVAL = 30.0
_JSON_RPC_ID    = 0


def _next_id() -> int:
    global _JSON_RPC_ID
    _JSON_RPC_ID += 1
    return _JSON_RPC_ID


class MCPClient:
    def __init__(self, url: str = MCP_URL):
        self.url        = url
        self._connected = False
        self._last_ok   = 0.0
        self._tools: list = []

    @property
    def connected(self) -> bool:
        return self._connected and (time.monotonic() - self._last_ok) < 90

    async def call(self, tool: str, arguments: dict = None) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "method":  "tools/call",
            "params":  {"name": tool, "arguments": arguments or {}},
            "id":      _next_id(),
        }
        async with aiohttp.ClientSession() as sess:
            async with sess.post(
                self.url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=MCP_TIMEOUT),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json(content_type=None)

        if "error" in data:
            raise RuntimeError(f"MCP error: {data['error']}")

        result  = data.get("result", {})
        content = result.get("content", [])
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                try:
                    return json.loads(block["text"])
                except (json.JSONDecodeError, TypeError):
                    return block["text"]
        return result

    async def list_tools(self) -> list:
        payload = {"jsonrpc": "2.0", "method": "tools/list", "params": {}, "id": _next_id()}
        async with aiohttp.ClientSession() as sess:
            async with sess.post(
                self.url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=MCP_TIMEOUT),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        self._tools = data.get("result", {}).get("tools", [])
        return self._tools

    async def ping(self) -> bool:
        try:
            await self.call("get_account_info")
            self._connected = True
            self._last_ok   = time.monotonic()
            return True
        except Exception:
            self._connected = False
            return False


class MCPExecutor:
    def __init__(self, balance_manager=None, channel_reporter=None):
        self._client      = MCPClient(MCP_URL)
        self._balance_mgr = balance_manager
        self._channel     = channel_reporter
        self._executed    = 0
        self._rejected    = 0
        self._running     = False
        self._positions: Dict[str, str] = {}
        logger.info(f"MCPExecutor ready | endpoint: {MCP_URL}")

    async def _open_position(
        self,
        symbol: str, direction: str, volume: float,
        sl: float, tp: float, label: str,
    ) -> Optional[str]:
        args = {
            "symbolName": symbol, "tradeType": direction.upper(),
            "volume": volume, "stopLoss": sl, "takeProfit": tp, "label": label,
        }
        try:
            result = await self._client.call("open_position", args)
            pos_id = None
            if isinstance(result, dict):
                pos_id = str(
                    result.get("positionId") or
                    result.get("position_id") or
                    result.get("id") or ""
                )
            elif isinstance(result, str):
                pos_id = result.strip()
            if pos_id:
                self._positions[label] = pos_id
                self._client._connected = True
                self._client._last_ok   = time.monotonic()
                logger.info(f"[MCP] OPENED {direction} {volume}L {symbol} | positionId={pos_id}")
            return pos_id
        except Exception as e:
            logger.error(f"[MCP] open_position failed: {e}")
            return None

    async def _modify_position(self, position_id: str, new_sl: float, new_tp: float) -> bool:
        try:
            await self._client.call("modify_position", {
                "positionId": position_id, "stopLoss": new_sl, "takeProfit": new_tp,
            })
            return True
        except Exception as e:
            logger.error(f"[MCP] modify_position failed: {e}")
            return False

    async def execute_signal(self, validated_signal) -> Dict:
        sd = (
            validated_signal.to_dict()
            if hasattr(validated_signal, 'to_dict')
            else validated_signal
        )
        direction = sd['signal_type']
        sl        = float(sd['stop_loss'])
        tp        = float(sd['take_profit'])
        lots      = float(sd['lot_size'])
        label     = f"GB-{uuid.uuid4().hex[:10].upper()}"

        pos_id = await self._open_position(
            symbol="XAUUSD", direction=direction,
            volume=lots, sl=sl, tp=tp, label=label,
        )
        if pos_id:
            self._executed += 1
            return {"mcp": pos_id, "live": pos_id, "demo": "MCP"}
        else:
            self._rejected += 1
            return {"mcp": "FAILED", "live": "FAILED", "demo": "MCP"}

    async def modify_position_sl(self, modification: dict) -> Dict:
        new_sl = float(modification['stop_loss'])
        new_tp = float(modification.get('take_profit', 0))
        pos_id = modification.get('positionId', '')
        if not pos_id:
            label  = modification.get('cl_ord_id_live', '')
            pos_id = self._positions.get(label, '')
        if not pos_id:
            return {"mcp": "NO_POSITION_ID", "live": "NO_POSITION_ID", "demo": "MCP"}
        ok     = await self._modify_position(pos_id, new_sl=new_sl, new_tp=new_tp)
        status = pos_id if ok else "FAILED"
        return {"mcp": status, "live": status, "demo": "MCP"}

    async def get_positions(self) -> list:
        try:
            return await self._client.call("get_positions") or []
        except Exception:
            return []

    async def run_forever(self):
        self._running = True
        logger.info(f"[MCP] Connecting to {MCP_URL}")
        try:
            tools = await self._client.list_tools()
            names = [t.get('name', '?') for t in tools]
            logger.info(f"[MCP] Available tools ({len(names)}): {names}")
        except Exception as e:
            logger.warning(f"[MCP] tools/list failed — cTrader may not be running: {e}")

        while self._running:
            ok = await self._client.ping()
            if ok:
                logger.info(
                    f"[MCP] ✓ Connected | "
                    f"Executed={self._executed} | Rejected={self._rejected}"
                )
            else:
                logger.warning(f"[MCP] ✗ Unreachable ({MCP_URL})")
            await asyncio.sleep(HEALTH_INTERVAL)

    def stats(self) -> dict:
        return {
            "executed":       self._executed,
            "rejected":       self._rejected,
            "mcp_connected":  self._client.connected,
            "live_logged_in": self._client.connected,
            "demo_logged_in": False,
            "open_positions": len(self._positions),
        }


DualAccountFIXExecutor = MCPExecutor
