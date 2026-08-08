"""
validation/test_signal_parser.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Compatibility tests for current parser + MarketAnalyzer filters.
"""

import sys
import os
import unittest
import asyncio

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'python-brain'))

from signal_parser import parse_signal
from market_analyzer import MarketAnalyzer


class _NewsFeedStub:
    def __init__(self, blocked=False):
        self._blocked = blocked
        self.NEWS_WINDOW_MIN = 15

    def is_high_impact_window(self):
        return self._blocked


class TestSignalParser(unittest.TestCase):
    def test_parse_formal_buy(self):
        sig = parse_signal("XAUUSD BUY @ 2450.50 SL: 2445.00 TP1: 2460.00")
        self.assertIsNotNone(sig)
        self.assertEqual(sig.symbol, "XAUUSD")
        self.assertEqual(sig.direction, "BUY")
        self.assertAlmostEqual(sig.entry, 2450.50)
        self.assertAlmostEqual(sig.sl, 2445.00)
        self.assertGreaterEqual(len(sig.tp), 1)

    def test_parse_arabic_sell(self):
        sig = parse_signal("ذهب بيع 2450 وقف 2455 هدف 2440")
        self.assertIsNotNone(sig)
        self.assertEqual(sig.symbol, "XAUUSD")
        self.assertEqual(sig.direction, "SELL")

    def test_parse_invalid_message(self):
        sig = parse_signal("random chat message with no signal")
        self.assertIsNone(sig)

    def test_risk_reward_property(self):
        sig = parse_signal("XAUUSD BUY @ 2450 SL: 2445 TP1: 2460")
        self.assertIsNotNone(sig)
        self.assertGreater(sig.risk_reward, 1.0)


class TestMarketAnalyzerFilters(unittest.TestCase):
    def setUp(self):
        self.analyzer = MarketAnalyzer(
            signal_queue=asyncio.Queue(),
            news_queue=asyncio.Queue(),
            validated_queue=asyncio.Queue(),
            balance_manager=None,
            news_feed=_NewsFeedStub(blocked=False),
            channel_reporter=None,
            market_feed=None,
        )

    def test_basic_validation_missing_fields(self):
        passed, reason, fname = self.analyzer._f1_basic({"symbol": "XAUUSD"})
        self.assertFalse(passed)
        self.assertEqual(fname, "basic_validation")
        self.assertIn("ناقصة", reason)

    def test_rsi_filter_blocks_overbought_buy(self):
        self.analyzer.update_market_data({"rsi_14": 75.0})
        passed, _, fname = self.analyzer._f2_rsi({"buy": True})
        self.assertFalse(passed)
        self.assertEqual(fname, "rsi_filter")

    def test_news_filter_blocks_when_high_impact(self):
        self.analyzer.news_feed = _NewsFeedStub(blocked=True)
        passed, _, fname = self.analyzer._f3_news({})
        self.assertFalse(passed)
        self.assertEqual(fname, "news_filter")

    def test_spread_filter_blocks_high_xau_atr(self):
        self.analyzer.update_market_data({"atr_14": 250.0, "current_price": 2400.0})
        passed, _, fname = self.analyzer._f4_spread({"symbol": "XAUUSD"})
        self.assertFalse(passed)
        self.assertEqual(fname, "spread_filter")

    def test_rr_filter_blocks_weak_reward(self):
        signal = {"entry_price": 2450.0, "stop_loss": 2440.0, "take_profit": 2455.0}
        passed, _, fname = self.analyzer._f5_risk_reward(signal)
        self.assertFalse(passed)
        self.assertEqual(fname, "rr_filter")

    def test_market_boundary_filter_rejects_first_15m(self):
        signal = {"symbol": "US30", "received_at": "2026-08-03T13:35:00+00:00"}
        passed, _, fname = self.analyzer._f_market_boundaries(signal)
        self.assertFalse(passed)
        self.assertEqual(fname, "market_boundary_filter")

    def test_market_boundary_filter_allows_outside_guard(self):
        signal = {"symbol": "US30", "received_at": "2026-08-03T14:10:00+00:00"}
        passed, _, fname = self.analyzer._f_market_boundaries(signal)
        self.assertTrue(passed)
        self.assertEqual(fname, "market_boundary_filter")


if __name__ == "__main__":
    unittest.main(verbosity=2)
