"""
config.py — Configuration loaded from environment variables
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
All secrets must be set as Replit Secrets (Environment Variables).
Never hardcode values here.

Required secrets:
  TELEGRAM_API_ID          — from https://my.telegram.org/apps
  TELEGRAM_API_HASH        — from https://my.telegram.org/apps
  TELEGRAM_PHONE           — your phone number with country code
  CTRADER_ACCESS_TOKEN     — from cTrader Open API (OAuth2)
  CTRADER_ACCOUNT_ID       — your cTrader account ID (integer)
  CTRADER_CLIENT_ID        — from cTrader Open API application
  CTRADER_CLIENT_SECRET    — from cTrader Open API application

Optional secrets:
  TELEGRAM_STRING_SESSION  — generate once with: python python-brain/setup_session.py
  CTRADER_REFRESH_TOKEN    — for automatic token renewal
  TELEGRAM_BOT_TOKEN       — BotFather token for ControlBot (/status /balance /positions)
  CONTROL_BOT_CHAT_ID      — your chat ID to restrict ControlBot access
  PRIVATE_CHANNEL_ID       — private channel for signal log cards
  REPORTER_CHAT_ID         — alias for PRIVATE_CHANNEL_ID
  SIGNALS_FOLDER_ID        — Telegram folder/channel ID for trading signals
  NEWS_FOLDER_ID           — Telegram folder/channel ID for economic news
  CTRADER_MODE             — "demo" (default) or "live"
  DEFAULT_ACCOUNT_EQUITY   — fallback equity when cTrader offline (default: 10000)
  RISK_PER_TRADE_PCT       — risk percent per trade (default: 1.0)
  MAX_LOT_SIZE             — maximum lot size (default: 0.05)
  MIN_LOT_SIZE             — minimum lot size (default: 0.01)
  LOG_LEVEL                — DEBUG / INFO / WARNING (default: INFO)
  GITHUB_TOKEN             — for auto-push to GitHub after updates
"""

import os
from dotenv import load_dotenv

load_dotenv()


def _req(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if not val:
        raise EnvironmentError(f"Missing required environment variable: {key}")
    return val


def _opt(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


# ── Telegram API Credentials ──────────────────────────
TELEGRAM_API_ID   = int(_req("TELEGRAM_API_ID"))
TELEGRAM_API_HASH = _req("TELEGRAM_API_HASH")
TELEGRAM_PHONE    = _req("TELEGRAM_PHONE")

# ── Telegram String Session (silent / production mode) ─
# Generate with: python python-brain/setup_session.py
# Then save output as TELEGRAM_STRING_SESSION secret
TELEGRAM_STRING_SESSION = _opt("TELEGRAM_STRING_SESSION")

# ── Telegram Folder / Channel IDs ────────────────────
# Run python-brain/find_folders.py to discover these IDs
SIGNALS_FOLDER_ID = int(_opt("SIGNALS_FOLDER_ID", "0"))
NEWS_FOLDER_ID    = int(_opt("NEWS_FOLDER_ID", "0"))

# ── Session ───────────────────────────────────────────
SESSION_NAME = _opt("SESSION_NAME", "gold_blueprint_session")

# ── Telegram Bot Token (for ControlBot) ───────────────
TELEGRAM_BOT_TOKEN  = _opt("TELEGRAM_BOT_TOKEN") or _opt("CONTROL_BOT_TOKEN")
CONTROL_CHAT_ID     = _opt("CONTROL_BOT_CHAT_ID") or _opt("CONTROL_CHAT_ID")
REPORTER_CHAT_ID    = _opt("PRIVATE_CHANNEL_ID") or _opt("REPORTER_CHAT_ID")

# ── cTrader Open API ──────────────────────────────────
CTRADER_ACCESS_TOKEN  = _opt("CTRADER_ACCESS_TOKEN")
CTRADER_REFRESH_TOKEN = _opt("CTRADER_REFRESH_TOKEN")
CTRADER_ACCOUNT_ID    = _opt("CTRADER_ACCOUNT_ID")
CTRADER_CLIENT_ID     = _opt("CTRADER_CLIENT_ID")
CTRADER_CLIENT_SECRET = _opt("CTRADER_CLIENT_SECRET")
CTRADER_MODE          = _opt("CTRADER_MODE", "demo").lower()
ALLOW_LIVE_TRADING    = _opt("ALLOW_LIVE_TRADING", "false").lower() == "true"
DRY_RUN               = _opt("DRY_RUN", "false").lower() == "true"

# ── MCP Server (legacy fallback) ─────────────────────
MCP_URL = _opt("MCP_URL", "http://127.0.0.1:9876/mcp/")

# ── Risk Management ───────────────────────────────────
DEFAULT_ACCOUNT_EQUITY = float(_opt("DEFAULT_ACCOUNT_EQUITY", "10000"))
RISK_PER_TRADE_PCT     = float(_opt("RISK_PER_TRADE_PCT", "1.0"))
MAX_LOT_SIZE           = float(_opt("MAX_LOT_SIZE", "0.05"))
MIN_LOT_SIZE           = float(_opt("MIN_LOT_SIZE", "0.01"))
