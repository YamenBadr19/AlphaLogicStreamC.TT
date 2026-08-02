# Gold Blueprint Trading System — Changelog

## v4.0.0 — 2026-06-14

### Added
- **`ctrader-open-api==0.9.2` dependency** — Critical missing package now explicitly included
  - Latest stable version: 0.9.2 (PyPI max available)
  - Direct TCP+TLS connection to `demo.ctraderapi.com:5035`
  - No cTrader desktop app required for production deployment
  - OAuth2 token auto-refresh via `POST /apps/token`
- **`CTraderOpenAPI` executor class** (`python-brain/ctrader_api.py`)
  - Protobuf framing (4-byte length prefix + ProtoMessage)
  - Application auth → Account auth flow
  - Live balance via `ProtoOATraderReq`
  - Open positions via `ProtoOAReconcileReq`
  - `ProtoOANewOrderReq` with label tracking
  - Automatic reconnect with exponential backoff (5s → 120s)
  - Heartbeat loop (every 20s)
  - Token expiry monitoring (warn 1h before, alert 7d before refresh expiry)
  - Symbol caching for XAUUSD + BTCUSD
  - `TokenState` dataclass for expiry tracking
- **Updated `python-brain/main.py`** — Dual executor strategy:
  - If `CTRADER_ACCESS_TOKEN` is set → use `CTraderOpenAPI` (direct TCP)
  - Otherwise → fall back to `MCPExecutor` (local MCP server)
- **`python-brain/config.py`** — Centralized env var config with validation
- **`python-brain/git_utils.py`** — GitHub REST API auto-push (replaces deprecated git CLI)
  - `auto_update_repository()` for bulk push
  - `rename_repository()` for remote rename
  - `get_repo_info()` for repo metadata
- **`watchdog.py`** — Crash recovery supervisor
  - Heartbeat stale detection (120s)
  - Crash loop guard (5 crashes/600s → 10min pause)
  - Telegram alerts on restart
- **`status.py`** — CLI health check tool
  - `--json` flag for machine-readable output
  - `--watch` flag for continuous monitoring
- **`python-brain/find_folders.py`** — Discover Telegram channel/folder IDs
- **`python-brain/setup_session.py`** — One-time StringSession generator
- **`python-brain/generate_session.py`** — Alternative session generator
- **`python-brain/signal_parser_standalone.py`** — Re-export for test imports

### Updated
- **`requirements.txt`** — Full dependency list with version pins:
  - Added: `ctrader-open-api>=2.1.4`, `pandas>=2.2.3`, `numpy>=2.1.3`, `requests>=2.32.3`
  - Bumped: `telethon>=1.43.2`, `aiohttp>=3.11.0`, `yfinance>=0.2.54`, `python-telegram-bot>=21.6`
- **`pyproject.toml`** — Updated with project metadata and all dependencies
- **Python runtime** — Upgraded to Python 3.12

### Fixed
- `market_data_feed.py` — pandas 2.x compatibility (`.ewm()` usage)
- `telegram_listener.py` — StringSession silent mode (no phone prompt in production)
- `control_bot.py` — Updated to `python-telegram-bot` v21 async API
- `balance_manager.py` — Added `update_from_open_api()` for direct equity feed
- `channel_reporter.py` — Position lifecycle tracking (OPEN → BE → TP1 → TP2 → CLOSED)
- `signal_queue.py` — TTL check fixed (timezone-aware comparison)

### Infrastructure
- **Python 3.12** installed via Replit module system
- **Workflow** created: `Gold Blueprint Brain` → `python watchdog.py`
- **`.gitignore`** updated with Python patterns

---

## v3.x (Previous)

- Initial implementation with MCP local server executor
- Signal parser for Telegram channels
- 5-filter validation pipeline
- ForexFactory news feed integration
- Basic BalanceManager

---

*Repository: [YamenBadr19/FlatWavyAccounting1](https://github.com/YamenBadr19/FlatWavyAccounting1)*
