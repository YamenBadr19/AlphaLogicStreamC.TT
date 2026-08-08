import importlib
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_BRAIN = ROOT / "python-brain"
sys.path.insert(0, str(PYTHON_BRAIN))

market_data_feed = importlib.import_module("market_data_feed")


class WeekendSymbolMappingTests(unittest.TestCase):
    def test_weekend_gold_symbol_is_mapped_to_crypto_alias(self):
        self.assertEqual(
            market_data_feed.MarketDataFeed.resolve_symbol_for_market("XAUUSD", weekend=True),
            "PAXGUSD",
        )

    def test_weekday_gold_symbol_stays_native(self):
        self.assertEqual(
            market_data_feed.MarketDataFeed.resolve_symbol_for_market("XAUUSD", weekend=False),
            "XAUUSD",
        )

    def test_env_weekend_fallback_is_used_when_configured(self):
        os.environ["TRADING_SYMBOL_WEEKEND"] = "PAXGUSD"
        try:
            self.assertEqual(
                market_data_feed.MarketDataFeed.resolve_symbol_for_market("XAUUSD", weekend=True),
                "PAXGUSD",
            )
        finally:
            os.environ.pop("TRADING_SYMBOL_WEEKEND", None)


if __name__ == "__main__":
    unittest.main()
