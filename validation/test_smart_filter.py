"""
validation/test_smart_filter.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Unit tests for SmartFilterEngine:
  - Asset classification (classify_asset)
  - Metal filters (news guard, session guard)
  - Crypto filters (weekend, low-liquidity, slippage)
  - Equity filters (market hours, weekends)
  - Bounded _position_meta cache in TelegramListener
  - Chat name cache in TelegramListener

Run from the project root:
    python -m pytest validation/test_smart_filter.py -v

Or directly:
    python validation/test_smart_filter.py
"""

import sys
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, AsyncMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'python-brain'))

from smart_filter_engine import (
    SmartFilterEngine,
    FilterResult,
    classify_asset,
    CRYPTO_WEEKEND_DAYS,
    CRYPTO_LOW_LIQ_HOURS,
    CRYPTO_MAX_SLIPPAGE_PCT,
    LONDON_OPEN_UTC,
    LONDON_CLOSE_UTC,
    NEWYORK_OPEN_UTC,
    NEWYORK_CLOSE_UTC,
    US_EQUITY_OPEN_UTC_H,
    US_EQUITY_OPEN_UTC_M,
    US_EQUITY_CLOSE_UTC_H,
    US_EQUITY_CLOSE_UTC_M,
)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Helpers
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _utc(year=2025, month=4, day=14, hour=14, minute=0, second=0) -> datetime:
    """Create a UTC datetime (Monday 14 April 2025 at given UTC time by default)."""
    return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)


def _buy_signal(symbol: str, entry: float = 2400.0, sl: float = 2395.0, tp: float = 2410.0) -> dict:
    return {"symbol": symbol, "buy": True, "entry_price": entry, "stop_loss": sl, "take_profit": tp}


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Asset Classification Tests
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestClassifyAsset(unittest.TestCase):

    def test_btc_is_crypto(self):
        self.assertEqual(classify_asset("BTCUSD"), "crypto")

    def test_btcusdt_is_crypto(self):
        self.assertEqual(classify_asset("BTCUSDT"), "crypto")

    def test_eth_is_crypto(self):
        self.assertEqual(classify_asset("ETHUSD"), "crypto")

    def test_paxg_is_crypto(self):
        self.assertEqual(classify_asset("PAXGUSD"), "crypto")

    def test_xaut_is_crypto(self):
        self.assertEqual(classify_asset("XAUTUSD"), "crypto")

    def test_xauusd_is_metal(self):
        self.assertEqual(classify_asset("XAUUSD"), "metal")

    def test_xagusd_is_metal(self):
        self.assertEqual(classify_asset("XAGUSD"), "metal")

    def test_gold_is_metal(self):
        self.assertEqual(classify_asset("GOLD"), "metal")

    def test_aapl_is_equity(self):
        self.assertEqual(classify_asset("AAPL"), "equity")

    def test_nvda_is_equity(self):
        self.assertEqual(classify_asset("NVDA"), "equity")

    def test_aapl_us_is_equity(self):
        """Broker suffix (e.g. AAPL.US) should still classify as equity."""
        self.assertEqual(classify_asset("AAPL.US"), "equity")

    def test_eurusd_is_forex(self):
        self.assertEqual(classify_asset("EURUSD"), "forex")

    def test_gbpusd_is_forex(self):
        self.assertEqual(classify_asset("GBPUSD"), "forex")

    def test_unknown_symbol_is_forex(self):
        self.assertEqual(classify_asset("RANDOM123"), "forex")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Metal Filter Tests
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestMetalFilters(unittest.TestCase):

    def setUp(self):
        self.engine = SmartFilterEngine()
        self.signal = _buy_signal("XAUUSD")

    def _eval(self, hour: int, news_blocked: bool = False) -> FilterResult:
        """Evaluate a XAUUSD signal at the given UTC hour."""
        mock_news = MagicMock()
        mock_news.is_high_impact_window.return_value = news_blocked
        now = _utc(hour=hour)
        return self.engine._eval_metal(self.signal, "XAUUSD", {}, mock_news, now)

    def test_news_blocked_returns_false(self):
        result = self._eval(hour=14, news_blocked=True)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "metal_news_guard")

    def test_news_not_blocked_passes_news_guard(self):
        result = self._eval(hour=14, news_blocked=False)
        self.assertTrue(result.passed)

    def test_london_session_passes(self):
        result = self._eval(hour=LONDON_OPEN_UTC + 1)
        self.assertTrue(result.passed)

    def test_newyork_session_passes(self):
        result = self._eval(hour=NEWYORK_OPEN_UTC + 1)
        self.assertTrue(result.passed)

    def test_outside_both_sessions_fails(self):
        # Hour 3 UTC is outside both London (7–16) and New York (12–21)
        result = self._eval(hour=3)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "metal_session_guard")

    def test_late_night_outside_sessions_fails(self):
        result = self._eval(hour=22)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "metal_session_guard")

    def test_no_news_context_skips_news_guard(self):
        now = _utc(hour=14)
        result = self.engine._eval_metal(self.signal, "XAUUSD", {}, None, now)
        self.assertTrue(result.passed)

    def test_news_context_exception_fails_open(self):
        """If news_context.is_high_impact_window raises, filter fails open."""
        mock_news = MagicMock()
        mock_news.is_high_impact_window.side_effect = RuntimeError("API down")
        now = _utc(hour=14)
        result = self.engine._eval_metal(self.signal, "XAUUSD", {}, mock_news, now)
        self.assertTrue(result.passed)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Crypto Filter Tests
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestCryptoFilters(unittest.TestCase):

    def setUp(self):
        self.engine = SmartFilterEngine()
        self.signal = _buy_signal("BTCUSD", entry=60000.0, sl=59000.0, tp=62000.0)

    def _eval(self, weekday: int, hour: int, ctx: dict = None) -> FilterResult:
        # Build a datetime with the given weekday and hour.
        # April 2025: Mon=14, Tue=15, Sat=19, Sun=20
        day = 14 + weekday  # weekday 0=Mon → day=14
        now = _utc(day=day, hour=hour)
        return self.engine._eval_crypto(self.signal, "BTCUSD", ctx or {}, now)

    def test_saturday_blocked(self):
        result = self._eval(weekday=5, hour=14)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "crypto_weekend_guard")

    def test_sunday_blocked(self):
        result = self._eval(weekday=6, hour=10)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "crypto_weekend_guard")

    def test_monday_passes_normal_hour(self):
        result = self._eval(weekday=0, hour=14)
        self.assertTrue(result.passed)

    def test_low_liquidity_hour_blocked_on_weekday(self):
        result = self._eval(weekday=1, hour=2)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "crypto_low_liquidity_guard")

    def test_slippage_within_limit_passes(self):
        # 0.1% slippage — within the 0.2% limit
        ctx = {"current_price": 60060.0}
        result = self._eval(weekday=0, hour=14, ctx=ctx)
        self.assertTrue(result.passed)

    def test_slippage_exceeds_limit_blocked(self):
        # 0.3% slippage — exceeds the 0.2% limit
        ctx = {"current_price": 60180.0}
        signal = dict(self.signal)
        signal["entry_price"] = 60000.0
        now = _utc(day=14, hour=14)
        result = self.engine._eval_crypto(signal, "BTCUSD", ctx, now)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "crypto_slippage_guard")
        self.assertIn("slippage_pct", result.metadata)

    def test_no_price_context_skips_slippage_guard(self):
        result = self._eval(weekday=0, hour=14, ctx={})
        self.assertTrue(result.passed)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Equity Filter Tests
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestEquityFilters(unittest.TestCase):

    def setUp(self):
        self.engine = SmartFilterEngine()
        self.signal = _buy_signal("AAPL", entry=185.0, sl=183.0, tp=190.0)

    def _eval(self, weekday: int, hour: int, minute: int = 0) -> FilterResult:
        day = 14 + weekday
        now = _utc(day=day, hour=hour, minute=minute)
        return self.engine._eval_equity(self.signal, "AAPL", {}, now)

    def test_weekday_within_market_hours_passes(self):
        # Monday at 15:00 UTC = 11:00 ET — within market hours
        result = self._eval(weekday=0, hour=15, minute=0)
        self.assertTrue(result.passed)

    def test_saturday_blocked(self):
        result = self._eval(weekday=5, hour=14)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "equity_market_closed_guard")

    def test_sunday_blocked(self):
        result = self._eval(weekday=6, hour=14)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "equity_market_closed_guard")

    def test_before_market_open_blocked(self):
        # 12:00 UTC = 08:00 ET — before 09:30 ET open
        result = self._eval(weekday=0, hour=12, minute=0)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "equity_market_closed_guard")

    def test_exactly_at_open_passes(self):
        result = self._eval(weekday=0, hour=US_EQUITY_OPEN_UTC_H, minute=US_EQUITY_OPEN_UTC_M)
        self.assertTrue(result.passed)

    def test_after_market_close_blocked(self):
        # 20:30 UTC = 16:30 ET — after close
        result = self._eval(weekday=0, hour=20, minute=30)
        self.assertFalse(result.passed)
        self.assertEqual(result.filter_name, "equity_market_closed_guard")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Forex / Default pass-through
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestForexPassthrough(unittest.TestCase):

    def test_forex_always_passes(self):
        engine = SmartFilterEngine()
        for sym in ("EURUSD", "GBPUSD", "USDJPY", "RANDOM"):
            signal = _buy_signal(sym, entry=1.1, sl=1.09, tp=1.12)
            result = engine.evaluate(signal)
            self.assertTrue(result.passed, f"{sym} should pass through")
            self.assertEqual(result.asset_class, "forex")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# FilterResult structure
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestFilterResult(unittest.TestCase):

    def test_to_dict_contains_all_keys(self):
        r = FilterResult(passed=True, asset_class="metal", filter_name="test", reason="ok")
        d = r.to_dict()
        for key in ("passed", "asset_class", "filter_name", "reason", "metadata"):
            self.assertIn(key, d)

    def test_metadata_defaults_to_empty_dict(self):
        r = FilterResult(passed=False, asset_class="crypto", filter_name="f", reason="r")
        self.assertEqual(r.metadata, {})


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Bounded _position_meta cache tests
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestBoundedPositionMeta(unittest.TestCase):

    def _make_listener(self):
        from telegram_listener import TelegramListener, _POSITION_META_MAXSIZE
        listener = TelegramListener(
            signal_queue=None,
            news_queue=None,
        )
        return listener, _POSITION_META_MAXSIZE

    def test_entries_within_limit_all_stored(self):
        listener, maxsize = self._make_listener()
        for i in range(10):
            listener.register_position(i, f"pos_{i}")
        self.assertEqual(len(listener._position_meta), 10)

    def test_overflow_evicts_oldest(self):
        listener, maxsize = self._make_listener()
        for i in range(maxsize + 5):
            listener.register_position(i, f"pos_{i}")
        # Cache should not exceed maxsize
        self.assertLessEqual(len(listener._position_meta), maxsize)
        # Oldest entries should be gone
        self.assertNotIn(0, listener._position_meta)
        self.assertNotIn(1, listener._position_meta)

    def test_newest_entry_retained(self):
        listener, maxsize = self._make_listener()
        for i in range(maxsize + 5):
            listener.register_position(i, f"pos_{i}")
        # The most recently added entry must be present
        self.assertIn(maxsize + 4, listener._position_meta)

    def test_get_position_for_message_returns_correct(self):
        listener, _ = self._make_listener()
        listener.register_position(42, "POS_XYZ")
        self.assertEqual(listener.get_position_for_message(42), "POS_XYZ")

    def test_get_position_for_missing_returns_none(self):
        listener, _ = self._make_listener()
        self.assertIsNone(listener.get_position_for_message(9999))


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Chat name cache tests
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestChatNameCache(unittest.IsolatedAsyncioTestCase):

    def _make_listener(self):
        from telegram_listener import TelegramListener, _CHAT_NAME_CACHE_MAXSIZE
        listener = TelegramListener(signal_queue=None, news_queue=None)
        return listener, _CHAT_NAME_CACHE_MAXSIZE

    async def test_result_cached_after_first_lookup(self):
        listener, _ = self._make_listener()
        mock_entity = MagicMock()
        mock_entity.title = "Test Channel"
        mock_client = AsyncMock()
        mock_client.get_entity = AsyncMock(return_value=mock_entity)
        listener.client = mock_client

        name1 = await listener._get_chat_name(12345)
        name2 = await listener._get_chat_name(12345)

        self.assertEqual(name1, "Test Channel")
        self.assertEqual(name2, "Test Channel")
        # get_entity should only be called once
        mock_client.get_entity.assert_called_once()

    async def test_fallback_when_no_client(self):
        listener, _ = self._make_listener()
        name = await listener._get_chat_name(99999)
        self.assertEqual(name, "chat:99999")

    async def test_fallback_on_exception(self):
        listener, _ = self._make_listener()
        mock_client = AsyncMock()
        mock_client.get_entity = AsyncMock(side_effect=Exception("network error"))
        listener.client = mock_client

        name = await listener._get_chat_name(55555)
        self.assertEqual(name, "chat:55555")

    async def test_cache_evicts_oldest_when_full(self):
        from telegram_listener import _CHAT_NAME_CACHE_MAXSIZE
        listener, maxsize = self._make_listener()

        # Pre-populate cache without actual client calls (inject directly)
        from collections import OrderedDict
        for i in range(maxsize):
            listener._chat_name_cache[i] = f"channel_{i}"

        # Now add one more via lookup (triggers eviction)
        mock_entity = MagicMock()
        mock_entity.title = "New Channel"
        mock_client = AsyncMock()
        mock_client.get_entity = AsyncMock(return_value=mock_entity)
        listener.client = mock_client

        await listener._get_chat_name(maxsize + 1)

        self.assertLessEqual(len(listener._chat_name_cache), maxsize)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SmartFilterEngine full evaluate() integration
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class TestSmartFilterEngineEvaluate(unittest.TestCase):

    def setUp(self):
        self.engine = SmartFilterEngine()

    def test_unknown_symbol_passes(self):
        signal = _buy_signal("RANDOM999", entry=1.0, sl=0.9, tp=1.2)
        result = self.engine.evaluate(signal)
        self.assertTrue(result.passed)

    def test_result_has_asset_class(self):
        signal = _buy_signal("XAUUSD")
        result = self.engine.evaluate(signal)
        self.assertEqual(result.asset_class, "metal")

    def test_engine_exception_fails_open(self):
        """If an internal error occurs, the engine should fail open."""
        with patch.object(self.engine, '_eval_metal', side_effect=RuntimeError("boom")):
            signal = _buy_signal("XAUUSD")
            result = self.engine.evaluate(signal)
            self.assertTrue(result.passed)
            self.assertEqual(result.filter_name, "error_fail_open")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# RUN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite  = unittest.TestSuite()

    for cls in (
        TestClassifyAsset,
        TestMetalFilters,
        TestCryptoFilters,
        TestEquityFilters,
        TestForexPassthrough,
        TestFilterResult,
        TestBoundedPositionMeta,
        TestChatNameCache,
        TestSmartFilterEngineEvaluate,
    ):
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
