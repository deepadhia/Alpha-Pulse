# -*- coding: utf-8 -*-
"""Old-IPO (S3) paper book at the open: buys and stop sales against the real bid / ask book (core/s3_open_exec.py, 2026-12-05)."""

import unittest
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from core import s3_autofill as af
from core import s3_open_exec as S
from core import upstox_quotes as UQ
from test_s3_paper import FakeCol

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
MON = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 9, 16, 30, tzinfo=IST)
TS = "2026-12-07T09:15:37.551+05:30"
LT = str(int(pd.Timestamp("2026-12-07 09:15:20", tz="Asia/Kolkata").timestamp() * 1000))       # epoch-ms string, as Upstox sends it


def trading(d):
    return d.weekday() < 5


def quote(open_=101.0, bid=100.9, ask=101.1, asks=None, bids=None, ts=TS, ltp=None, uc=None, lc=None, lt=LT):
    return dict(last_trade_ts=lt, open=open_, ltp=ltp if ltp is not None else open_, bid=bid, ask=ask, bid_qty=(bids or [(bid, 500)])[0][1] if bid else None,
                ask_qty=(asks or [(ask, 500)])[0][1] if ask else None, upper_circuit=uc, lower_circuit=lc, ts=ts,
                asks=asks if asks is not None else ([(ask, 500)] if ask else []), bids=bids if bids is not None else ([(bid, 500)] if bid else []))


def order(sym="AAA", day=MON, trig=100.0, lim=102.5, qty=50):
    return dict(symbol=sym, order_date=datetime(day.year, day.month, day.day, tzinfo=UTC), trigger=trig, limit=lim, quantity=qty, status="PLACED",
                created_at=datetime(2026, 12, 4, 13, 30, tzinfo=UTC))


class TestHelpers(unittest.TestCase):
    def test_quote_day_and_freshness(self):
        self.assertEqual(S.quote_day(TS), MON)
        self.assertEqual(S.quote_day(1765078537551), date(2025, 12, 7))      # epoch ms
        self.assertTrue(S.quote_is_fresh(quote(), MON))
        self.assertFalse(S.quote_is_fresh(quote(ts="2026-12-04T15:29:59+05:30"), MON))   # Friday's book
        self.assertFalse(S.quote_is_fresh(quote(ts=None), MON))                          # unknown = refused
        # the real Saturday case: snapshot stamped today, last trade Friday 15:50 -> not today's book
        fri = str(int(pd.Timestamp("2026-12-04 15:50:01", tz="Asia/Kolkata").timestamp() * 1000))
        self.assertIn("no trade in today's session", S.stale_reason(quote(lt=fri), MON))
        pre = str(int(pd.Timestamp("2026-12-07 09:07:00", tz="Asia/Kolkata").timestamp() * 1000))   # pre-open auction trade
        self.assertFalse(S.quote_is_fresh(quote(lt=pre, ts="2026-12-07T09:07:30+05:30"), MON))      # snapshot before the open
        self.assertTrue(S.quote_is_fresh(quote(lt=pre), MON))                                        # after the open: today's book
        self.assertIn("last-trade time", S.stale_reason(quote(lt=None), MON))

    def test_walk_book_buy_and_sale(self):
        w = S.walk_book([(101.0, 10), (101.5, 30), (103.0, 100)], 30, limit=102.5)
        self.assertAlmostEqual(w["price"], round((10 * 101.0 + 20 * 101.5) / 30, 2))
        self.assertFalse(w["shortfall"])
        w = S.walk_book([(101.0, 10), (103.0, 100)], 30, limit=102.5)               # only 10 shares within the limit
        self.assertTrue(w["shortfall"])
        self.assertAlmostEqual(w["price"], round((10 * 101.0 + 20 * 102.5) / 30, 2))
        w = S.walk_book([(99.0, 5), (98.9, 5)], 20, side="SELL")
        self.assertTrue(w["shortfall"])
        self.assertAlmostEqual(w["price"], round((5 * 99.0 + 5 * 98.9 + 10 * 98.85) / 20, 2))

    def test_quote_parser_keeps_the_book(self):
        q = UQ.normalise_quote({"ohlc": {"open": 10}, "last_price": 10, "timestamp": TS, "last_trade_time": LT,
                                "depth": {"buy": [{"price": 9.95, "quantity": 7}, {"price": 0, "quantity": 0}],
                                          "sell": [{"price": 10.05, "quantity": 1}, {"price": 10.1, "quantity": 40}]}})
        self.assertEqual(q["asks"], [(10.05, 1.0), (10.1, 40.0)])
        self.assertEqual(q["bids"], [(9.95, 7.0)])
        self.assertEqual(q["ask"], 10.05)
        self.assertEqual(S.quote_time(q["last_trade_ts"]), pd.Timestamp("2026-12-07 09:15:20"))


class TestBuys(unittest.TestCase):
    def setUp(self):
        self.orders, self.pos = FakeCol(), FakeCol()
        self.orders.docs.append(order())

    def run_(self, q, now=NOW):
        return S.run_morning(self.orders, self.pos, {"AAA": q}, now, trading, exec_version=af.EXEC_VERSION)

    def test_gap_up_fills_at_the_real_ask(self):
        rep = self.run_(quote(open_=101.0, ask=101.1))
        p = self.pos.docs[0]
        self.assertEqual(p["entry_price"], 101.1)
        self.assertEqual(p["fill_model"], S.OPEN_FILL_MODEL)
        self.assertEqual(p["exec_version"], "3.0.0")
        self.assertAlmostEqual(p["fill_half_spread_bps"], (101.1 - 100.9) / (202.0) * 1e4)
        self.assertEqual(self.orders.docs[0]["status"], "FILLED")
        self.assertEqual(len(rep["filled"]), 1)

    def test_thin_best_level_walks_the_book(self):
        # the real 4 Dec book of one stock had a single share at the best ask
        self.run_(quote(open_=101.0, ask=101.1, asks=[(101.1, 1), (101.6, 20), (102.0, 100)]))
        p = self.pos.docs[0]
        self.assertAlmostEqual(p["entry_price"], round((1 * 101.1 + 20 * 101.6 + 29 * 102.0) / 50, 2))
        self.assertEqual(p["fill_best_ask"], 101.1)
        self.assertFalse(p["fill_depth_shortfall"])

    def test_opened_below_trigger_is_left_for_the_evening(self):
        rep = self.run_(quote(open_=99.0, bid=98.9, ask=99.1))
        self.assertEqual(self.pos.docs, [])
        self.assertEqual(self.orders.docs[0]["status"], "PLACED")
        self.assertIn("minute bars", rep["left"][0])

    def test_ask_above_limit_or_open_above_limit_expires(self):
        self.run_(quote(open_=102.0, ask=102.8))
        self.assertEqual(self.orders.docs[0]["status"], "EXPIRED")
        self.orders.docs[0]["status"] = "PLACED"
        self.run_(quote(open_=103.0, ask=103.1))
        self.assertIn("above the limit", self.orders.docs[0]["expired_reason"])

    def test_upper_circuit_no_sellers_expires(self):
        self.run_(quote(open_=105.0, ltp=105.0, ask=None, bid=105.0, asks=[], uc=105.0))
        self.assertEqual(self.orders.docs[0]["status"], "EXPIRED")
        self.assertEqual(self.pos.docs, [])

    def test_stale_quote_is_refused(self):
        rep = self.run_(quote(open_=101.0, ask=101.1, ts="2026-12-04T15:29:00+05:30"))
        self.assertEqual(self.pos.docs, [])
        self.assertEqual(self.orders.docs[0]["status"], "PLACED")
        self.assertIn("not taken today", rep["left"][0])

    def test_after_open_window_or_holiday_does_nothing(self):
        rep = self.run_(quote(), now=datetime(2026, 12, 7, 10, 5, tzinfo=IST))
        self.assertIn("open window", rep["skipped"])
        rep = S.run_morning(self.orders, self.pos, {"AAA": quote()}, datetime(2026, 12, 5, 9, 16, tzinfo=IST), trading)
        self.assertIn("trading day", rep["skipped"])
        self.assertEqual(self.pos.docs, [])

    def test_dry_run_writes_nothing(self):
        rep = S.run_morning(self.orders, self.pos, {"AAA": quote()}, NOW, trading, apply=False)
        self.assertEqual(len(rep["filled"]), 1)
        self.assertEqual(self.pos.docs, [])
        self.assertEqual(self.orders.docs[0]["status"], "PLACED")

    def test_second_start_changes_nothing(self):
        self.run_(quote())
        rep = self.run_(quote())
        self.assertEqual(len(self.pos.docs), 1)
        self.assertEqual(rep["filled"], [])

    def test_morning_buy_is_reported_in_the_evening(self):
        self.run_(quote())
        m = S.morning_records(self.pos, MON)
        self.assertIn("real ask at the open", m["filled"][0])


class TestSales(unittest.TestCase):
    def setUp(self):
        self.pos = FakeCol()
        # stop fired on Friday 4 Dec's close: the sale belongs to Monday's open
        self.pos.docs.append(dict(symbol="AAA", status="OPEN", entry_price=100.0, quantity=50, entry_date=datetime(2026, 11, 20, tzinfo=UTC),
                                  exit_pending=dict(decision_day=datetime(2026, 12, 4, tzinfo=UTC), decision_close=91.0, reason="Stop Loss",
                                                    deferred_days=0)))

    def run_(self, q, now=NOW):
        return S.run_morning(FakeCol(), self.pos, {"AAA": q}, now, trading, exec_version=af.EXEC_VERSION)

    def test_sale_at_the_real_bid(self):
        rep = self.run_(quote(open_=90.0, bid=89.9, ask=90.1, bids=[(89.9, 30), (89.8, 100)]))
        p = self.pos.docs[0]
        self.assertEqual(p["status"], "CLOSED")
        self.assertAlmostEqual(p["exit_price"], round((30 * 89.9 + 20 * 89.8) / 50, 2))
        self.assertEqual(p["exit_model"], S.OPEN_SALE_MODEL)
        self.assertEqual(p["exit_price_engine"], 91.0)
        self.assertIsNone(p["exit_pending"])
        self.assertAlmostEqual(p["pnl_pct"], (p["exit_price"] / 100.0 - 1) * 100)
        self.assertIn("real bid", rep["sold"][0])
        self.assertIn("real bid at the open", S.morning_records(self.pos, MON)["sold"][0])

    def test_lower_circuit_defers_to_the_next_session(self):
        rep = self.run_(quote(open_=86.45, ltp=86.45, bid=None, ask=86.45, bids=[], lc=86.45))
        p = self.pos.docs[0]
        self.assertEqual(p["status"], "OPEN")
        self.assertEqual(p["exit_pending"]["deferred_days"], 1)
        self.assertEqual(len(rep["deferred"]), 1)
        self.assertEqual(S.sale_target(p["exit_pending"], trading), date(2026, 12, 8))
        rep = self.run_(quote(open_=86.45, ltp=86.45, bid=None, ask=86.45, bids=[], lc=86.45))   # a second start the same morning
        self.assertEqual(self.pos.docs[0]["exit_pending"]["deferred_days"], 1)
        tue = str(int(pd.Timestamp("2026-12-08 09:15:30", tz="Asia/Kolkata").timestamp() * 1000))
        rep = self.run_(quote(open_=85.0, bid=84.9, ask=85.1, ts="2026-12-08T09:15:40+05:30", lt=tue), now=datetime(2026, 12, 8, 9, 16, tzinfo=IST))
        p = self.pos.docs[0]
        self.assertEqual(p["status"], "CLOSED")
        self.assertEqual(p["exit_deferred_days"], 1)

    def test_not_due_yet_is_not_sold(self):
        self.pos.docs[0]["exit_pending"]["decision_day"] = datetime(2026, 12, 7, tzinfo=UTC)     # fired on Monday's close: sold Tuesday
        rep = self.run_(quote(open_=90.0, bid=89.9, ask=90.1))
        self.assertEqual(self.pos.docs[0]["status"], "OPEN")
        self.assertEqual(rep["sold"], [])

    def test_stale_quote_leaves_the_sale_for_the_evening(self):
        rep = self.run_(quote(open_=90.0, bid=89.9, ask=90.1, ts="2026-12-04T15:29:00+05:30"))
        self.assertEqual(self.pos.docs[0]["status"], "OPEN")
        self.assertIn("not taken today", rep["left"][0])


def frame(rows):
    return pd.DataFrame([dict(DATE=pd.Timestamp(d), OPEN=o, HIGH=h, LOW=l, CLOSE=c, VOLUME=10000) for d, o, h, l, c in rows])


class TestEveningHandOff(unittest.TestCase):
    """The evening job marks the 09:15 sale, and falls back to the modelled open only when the morning sold nothing."""

    def setUp(self):
        self.pos = FakeCol()
        self.pos.docs.append(dict(symbol="AAA", status="OPEN", entry_price=100.0, quantity=50, entry_date=datetime(2026, 11, 20, tzinfo=UTC)))
        days = pd.bdate_range(end="2026-12-04", periods=30)
        self.rows = [(str(d.date()), 95.0, 96.0, 94.0, 95.0) for d in days[:-1]] + [("2026-12-04", 93.0, 93.5, 90.5, 91.0)]

    def test_alert_marks_the_pending_sale_once(self):
        r = dict(symbol="AAA", status="OPEN", alert=True, last_close=91.0, trailing=92.0)
        out = af.mark_pending_exits(self.pos, [r], {"AAA": frame(self.rows)})
        pend = self.pos.docs[0]["exit_pending"]
        self.assertEqual(pend["decision_day"], datetime(2026, 12, 4, tzinfo=UTC))
        self.assertEqual(pend["decision_close"], 91.0)
        self.assertEqual(S.sale_target(pend, trading), MON)
        self.assertEqual(len(out), 1)
        self.pos.docs[0]["exit_pending"]["deferred_days"] = 1
        af.mark_pending_exits(self.pos, [r], {"AAA": frame(self.rows)})
        self.assertEqual(self.pos.docs[0]["exit_pending"]["deferred_days"], 1)     # never overwritten

    def test_no_alert_no_mark_and_dry_run(self):
        af.mark_pending_exits(self.pos, [dict(symbol="AAA", status="OPEN", alert=False)], {"AAA": frame(self.rows)})
        self.assertNotIn("exit_pending", self.pos.docs[0])
        af.mark_pending_exits(self.pos, [dict(symbol="AAA", status="OPEN", alert=True, last_close=91.0)], {"AAA": frame(self.rows)}, apply=False)
        self.assertNotIn("exit_pending", self.pos.docs[0])

    def test_fallback_respects_a_morning_deferral(self):
        # morning of Mon 7 Dec saw a lower circuit (deferred 1); the evening fallback must not sell at Monday's open
        self.pos.docs[0]["exit_pending"] = dict(decision_day=datetime(2026, 12, 4, tzinfo=UTC), decision_close=91.0, deferred_days=1)
        r = dict(symbol="AAA", status="EXITED", exit_date=pd.Timestamp("2026-12-07"), exit_price=88.0, exit_reason="Stop Loss")
        c = {"AAA": frame(self.rows + [("2026-12-07", 88.0, 90.0, 86.5, 89.0)])}
        out = af.autoclose(self.pos, [r], c)
        self.assertEqual(self.pos.docs[0]["status"], "OPEN")
        self.assertEqual(len(out["waiting"]), 1)
        c = {"AAA": frame(self.rows + [("2026-12-07", 88.0, 90.0, 86.5, 89.0), ("2026-12-08", 87.0, 88.0, 86.0, 87.5)])}
        af.autoclose(self.pos, [r], c)
        p = self.pos.docs[0]
        self.assertEqual(p["status"], "CLOSED")
        self.assertEqual(str(pd.Timestamp(p["exit_date"]).date()), "2026-12-08")
        self.assertEqual(p["exit_deferred_days"], 1)
        self.assertIsNone(p["exit_pending"])


if __name__ == "__main__":
    unittest.main()
