import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_BRAIN = ROOT / "python-brain"
sys.path.insert(0, str(PYTHON_BRAIN))

signal_parser = importlib.import_module("signal_parser")


class PAXGSignalParserTests(unittest.TestCase):
    def test_explicit_paxg_symbol_is_preferred_over_generic_gold_alias(self):
        text = (
            "🚨 توصية تداول جديدة | NEW SIGNAL 🚨\n\n"
            "📈 الزوج (Symbol): PAXGUSD (الذهب الرقمي)\n"
            "🟢 النوع (Action): BUY (شراء)\n\n"
            "🎯 سعر الدخول (Entry): 4336.60\n"
            "❌ وقف الخسارة (SL): 4280.00\n"
            "✅ الهدف الأول (TP1): 4375.00\n"
            "✅ الهدف الثاني (TP2): 4410.00"
        )
        parsed = signal_parser.parse_signal(text)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.symbol, "PAXGUSD")


if __name__ == "__main__":
    unittest.main()
