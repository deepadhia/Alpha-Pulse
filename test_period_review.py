"""Weekly and monthly reviews from the evening report's snapshot (core/period_review.py, 2026-12-05): per strategy, never pooled, honest wording."""
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core import period_review as PR
from core import report_snapshot as rs
from test_report_snapshot import pos, snapshot

UTC = timezone.utc


def snap_with_versions():
    """Main strategy with a 1.1.0 and a 1.2.0 trade, an S3 holding, a switched-off book with a holding."""
    groups = {"g": dict(
        open=[pos("NEW", entry_source="RESTING_AUTOFILL", resting_version="1.2.0", entry_date=datetime(2026, 12, 2, 4, 0, tzinfo=UTC)),
              pos("VEE", status="PAPER_ONLY", signal_id="SHELF_VEE_1")],
        closed=[pos("WIN", status="CLOSED", entry_source="RESTING_AUTOFILL", resting_version="1.1.0", pnl_pct=11.0,
                    entry_date=datetime(2026, 11, 20, tzinfo=UTC), exit_date=datetime(2026, 12, 3, tzinfo=UTC), exit_reason="Stop Loss"),
                pos("OLD", status="CLOSED", entry_source="RESTING_AUTOFILL", resting_version="1.1.0", pnl_pct=-4.0,
                    entry_date=datetime(2026, 11, 10, tzinfo=UTC), exit_date=datetime(2026, 11, 24, tzinfo=UTC),
                    exit_reason="Time Stop - Dead Money (14-Day Velocity Gate, PnL -4%)")],
        pending=[])}
    return rs.build_snapshot(position_groups=groups, s3_positions=[], s3_marks={}, s3_orders_next=[], p_orders_next=[], last_session={},
                             closes={}, health=[], as_of="2026-12-04", mode="paper", switched_off=["scanner_intraday", "shelf", "range", "hourly"],
                             generated_at=datetime(2026, 12, 4, 14, 0, tzinfo=UTC))


class TestPeriods(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(PR.week_bounds("2026-12-04"), ("2026-11-30", "2026-12-04"))
        self.assertEqual(PR.month_bounds("2026-11"), ("2026-11-01", "2026-11-30"))
        self.assertEqual(PR.month_bounds("2026-12"), ("2026-12-01", "2026-12-31"))
        self.assertEqual(PR.previous_month(date(2026, 12, 1)), "2026-11")
        self.assertEqual(PR.previous_month(date(2027, 1, 1)), "2026-12")

    def test_pf_without_the_best_three(self):
        self.assertIsNone(PR.pf_ex_top([5.0, -1.0, 2.0]))
        self.assertAlmostEqual(PR.pf_ex_top([30.0, 20.0, 10.0, 4.0, -2.0]), 2.0)


class TestWeekly(unittest.TestCase):
    def setUp(self):
        self.snap = snap_with_versions()
        self.text = PR.build_review(self.snap, "weekly", *PR.week_bounds("2026-12-04"), data_checks=dict(errors=[], warnings=["w"], fixes=2))

    def test_each_active_strategy_has_its_own_block_and_nothing_is_pooled(self):
        t = self.text
        self.assertIn("weekly review: 30 Nov to 04 Dec 2026", t)
        self.assertIn("<b>IPO Listing-High Breakout</b> (pre-placed orders)", t)
        self.assertIn("<b>Old-IPO Record-High Breakout</b>", t)
        for pooled in ("WEEKLY SUMMARY", "Evidence Store", "Live Book", "━"):
            self.assertNotIn(pooled, t)

    def test_week_activity_is_listed(self):
        t = self.text
        self.assertIn("This week: 1 bought, 1 sold.", t)
        self.assertIn("Bought NEW on 02 Dec", t)
        self.assertIn("Sold WIN on 03 Dec: +10.0% after costs (Stop-loss hit, held 13 days)", t)     # 11% less the 1% friction
        self.assertNotIn("Sold OLD", t)                                            # sold in an earlier week

    def test_results_so_far_and_honest_verdict(self):
        t = self.text
        self.assertIn("All closed trades so far: 2, won 1 (50.0%), average +2.5% after costs", t)
        self.assertIn("closed only", t)
        self.assertIn("including open trades", t)
        self.assertNotIn("without the best 3", t)                                  # monthly only
        self.assertIn("Verdict: 2 of 20 closed trades needed, too early to judge", t)
        self.assertIn("treat these numbers as progress, not proof", t)

    def test_version_split_is_shown(self):
        self.assertIn("By version: 1.1.0: 2 closed, 0 open · 1.2.0: 0 closed, 1 open", self.text)

    def test_switched_off_books_and_data_checks(self):
        t = self.text
        self.assertIn("<b>Switched off</b>", t)
        self.assertIn("Shelf Breakout (paper only): holding 1", t)
        self.assertIn("Data checks: 1 warning, 2 records repaired automatically", t)

    def test_problems_come_first(self):
        snap = snap_with_versions()
        snap["health"] = [dict(job="Morning fills (09:15)", ok=False, detail="did not run")]
        t = PR.build_review(snap, "weekly", "2026-11-30", "2026-12-04", data_checks=dict(errors=["❌ listing data missing for ABC"], warnings=[], fixes=0))
        self.assertLess(t.index("Needs attention"), t.index("IPO Listing-High Breakout"))
        self.assertIn("Data check: listing data missing for ABC", t)
        self.assertIn("Data checks: 1 error", t)

    def test_data_check_summary_drops_the_pooled_performance_gate(self):
        audit = dict(audit_id="audit_1", fixes_applied=["a"], findings=[
            dict(level="WARN", section="PERFORMANCE_GATE", message="Win rate 20% is below soft goal"),
            dict(level="ERROR", section="DB_INTEGRITY", message="❌ broken"), dict(level="WARN", section="X", message="w")])
        d = PR.data_check_summary(audit)
        self.assertEqual((d["errors"], d["warnings"], d["fixes"]), (["❌ broken"], ["w"], 1))
        self.assertIsNone(PR.data_check_summary(None))


class TestMonthly(unittest.TestCase):
    def test_month_block_has_three_profit_factors(self):
        t = PR.build_review(snap_with_versions(), "monthly", *PR.month_bounds("2026-11"))
        self.assertIn("monthly review: November 2026", t)
        self.assertIn("This month: 2 bought, 1 sold.", t)                          # WIN and OLD entered in November; OLD sold in November
        self.assertIn("Sold OLD on 24 Dec".replace("Dec", "Nov"), t)
        self.assertIn("without the best 3 needs 4+ closed trades", t)
        self.assertIn("Best +10.0%, worst -5.0%", t)

    def test_quiet_month_says_so(self):
        t = PR.build_review(snap_with_versions(), "monthly", *PR.month_bounds("2026-10"))
        self.assertIn("This month: no buys or sales.", t)


class TestRunners(unittest.TestCase):
    def test_make_review_uses_the_sending_mode_and_period_ids(self):
        import period_review as R
        with patch("utils.telegram_mode", return_value="paper"):
            aid, start, end, text = R.make_review("weekly", snap_with_versions())
            self.assertEqual((aid, start, end), ("weekly_review_2026-11-30", "2026-11-30", "2026-12-04"))
            self.assertIn("Paper test", text)
            aid, start, end, _ = R.make_review("monthly", snap_with_versions(), today=datetime(2026, 12, 1, 9, 0))
            self.assertEqual((aid, start, end), ("monthly_review_2026-11", "2026-11-01", "2026-11-30"))

    def test_send_once_does_not_repeat_a_delivered_period(self):
        import period_review as R
        col, send = MagicMock(), MagicMock(return_value=True)
        col.find_one.return_value = {"sent": True}
        with patch.dict("sys.modules", {"db": SimpleNamespace(system_audits_col=col), "utils": SimpleNamespace(send_telegram_msg=send)}):
            self.assertTrue(R.send_once("weekly_review_x", "weekly", "t", {}))
            send.assert_not_called()
            col.find_one.return_value = None
            self.assertTrue(R.send_once("weekly_review_x", "weekly", "t", {}))
            self.assertEqual(send.call_args.kwargs["priority"], "report")     # delivered under TELEGRAM_MODE=paper

    def test_weekly_audit_message_is_problem_only(self):
        import weekly_audit_report as W
        W.findings = [dict(level="ERROR", section="S", message="❌ broken thing", detail={}),
                      dict(level="WARN", section="PERFORMANCE_GATE", message="⚠️  Win rate low", detail={})]
        with patch("utils.escape_html_text", side_effect=lambda x: x):
            t = W._build_telegram_message("audit_1", {"win_rate": 0.2}, ["fix"], 1, 1)
        self.assertIn("weekly data check: 1 problem found", t)
        self.assertIn("broken thing", t)
        self.assertNotIn("Win rate", t)
        self.assertIn("1 record repaired automatically", t)


class TestHoldingsCount(unittest.TestCase):
    def test_a_holding_without_a_price_still_counts(self):
        snap = snapshot(switched_off=[], s3_positions=[
            dict(symbol="GYF", status="OPEN", s3_version="1.0.0", entry_price=200.0, entry_date=datetime(2026, 11, 5, tzinfo=UTC), quantity=50),
            dict(symbol="AER", status="OPEN", s3_version="1.0.0", entry_price=256.0, entry_date=datetime(2026, 12, 4, tzinfo=UTC), quantity=10)])
        s3 = next(s for s in snap["strategies"] if s["key"] == "s3")
        self.assertEqual((s3["stats"]["open"], s3["stats"]["open_unpriced"]), (2, 1))
        t = PR.build_review(snap, "weekly", "2026-11-30", "2026-12-04")
        self.assertIn("Holding now: 2 (average +7.0% before costs; 1 bought too recently to have a price)", t)

    def test_missing_weekly_audit_is_said(self):
        t = PR.build_review(snap_with_versions(), "weekly", "2026-11-30", "2026-12-04", data_checks=dict(missing=True))
        self.assertIn("no weekly data audit in the last 3 days", t)
