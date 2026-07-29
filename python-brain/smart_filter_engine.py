"""
smart_filter_engine.py — Asset-Specific Smart Filter Engine v1.0
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Provides extensible, asset-class-aware validation for trading signals.

Asset routing:
  crypto  → BTC, ETH, PAXG, XAUT (and variants)
  metal   → XAUUSD, XAGUSD, XPDUSD, XPTUSD
  equity  → AAPL, NVDA, MSFT, GOOGL, AMZN, TSLA, META (and others)
  forex   → everything else (default / fallback)

Public API:
    engine = SmartFilterEngine()
    result = engine.evaluate(signal, market_context, broker_context, news_context)
    if not result.passed:
        # result.filter_name, result.reason, result.metadata are populated

Design:
  - Fails OPEN when an external data source is unavailable (logs degraded mode).
  - All thresholds are module-level constants — change without restarting.
  - Provider stubs (funding-rate, on-chain, earnings) return None until integrated.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger("smart_filter")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Asset classification sets
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# Crypto / digital gold — substring match against normalised symbol
CRYPTO_SYMBOLS: frozenset = frozenset({
    "BTC", "BTCUSD", "BTCUSDT",
    "ETH", "ETHUSD", "ETHUSDT",
    "PAXG", "PAXGUSD",
    "XAUT", "XAUTUSD",
})

# Metals — exact normalised match (remove "/" for comparison)
METAL_SYMBOLS: frozenset = frozenset({
    "XAUUSD", "XAGUSD", "XPDUSD", "XPTUSD",
    "GOLD",   "SILVER",
})

# Equities — exact match against leading symbol segment
EQUITY_SYMBOLS: frozenset = frozenset({
    "AAPL", "NVDA", "MSFT", "GOOGL", "GOOG",
    "AMZN", "TSLA", "META", "NFLX", "AMD",
    "INTC", "BABA", "JPM",  "BAC",  "GS",
})

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Session / timing constants (UTC)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

LONDON_OPEN_UTC    = 7   # 07:00 UTC
LONDON_CLOSE_UTC   = 16  # 16:00 UTC
NEWYORK_OPEN_UTC   = 12  # 12:00 UTC (overlap 12–16 with London)
NEWYORK_CLOSE_UTC  = 21  # 21:00 UTC

# US equity market hours in UTC (09:30–16:00 ET  →  13:30–20:00 UTC)
US_EQUITY_OPEN_UTC_H  = 13
US_EQUITY_OPEN_UTC_M  = 30
US_EQUITY_CLOSE_UTC_H = 20
US_EQUITY_CLOSE_UTC_M = 0

# Crypto weekend / low-liquidity guard
CRYPTO_WEEKEND_DAYS: frozenset = frozenset({5, 6})  # weekday(): 0=Mon … 6=Sun
CRYPTO_LOW_LIQ_HOURS: frozenset = frozenset({0, 1, 2, 3, 4})  # 00:00–04:59 UTC

# Crypto slippage / spread guard (max % diff between entry and live price)
CRYPTO_MAX_SLIPPAGE_PCT: float = 0.2

# Funding-rate guard threshold — extreme overheated longs
CRYPTO_MAX_FUNDING_RATE: float = 0.01  # 1%


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Result data class
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class FilterResult:
    """Structured, machine-readable result returned by SmartFilterEngine.evaluate()."""

    __slots__ = ("passed", "asset_class", "filter_name", "reason", "metadata")

    def __init__(
        self,
        passed: bool,
        asset_class: str,
        filter_name: str,
        reason: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.passed      = passed
        self.asset_class = asset_class
        self.filter_name = filter_name
        self.reason      = reason
        self.metadata    = metadata or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed":      self.passed,
            "asset_class": self.asset_class,
            "filter_name": self.filter_name,
            "reason":      self.reason,
            "metadata":    self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"FilterResult(passed={self.passed}, asset_class={self.asset_class!r}, "
            f"filter={self.filter_name!r}, reason={self.reason!r})"
        )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Asset classification helper
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def classify_asset(symbol: str) -> str:
    """
    Return one of: 'crypto', 'metal', 'equity', 'forex'.

    Classification order (first match wins):
      1. Crypto  — any CRYPTO_SYMBOLS substring in normalised symbol
      2. Metal   — exact match against METAL_SYMBOLS (slash stripped)
      3. Equity  — exact match against EQUITY_SYMBOLS (root ticker)
      4. Forex   — fallback
    """
    s = symbol.upper().replace("/", "").strip()

    for cs in CRYPTO_SYMBOLS:
        if cs in s:
            return "crypto"

    if s in METAL_SYMBOLS:
        return "metal"

    # Equity: match the leading segment (e.g. "AAPL.US" → "AAPL")
    root = s.split(".")[0]
    if root in EQUITY_SYMBOLS:
        return "equity"

    return "forex"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Main engine
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class SmartFilterEngine:
    """
    Routes a signal to asset-class-specific validation.
    Instantiate once and reuse across signals.
    """

    def evaluate(
        self,
        signal: Dict[str, Any],
        market_context: Optional[Dict[str, Any]] = None,
        broker_context: Optional[Dict[str, Any]] = None,
        news_context: Optional[Any] = None,
    ) -> FilterResult:
        """
        Evaluate the signal against all asset-specific filters.

        Parameters
        ----------
        signal         : parsed signal dict (symbol, buy, entry_price, stop_loss, …)
        market_context : dict from MarketDataFeed snapshot (current_price, rsi_14, …)
        broker_context : dict or object from broker API (unused in phase 1)
        news_context   : NewsFeed instance or compatible object with
                         is_high_impact_window() → bool

        Returns
        -------
        FilterResult  — .passed=True if signal is approved by all asset-specific checks.
        """
        symbol = (signal.get("symbol") or "").upper()
        asset_class = classify_asset(symbol)
        ctx = market_context or {}
        now_utc = datetime.now(timezone.utc)

        try:
            if asset_class == "metal":
                return self._eval_metal(signal, symbol, ctx, news_context, now_utc)
            if asset_class == "crypto":
                return self._eval_crypto(signal, symbol, ctx, now_utc)
            if asset_class == "equity":
                return self._eval_equity(signal, symbol, ctx, now_utc)

            # forex / default — no additional asset-specific filters
            return FilterResult(
                passed=True,
                asset_class=asset_class,
                filter_name="default_pass",
                reason="Forex/default — no asset-specific filters applied",
            )

        except Exception as exc:
            # Fail open on unexpected errors; log clearly so degraded mode is visible
            logger.error(
                "SmartFilterEngine.evaluate error for %s: %s", symbol, exc, exc_info=True
            )
            return FilterResult(
                passed=True,
                asset_class=asset_class,
                filter_name="error_fail_open",
                reason=f"Filter engine error (fail-open): {exc}",
                metadata={"error": str(exc)},
            )

    # ── Metals / XAUUSD ─────────────────────────────────────────────────

    def _eval_metal(
        self,
        signal: Dict[str, Any],
        symbol: str,
        ctx: Dict[str, Any],
        news_context: Optional[Any],
        now_utc: datetime,
    ) -> FilterResult:
        """
        Metal / XAUUSD filters:
          1. High-impact news guard  — delegates to news_context.is_high_impact_window()
          2. Session-volatility guard — require London or New York session (UTC)
        """
        asset_class = "metal"

        # Filter 1: News guard
        if news_context is not None:
            try:
                if news_context.is_high_impact_window():
                    return FilterResult(
                        passed=False,
                        asset_class=asset_class,
                        filter_name="metal_news_guard",
                        reason="High-impact news window active — metals trading blocked",
                        metadata={"news_blocked": True},
                    )
            except Exception as exc:
                logger.warning(
                    "metal_news_guard: news_context check failed (%s) — failing open", exc
                )

        # Filter 2: Session-volatility guard
        hour = now_utc.hour
        in_london  = LONDON_OPEN_UTC <= hour < LONDON_CLOSE_UTC
        in_newyork = NEWYORK_OPEN_UTC <= hour < NEWYORK_CLOSE_UTC

        if not (in_london or in_newyork):
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="metal_session_guard",
                reason=(
                    f"Outside active trading sessions — "
                    f"UTC hour {hour:02d}:xx is outside "
                    f"London ({LONDON_OPEN_UTC:02d}:00–{LONDON_CLOSE_UTC:02d}:00) "
                    f"and New York ({NEWYORK_OPEN_UTC:02d}:00–{NEWYORK_CLOSE_UTC:02d}:00)"
                ),
                metadata={
                    "utc_hour":   hour,
                    "in_london":  in_london,
                    "in_newyork": in_newyork,
                },
            )

        return FilterResult(
            passed=True,
            asset_class=asset_class,
            filter_name="metal_all_pass",
            reason="All metal filters passed",
            metadata={
                "utc_hour":   hour,
                "in_london":  in_london,
                "in_newyork": in_newyork,
            },
        )

    # ── Crypto ──────────────────────────────────────────────────────────

    def _eval_crypto(
        self,
        signal: Dict[str, Any],
        symbol: str,
        ctx: Dict[str, Any],
        now_utc: datetime,
    ) -> FilterResult:
        """
        Crypto filters:
          1. Weekend / low-liquidity guard
          2. Slippage / spread guard  (entry vs live price)
          3. Funding-rate guard       (stub — provider not yet integrated)
          4. On-chain guard           (stub — provider not yet integrated)
        """
        asset_class = "crypto"
        weekday = now_utc.weekday()
        hour    = now_utc.hour

        # Filter 1: Weekend guard
        if weekday in CRYPTO_WEEKEND_DAYS:
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="crypto_weekend_guard",
                reason=(
                    f"Weekend low-liquidity — crypto trading discouraged on weekends "
                    f"(UTC day: {now_utc.strftime('%A')})"
                ),
                metadata={"weekday": weekday, "utc_hour": hour},
            )

        # Filter 1b: Low-liquidity hours (00:00–04:59 UTC on weekdays)
        if hour in CRYPTO_LOW_LIQ_HOURS:
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="crypto_low_liquidity_guard",
                reason=(
                    f"Low-liquidity hours — crypto trading discouraged 00:00–05:00 UTC "
                    f"(current UTC hour: {hour:02d}:xx)"
                ),
                metadata={"utc_hour": hour, "weekday": weekday},
            )

        # Filter 2: Slippage / spread guard
        entry_price   = float(signal.get("entry_price") or 0)
        current_price = float(ctx.get("current_price") or 0)
        if entry_price > 0 and current_price > 0:
            slippage_pct = abs(entry_price - current_price) / entry_price * 100.0
            if slippage_pct > CRYPTO_MAX_SLIPPAGE_PCT:
                return FilterResult(
                    passed=False,
                    asset_class=asset_class,
                    filter_name="crypto_slippage_guard",
                    reason=(
                        f"Slippage too high — entry={entry_price:.4f} "
                        f"vs market={current_price:.4f} "
                        f"= {slippage_pct:.3f}% > {CRYPTO_MAX_SLIPPAGE_PCT}% limit"
                    ),
                    metadata={
                        "entry_price":     entry_price,
                        "current_price":   current_price,
                        "slippage_pct":    round(slippage_pct, 4),
                        "max_allowed_pct": CRYPTO_MAX_SLIPPAGE_PCT,
                    },
                )

        # Filter 3: Funding-rate guard (stub)
        funding_rate = self._get_funding_rate(symbol)
        if funding_rate is not None:
            if funding_rate > CRYPTO_MAX_FUNDING_RATE and signal.get("buy"):
                return FilterResult(
                    passed=False,
                    asset_class=asset_class,
                    filter_name="crypto_funding_rate_guard",
                    reason=(
                        f"Funding rate {funding_rate:.3%} exceeds threshold "
                        f"{CRYPTO_MAX_FUNDING_RATE:.3%} — overheated longs, BUY blocked"
                    ),
                    metadata={"funding_rate": funding_rate},
                )
        else:
            logger.debug(
                "crypto_funding_rate_guard [DEGRADED]: provider not integrated for %s — failing open",
                symbol,
            )

        # Filter 4: On-chain guard (stub)
        onchain_ok = self._check_onchain(symbol)
        if onchain_ok is None:
            logger.debug(
                "crypto_onchain_guard [DEGRADED]: provider not integrated for %s — failing open",
                symbol,
            )

        return FilterResult(
            passed=True,
            asset_class=asset_class,
            filter_name="crypto_all_pass",
            reason="All crypto filters passed",
            metadata={"utc_hour": hour, "weekday": weekday},
        )

    def _get_funding_rate(self, symbol: str) -> Optional[float]:
        """
        Provider stub: fetch current perpetual funding rate.
        TODO: integrate with Binance/Bybit funding-rate endpoint.
        Returns None (fail-open) until a provider is wired in.
        """
        return None

    def _check_onchain(self, symbol: str) -> Optional[bool]:
        """
        Provider stub: check on-chain metrics (Glassnode / CryptoQuant).
        TODO: integrate with on-chain data provider.
        Returns None (fail-open) until a provider is wired in.
        """
        return None

    # ── Equities ────────────────────────────────────────────────────────

    def _eval_equity(
        self,
        signal: Dict[str, Any],
        symbol: str,
        ctx: Dict[str, Any],
        now_utc: datetime,
    ) -> FilterResult:
        """
        Equity filters:
          1. Market session status guard (US hours: Mon–Fri 13:30–20:00 UTC)
          2. Earnings release guard     (stub — earnings calendar not yet integrated)
          3. Pre/post-market gap guard  (stub — provider not yet integrated)
        """
        asset_class = "equity"
        weekday = now_utc.weekday()
        hour    = now_utc.hour
        minute  = now_utc.minute

        # Filter 1a: Weekend
        if weekday >= 5:
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="equity_market_closed_guard",
                reason=(
                    f"US equity market closed — weekend "
                    f"(UTC day: {now_utc.strftime('%A')})"
                ),
                metadata={"weekday": weekday},
            )

        # Filter 1b: Outside market hours
        after_open  = (hour > US_EQUITY_OPEN_UTC_H) or (
            hour == US_EQUITY_OPEN_UTC_H and minute >= US_EQUITY_OPEN_UTC_M
        )
        before_close = (hour < US_EQUITY_CLOSE_UTC_H) or (
            hour == US_EQUITY_CLOSE_UTC_H and minute < US_EQUITY_CLOSE_UTC_M
        )
        if not (after_open and before_close):
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="equity_market_closed_guard",
                reason=(
                    f"US equity market closed — "
                    f"UTC {hour:02d}:{minute:02d} outside 13:30–20:00 UTC "
                    f"(09:30–16:00 ET)"
                ),
                metadata={"utc_hour": hour, "utc_minute": minute},
            )

        # Filter 2: Earnings calendar guard (stub)
        earnings_blocked = self._check_earnings(symbol)
        if earnings_blocked is True:
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="equity_earnings_guard",
                reason=f"Earnings release within 24h for {symbol} — trading paused",
                metadata={"symbol": symbol},
            )
        if earnings_blocked is None:
            logger.info(
                "equity_earnings_guard [DEGRADED]: earnings calendar unavailable for %s — failing open",
                symbol,
            )

        # Filter 3: Pre/post-market gap guard (stub)
        gap_blocked = self._check_premkt_gap(symbol, signal, ctx)
        if gap_blocked is True:
            return FilterResult(
                passed=False,
                asset_class=asset_class,
                filter_name="equity_gap_guard",
                reason=f"Pre/post-market price gap exceeds stop loss for {symbol}",
                metadata={"symbol": symbol},
            )

        return FilterResult(
            passed=True,
            asset_class=asset_class,
            filter_name="equity_all_pass",
            reason="All equity filters passed",
            metadata={"utc_hour": hour, "utc_minute": minute},
        )

    def _check_earnings(self, symbol: str) -> Optional[bool]:
        """
        Provider stub: check for earnings releases within 24h.
        TODO: integrate with Finnhub /calendar/earnings or similar.
        Returns None (fail-open) until a provider is wired in.
        """
        return None

    def _check_premkt_gap(
        self,
        symbol: str,
        signal: Dict[str, Any],
        ctx: Dict[str, Any],
    ) -> Optional[bool]:
        """
        Provider stub: check pre/post-market gap vs stop loss distance.
        TODO: integrate with broker or market-data API for pre-market price.
        Returns None (fail-open) until a provider is wired in.
        """
        return None
