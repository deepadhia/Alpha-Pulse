"""The generated monthly artifact must survive a delivery failure."""
import tempfile
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import unittest

import monthly_strategy_audit as M
from test_period_review import snap_with_versions

DEC1 = datetime(2026, 12, 1, 9, 0)


def modules(send):
    audits = MagicMock()
    audits.find_one.return_value = None
    return {"db": SimpleNamespace(system_audits_col=audits), "utils": SimpleNamespace(send_telegram_msg=send, telegram_mode=lambda: "paper")}


class TestMonthlyDelivery(unittest.TestCase):
    def test_report_is_saved_even_if_telegram_rejects_it(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(M, "__file__", str(Path(directory) / "monthly_strategy_audit.py")), \
             patch.dict("sys.modules", modules(lambda *a, **k: False)):
            with self.assertRaisesRegex(RuntimeError, "delivery"):
                M.run_monthly_audit(snapshot=snap_with_versions(), now=DEC1)
            files = list((Path(directory) / "audit_reports").glob("monthly_audit_*.json"))
            self.assertEqual([f.name for f in files], ["monthly_audit_2026_11.json"])
            report = json.loads(files[0].read_text(encoding="utf-8"))
            self.assertEqual(report["delivery"], "failed")
            self.assertIn("monthly review: November 2026", report["text"])

    def test_no_telegram_mode_saves_without_attempting_delivery(self):
        send = MagicMock()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(M, "__file__", str(Path(directory) / "monthly_strategy_audit.py")), \
             patch.dict("sys.modules", modules(send)):
            report = M.run_monthly_audit(send_alert=False, snapshot=snap_with_versions(), now=DEC1)
            send.assert_not_called()
            self.assertEqual(report["delivery"], "not_requested")
