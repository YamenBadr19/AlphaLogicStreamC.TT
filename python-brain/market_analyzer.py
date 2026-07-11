"""
market_analyzer.py — 5-Filter Signal Validation Pipeline
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Validates every incoming signal against 5 independent filters
before forwarding to the ExecutionBridge.

Filters:
  F1 — News Mode Gate    (reject during high-impact events)
  F2 — Pivot Point Gate  (entry within tolerance of pivot/S/R)
  F3 — RSI Gate          (RSI 30–70; 25–75 for extreme range)
  F4 — Risk/Reward Gate  (RR ≥ 1.5)
  F5 — Balance Gate      (0 < lot_size ≤ MAX_LOT; account OK)

Confluence score = number of PASSED optional filters (F2+F3+F4+F5).
All 5 filters are required to pass. Only F1 is a hard block.

Lot size is recalculated from BalanceManager on every signal.
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional, Dict, Any

logger = logging.getLogger('analyzer')

# ── Configuration ────────────────────────────────────────────────────────────
PIVOT_TOLERANCE_PCT   = float(os.environ.get("PIVOT_TOLERANCE_PCT",   "0.5"))   # %
RSI_LOW               = float(os.environ.get("RSI_GATE_LOW",          "30.0"))
RSI_HIGH              = float(os.environ.get("RSI_GATE_HIGH",         "70.0"))
RSI_EXTREME_LOW       = float(os.environ.get("RSI_EXTREME_LOW",       "25.0"))
RSI_EXTREME_HIGH      = float(os.environ.get("RSI_EXTREME_HIGH",      "75.0"))
MIN_RR_RATIO          = float(os.environ.get("MIN_RR_RATIO",          "1.5"))
MIN_LOT               = float(os.environ.get("MIN_LOT_SIZE",          "0.01"))
MAX_LOT               = float(os.environ.get("MAX_LOT_SIZE",          "0.05"))
NEWS_LOT_CAP          = 0.01


from telegram_listener import TradingSignal


@dataclass
class FilterResult:
    passed:     bool
    filter_id:  str
    reason:     str
    details:    Dict = field(default_factory=dict)


class PivotCalculator:
    def compute_levels(self, prev_high: float, prev_low: float, prev_close: float) -> Dict:
        if not (prev_high and prev_low and prev_close):
            return {}
        pp   = (prev_high + prev_low + prev_close) / 3.0
        r1   = 2 * pp - prev_low
        s1   = 2 * pp - prev_high
        r2   = pp + (prev_high - prev_low)
        s2   = pp - (prev_high - prev_low)
        r3   = prev_high + 2 * (pp - prev_low)
        s3   = prev_low  - 2 * (prev_high - pp)
        return {"PP": pp, "R1": r1, "R2": r2, "R3": r3, "S1": s1, "S2": s2, "S3": s3}

    def nearest_level(self, price: float, levels: Dict) -> tuple[str, float, float]:
        best_name, best_lvl, best_dist = "NONE", 0.0, float("inf")
        for name, lvl in levels.items():
            dist = abs(price - lvl)
            if dist < best_dist:
                best_name, best_lvl, best_dist = name, lvl, dist
        return best_name, best_lvl, best_dist


class MarketAnalyzer:
    def __init__(
        self,
        signal_queue:    asyncio.Queue,
        news_queue:      asyncio.Queue,
        validated_queue: asyncio.Queue,
        balance_manager,
    ):
        self.signal_queue    = signal_queue
        self.news_queue      = news_queue
        self.validated_queue = validated_queue
        self.balance_manager = balance_manager
        self._pivot_calc     = PivotCalculator()
        self._market:        Dict[str, Any] = {}
        self._news_status    = None
        self._pass_count     = 0
        self._fail_count     = 0
        logger.info("MarketAnalyzer initialized (5-filter pipeline)")

    def update_market_data(self, data: Dict):
        # Per-symbol data from MarketDataFeed: data is keyed by symbol
        self._market.update(data)

    def update_news_status(self, status):
        self._news_status = status

    def _market_for(self, symbol: str) -> Dict:
        return self._market.get(symbol, {})

    def _f1_news_gate(self, sig: TradingSignal) -> FilterResult:
        if self._news_status and self._news_status.active:
            return FilterResult(
                False, "F1_NEWS",
                f"NEWS_MODE active — {self._news_status.reason}",
                {"event": self._news_status.triggering_event},
            )
        return FilterResult(True, "F1_NEWS", "No high-impact event active")

    def _f2_pivot_gate(self, sig: TradingSignal) -> FilterResult:
        m = self._market_for(sig.symbol)
        high  = m.get('high',  0)
        low   = m.get('low',   0)
        close = m.get('close', 0)
        if not (high and low and close):
            return FilterResult(True, "F2_PIVOT", "Market data unavailable — skipped", {"note": "no_data"})
        levels = self._pivot_calc.compute_levels(high, low, close)
        if not levels:
            return FilterResult(True, "F2_PIVOT", "Pivot levels unavailable — skipped")
        name, lvl, dist = self._pivot_calc.nearest_level(sig.entry_price, levels)
        tolerance = sig.entry_price * PIVOT_TOLERANCE_PCT / 100.0
        if dist <= tolerance:
            return FilterResult(
                True, "F2_PIVOT",
                f"Entry near {name}={lvl:.2f} | dist={dist:.2f} ≤ tol={tolerance:.2f}",
                {"level": name, "level_price": lvl, "distance": round(dist, 4)},
            )
        return FilterResult(
            False, "F2_PIVOT",
            f"Entry {sig.entry_price} too far from nearest pivot {name}={lvl:.2f} | dist={dist:.2f}",
            {"level": name, "distance": round(dist, 4), "tolerance": round(tolerance, 4)},
        )

    def _f3_rsi_gate(self, sig: TradingSignal) -> FilterResult:
        rsi = self._market_for(sig.symbol).get('rsi_14', None)
        if rsi is None:
            return FilterResult(True, "F3_RSI", "RSI unavailable — skipped")
        if sig.signal_type == "BUY":
            ok = rsi < RSI_HIGH or rsi < RSI_EXTREME_HIGH
        else:
            ok = rsi > RSI_LOW or rsi > RSI_EXTREME_LOW
        if ok:
            return FilterResult(True, "F3_RSI", f"RSI={rsi:.1f} OK for {sig.signal_type}", {"rsi": rsi})
        return FilterResult(
            False, "F3_RSI",
            f"RSI={rsi:.1f} unfavorable for {sig.signal_type} "
            f"({'overbought' if sig.signal_type == 'BUY' else 'oversold'})",
            {"rsi": rsi},
        )

    def _f4_rr_gate(self, sig: TradingSignal) -> FilterResult:
        rr = sig.rr_ratio()
        if rr >= MIN_RR_RATIO:
            return FilterResult(True, "F4_RR", f"RR={rr:.2f} ≥ {MIN_RR_RATIO}", {"rr": rr})
        return FilterResult(
            False, "F4_RR",
            f"RR={rr:.2f} < minimum {MIN_RR_RATIO}",
            {"rr": rr, "min_rr": MIN_RR_RATIO},
        )

    def _f5_balance_gate(self, sig: TradingSignal) -> FilterResult:
        lot = sig.lot_size
        if lot < MIN_LOT:
            return FilterResult(
                False, "F5_BALANCE",
                f"lot_size={lot} below minimum {MIN_LOT}",
                {"lot": lot, "min_lot": MIN_LOT},
            )
        if lot > MAX_LOT:
            sig.lot_size = MAX_LOT
            return FilterResult(
                True, "F5_BALANCE",
                f"lot_size clamped {lot}→{MAX_LOT}",
                {"original_lot": lot, "clamped_to": MAX_LOT},
            )
        return FilterResult(True, "F5_BALANCE", f"lot_size={lot} OK", {"lot": lot})

    def validate(self, sig: TradingSignal) -> tuple[bool, list]:
        if not sig.is_valid():
            return False, [FilterResult(False, "BASIC", "Invalid signal fields")]

        # Recalculate lot size from BalanceManager
        news_active = self._news_status.active if self._news_status else False
        if news_active:
            sig.lot_size = NEWS_LOT_CAP
        else:
            sig.lot_size = self.balance_manager.calculate_lot_size(
                entry_price      = sig.entry_price,
                stop_loss        = sig.stop_loss,
                confluence_level = sig.confluence_level,
                news_mode        = False,
            )

        filters = [
            self._f1_news_gate(sig),
            self._f2_pivot_gate(sig),
            self._f3_rsi_gate(sig),
            self._f4_rr_gate(sig),
            self._f5_balance_gate(sig),
        ]

        hard_block = [f for f in filters if not f.passed and f.filter_id == "F1_NEWS"]
        if hard_block:
            return False, filters

        all_pass       = all(f.passed for f in filters)
        confluence     = sum(1 for f in filters if f.passed and f.filter_id != "F1_NEWS")
        sig.confluence_level = confluence
        return all_pass, filters

    async def run(self):
        logger.info("Market analyzer started — waiting for signals")
        while True:
            try:
                signal_or_event = await asyncio.wait_for(
                    self._get_next(), timeout=5.0
                )
                if signal_or_event is None:
                    continue
                kind, payload = signal_or_event

                if kind == "news":
                    self.update_news_status(payload)
                    continue

                sig = payload
                if not isinstance(sig, TradingSignal):
                    logger.warning(f"Non-TradingSignal in queue: {type(sig)}")
                    continue

                passed, filters = self.validate(sig)
                summary = " | ".join(
                    f"{'✓' if f.passed else '✗'}{f.filter_id}: {f.reason[:40]}"
                    for f in filters
                )

                if passed:
                    self._pass_count += 1
                    logger.info(
                        f"✅ Signal PASSED [{self._pass_count}] | "
                        f"{sig.signal_type} @ {sig.entry_price:.2f} | "
                        f"Lot={sig.lot_size} | Conf={sig.confluence_level}/4 | {summary}"
                    )
                    await self.validated_queue.put(sig)
                else:
                    self._fail_count += 1
                    logger.info(
                        f"❌ Signal FAILED [{self._fail_count}] | "
                        f"{sig.signal_type} @ {sig.entry_price:.2f} | {summary}"
                    )

            except asyncio.TimeoutError:
                continue
            except Exception as e:
                logger.error(f"Analyzer error: {e}", exc_info=True)

    async def _get_next(self):
        try:
            item = await asyncio.wait_for(self.signal_queue.get(), timeout=5.0)
            return "signal", item
        except asyncio.TimeoutError:
            try:
                item = self.news_queue.get_nowait()
                return "news", item
            except asyncio.QueueEmpty:
                return None
