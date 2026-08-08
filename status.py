"""
status.py — Live System Status Reporter
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Quick health check for the Gold Blueprint Trading System.
Reads the heartbeat file, audit log, and MCP endpoint
to summarize system state without starting the full bot.

Usage:
  python status.py
  python status.py --json
  python status.py --watch          # refresh every 30s
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

HEARTBEAT_FILE = Path("/tmp/gold_blueprint_heartbeat")
AUDIT_LOG_FILE = Path("signal_audit.jsonl")
BOT_LOG_FILE   = Path("gold_blueprint.log")
WATCHDOG_LOG   = Path("watchdog.log")
MCP_URL        = os.environ.get("MCP_URL", "http://127.0.0.1:9876/mcp/")


def _ts_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def heartbeat_status() -> dict:
    if not HEARTBEAT_FILE.exists():
        return {"alive": False, "reason": "heartbeat file missing"}
    age_secs = time.time() - HEARTBEAT_FILE.stat().st_mtime
    ts       = datetime.fromtimestamp(HEARTBEAT_FILE.stat().st_mtime, tz=timezone.utc)
    alive    = age_secs < 120
    return {
        "alive":     alive,
        "age_secs":  round(age_secs, 1),
        "last_beat": ts.strftime("%H:%M:%S UTC"),
        "reason":    "fresh" if alive else f"stale ({age_secs:.0f}s)",
    }


def audit_summary(last_n: int = 10) -> dict:
    if not AUDIT_LOG_FILE.exists():
        return {"total": 0, "executed": 0, "stale": 0, "recent": []}
    lines   = AUDIT_LOG_FILE.read_text(encoding="utf-8").strip().splitlines()
    records = []
    for line in lines[-200:]:
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    executed = sum(1 for r in records if r.get("relay_status") == "executed")
    stale    = sum(1 for r in records if r.get("relay_status") == "stale_discarded")
    recent   = [
        {
            "ts":        r.get("relay_ts", "")[:19],
            "type":      r.get("signal_type", "?"),
            "entry":     r.get("entry_price", "?"),
            "status":    r.get("relay_status", "?"),
        }
        for r in records[-last_n:]
    ]
    return {
        "total":    len(records),
        "executed": executed,
        "stale":    stale,
        "recent":   recent,
    }


async def mcp_status() -> dict:
    try:
        import aiohttp
        payload = {"jsonrpc": "2.0", "method": "tools/call",
                   "params": {"name": "get_account_info", "arguments": {}}, "id": 1}
        async with aiohttp.ClientSession() as sess:
            async with sess.post(MCP_URL, json=payload,
                                 timeout=aiohttp.ClientTimeout(total=3.0)) as r:
                if r.status == 200:
                    data = await r.json(content_type=None)
                    content = data.get("result", {}).get("content", [])
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            info = json.loads(block["text"])
                            return {
                                "connected": True,
                                "equity":    info.get("equity"),
                                "currency":  info.get("currency", "USD"),
                                "mode":      info.get("tradingMode", "?"),
                            }
                    return {"connected": True, "equity": None}
                return {"connected": False, "http_status": r.status}
    except Exception as e:
        return {"connected": False, "error": str(e)[:80]}


def _last_log_lines(path: Path, n: int = 5) -> list[str]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-n:]


def _print_status(data: dict):
    hb   = data["heartbeat"]
    mc   = data["mcp"]
    au   = data["audit"]
    mode = os.environ.get("CTRADER_MODE", "demo").upper()

    alive_icon = "🟢" if hb["alive"] else "🔴"
    mcp_icon   = "🟢" if mc["connected"] else "🔴"
    equity_str = f" | Equity=${mc['equity']:,.2f}" if mc.get("equity") else ""

    print()
    print("═" * 56)
    print("  GOLD BLUEPRINT v4.0.0 — System Status")
    print("  " + data["timestamp"])
    print("═" * 56)
    print(f"  {alive_icon} Brain:    {hb['reason']}  (last beat: {hb.get('last_beat','N/A')})")
    print(f"  {mcp_icon} MCP/API:  {'Connected' if mc['connected'] else 'Offline'}{equity_str} ({mode})")
    print(f"  📊 Audit:   {au['total']} signals | {au['executed']} executed | {au['stale']} stale")
    if au["recent"]:
        print()
        print("  Recent signals:")
        for r in au["recent"][-5:]:
            print(f"    {r['ts']}  {r['type']:4s}  @{r['entry']}  → {r['status']}")
    if data.get("log_tail"):
        print()
        print("  Last log lines:")
        for line in data["log_tail"]:
            print(f"    {line[-100:]}")
    print("═" * 56)
    print()


async def _collect() -> dict:
    return {
        "timestamp": _ts_now(),
        "heartbeat": heartbeat_status(),
        "mcp":       await mcp_status(),
        "audit":     audit_summary(),
        "log_tail":  _last_log_lines(BOT_LOG_FILE, 3),
    }


async def main():
    parser = argparse.ArgumentParser(description="Gold Blueprint status reporter")
    parser.add_argument("--json",  action="store_true", help="Output as JSON")
    parser.add_argument("--watch", action="store_true", help="Refresh every 30 seconds")
    args = parser.parse_args()

    while True:
        data = await _collect()
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            _print_status(data)
        if not args.watch:
            break
        await asyncio.sleep(30)


if __name__ == "__main__":
    asyncio.run(main())
