"""The generated monthly artifact must survive a delivery failure."""
import tempfile
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import unittest

import monthly_strategy_audit as M


class TestMonthlyDelivery(unittest.TestCase):
    def test_report_is_saved_even_if_telegram_rejects_it(self):
        positions = MagicMock()
        positions.find.return_value = []
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(M, "__file__", str(Path(directory) / "monthly_strategy_audit.py")), \
             patch.dict("sys.modules", {"db": SimpleNamespace(positions_col=positions),
                                       "utils": SimpleNamespace(send_telegram_msg=lambda *a, **k: False)}):
            with self.assertRaisesRegex(RuntimeError, "delivery"):
                M.run_monthly_audit()
            self.assertEqual(len(list((Path(directory) / "audit_reports").glob("monthly_audit_*.json"))), 1)
            report_path = next((Path(directory) / "audit_reports").glob("monthly_audit_*.json"))
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["delivery"], "failed")

    def test_no_telegram_mode_saves_without_attempting_delivery(self):
        positions, send = MagicMock(), MagicMock()
        positions.find.return_value = []
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(M, "__file__", str(Path(directory) / "monthly_strategy_audit.py")), \
             patch.dict("sys.modules", {"db": SimpleNamespace(positions_col=positions),
                                       "utils": SimpleNamespace(send_telegram_msg=send)}):
            report = M.run_monthly_audit(send_alert=False)
            send.assert_not_called()
            self.assertEqual(report["delivery"], "not_requested")
