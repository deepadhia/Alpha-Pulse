import unittest
from unittest.mock import MagicMock
from core.closed_metrics import closed_metrics, snapshot_metrics


class TestClosedMetrics(unittest.TestCase):
    def test_stale_success_metadata_repair_is_read_only_by_default(self):
        from scripts.closed_metrics_audit import repair_success_diagnostics
        col, audit = MagicMock(), MagicMock(return_value={"seq": 1})
        col.find.return_value = [dict(_id=1, audit_id="a1", timestamp="t1", date="2026-11-30", exec_waiting=["old wait"])]
        col.update_one.return_value.matched_count = 1
        repair_success_diagnostics(col, audit)
        col.update_one.assert_not_called()
        repair_success_diagnostics(col, audit, True)
        self.assertEqual(col.update_one.call_args.args[0]["timestamp"], "t1")
        self.assertEqual(col.update_one.call_args.args[1]["$set"]["exec_waiting"], [])
        self.assertEqual(audit.call_count, 2)

    def test_shadow_quote_cannot_change_completed_trade_metrics(self):
        p = dict(status="CLOSED", pnl_pct=0.03, days_held=24)
        self.assertEqual(snapshot_metrics(p, 575, 3.58, 25, 20, -5), {"current_price": 575})

    def test_open_trade_still_updates_metrics(self):
        self.assertEqual(snapshot_metrics(dict(status="ACTIVE"), 110, 10, 3, 12, -2)["pnl_pct"], 10)

    def test_paper_closed_return_and_days_are_based_on_frozen_exit(self):
        p = dict(status="PAPER_CLOSED", entry_price=807.9, exit_price=829.8,
                 entry_date="2026-11-01", exit_date="2026-11-17", pnl_pct=5.97, days_held=18)
        result = closed_metrics(p)
        self.assertAlmostEqual(result["pnl_pct"], 2.710731526, places=6)
        self.assertEqual(result["days_held"], 16)

    def test_active_or_invalid_prices_are_not_repaired(self):
        self.assertEqual(closed_metrics(dict(status="ACTIVE", entry_price=10, exit_price=15)), {})
        self.assertEqual(closed_metrics(dict(status="CLOSED", entry_price=0, exit_price=15)), {})

    def test_read_only_audit_does_not_write(self):
        from scripts.closed_metrics_audit import repair
        col, audit = MagicMock(), MagicMock(return_value={"seq": 1})
        col.find.return_value = [dict(_id=1, symbol="ABC", status="PAPER_CLOSED", entry_price=100, exit_price=105, pnl_pct=20)]
        self.assertEqual(repair(col, audit), ["ABC"])
        col.update_one.assert_not_called()
        audit.assert_not_called()

    def test_repair_preserves_old_metrics_in_ledger_and_compares_before_writing(self):
        from scripts.closed_metrics_audit import repair
        col, audit = MagicMock(), MagicMock(return_value={"seq": 1})
        col.find.return_value = [dict(_id=1, symbol="ABC", signal_id="s1", status="PAPER_CLOSED", entry_price=100, exit_price=105, pnl_pct=20)]
        col.update_one.return_value.matched_count = 1
        repair(col, audit, True)
        query, update = col.update_one.call_args.args
        self.assertEqual(query["pnl_pct"], 20)
        self.assertEqual(query["signal_id"], "s1")
        self.assertEqual(update, {"$set": {"pnl_pct": 5.0}})
        self.assertEqual(audit.call_args_list[0].args[1]["before"], {"pnl_pct": 20})

    def test_failed_ledger_backup_blocks_repair(self):
        from scripts.closed_metrics_audit import repair
        col = MagicMock()
        col.find.return_value = [dict(_id=1, symbol="ABC", status="CLOSED", entry_price=100, exit_price=105, pnl_pct=20)]
        with self.assertRaises(RuntimeError):
            repair(col, lambda *a: None, True)
        col.update_one.assert_not_called()

    def test_forward_audit_requires_ledger_entry_instead_of_scanner_signal(self):
        from core.forward_cohorts import missing_active_signals
        col = MagicMock()
        positions = [dict(symbol="ABC", entry_source="RESTING_AUTOFILL", signal_id="s1")]
        col.find_one.return_value = {"seq": 1}
        self.assertEqual(missing_active_signals(positions, set(), col), set())
        col.find_one.return_value = None
        self.assertEqual(missing_active_signals(positions, {"ABC"}, col), {"ABC"})
