"""Dashboard snapshot, evening report, Telegram mode and entry-date drift audit (pure; no MongoDB, no Telegram)."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np

from core import report_snapshot as rs
from core.daily_report import build_alert, build_report

UTC = timezone.utc


def pos(symbol, status="ACTIVE", **kw):
    d = dict(symbol=symbol, status=status, version="3.8.0", entry_price=100.0, entry_date=datetime(2026, 12, 1, 3, 45, tzinfo=UTC),
             current_price=110.0, trailing_stop=95.0, max_runup_pct=12.0, updated_at=datetime(2026, 12, 4, 13, 5, tzinfo=UTC))
    d.update(kw)
    return d


def snapshot(**kw):
    groups = {"g": dict(
        open=[pos("SFC", entry_source="RESTING_AUTOFILL", signal_id="RESTING_SFC_1"), pos("VEE", status="PAPER_ONLY", signal_id="SHELF_VEE_1")],
        closed=[pos("WIN", status="CLOSED", entry_source="RESTING_AUTOFILL", pnl_pct=11.0, exit_price=111.0,
                    exit_date=datetime(2026, 12, 4, tzinfo=UTC), exit_reason="Stop Loss"),
                pos("LOSE", status="CLOSED", entry_source="RESTING_AUTOFILL", pnl_pct=-4.0, exit_price=96.0,
                    exit_date=datetime(2026, 12, 2, tzinfo=UTC), exit_reason="Time Stop - Dead Money (14-Day Velocity Gate, PnL -4%)"),
                pos("RNG", status="PAPER_CLOSED", signal_id="CONSOL_RNG_1", pnl_pct=-2.0, exit_date=datetime(2026, 12, 3, tzinfo=UTC))],
        pending=[pos("PND", status="CLOSED", entry_source="RESTING_AUTOFILL")])}
    args = dict(position_groups=groups,
                s3_positions=[dict(symbol="GYF", status="OPEN", s3_version="1.0.0", entry_price=200.0, entry_date=datetime(2026, 11, 5, tzinfo=UTC), quantity=50),
                              dict(symbol="OLD", status="OPEN", s3_version="0.9.0", entry_price=1.0, entry_date=datetime(2026, 11, 5, tzinfo=UTC))],
                s3_marks={"GYF": dict(last_close=214.0, pnl_pct=7.0, trailing=207.0, max_runup=15.0, price_date="2026-12-04")},
                s3_orders_next=[dict(symbol="KAR", trigger=450.0, limit=455.0, stop_alert=398.0, quantity=21, order_date=datetime(2026, 12, 7, tzinfo=UTC))],
                p_orders_next=[dict(symbol="MKJ", trigger=177.65, limit=179.35, stop_alert=156.75, quantity=55, order_date="2026-12-07"),
                               dict(symbol="TRI", trigger=730.8, limit=738.0, stop_alert=645.0, quantity=13, order_date="2026-12-07")],
                last_session={"s3": dict(filled=[dict(symbol="AER", price=256.57)], expired=[dict(symbol="KAR", trigger=450.7)])},
                closes={"MKJ": dict(date="2026-12-04", close=166.0), "TRI": dict(date="2026-12-04", close=524.7)},
                health=[], as_of="2026-12-04", mode="paper", generated_at=datetime(2026, 12, 4, 14, 0, tzinfo=UTC))
    args.update(kw)
    return rs.build_snapshot(**args)


class TestSnapshot(unittest.TestCase):
    def setUp(self):
        self.s = snapshot()
        self.by = {x["key"]: x for x in self.s["strategies"]}

    def test_books_are_separated_like_the_scorecard(self):
        self.assertEqual([r["symbol"] for r in self.by["p_resting"]["open"]], ["SFC"])
        self.assertEqual([r["symbol"] for r in self.by["shelf"]["open"]], ["VEE"])
        self.assertEqual([r["symbol"] for r in self.by["range"]["closed"]], ["RNG"])
        self.assertEqual([r["symbol"] for r in self.by["s3"]["open"]], ["GYF"])          # other S3 rule versions stay out
        self.assertEqual(self.by["p_resting"]["pending_settlement"], 1)                 # unsettled sale is not a result

    def test_stats_are_net_of_costs(self):
        st = self.by["p_resting"]["stats"]
        self.assertEqual((st["closed"], st["wins"]), (2, 1))
        self.assertAlmostEqual(st["avg_net"], (10.0 - 5.0) / 2)
        self.assertAlmostEqual(st["pf_closed"], 2.0)
        self.assertEqual(self.by["p_resting"]["verdict"]["needed"], 20)
        self.assertEqual(self.by["s3"]["verdict"]["needed"], 40)
        self.assertEqual([p["cum_net"] for p in self.by["p_resting"]["equity"]], [-5.0, 5.0])

    def test_open_row_values(self):
        r = self.by["p_resting"]["open"][0]
        self.assertEqual(r["entry_date"], "2026-12-01")
        self.assertEqual(r["days_held"], 3)
        self.assertAlmostEqual(r["pnl_pct"], 10.0)
        self.assertAlmostEqual(r["stop_gap_pct"], (110 - 95) / 110 * 100, places=2)
        g = self.by["s3"]["open"][0]
        self.assertEqual((g["price"], g["stop"], g["price_date"]), (214.0, 207.0, "2026-12-04"))
        self.assertGreater(g["stop_vs_entry_pct"], 0)

    def test_orders_sorted_by_distance_and_far_flagged(self):
        o = self.by["p_resting"]["orders"]
        self.assertEqual([x["symbol"] for x in o], ["MKJ", "TRI"])
        self.assertFalse(o[0]["far"])
        self.assertTrue(o[1]["far"])

    def test_plain_exit_reasons(self):
        reasons = {r["symbol"]: r["exit_reason"] for r in self.by["p_resting"]["closed"]}
        self.assertEqual(reasons, {"WIN": "Stop-loss hit", "LOSE": "No progress within 14 days"})

    def test_ist_date_conventions(self):
        self.assertEqual(rs.ist_date(datetime(2026, 12, 1, 20, 0, tzinfo=UTC)), "2026-12-02")    # 01:30 IST next day
        self.assertEqual(rs.ist_date(datetime(2026, 12, 2)), "2026-12-02")                      # naive midnight = that date
        self.assertIsNone(rs.ist_date(None))

    def test_no_numbers_are_nan_or_infinite(self):
        import json
        json.dumps(self.s, default=str, allow_nan=False)
        only_wins = snapshot(position_groups={"g": dict(open=[], pending=[], closed=[pos("W", status="CLOSED", entry_source="RESTING_AUTOFILL", pnl_pct=5.0)])})
        st = [x for x in only_wins["strategies"] if x["key"] == "p_resting"][0]["stats"]
        self.assertIsNone(st["pf_closed"])
        self.assertTrue(st["pf_closed_no_losses"])


class TestHealth(unittest.TestCase):
    def test_older_session_is_flagged(self):
        rows = rs.health_rows(morning=None, p_evening=dict(sent=True, exec_ok=True, withheld=False, data_asof="2026-12-04", date="2026-12-07"),
                              s3_run=dict(sent=True, stale=False, data_asof=datetime(2026, 12, 3, tzinfo=UTC)), stop_update_date="2026-12-04")
        by = {r["job"].split(",")[0]: r for r in rows}
        self.assertTrue(by["Evening orders"]["ok"])
        self.assertFalse(by["Evening update"]["ok"])

    def test_withheld_orders_are_a_problem(self):
        rows = rs.health_rows(morning=None, p_evening=dict(sent=True, exec_ok=True, withheld=True, data_asof="2026-12-04"), s3_run=None, stop_update_date=None)
        self.assertFalse(rows[0]["ok"])


class TestReport(unittest.TestCase):
    def test_report_reads_plainly(self):
        text = build_report(snapshot(), "https://example.pages.dev")
        self.assertIn("paper test, no real money is used", text)
        self.assertIn("Bought: AER at ₹256.57", text)
        self.assertIn("Sold: WIN +10.0% after costs, stop-loss hit", text)
        self.assertIn("Buys if it trades above ₹177.65", text)
        self.assertIn("Last close ₹166.00, needs a rise of 7.0%", text)
        self.assertIn("Far away (would need a rise of more than 10%): TRI", text)
        self.assertIn("2 trades finished: 1 made money, average +2.5% per trade.", text)
        self.assertIn("Too early to judge: needs 40 finished trades, has 0.", text)
        self.assertNotIn("Quantity", text)                     # paper mode does not ask for broker orders
        self.assertTrue(text.rstrip().endswith("https://example.pages.dev"))

    def test_live_mode_gives_order_details_only_for_live_books(self):
        text = build_report(snapshot(mode="live"))
        self.assertIn("Quantity 55, stop-loss ₹156.75", text)
        self.assertNotIn("Quantity 21", text)                  # the S3 test never places broker orders

    def test_summary_comes_first_and_names_the_closest_exit(self):
        text = build_report(snapshot())
        self.assertLess(text.index("Summary"), text.index("What you hold"))
        self.assertIn("Holding 3 stocks: 3 up, 0 down.", text)
        self.assertIn("Closest to its exit price: GYF (3.3% away).", text)
        self.assertIn("Tomorrow: 2 buy orders within reach: MKJ (needs +7.0%), KAR.", text)
        self.assertLess(len(text), 4096)                       # one Telegram message

    def test_a_sale_waiting_for_its_final_price_is_named_not_hidden(self):
        text = build_report(snapshot())
        self.assertIn("Sold: PND (Main strategy: IPO listing-high breakout); final price is confirmed at the next open", text)
        s = snapshot()
        p = [x for x in s["strategies"] if x["key"] == "p_resting"][0]
        p["sold_unsettled"] = [dict(symbol="GONE", net_pct=-1.0, exit_reason="Stop-loss hit")]
        self.assertIn("Sold: GONE about -1.0% after costs, stop-loss hit", build_report(s))

    def test_pending_sales_are_in_the_snapshot_but_not_in_results(self):
        p = [x for x in snapshot()["strategies"] if x["key"] == "p_resting"][0]
        self.assertEqual([r["symbol"] for r in p["sold_unsettled"]], ["PND"])
        self.assertEqual(p["stats"]["closed"], 2)

    def test_daily_message_is_sent_only_when_something_is_wrong(self):
        self.assertIsNone(build_alert(snapshot()))
        a = build_alert(snapshot(health=[dict(job="Evening orders", ok=False, detail="orders withheld")], warnings=["Prices are one session old."]), "https://x.dev")
        self.assertIn("needs attention", a)
        self.assertIn("• Evening orders: orders withheld", a)
        self.assertIn("• Prices are one session old.", a)
        self.assertNotIn("What you hold", a)                   # the alert is short; routine detail lives in the weekly review

    def test_weekly_and_monthly_reviews_list_a_sale_waiting_for_its_final_price(self):
        from core import period_review as PR
        s = snapshot()
        p = [x for x in s["strategies"] if x["key"] == "p_resting"][0]
        p["sold_unsettled"] = [dict(symbol="GONE", entry_date="2026-12-02", exit_date="2026-12-03", net_pct=-1.0, exit_reason="Stop-loss hit")]
        text = PR.build_review(s, "weekly", "2026-11-30", "2026-12-04")
        self.assertIn("GONE", text.split("Sold:")[0])
        self.assertIn("<b>GONE</b>  -1.0% so far (final price pending)", text)
        self.assertIn("02 Dec to 03 Dec · stop-loss hit", text)

    def test_problems_come_first(self):
        text = build_report(snapshot(health=[dict(job="Evening orders", ok=False, detail="orders withheld")]))
        self.assertLess(text.index("Needs attention"), text.index("Today"))


class TestTelegramMode(unittest.TestCase):
    def check(self, mode, msg, priority="routine"):
        from utils import telegram_mode_allows
        with patch.dict(os.environ, {"TELEGRAM_MODE": mode}):
            return telegram_mode_allows(msg, priority)

    def test_modes(self):
        card = "<b>P RESTING ORDERS</b>\nOrders for: 04 Dec"
        self.assertTrue(self.check("live", card))
        self.assertFalse(self.check("paper", card))
        self.assertTrue(self.check("paper", "report", "report"))
        self.assertTrue(self.check("paper", "<b>P ORDERS PAUSED</b>\nmissing bars"))
        self.assertTrue(self.check("paper", "S3 PAPER\nData status: STALE"))
        self.assertFalse(self.check("off", "report", "report"))
        self.assertTrue(self.check("off", "x", "problem"))
        self.assertTrue(self.check("nonsense", card))           # unknown value behaves like live

    def test_held_message_counts_as_delivered(self):
        import types
        import utils
        env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", "TESTING", "DISABLE_TELEGRAM")}
        env.update(TELEGRAM_MODE="paper", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="c")
        # Step past the test-suite guard so the mode check itself is exercised; any real send would raise.
        with patch.dict(os.environ, env, clear=True), patch.object(utils, "sys", types.SimpleNamespace(modules={})), \
                patch.object(utils.requests, "post", side_effect=AssertionError("must not send")) as post:
            self.assertTrue(utils.send_telegram_msg("<b>S3 PAPER</b>\nfresh"))
            post.assert_not_called()
            self.assertFalse(utils.send_telegram_msg("evening report", priority="report"))   # reaches the (failing) network layer
            post.assert_called_once()


class TestRunMarks(unittest.TestCase):
    def test_marks_are_plain_python(self):
        from s3_paper_alerts import run_marks
        rows = [dict(symbol="GYF", status="OPEN", last_close=np.float64(214.0), pnl_pct=np.float64(8.4), trailing=np.float64(207.31),
                     max_runup=np.float64(15.3), days_held=np.int64(28), alert=np.bool_(False)),
                dict(symbol="X", status="EXITED"), dict(symbol="Y", error="no candles")]
        m = run_marks(rows, "2026-12-04")
        self.assertEqual(len(m), 1)
        self.assertIs(type(m[0]["last_close"]), float)
        self.assertIs(type(m[0]["days_held"]), int)
        self.assertEqual(m[0]["price_date"], "2026-12-04")


class TestEntryDateDrift(unittest.TestCase):
    def test_drift_found_against_the_ledger_anchor(self):
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location("eda", pathlib.Path(__file__).parent / "scripts" / "entry_date_drift_audit.py")
        eda = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(eda)
        anchors = eda.accepted_entry_dates([dict(payload=dict(signal_id="R1", entry_date="2026-12-01 03:45:41.787832+00:00")),
                                             dict(payload=dict(signal_id="R2", entry_date="2026-12-01 05:54:23+00:00"))])
        drifted, unanchored = eda.find_drift([
            dict(symbol="ARHAM", signal_id="R1", entry_date=datetime(2026, 11, 30, 11, 15, 41, 787000, tzinfo=UTC)),
            dict(symbol="OK", signal_id="R2", entry_date=datetime(2026, 12, 1, 5, 54, 23, tzinfo=UTC)),
            dict(symbol="NEW", signal_id="R3", entry_date=datetime(2026, 12, 1, tzinfo=UTC))], anchors)
        self.assertEqual([d[0]["symbol"] for d in drifted], ["ARHAM"])
        self.assertAlmostEqual((drifted[0][2] - drifted[0][1]).total_seconds() / 3600, 16.5, places=2)
        self.assertEqual(unanchored, ["NEW"])


if __name__ == "__main__":
    unittest.main()


class TestStrategySwitches(unittest.TestCase):
    def test_parsing(self):
        from core import strategy_switches as sw
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("STRATEGIES_OFF", None)
            self.assertEqual(sw.strategies_off(), frozenset(sw.DEFAULT_OFF))
        with patch.dict(os.environ, {"STRATEGIES_OFF": ""}):
            self.assertEqual(sw.strategies_off(), frozenset(sw.DEFAULT_OFF))      # unset GitHub variable arrives as ""
        with patch.dict(os.environ, {"STRATEGIES_OFF": "none"}):
            self.assertTrue(sw.is_on("shelf"))
        with patch.dict(os.environ, {"STRATEGIES_OFF": "shelf, bogus"}):
            self.assertEqual(sw.strategies_off(), frozenset({"shelf"}))
            self.assertTrue(sw.is_on("range"))
        self.assertEqual(sw.listing_signal_key("SHELF_BREAKOUT"), "shelf")
        self.assertEqual(sw.listing_signal_key("BREAKOUT"), "scanner_intraday")

    def test_switched_off_books_are_labelled_and_kept_while_holding(self):
        s = snapshot(switched_off={"shelf", "range", "scanner_intraday", "hourly"})
        by = {x["key"]: x for x in s["strategies"]}
        self.assertTrue(by["p_resting"]["active"] and by["s3"]["active"])
        self.assertFalse(by["shelf"]["active"])                       # still listed: it holds VEE
        self.assertNotIn("p_scanner", by)                              # off and empty: dropped
        self.assertEqual([x["active"] for x in s["strategies"]], sorted([x["active"] for x in s["strategies"]], reverse=True))
        text = build_report(s)
        self.assertIn("Switched off (no new buys): Shelf breakout, Sideways-range breakout", text)
        self.assertIn("Shelf breakout (switched off: no new buys, held until its exit)</i>", text)
        self.assertNotIn("<b>Shelf breakout</b>\n", text)  # no results block for a switched-off book

    def test_hourly_signals_have_their_own_book(self):
        self.assertEqual(rs.strategy_of(dict(signal_id="INTRADAY_X_20261201_1015", status="PAPER_ONLY")), "hourly")
