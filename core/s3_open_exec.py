# -*- coding: utf-8 -*-
"""
core/s3_open_exec.py -- the open-time half of the Old-IPO Record-High Breakout (S3) paper book: real bid / ask instead of modelled prices.

Run inside resting_morning_exec.py (09:15 IST, the same job and the same real quotes as policy P's resting orders), after P is done:
  * BUYS   An S3 order for today whose stock OPENS at or above its trigger fills against the real book: the visible sell levels are walked from the best
           ask up to the order's limit (Learning-Lab idea: an order larger than the best level does not all trade at the best price).  Opened above the
           limit / best ask above the limit / upper circuit with no sellers -> no fill.  Opened below the trigger -> left for the evening job, which prices
           the crossing minute from the 1-minute bars with THIS morning's measured spread (every quote taken here is audited).
  * SALES  An S3 holding whose close-based stop fired on the previous session (the evening job marked it `exit_pending`) is sold against the real bid
           side (walked down the visible levels).  Lower circuit with no bids defers the sale to the next session.
  * Quotes are refused when their timestamp is missing or from another day (Learning-Lab fail-closed rule): such an order or sale is left for the
    evening job, which then uses the session's daily / minute data and the modelled spread, and says so.
Nothing here places a broker order.  Pure decisions are separate from the MongoDB / Upstox glue (`run_live`) so they are unit-tested without either.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

import pandas as pd

from core import resting_exec as X
from core import s3_store
from core.realistic_friction import tick_down

IST = timezone(timedelta(hours=5, minutes=30))
OPEN_FILL_MODEL = "quote_book_open"         # walked the real visible book at the open
OPEN_SALE_MODEL = "quote_book_open"


# ------------------------------------------------------------------------------------------------ pure helpers
def quote_time(ts) -> Optional[pd.Timestamp]:
    """Naive IST time of an Upstox timestamp (ISO string or epoch s / ms, also as a digit string; naive strings are IST), else None."""
    if ts is None or ts == "":
        return None
    try:
        if isinstance(ts, (int, float)) or (isinstance(ts, str) and ts.strip().replace(".", "", 1).isdigit()):
            v = float(ts)
            t = pd.to_datetime(v, unit="ms" if v > 1e11 else "s", utc=True)
        else:
            t = pd.Timestamp(ts)
            if t.tzinfo is None:
                return t
        return t.tz_convert("Asia/Kolkata").tz_localize(None)
    except (TypeError, ValueError):
        return None


def quote_day(ts) -> Optional[date]:
    t = quote_time(ts)
    return None if t is None else t.date()


SESSION_OPEN = pd.Timedelta(hours=9, minutes=15)


def stale_reason(quote: Optional[dict], day: date) -> Optional[str]:
    """
    None when the book is today's live book, else why not (fail closed).  Two checks: the snapshot was taken today, and the stock has TRADED in today's
    session since 09:15 (`last_trade_ts`).  The snapshot time alone proves nothing: Upstox stamps a Saturday quote with Saturday's time while the book
    is Friday's closing book (checked 2026-12-05); a pre-open or holiday book is caught the same way.  No trade yet = left for the evening job.
    """
    if not quote:
        return "no quote"
    if quote_day(quote.get("ts")) != day:
        return f"quote not taken today (timestamp {quote.get('ts')!r})"
    lt = quote_time(quote.get("last_trade_ts"))
    if lt is None:
        return "quote has no last-trade time: cannot prove it is today's book"
    if lt.date() != day or lt - pd.Timestamp(day) < SESSION_OPEN:
        return f"no trade in today's session yet (last trade {lt})"
    return None


def quote_is_fresh(quote: Optional[dict], day: date) -> bool:
    return stale_reason(quote, day) is None


def walk_book(levels: List[Tuple[float, float]], qty: float, limit: Optional[float] = None, side: str = "BUY") -> dict:
    """
    Price `qty` shares against the visible levels (best first).  BUY stops at `limit`.  Returns dict(price (average), shown (shares visible within the
    limit), shortfall (bool)).  When the visible book holds fewer shares than the order, the rest is priced at the worst price the order could get:
    the limit for a buy, one tick below the last visible bid for a sale (a cautious bound, flagged as `shortfall`).  price None when nothing is usable.
    """
    qty = float(qty)
    usable = [(float(p), float(q)) for p, q in levels if p > 0 and q > 0 and (limit is None or side != "BUY" or p <= limit)]
    if qty <= 0 or not usable:
        return dict(price=None, shown=0.0, shortfall=qty > 0)
    left, cost = qty, 0.0
    for p, q in usable:
        take = min(left, q)
        cost += take * p
        left -= take
        if left <= 0:
            break
    shown = sum(q for _, q in usable)
    if left > 0:
        if side == "BUY":
            worst = float(limit) if limit is not None else usable[-1][0]
        else:
            worst = max(tick_down(usable[-1][0] - 0.05), 0.05)
        cost += left * worst
    return dict(price=round(cost / qty, 2), shown=shown, shortfall=left > 0)


def decide_buy(order: dict, quote: Optional[dict], now_ist: datetime) -> dict:
    """policy P's open-time rule (core.resting_exec.decide_entry_at_open) plus the freshness check and the walk of the visible sell side."""
    day = now_ist.astimezone(IST).date()
    why = stale_reason(quote, day) if quote else None
    if why:
        return dict(action="WAIT", price=None, reason=f"{why}: left for the evening job", model=None, half_spread_bps=None)
    d = X.decide_entry_at_open(order, quote, now_ist)
    if d["action"] != "FILL":
        return d
    qty = float(order.get("quantity") or 1)
    w = walk_book(quote.get("asks") or [(quote["ask"], quote.get("ask_qty") or qty)], qty, float(order["limit"]), "BUY")
    if w["price"] is None:
        return dict(d, action="EXPIRE", price=None, reason="no sellers within the limit")
    reason = d["reason"] + (f"; {int(qty)} shares walked the book (avg {w['price']:.2f})" if w["price"] != d["price"] else "")
    if w["shortfall"]:
        reason += f"; only {int(w['shown'])} shares visible within the limit, rest priced at the limit"
    return dict(d, price=w["price"], reason=reason, model=OPEN_FILL_MODEL, best_ask=d["price"], ask_qty=quote.get("ask_qty"), depth_shortfall=w["shortfall"])


def decide_sale(qty: float, quote: Optional[dict], now_ist: datetime) -> dict:
    """policy P's open-time sale rule (best bid; lower circuit defers) plus the freshness check and the walk of the visible buy side."""
    day = now_ist.astimezone(IST).date()
    why = stale_reason(quote, day) if quote else None
    if why:
        return dict(action="WAIT", price=None, reason=f"{why}: left for the evening job", model=None, half_spread_bps=None)
    d = X.decide_exit_at_open(quote, now_ist)
    if d["action"] != "SELL":
        return d
    w = walk_book(quote.get("bids") or [(quote["bid"], quote.get("bid_qty") or qty)], qty, None, "SELL")
    reason = "sold at the best bid after the open" + (f"; {int(qty)} shares walked the book (avg {w['price']:.2f})" if w["price"] != d["price"] else "")
    if w["shortfall"]:
        reason += f"; only {int(w['shown'])} shares visible, rest priced one tick under the last bid"
    return dict(d, price=w["price"], reason=reason, model=OPEN_SALE_MODEL, best_bid=d["price"], bid_qty=quote.get("bid_qty"), depth_shortfall=w["shortfall"])


def _day(x) -> Optional[date]:
    if x is None:
        return None
    t = pd.Timestamp(x)
    return (t.tz_convert("UTC") if t.tzinfo else t).date()


def sale_target(pending: dict, is_trading_day: Callable) -> Optional[date]:
    """The session the pending sale belongs to: the first trading day after the stop fired, later by one per deferral."""
    from core.resting_jobs import target_sale_day
    dd = _day(pending.get("decision_day"))
    return None if dd is None else target_sale_day(dd, int(pending.get("deferred_days") or 0), is_trading_day)


# ------------------------------------------------------------------------------------------------ the run (collections injected)
def orders_for_day(orders_col, day: date) -> List[dict]:
    od = s3_store.to_utc_midnight(day)
    return [o for o in orders_col.find({"status": "PLACED"}) if s3_store.to_utc_midnight(o["order_date"]) == od]


def sales_due(positions_col, day: date, is_trading_day: Callable) -> List[dict]:
    out = []
    for p in positions_col.find({"status": "OPEN"}):
        pend = p.get("exit_pending")
        if pend and sale_target(pend, is_trading_day) == day:
            out.append(p)
    return out


def needed_symbols(orders_col, positions_col, day: date, is_trading_day: Callable) -> List[str]:
    return sorted({o["symbol"] for o in orders_for_day(orders_col, day)} | {p["symbol"] for p in sales_due(positions_col, day, is_trading_day)})


def run_morning(orders_col, positions_col, quotes: Dict[str, dict], now_ist: datetime, is_trading_day: Callable, apply: bool = True,
                exec_version: str = "") -> dict:
    """Settle today's S3 orders and due sales against the open-time quotes.  Returns human-readable lists; apply=False writes nothing."""
    now_ist = now_ist.astimezone(IST)
    day = now_ist.date()
    rep = dict(day=str(day), skipped=None, filled=[], expired=[], left=[], sold=[], deferred=[])
    if not is_trading_day(day):
        rep["skipped"] = "not an NSE trading day"
        return rep
    if not X._in_open_window(now_ist):
        rep["skipped"] = "after the 09:45 IST open window: the evening job prices today from the session's data"
        return rep
    stamp = str(now_ist.replace(tzinfo=None, microsecond=0))
    for p in sales_due(positions_col, day, is_trading_day):
        sym, pend = p["symbol"], p["exit_pending"]
        qty = float(p.get("quantity") or 1)
        d = decide_sale(qty, quotes.get(sym), now_ist)
        if d["action"] == "SELL":
            pnl = (d["price"] / float(p["entry_price"]) - 1.0) * 100.0
            if apply:
                s3_store.close_position(positions_col, sym, day, d["price"], str(pend.get("reason") or "Stop Loss"))
                positions_col.update_one({"symbol": sym, "entry_date": p["entry_date"], "status": "CLOSED"}, {"$set": dict(
                    exit_model=d["model"], exit_reason_detail=d["reason"], exit_half_spread_bps=d.get("half_spread_bps"), exit_best_bid=d.get("best_bid"),
                    exit_bid_qty=d.get("bid_qty"), exit_depth_shortfall=d.get("depth_shortfall"), exit_time=stamp,
                    exit_price_engine=pend.get("decision_close"), exit_deferred_days=int(pend.get("deferred_days") or 0), exit_exec_version=exec_version,
                    exit_pending=None)})
            rep["sold"].append(f"{sym}: SELL {int(qty)} @ {d['price']:.2f} (real bid at the open; P&L {pnl:+.1f}%)")
        elif d["action"] == "DEFER":
            if apply:
                positions_col.update_one({"symbol": sym, "status": "OPEN"},
                                         {"$set": {"exit_pending": dict(pend, deferred_days=int(pend.get("deferred_days") or 0) + 1)}})
            rep["deferred"].append(f"{sym}: {d['reason']}")
        else:
            rep["left"].append(f"{sym} sale: {d['reason']}")
    for o in orders_for_day(orders_col, day):
        sym = o["symbol"]
        d = decide_buy(o, quotes.get(sym), now_ist)
        if d["action"] == "FILL":
            qty = int(o.get("quantity") or 0)
            if apply:
                try:
                    s3_store.open_position(positions_col, orders_col, sym, day, d["price"], qty or None, extra=dict(
                        auto_filled=True, exec_version=exec_version, fill_model=d["model"], fill_reason=d["reason"],
                        fill_half_spread_bps=d.get("half_spread_bps"), fill_best_ask=d.get("best_ask"), fill_ask_qty=d.get("ask_qty"),
                        fill_depth_shortfall=d.get("depth_shortfall"), fill_time=stamp,
                        fill_vs_trigger_pct=round((d["price"] / float(o["trigger"]) - 1.0) * 100.0, 3)))
                except ValueError as e:            # e.g. a position in the symbol is already open: not a fill
                    orders_col.update_one({"order_date": o["order_date"], "symbol": sym},
                                          {"$set": {"status": "EXPIRED", "expired_reason": f"not filled: {e}", "updated_at": datetime.now(timezone.utc)}})
                    rep["expired"].append(f"{sym}: not filled ({e})")
                    continue
            rep["filled"].append(f"{sym}: BUY {qty} @ {d['price']:.2f} ({d['reason']})")
        elif d["action"] == "EXPIRE":
            if apply:
                orders_col.update_one({"order_date": o["order_date"], "symbol": sym},
                                      {"$set": {"status": "EXPIRED", "expired_reason": d["reason"], "expired_model": d.get("model"),
                                                "expired_half_spread_bps": d.get("half_spread_bps"), "updated_at": datetime.now(timezone.utc)}})
            rep["expired"].append(f"{sym}: {d['reason']}")
        else:
            rep["left"].append(f"{sym} buy: {d['reason']}")
    return rep


def morning_records(positions_col, day) -> dict:
    """Today's S3 buys and sales made at the open against the real book, as lines for the evening S3 message."""
    d = s3_store.to_utc_midnight(day)
    filled, sold = [], []
    for p in positions_col.find({"fill_model": OPEN_FILL_MODEL}):
        if p.get("entry_date") is not None and s3_store.to_utc_midnight(p["entry_date"]) == d:
            filled.append(f"{p['symbol']}: BUY {int(p.get('quantity') or 0)} @ {float(p['entry_price']):.2f} (real ask at the open)")
    for p in positions_col.find({"exit_model": OPEN_SALE_MODEL}):
        if p.get("exit_date") is not None and s3_store.to_utc_midnight(p["exit_date"]) == d:
            sold.append(f"{p['symbol']}: SELL {int(p.get('quantity') or 0)} @ {float(p['exit_price']):.2f} (real bid at the open; "
                        f"P&L {float(p.get('pnl_pct') or 0.0):+.1f}%)")
    return dict(filled=filled, sold=sold)


def morning_lines(rep: dict) -> List[str]:
    out = []
    for key, title in (("filled", "S3 paper buys at the open"), ("sold", "S3 paper sales at the open"), ("expired", "S3 orders not filled"),
                       ("deferred", "S3 sales deferred"), ("left", "S3 left for the evening job")):
        if rep.get(key):
            out.append(f"{title}:")
            out += [f"  • {x}" for x in rep[key]]
    return out


# ------------------------------------------------------------------------------------------------ live glue
def run_live(now_ist: datetime, dry_run: bool = False) -> dict:
    """MongoDB + Upstox: fetch today's quotes for S3, audit them (the measured spread the evening job uses), settle.  Raises on quote / DB errors."""
    import os
    from core import upstox_quotes as UQ
    from core import s3_autofill
    from core.resting_runtime import audit_quote
    from core.trade_guard import default_is_trading_day
    from db import get_instrument_key_mapping, s3_paper_orders_col, s3_paper_positions_col
    if s3_paper_orders_col is None or s3_paper_positions_col is None:
        raise SystemExit("MongoDB is not connected")
    day = now_ist.astimezone(IST).date()
    syms = needed_symbols(s3_paper_orders_col, s3_paper_positions_col, day, default_is_trading_day) if default_is_trading_day(day) else []
    quotes = {}
    if syms and X._in_open_window(now_ist):
        mapping = get_instrument_key_mapping()
        quotes = UQ.fetch_quotes({s: mapping.get(s) for s in syms if mapping.get(s)}, os.getenv("UPSTOX_ACCESS_TOKEN"))
        if not dry_run:
            for s, q in quotes.items():
                audit_quote(s, q, day, now_ist)
    rep = run_morning(s3_paper_orders_col, s3_paper_positions_col, quotes, now_ist, default_is_trading_day, apply=not dry_run,
                      exec_version=s3_autofill.EXEC_VERSION)
    rep["quotes"] = len(quotes)
    rep["symbols"] = syms
    return rep
