# Gold Blueprint Trading System

Autonomous Telegram ↔ cTrader XAUUSD trading bot — listens on Telegram signal channels, validates trades through a 5-filter pipeline, and executes directly on cTrader via the official Open API (protobuf TCP+TLS, no desktop app required).

## Run & Operate

```bash
# Start the bot (production — with crash recovery watchdog)
python watchdog.py

# Start brain directly (dev / debugging)
python python-brain/main.py

# Check system health
python status.py
python status.py --json   # machine-readable
python status.py --watch  # continuous 30s refresh

# Generate Telegram session (one time)
python python-brain/setup_session.py

# Discover Telegram channel IDs (one time)
python python-brain/find_folders.py

# Install / update Python dependencies
pip install -r requirements.txt

# TypeScript artifacts (Node.js)
pnpm --filter @workspace/api-server run dev
pnpm run typecheck
```

## Stack

**Python Brain:**
- Python 3.12
- `ctrader-open-api` ≥ 2.1.4 — Official Spotware protobuf client (TCP+TLS)
- `telethon` ≥ 1.43.2 — Telegram MTProto userbot
- `python-telegram-bot` ≥ 21.6 — ControlBot (Bot API)
- `aiohttp` ≥ 3.11.0 — Async HTTP
- `yfinance` ≥ 0.2.54 — Free XAUUSD market data
- `pandas` ≥ 2.2.3 / `numpy` ≥ 2.1.3 — Indicators

**Node.js Layer (existing scaffolding):**
- pnpm workspaces, Node.js 24, TypeScript 5.9
- API: Express 5

## Where things live

| Path | Purpose |
|------|---------|
| `watchdog.py` | Supervisor — run this in production |
| `status.py` | Health check CLI |
| `requirements.txt` | Python dependencies |
| `python-brain/main.py` | Bot entry point |
| `python-brain/ctrader_api.py` | cTrader Open API v2 executor |
| `python-brain/config.py` | All env vars with validation |
| `python-brain/telegram_listener.py` | Userbot + signal parser |
| `python-brain/market_analyzer.py` | 5-filter validation pipeline |
| `python-brain/market_data_feed.py` | yfinance XAUUSD feed |
| `python-brain/news_feed.py` | ForexFactory calendar |
| `python-brain/balance_manager.py` | Equity + lot sizing |
| `python-brain/channel_reporter.py` | Private channel signal cards |
| `python-brain/control_bot.py` | Telegram /status /balance etc. |
| `python-brain/fix_executor.py` | MCP fallback executor |
| `python-brain/signal_queue.py` | Execution bridge + audit log |
| `python-brain/git_utils.py` | GitHub REST API auto-push |
| `python-brain/setup_session.py` | One-time session generator |
| `python-brain/find_folders.py` | Discover channel IDs |
| `docs/SECRETS_GUIDE.md` | Full secrets setup guide |

## Architecture decisions

- **Dual executor strategy**: if `CTRADER_ACCESS_TOKEN` is set → use `CTraderOpenAPI` (direct TCP+TLS to Spotware servers); otherwise fall back to `MCPExecutor` (local MCP server — requires cTrader desktop app).
- **cTrader protobuf framing**: messages use 4-byte big-endian length prefix + `ProtoMessage` — matches the official `ctrader-open-api` library format exactly.
- **No Python-to-Node bridge**: the Python brain runs independently; the Node.js `api-server` artifact coexists in the same monorepo but is a separate concern.
- **Crash recovery**: `watchdog.py` uses heartbeat file staleness (120s) to detect hung processes, not just exit codes. 5 crashes/600s → 10-minute pause to prevent crash loops.
- **TTL enforcement**: `ExecutionBridge` discards signals older than 30 seconds — prevents stale signals executing after Telegram reconnect delays.

## Product

Fully autonomous XAUUSD gold trading bot:
- Monitors Telegram signal channels 24/7
- Validates every signal through 5 independent filters
- Calculates lot size dynamically from live account equity
- Executes directly on cTrader (demo or live)
- Manages break-even and trailing stops autonomously
- Sends live status to Telegram ControlBot
- Auto-pushes code updates to GitHub

## User preferences

- Project language: Arabic (user communicates in Arabic)
- GitHub repo: `YamenBadr19/FlatWavyAccounting1`
- cTrader mode: demo by default (set `CTRADER_MODE=live` for live)
- Entry executor: cTrader Open API (direct TCP) is preferred over MCP local server

## Gotchas

- **ALWAYS run `python watchdog.py`** not `python python-brain/main.py` in production — the watchdog handles crash recovery.
- `TELEGRAM_STRING_SESSION` must be generated once before cloud deployment (run `setup_session.py` locally with phone access first).
- `ctrader-open-api` protobuf messages are imported from `ctrader_open_api.messages.*` — note the underscore vs hyphen difference.
- If Telegram login prompts appear in production, `TELEGRAM_STRING_SESSION` is missing — add it to Secrets.
- `CTRADER_ACCESS_TOKEN` expires in 24h; set `CTRADER_REFRESH_TOKEN` + `CTRADER_CLIENT_SECRET` for auto-renewal.

## Pointers

- See `docs/SECRETS_GUIDE.md` for full secrets documentation
- See `CHANGELOG.md` for version history
- See the `pnpm-workspace` skill for Node.js workspace structure
