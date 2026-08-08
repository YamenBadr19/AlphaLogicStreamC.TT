from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int = 0) -> int:
    value = os.getenv(name)
    if value is None or str(value).strip() == "":
        return default
    try:
        return int(value)
    except ValueError:
        return default


# Telegram
TELEGRAM_API_ID = _get_int("TELEGRAM_API_ID", 0)
TELEGRAM_API_HASH = os.getenv("TELEGRAM_API_HASH", "")
TELEGRAM_PHONE = os.getenv("TELEGRAM_PHONE", "")
TELEGRAM_STRING_SESSION = os.getenv("TELEGRAM_STRING_SESSION", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")

# Telegram folders / channels
SIGNALS_FOLDER_ID = _get_int("SIGNALS_FOLDER_ID", 0)
NEWS_FOLDER_ID = _get_int("NEWS_FOLDER_ID", 0)
CONTROL_BOT_CHAT_ID = os.getenv("CONTROL_BOT_CHAT_ID", "")
TEST_CHANNEL_ID = os.getenv("TEST_CHANNEL_ID", "")

# Session / bridge
SESSION_NAME = os.getenv("SESSION_NAME", "gold_blueprint_session")
CBOT_HTTP_URL = os.getenv("CBOT_HTTP_URL", "http://localhost:8765/execute")

# cTrader
CTRADER_CLIENT_ID = os.getenv("CTRADER_CLIENT_ID", "")
CTRADER_CLIENT_SECRET = os.getenv("CTRADER_CLIENT_SECRET", "")
CTRADER_ACCESS_TOKEN = os.getenv("CTRADER_ACCESS_TOKEN", "")
CTRADER_REFRESH_TOKEN = os.getenv("CTRADER_REFRESH_TOKEN", "")
CTRADER_ACCOUNT_ID = os.getenv("CTRADER_ACCOUNT_ID", "")
CTRADER_HOST = os.getenv("CTRADER_HOST", "live.ctraderapi.com")
CTRADER_PORT = _get_int("CTRADER_PORT", 5035)
CTRADER_MODE = os.getenv("CTRADER_MODE", "LIVE")

# Trading flags
DRY_RUN = _get_bool("DRY_RUN", False)
ALLOW_LIVE_TRADING = _get_bool("ALLOW_LIVE_TRADING", False)
TRADING_SYMBOL = os.getenv("TRADING_SYMBOL", "XAUUSD")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")
