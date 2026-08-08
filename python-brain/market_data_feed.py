"""
market_data_feed.py — Real-time Market Data for XAUUSD & BTCUSD
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Fetches live price data and calculates:
  ✓ Price action (OHLC)
  ✓ RSI(14), ATR(14), EMA(50), EMA(200)
  ✓ MACD, Bollinger Bands
  ✓ Volume analysis
  ✓ Trend direction

USAGE:
  from market_data_feed import MarketDataFeed
  feed = MarketDataFeed()
  await feed.run_forever()
"""

import asyncio
import logging
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from typing import Optional, Dict, Any, List

logger = logging.getLogger('market_data')


@dataclass
class MarketSnapshot:
    """Current market data snapshot."""
    symbol: str
    timestamp: datetime
    current_price: float
    
    # OHLC
    open: float
    high: float
    low: float
    close: float
    prev_open: float
    prev_high: float
    prev_low: float
    prev_close: float
    
    # Indicators
    rsi_14: float
    atr_14: float
    ema_50: float
    ema_200: float
    macd: float
    macd_signal: float
    macd_histogram: float
    bb_upper: float
    bb_middle: float
    bb_lower: float
    
    # Volume
    volume: float
    sma_volume: float
    
    # Trend
    trend: str  # "UPTREND", "DOWNTREND", "SIDEWAYS"
    volatility_level: str  # "LOW", "NORMAL", "HIGH"
    
    # History for further analysis
    close_history: List[float]
    high_history: List[float]
    low_history: List[float]


class MarketDataFeed:
    """
    Real-time market data feed for XAUUSD and BTCUSD.
    Uses a slower refresh rate and weekend-aware gold fallback.
    """

    def __init__(self, symbols: List[str] = None):
        self.symbols = symbols or ["XAUUSD", "BTCUSD"]
        self.snapshots: Dict[str, MarketSnapshot] = {}
        self._running = False
        self.refresh_interval_seconds = 15
        logger.info(f"MarketDataFeed initialized | Symbols: {self.symbols} | Refresh={self.refresh_interval_seconds}s")

    @staticmethod
    def resolve_symbol_for_market(symbol: str, weekend: bool = False) -> str:
        """Map gold symbols to a 24/7 crypto alias during weekends."""
        import os
        normalized = (symbol or "").strip().upper()
        weekend_symbol = (os.environ.get("TRADING_SYMBOL_WEEKEND") or os.environ.get("TRADING_SYMBOL") or "PAXGUSD").strip().upper()
        if weekend and normalized in {"XAUUSD", "GOLD"}:
            return weekend_symbol if weekend_symbol else "PAXGUSD"
        return normalized

    @property
    def snapshot(self) -> Optional[MarketSnapshot]:
        """Get latest XAUUSD snapshot (primary symbol)."""
        return self.snapshots.get("XAUUSD")

    async def run_forever(self):
        """Main loop: fetch and update market data with a slower cadence."""
        self._running = True
        logger.info("MarketDataFeed started")

        while self._running:
            try:
                await self._update_all_symbols()
                await asyncio.sleep(self.refresh_interval_seconds)
            except Exception as e:
                logger.error(f"MarketDataFeed error: {e}")
                await asyncio.sleep(15)

    async def _update_all_symbols(self):
        """
        Fetch and update data for all tracked symbols.
        """
        try:
            import yfinance as yf
            import numpy as np

            weekend = datetime.now(timezone.utc).weekday() >= 5
            for symbol in self.symbols:
                try:
                    resolved_symbol = self.resolve_symbol_for_market(symbol, weekend=weekend)
                    await self._fetch_and_calculate(resolved_symbol)
                except Exception as e:
                    logger.warning(f"Failed to update {symbol}: {e}")

        except ImportError as e:
            logger.error(f"Required library missing: {e}")
            await asyncio.sleep(30)

    # ── Pure-numpy indicator helpers (no C library needed) ──────────────

    @staticmethod
    def _ema(arr, period):
        """Exponential Moving Average — pure numpy."""
        import numpy as np
        if len(arr) < period:
            return np.full(len(arr), arr[-1])
        k = 2.0 / (period + 1)
        result = np.empty(len(arr))
        result[:period] = np.nan
        result[period - 1] = np.mean(arr[:period])
        for i in range(period, len(arr)):
            result[i] = arr[i] * k + result[i - 1] * (1 - k)
        return result

    @staticmethod
    def _rsi(closes, period=14):
        """Relative Strength Index — pure numpy."""
        import numpy as np
        if len(closes) < period + 1:
            return np.full(len(closes), 50.0)
        deltas = np.diff(closes)
        gains = np.where(deltas > 0, deltas, 0.0)
        losses = np.where(deltas < 0, -deltas, 0.0)
        avg_gain = np.convolve(gains, np.ones(period) / period, mode='valid')
        avg_loss = np.convolve(losses, np.ones(period) / period, mode='valid')
        rs = np.where(avg_loss == 0, 100.0, avg_gain / avg_loss)
        rsi = 100.0 - 100.0 / (1.0 + rs)
        pad = np.full(len(closes) - len(rsi), np.nan)
        return np.concatenate([pad, rsi])

    @staticmethod
    def _atr(highs, lows, closes, period=14):
        """Average True Range — pure numpy."""
        import numpy as np
        if len(closes) < 2:
            return np.full(len(closes), 0.0)
        tr = np.maximum(highs[1:] - lows[1:],
             np.maximum(np.abs(highs[1:] - closes[:-1]),
                        np.abs(lows[1:]  - closes[:-1])))
        atr = np.full(len(closes), np.nan)
        if len(tr) >= period:
            atr[period] = np.mean(tr[:period])
            for i in range(period + 1, len(closes)):
                atr[i] = (atr[i - 1] * (period - 1) + tr[i - 1]) / period
        return atr

    @classmethod
    def _macd(cls, closes, fast=12, slow=26, signal=9):
        """MACD — pure numpy."""
        import numpy as np
        ema_fast = cls._ema(closes, fast)
        ema_slow = cls._ema(closes, slow)
        macd_line = ema_fast - ema_slow
        valid = macd_line[~np.isnan(macd_line)]
        if len(valid) < signal:
            z = np.zeros(len(closes))
            return z, z, z
        sig_arr = cls._ema(valid, signal)
        pad = np.full(len(closes) - len(valid), np.nan)
        macd_full = np.concatenate([pad, valid])
        sig_pad  = np.full(len(closes) - len(sig_arr), np.nan)
        sig_full = np.concatenate([sig_pad, sig_arr])
        return macd_full, sig_full, macd_full - sig_full

    @staticmethod
    def _bbands(closes, period=20, std_dev=2):
        """Bollinger Bands — pure numpy."""
        import numpy as np
        mid = np.full(len(closes), np.nan)
        upper = np.full(len(closes), np.nan)
        lower = np.full(len(closes), np.nan)
        for i in range(period - 1, len(closes)):
            window = closes[i - period + 1:i + 1]
            m = np.mean(window)
            s = np.std(window, ddof=0)
            mid[i] = m
            upper[i] = m + std_dev * s
            lower[i] = m - std_dev * s
        return upper, mid, lower

    def _get_ticker(self, symbol: str) -> str:
        """Map internal symbols to Yahoo Finance tickers when possible."""
        mapping = {
            "XAUUSD": "GC=F",
            "GOLD": "GC=F",
            "BTCUSD": "BTC-USD",
            "PAXGUSD": "PAXGUSD",
            "PAXGUSDT": "PAXGUSDT",
        }
        return mapping.get(symbol, symbol)

    async def _fetch_and_calculate(self, symbol: str):
        """
        Fetch OHLC data and calculate all technical indicators.
        """
        try:
            import yfinance as yf
            import numpy as np

            loop = asyncio.get_event_loop()

            # Fetch 200 days of data for indicator calculation
            ticker = yf.Ticker(self._get_ticker(symbol))
            df = await loop.run_in_executor(
                None,
                lambda: ticker.history(period="200d", interval="1d", auto_adjust=True)
            )

            if df.empty:
                logger.warning(f"No data for {symbol}")
                return

            # Extract OHLCV
            opens = df['Open'].values.astype(float)
            highs = df['High'].values.astype(float)
            lows = df['Low'].values.astype(float)
            closes = df['Close'].values.astype(float)
            volumes = df['Volume'].values.astype(float) if 'Volume' in df else np.zeros(len(df))

            # Current values
            current_price = float(closes[-1])
            prev_close = float(closes[-2]) if len(closes) > 1 else current_price
            current_open = float(opens[-1])
            current_high = float(highs[-1])
            current_low = float(lows[-1])

            prev_open = float(opens[-2]) if len(opens) > 1 else current_open
            prev_high = float(highs[-2]) if len(highs) > 1 else current_high
            prev_low = float(lows[-2]) if len(lows) > 1 else current_low

            # Calculate indicators (pure numpy, no ta-lib)
            rsi_arr  = self._rsi(closes, 14)
            atr_arr  = self._atr(highs, lows, closes, 14)
            ema50_arr  = self._ema(closes, 50)
            ema200_arr = self._ema(closes, 200)

            rsi   = float(rsi_arr[-1])   if not (len(closes) <= 14  or np.isnan(rsi_arr[-1]))   else 50.0
            atr   = float(atr_arr[-1])   if not (len(closes) <= 14  or np.isnan(atr_arr[-1]))   else 0.0
            ema50 = float(ema50_arr[-1]) if not (len(closes) <= 50  or np.isnan(ema50_arr[-1])) else current_price
            ema200= float(ema200_arr[-1])if not (len(closes) <= 200 or np.isnan(ema200_arr[-1]))else current_price

            # MACD
            if len(closes) > 26:
                macd_arr, sig_arr, hist_arr = self._macd(closes)
                def _safe(a): return float(a[-1]) if not np.isnan(a[-1]) else 0.0
                macd_val, macd_signal, macd_hist = _safe(macd_arr), _safe(sig_arr), _safe(hist_arr)
            else:
                macd_val = macd_signal = macd_hist = 0.0

            # Bollinger Bands
            if len(closes) > 20:
                bb_u, bb_m, bb_l = self._bbands(closes)
                bb_upper  = float(bb_u[-1]) if not np.isnan(bb_u[-1]) else current_price * 1.02
                bb_middle = float(bb_m[-1]) if not np.isnan(bb_m[-1]) else current_price
                bb_lower  = float(bb_l[-1]) if not np.isnan(bb_l[-1]) else current_price * 0.98
            else:
                bb_upper = current_price * 1.02
                bb_middle = current_price
                bb_lower = current_price * 0.98

            # Volume analysis
            volume = float(volumes[-1]) if len(volumes) > 0 else 0.0
            sma_volume = float(np.mean(volumes[-20:])) if len(volumes) > 20 else volume

            # Trend determination
            trend = "SIDEWAYS"
            if current_price > ema50 > ema200:
                trend = "UPTREND"
            elif current_price < ema50 < ema200:
                trend = "DOWNTREND"

            # Volatility assessment
            volatility_level = "NORMAL"
            if atr > np.mean(highs[-20:] - lows[-20:]) * 1.5:
                volatility_level = "HIGH"
            elif atr < np.mean(highs[-20:] - lows[-20:]) * 0.7:
                volatility_level = "LOW"

            # Create snapshot
            snapshot = MarketSnapshot(
                symbol=symbol,
                timestamp=datetime.now(timezone.utc),
                current_price=current_price,
                open=current_open,
                high=current_high,
                low=current_low,
                close=current_price,
                prev_open=prev_open,
                prev_high=prev_high,
                prev_low=prev_low,
                prev_close=prev_close,
                rsi_14=rsi,
                atr_14=atr,
                ema_50=ema50,
                ema_200=ema200,
                macd=macd_val,
                macd_signal=macd_signal,
                macd_histogram=macd_hist,
                bb_upper=bb_upper,
                bb_middle=bb_middle,
                bb_lower=bb_lower,
                volume=volume,
                sma_volume=sma_volume,
                trend=trend,
                volatility_level=volatility_level,
                close_history=list(closes[-50:]),
                high_history=list(highs[-50:]),
                low_history=list(lows[-50:]),
            )

            self.snapshots[symbol] = snapshot
            logger.info(
                f"📊 {symbol}: ${current_price:.5f} | "
                f"RSI={rsi:.1f} | ATR=${atr:.4f} | "
                f"Trend={trend} | Vol={volatility_level}"
            )

        except Exception as e:
            logger.error(f"Error fetching {symbol} data: {e}")

    def _get_ticker(self, symbol: str) -> str:
        """
        Convert trading symbol to yfinance ticker.
        """
        mapping = {
            "XAUUSD": "GC=F",      # Gold futures
            "BTCUSD": "BTC-USD",   # Bitcoin
        }
        return mapping.get(symbol, symbol)

    async def stop(self):
        """Stop the feed."""
        self._running = False
        logger.info("MarketDataFeed stopped")
