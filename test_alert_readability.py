"""Regressions for pasted alert failures and clean, isolated presentation."""
import unittest
import pandas as pd
from datetime import datetime
from core.monthly_review import build_review
from core.alert_layout import execution_card
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from core.closed_metrics import closed_metrics
from core.session_dates import session_date


class TestMissingDates(unittest.TestCase):
    def test_missing_exit_date_does_not_crash_a_closed_trade_card(self):
        p = dict(status="PAPER_CLOSED", entry_date="2026-11-14", exit_date=pd.NaT, entry_price=568.5, exit_price=524.05)
        self.assertAlmostEqual(closed_metrics(p)["pnl_pct"], -7.819, places=2)

    def test_missing_session_is_rejected_as_invalid_data(self):
        with self.assertRaises(ValueError):
            session_date(pd.NaT)


class TestReadableCards(unittest.TestCase):
    def test_fill_day_peak_is_not_below_its_current_return(self):
        from s3_paper_alerts import build_message
        import s3_paper_alerts as S
        row = dict(symbol="VEEGALAND", status="OPEN", alert=False, last_close=160.50,
                   pnl_pct=2.3, max_runup=0, days_held=0, trailing=138)
        with patch.object(S, "previous_session", return_value=pd.Timestamp("2026-12-01")):
            text = build_message([row], [], pd.Timestamp("2026-12-02"), pd.Timestamp("2026-12-01"))["text"]
        self.assertIn("Peak: +2.3%", text)

    def test_monthly_missing_date_is_excluded_without_crashing(self):
        report = build_review([dict(entry_date=pd.NaT, version="3.8.0", status="CLOSED")], datetime(2026, 12, 2))
        self.assertEqual(report["excluded"], 1)

    def test_dated_execution_keeps_the_stock_name_on_its_own_line(self):
        text = execution_card("KNACK 2026-12-01: trigger not reached (high 204.25 < trigger 225.35)")
        self.assertIn("<b>KNACK</b>\nSession: 2026-12-01\nStatus: Not triggered", text)

    def test_fill_is_a_vertical_card_not_a_technical_sentence(self):
        text = execution_card("ARHAM: BUY 44 @ 222.37 (ask, spread 98 bps; trigger 222.00)")
        self.assertIn("<b>ARHAM</b>\nAction: BUY\nQuantity: 44\nFill price: ₹222.37", text)
        self.assertNotIn("spread 98 bps;", text)

    def test_monthly_review_keeps_versions_and_sources_separate(self):
        base = dict(entry_date="2026-11-01", status="ACTIVE", grade="LISTING_BREAKOUT")
        rows = [dict(base, version="3.5.0"), dict(base, version="3.8.0"),
                dict(base, version="3.8.0", entry_source="RESTING_AUTOFILL"),
                dict(base, version="3.8.0", _backfilled=True)]
        report = build_review(rows, datetime(2026, 12, 2, 3, 18))
        self.assertEqual(len(report["cohorts"]), 3)
        self.assertEqual(report["excluded"], 1)
        for unsupported in ("Benchmark Proof", "Zero Open Strategy Leaks", "Eliminated", "+11.2%", "Win Rate"):
            self.assertNotIn(unsupported, report["text"])


class TestS3SessionRetries(unittest.TestCase):
    def test_retry_does_not_exceed_its_refresh_budget(self):
        from resting_order_alerts import compute_with_retry
        clock = MagicMock(side_effect=[0, 400, 400])
        compute, sleep = MagicMock(return_value="stale"), MagicMock()
        self.assertEqual(compute_with_retry(compute, lambda r: 1, clock=clock, budget_s=600, sleep=sleep), "stale")
        compute.assert_called_once()
        sleep.assert_not_called()

    def run_main(self, now, already_sent, results, send_ok=True):
        import s3_paper_alerts as S
        from core import s3_store
        collect, send = MagicMock(side_effect=results), MagicMock(return_value=send_ok)
        database = SimpleNamespace(s3_paper_orders_col=MagicMock(), s3_paper_positions_col=MagicMock(),
                                   s3_paper_runs_col=MagicMock(), get_instrument_key_mapping=lambda: {})
        with patch.dict(sys.modules, {"db": database, "order_sheet": SimpleNamespace(s3_collect=collect),
                                     "utils": SimpleNamespace(send_telegram_msg=send)}), \
             patch.object(S, "datetime", wraps=datetime) as clock, \
             patch.object(S, "enable_exchange_holidays", return_value=True), \
             patch.object(S, "_closed", side_effect=lambda d: d.weekday() >= 5), \
             patch.object(S, "next_session", side_effect=lambda d: d + pd.Timedelta(days=1)), \
             patch.object(s3_store, "run_already_sent", return_value=already_sent) as sent, \
             patch.object(s3_store, "ensure_indexes"), patch.object(s3_store, "record_run") as record, patch("time.sleep"):
            clock.now.return_value = pd.Timestamp(now).to_pydatetime()
            self.last_record = record
            S.main(["--no-autofill"])
            return collect, send, sent, record

    def test_rejected_s3_delivery_fails_the_run(self):
        res = dict(rows=[], entries=[], candles={}, warnings=[], refresh={}, data_asof=pd.Timestamp("2026-12-01"))
        with self.assertRaisesRegex(RuntimeError, "delivery"):
            self.run_main("2026-12-01T13:15:00+00:00", False, [res], send_ok=False)
        self.assertFalse(self.last_record.call_args.kwargs["sent"])

    def test_early_backup_uses_prior_completed_session_and_deduplicates(self):
        collect, send, sent, record = self.run_main("2026-12-01T04:00:00+00:00", True, [])
        self.assertEqual(sent.call_args.args[1], pd.Timestamp("2026-11-30"))
        collect.assert_not_called()
        send.assert_not_called()

    def test_stale_refresh_retries_before_one_fresh_message(self):
        base = dict(rows=[], entries=[], candles={}, warnings=[], refresh={})
        collect, send, sent, record = self.run_main("2026-12-01T13:15:00+00:00", False,
            [dict(base, data_asof=pd.Timestamp("2026-11-30")), dict(base, data_asof=pd.Timestamp("2026-12-01"))])
        self.assertEqual(collect.call_count, 2)
        send.assert_called_once()
        self.assertNotIn("STALE", send.call_args.args[0])
        self.assertFalse(record.call_args.kwargs["stale"])
