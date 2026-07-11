"""
market_data_feed.py — Live Multi-Symbol Market Data Feed
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Fetches live data for XAUUSD (GC=F) and BTCUSD (BTC-USD) via yfinance.
Exposes per-symbol MarketSnapshot consumed by MarketAnalyzer and TelegramListener.

Indicators (per symbol):
  - Previous day OHLC → Pivot Point calculation
  - RSI(14) Wilder    → Momentum filter
  - ATR(14)           → Volatility / trailing stop sizing
  - EMA(50)           → Trend alignment filter
  - Current price     → Entry sanity check

Updated 2026-07-11: multi-symbol support (XAUUSD + BTCUSD in parallel)
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Optional, List, Dict
from datetime import datetime, timezone

import os
import yfinance as yf
import pandas as pd

logger = logging.getLogger('market_data')

# yfinance ticker → trading symbol used throughout the bot
TICKER_MAP: Dict[str, str] = {
    "GC=F":     "XAUUSD",
    "BTC-USD":  "BTCUSD",
}

TICKERS_ENV       = os.environ.get("YFINANCE_TICKERS", "GC=F BTC-USD").strip()
TICKERS           = [t.strip() for t in TICKERS_ENV.split() if t.strip()] or list(TICKER_MAP.keys())
DATA_REFRESH_SECS = 60
HISTORY_DAYS      = 70
RSI_PERIOD        = 14
ATR_PERIOD        = 14
EMA_PERIOD        = 50


@dataclass
class MarketSnapshot:
    symbol:        str   = ""
    timestamp:     str   = ""
    prev_high:     float = 0.0
    prev_low:      float = 0.0
    prev_close:    float = 0.0
    rsi_14:        float = 50.0
    atr_14:        float = 10.0
    ema_50:        float = 0.0
    current_price: float = 0.0
    close_history: List[float] = field(default_factory=list)
    is_stale:      bool  = True


class _MarketDataUtils:
    @staticmethod
    def compute_rsi(closes: pd.Series, period: int = RSI_PERIOD) -> float:
        if len(closes) < period + 1:
            return 50.0
        delta    = closes.diff()
        gain     = delta.clip(lower=0)
        loss     = (-delta).clip(lower=0)
        avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean().iloc[-1]
        avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean().iloc[-1]
        if avg_loss == 0:
            return 100.0
        return round(100.0 - (100.0 / (1.0 + avg_gain / avg_loss)), 2)

    @staticmethod
    def compute_atr(df: pd.DataFrame, period: int = ATR_PERIOD) -> float:
        if len(df) < period + 1:
            return 10.0
        tr = pd.concat([
            df['High'] - df['Low'],
            (df['High'] - df['Close'].shift()).abs(),
            (df['Low']  - df['Close'].shift()).abs(),
        ], axis=1).max(axis=1)
        return round(float(tr.ewm(alpha=1/period, min_periods=period, adjust=False).mean().iloc[-1]), 4)

    @staticmethod
    def compute_ema(closes: pd.Series, period: int = EMA_PERIOD) -> float:
        if len(closes) < period:
            return float(closes.iloc[-1]) if len(closes) > 0 else 0.0
        return round(float(closes.ewm(span=period, min_periods=period, adjust=False).mean().iloc[-1]), 4)

    @staticmethod
    def fetch_ticker(ticker: str) -> Optional[pd.DataFrame]:
        try:
            tkr = yf.Ticker(ticker)
            df = tkr.history(period=f"{HISTORY_DAYS}d", interval="1d", auto_adjust=True)
            return df.dropna() if not df.empty else None
        except Exception as e:
            logger.warning(f"yfinance fetch error for {ticker}: {e}")
            return None


class MarketDataFeed:
    def __init__(self):
        self._snapshots: Dict[str, MarketSnapshot] = {
            TICKER_MAP.get(t, t): MarketSnapshot(symbol=TICKER_MAP.get(t, t), is_stale=True)
            for t in TICKERS
        }
        self._lock     = asyncio.Lock()
        self._utils    = _MarketDataUtils()
        logger.info(f"MarketDataFeed initialized ({', '.join(TICKERS)} via yfinance)")

    @property
    def snapshot(self) -> MarketSnapshot:
        """Legacy default snapshot for XAUUSD (keeps existing callers working)."""
        return self._snapshots.get("XAUUSD", MarketSnapshot(is_stale=True))

    def snapshot_for(self, symbol: str) -> MarketSnapshot:
        return self._snapshots.get(symbol, MarketSnapshot(symbol=symbol, is_stale=True))

    def all_snapshots(self) -> Dict[str, MarketSnapshot]:
        return dict(self._snapshots)

    async def fetch_once(self, ticker: str) -> bool:
        symbol = TICKER_MAP.get(ticker, ticker)
        try:
            loop = asyncio.get_event_loop()
            df   = await loop.run_in_executor(None, self._utils.fetch_ticker, ticker)
            if df is None or len(df) < 20:
                logger.warning(f"Insufficient data from yfinance for {ticker}")
                return False

            prev   = df.iloc[-2]
            closes = df['Close']
            snap   = MarketSnapshot(
                symbol        = symbol,
                timestamp     = datetime.now(timezone.utc).isoformat(),
                prev_high     = round(float(prev['High']),  4),
                prev_low      = round(float(prev['Low']),   4),
                prev_close    = round(float(prev['Close']), 4),
                rsi_14        = self._utils.compute_rsi(closes),
                atr_14        = self._utils.compute_atr(df),
                ema_50        = self._utils.compute_ema(closes),
                current_price = round(float(df['Close'].iloc[-1]), 4),
                close_history = [round(float(c), 4) for c in closes.tolist()],
                is_stale      = False,
            )
            async with self._lock:
                self._snapshots[symbol] = snap
            logger.info(
                f"Market updated | {symbol} Price={snap.current_price} | "
                f"RSI={snap.rsi_14} | ATR={snap.atr_14} | EMA50={snap.ema_50}"
            )
            return True
        except Exception as e:
            logger.error(f"Market data fetch error for {ticker}: {e}", exc_info=True)
            return False

    async def run_forever(self):
        logger.info(f"Market data feed starting (refresh every {DATA_REFRESH_SECS}s)")
        while True:
            # Fetch all configured tickers in parallel
            tasks = [self.fetch_once(ticker) for ticker in TICKERS]
            await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(DATA_REFRESH_SECS)
