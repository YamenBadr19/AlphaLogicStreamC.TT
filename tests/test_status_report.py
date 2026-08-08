import importlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_BRAIN = ROOT / "python-brain"
sys.path.insert(0, str(PYTHON_BRAIN))

telegram_listener = importlib.import_module("telegram_listener")
TelegramListener = telegram_listener.TelegramListener


class StatusReportTests(unittest.TestCase):
    def test_load_rejected_orders_reads_reasons_from_audit_log(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as handle:
            handle.write(
                '{"relay_ts":"2026-08-08T17:00:00Z","relay_status":"rejected","rejection_reason":"spread_above_max_0.35%","symbol":"XAUUSD","side":"BUY"}\n'
            )
            handle.write(
                '{"relay_ts":"2026-08-08T17:01:00Z","relay_status":"executed","position_id":"123","symbol":"BTCUSD","side":"SELL"}\n'
            )
            temp_path = handle.name

        try:
            rows = TelegramListener._load_rejected_orders_from_audit(temp_path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["reason"], "spread_above_max_0.35%")
            self.assertEqual(rows[0]["symbol"], "XAUUSD")
        finally:
            Path(temp_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
