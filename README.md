# Gold Blueprint Trading System v4.0.0

**Autonomous Telegram ↔ cTrader XAUUSD Trading Bot**

Listens on Telegram signal channels, validates every trade through a 5-filter pipeline, and executes directly on cTrader via the **Official Open API (protobuf TCP+TLS)** — no desktop app required.

---

## Architecture

```
Telegram Channels (signals)
        │
        ▼
TelegramListener (Telethon MTProto)
        │
        ▼
signal_queue (asyncio.Queue)
        │
        ▼
MarketAnalyzer ──── 5-filter pipeline ────┐
   F1: News Gate       (ForexFactory)      │
   F2: Pivot Gate      (Prev day OHLC)     │
   F3: RSI Gate        (RSI-14 Wilder)     │
   F4: RR Gate         (≥ 1.5 R:R)         │
   F5: Balance Gate    (lot sizing)        │
        │                                  │
        ▼                                  │
validated_queue                            │
        │                                  │
        ▼                                  │
ExecutionBridge ◄──────────────────────────┘
        │ TTL check (≤ 30s old)
        ▼
CTraderOpenAPI (direct TCP+TLS)
   demo.ctraderapi.com:5035
   ── OR ──
MCPExecutor (local MCP server fallback)

Side modules running in parallel:
  BreakEvenMonitor   → Tier 1/2 SL management (autonomous)
  BalanceManager     → Live equity polling (30s)
  ChannelReporter    → Private channel signal cards
  ControlBot         → /status /balance /positions /pause /resume
  Watchdog           → Crash recovery + Telegram alerts
```

---

## Quick Start

### 1. Add Secrets (Replit Secrets tab)

**Required:**
| Secret | Value |
|--------|-------|
| `TELEGRAM_API_ID` | From https://my.telegram.org/apps |
| `TELEGRAM_API_HASH` | From https://my.telegram.org/apps |
| `TELEGRAM_PHONE` | Your phone with country code |

**Required for cTrader Direct API:**
| Secret | Value |
|--------|-------|
| `CTRADER_ACCESS_TOKEN` | OAuth2 Access Token |
| `CTRADER_ACCOUNT_ID` | Your cTrader account ID |
| `CTRADER_CLIENT_ID` | From Open API application |
| `CTRADER_CLIENT_SECRET` | From Open API application |

**Optional:**
| Secret | Value |
|--------|-------|
| `TELEGRAM_STRING_SESSION` | Generate once (see below) |
| `CTRADER_REFRESH_TOKEN` | For auto token renewal |
| `TELEGRAM_BOT_TOKEN` | ControlBot (BotFather) |
| `CONTROL_BOT_CHAT_ID` | Your Telegram user ID |
| `PRIVATE_CHANNEL_ID` | Signal log channel |
| `SIGNALS_FOLDER_ID` | Telegram folder/channel to monitor |
| `CTRADER_MODE` | `demo` (default) or `live` |
| `GITHUB_TOKEN` | Auto-push to GitHub |

### Windows setup

The complete PowerShell guide, environment-variable reference, Telegram setup,
monitoring commands, and troubleshooting steps are in
[docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md). Install Python 3.11–3.13 from
[python.org](https://www.python.org/downloads/windows/) and select **Add Python
to PATH**. From PowerShell in the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill in `.env` with the required values below, then run the bot and its status
tool with the virtual environment active:

```powershell
py watchdog.py
py status.py
```

The watchdog, brain, and status tool share a heartbeat file in the Windows
temporary directory, so no Unix `/tmp` directory or shell commands are needed.

### 2. Generate Telegram Session (one time)

```bash
python python-brain/setup_session.py
```

Copy the output string → add to `TELEGRAM_STRING_SESSION` secret.

### 3. Find Channel IDs (one time)

```bash
python python-brain/find_folders.py
```

Copy the IDs for your signal channels → add to `SIGNALS_FOLDER_ID` secret.

### 4. Run the Bot

Click **Run** in Replit, or from the Shell:

```bash
python watchdog.py
```

The watchdog supervises the brain and restarts it automatically on crash.

### 5. Check Status

```bash
python status.py
```

---

## Signal Format

Any message in monitored channels matching this pattern is parsed:

```
Gold BUY
Entry: 2340.50
SL: 2330.00
TP: 2355.00
```

Supported variations: `SELL`, `@`, `EP:`, `Entry Price:`, multiple TP levels (TP1 used).

---

## 5-Filter Validation

Every signal must pass all filters before execution:

| Filter | Description | Block Type |
|--------|-------------|------------|
| F1 — News Gate | Rejects during high-impact USD events ±30min | Hard block |
| F2 — Pivot Gate | Entry within 0.5% of daily pivot/S/R | Soft |
| F3 — RSI Gate | RSI 25–75 range check | Soft |
| F4 — RR Gate | Minimum 1.5 Risk:Reward | Soft |
| F5 — Balance Gate | Lot size within balance limits | Soft |

Lot size is calculated automatically:
```
risk_usd  = equity × RISK_PER_TRADE_PCT / 100
lot_size  = risk_usd / (sl_distance × 100)
```

---

## ControlBot Commands

After adding `TELEGRAM_BOT_TOKEN` to Secrets:

| Command | Description |
|---------|-------------|
| `/status` | Full system health |
| `/balance` | Account equity + margin |
| `/positions` | Open positions |
| `/news` | Economic calendar status |
| `/pause` | Pause trading for 1 hour |
| `/resume` | Resume trading |
| `/stats` | Session statistics |

---

## File Structure

```
gold-blueprint/
├── watchdog.py              ← Supervisor (run this in production)
├── status.py                ← Health check CLI tool
├── requirements.txt         ← Python dependencies
├── pyproject.toml           ← Project metadata
├── python-brain/
│   ├── main.py              ← Entry point (launched by watchdog)
│   ├── config.py            ← All env var configuration
│   ├── ctrader_api.py       ← cTrader Open API v2 (TCP+TLS)
│   ├── telegram_listener.py ← Userbot + signal parser
│   ├── market_analyzer.py   ← 5-filter validation pipeline
│   ├── market_data_feed.py  ← yfinance XAUUSD data feed
│   ├── news_feed.py         ← ForexFactory calendar
│   ├── balance_manager.py   ← Equity + lot sizing
│   ├── channel_reporter.py  ← Private channel cards
│   ├── control_bot.py       ← Telegram bot commands
│   ├── fix_executor.py      ← MCP fallback executor
│   ├── signal_queue.py      ← Execution bridge + audit log
│   ├── git_utils.py         ← GitHub auto-push
│   ├── setup_session.py     ← One-time session generator
│   ├── find_folders.py      ← Discover channel IDs
│   └── generate_session.py  ← Alternative session generator
└── docs/
    └── SECRETS_GUIDE.md     ← Full secrets documentation
```

---

## Dependencies

- **telethon** ≥ 1.43.2 — Telegram MTProto userbot
- **ctrader-open-api** ≥ 2.1.4 — Official Spotware protobuf client *(was missing!)*
- **python-telegram-bot** ≥ 21.6 — Bot API for ControlBot
- **aiohttp** ≥ 3.11.0 — Async HTTP
- **yfinance** ≥ 0.2.54 — Free XAUUSD market data
- **pandas** ≥ 2.2.3 — Data processing
- **numpy** ≥ 2.1.3 — Numerical computing

---

## GitHub Repository

[YamenBadr19/FlatWavyAccounting1](https://github.com/YamenBadr19/FlatWavyAccounting1)

Auto-push is handled by `git_utils.py` using `GITHUB_TOKEN` secret.

---

*Gold Blueprint v4.0.0 — Updated 2026-06-14*
