# -*- coding: utf-8 -*-
"""
core/s3_open_exec.py -- the open-time BUY half of the Old-IPO Record-High Breakout (S3) paper book: real ask instead of a modelled price.

Run inside resting_morning_exec.py (09:15 IST, the same job and the same real quotes as policy P's resting orders), after P is done:
  * BUYS   An S3 order for today whose stock OPENS at or above its trigger fills against the real book: the visible sell levels are walked from the best
           ask up to the order's limit (Learning-Lab idea: an order larger than the best level does not all trade at the best price).  Opened above the
           limit / best ask above the limit / upper circuit with no sellers -> no fill.  Opened below the trigger -> left for the evening job, which prices
           the crossing minute from the 1-minute bars with THIS morning's measured spread (every quote taken here is audited).
  * SALES  are NOT done here since exec version 4.0.0 (2026-12-10): a stop sale is the next session's official open, recorded by the evening job
           (core/s3_autofill.autoclose) once the official close of the decision day is in the data.
  * A quote is used only when it is today's live book (snapshot today at or after 09:15, a trade today; core.resting_exec.stale_reason): otherwise the
    order is left for the evening job, which then uses the session's daily / minute data and the modelled spread, and says so.
Nothing here places a broker order.  Pure decisions are separate from the MongoDB / Upstox glue (`run_live`) so they are unit-tested without either.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

import pandas as pd

from core import resting_exec as X
from core import s3_store

IST = timezone(timedelta(hours=5, minutes=30))
OPEN_FILL_MODEL = "quote_ask_open"          # policy P's model names: the real visible book at the open


# ------------------------------------------------------------------------------------------------ pure helpers
# The session check and the book walk are policy P's (core/resting_exec.py, RESTING_VERSION 1.2.0): one implementation for both books.
quote_time = X.quote_time
stale_reason = X.stale_reason
walk_book = X.walk_book


def quote_day(ts) -> Optional[date]:
    t = quote_time(ts)
    return None if t is None else t.date()


def quote_is_fresh(quote: Optional[dict], day: date) -> bool:
    return stale_reason(quote, day) is None


def decide_buy(order: dict, quote: Optional[dict], now_ist: datetime) -> dict:
    """policy P's open-time buy rule: today's book only, best ask walked up to the limit."""
    return X.decide_entry_at_open(order, quote, now_ist)


# ------------------------------------------------------------------------------------------------ the run (collections injected)
def orders_for_day(orders_col, day: date) -> List[dict]:
    od = s3_store.to_utc_midnight(day)
    return [o for o in orders_col.find({"status": "PLACED"}) if s3_store.to_utc_midnight(o["order_date"]) == od]


def needed_symbols(orders_col, day: date) -> List[str]:
    return sorted({o["symbol"] for o in orders_for_day(orders_col, day)})


def run_morning(orders_col, positions_col, quotes: Dict[str, dict], now_ist: datetime, is_trading_day: Callable, apply: bool = True,
                exec_version: str = "") -> dict:
    """Settle today's S3 orders against the open-time quotes.  Returns human-readable lists; apply=False writes nothing."""
    now_ist = now_ist.astimezone(IST)
    day = now_ist.date()
    rep = dict(day=str(day), skipped=None, filled=[], expired=[], left=[])
    if not is_trading_day(day):
        rep["skipped"] = "not an NSE trading day"
        return rep
    if not X._in_open_window(now_ist):
        rep["skipped"] = "after the 09:45 IST open window: the evening job prices today from the session's data"
        return rep
    stamp = str(now_ist.replace(tzinfo=None, microsecond=0))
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
    """Today's S3 buys made at the open against the real book, as lines for the evening S3 message."""
    d = s3_store.to_utc_midnight(day)
    filled = []
    for p in positions_col.find({"fill_model": OPEN_FILL_MODEL}):
        if p.get("entry_date") is not None and s3_store.to_utc_midnight(p["entry_date"]) == d:
            filled.append(f"{p['symbol']}: BUY {int(p.get('quantity') or 0)} @ {float(p['entry_price']):.2f} (real ask at the open)")
    return dict(filled=filled)


def morning_lines(rep: dict) -> List[str]:
    out = []
    for key, title in (("filled", "S3 paper buys at the open"), ("expired", "S3 orders not filled"), ("left", "S3 left for the evening job")):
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
    syms = needed_symbols(s3_paper_orders_col, day) if default_is_trading_day(day) else []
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
