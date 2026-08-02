# Gold Blueprint — Secrets Setup Guide

All sensitive values go into **Replit Secrets** (never hardcoded).
Go to: Replit sidebar → **Secrets** tab → Add each key/value below.

---

## Required Secrets

### Telegram API

1. Go to https://my.telegram.org/apps
2. Create an application
3. Copy the values:

| Secret | Where to find |
|--------|--------------|
| `TELEGRAM_API_ID` | App api_id (integer) |
| `TELEGRAM_API_HASH` | App api_hash |
| `TELEGRAM_PHONE` | Your phone e.g. `+12025551234` |

### cTrader Open API

1. Go to https://connect.spotware.com
2. Create a new application
3. Generate OAuth tokens

| Secret | Value |
|--------|-------|
| `CTRADER_CLIENT_ID` | Application Client ID |
| `CTRADER_CLIENT_SECRET` | Application Client Secret |
| `CTRADER_ACCESS_TOKEN` | OAuth2 Access Token |
| `CTRADER_ACCOUNT_ID` | Your cTrader account ID (integer) |
| `CTRADER_MODE` | `demo` (default) or `live` |

---

## Optional Secrets

### Telegram String Session (Recommended for Production)

Generate once — enables silent startup with no phone/SMS prompts:

```bash
python python-brain/setup_session.py
```

| Secret | Value |
|--------|-------|
| `TELEGRAM_STRING_SESSION` | Long string from setup_session.py |

### cTrader Token Refresh

| Secret | Value |
|--------|-------|
| `CTRADER_REFRESH_TOKEN` | OAuth2 Refresh Token (for auto-renewal) |

### ControlBot (Telegram Bot Commands)

1. Message @BotFather → `/newbot` → copy token
2. Find your chat ID: message @userinfobot

| Secret | Value |
|--------|-------|
| `TELEGRAM_BOT_TOKEN` | BotFather token |
| `CONTROL_BOT_CHAT_ID` | Your Telegram user ID |

### Signal Reporting Channel

| Secret | Value |
|--------|-------|
| `PRIVATE_CHANNEL_ID` | Private channel ID for signal cards |

### Channel Monitoring

```bash
# Run this to find your channel IDs:
python python-brain/find_folders.py
```

| Secret | Value |
|--------|-------|
| `SIGNALS_FOLDER_ID` | ID of your signals channel/folder |
| `NEWS_FOLDER_ID` | ID of your news channel/folder |

### Risk Management

| Secret | Default | Description |
|--------|---------|-------------|
| `RISK_PER_TRADE_PCT` | `1.0` | Risk % per trade |
| `MAX_LOT_SIZE` | `0.05` | Maximum lot size |
| `MIN_LOT_SIZE` | `0.01` | Minimum lot size |
| `DEFAULT_ACCOUNT_EQUITY` | `10000` | Fallback when offline |

### GitHub Auto-Push

| Secret | Value |
|--------|-------|
| `GITHUB_TOKEN` | Personal Access Token (repo scope) |

---

## Verification

After setting secrets, run:

```bash
python status.py
```

For full health check including all connections.
