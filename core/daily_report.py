"""
The one evening Telegram report, written from the dashboard snapshot (core/report_snapshot.py) in plain language.

Replaces the three routine evening cards while TELEGRAM_MODE=paper.  Layout (redesigned 2026-12-10 after the owner found the first version
confusing): a five-line summary first, then what happened today, what is held, the buy orders for tomorrow and the results.  Every stock is
three lines (name and gain, what it cost and what it is now, the exit price and what happens if it is hit); no strategy jargon is repeated per
stock.  A sold stock that is still waiting for its final price is named under "Sold", never left to vanish from the list.
Pure function: build_report(snapshot, dashboard_url) -> str (Telegram HTML).
"""
from __future__ import annotations

import html
from typing import List, Optional

import pandas as pd

MAX_NEAR_ORDERS = 5
CLOSE_TO_EXIT_PCT = 3.0                     # a holding closer than this to its exit price gets a warning mark
LIVE_CAPABLE = ("p_resting", "p_scanner")   # the only books that would place broker orders in live mode

# Short plain headings; the long names in report_snapshot.STRATEGIES stay for the dashboard.
HEADINGS = {
    "p_resting": "Main strategy: IPO listing-high breakout",
    "p_scanner": "IPO listing-high breakout, intraday alerts",
    "s3": "Test strategy: old-IPO record-high breakout",
    "shelf": "Shelf breakout",
    "range": "Sideways-range breakout",
    "hourly": "Hourly watchlist breakout",
}


def _rs(x) -> str:
    return "n/a" if x is None else f"₹{x:,.2f}"


def _pct(x, signed=True) -> str:
    if x is None:
        return "n/a"
    return f"{x:+.1f}%" if signed else f"{x:.1f}%"


def _day(d: Optional[str]) -> str:
    return pd.Timestamp(d).strftime("%d %b") if d else "n/a"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _heading(s: dict) -> str:
    return HEADINGS.get(s["key"], s["name"])


def _position_lines(r: dict) -> List[str]:
    """Three lines: name and gain; bought/now; exit price and what happens if it is hit."""
    e = html.escape
    pnl = r.get("pnl_pct")
    if pnl is None:
        return [f"⚪ <b>{e(r['symbol'])}</b>  bought today", f"Bought at {_rs(r['entry_price'])}; first price tomorrow"]
    mark = "🟢" if pnl >= 0 else "🔴"
    lines = [f"{mark} <b>{e(r['symbol'])}</b>  {_pct(pnl)}"]
    now = f", now {_rs(r['price'])}" if r.get("price") is not None else ""
    days = f" (held {r['days_held']} day{'s' if r['days_held'] != 1 else ''})" if r.get("days_held") is not None else ""
    lines.append(f"Bought {_day(r['entry_date'])} at {_rs(r['entry_price'])}{now}{days}")
    if r.get("stop") is not None:
        vs_entry, gap = r.get("stop_vs_entry_pct"), r.get("stop_gap_pct")
        away = f" · {_pct(gap, False)} below now" if gap is not None else ""
        if vs_entry is None:
            outcome = ""
        elif vs_entry > 0:
            outcome = f" · still {_pct(vs_entry)} profit if hit"
        else:
            outcome = f" · {_pct(abs(vs_entry), False)} loss if hit"
        warn = " ⚠️ close" if gap is not None and gap < CLOSE_TO_EXIT_PCT else ""
        lines.append(f"Exit if it closes below {_rs(r['stop'])}{away}{outcome}{warn}")
    return lines


def _summary(snap: dict, bought: list, sold: list) -> List[str]:
    e = html.escape
    rows = [r for s in snap["strategies"] for r in s["open"]]
    priced = [r for r in rows if r.get("pnl_pct") is not None]
    up = sum(1 for r in priced if r["pnl_pct"] >= 0)
    out = ["<b>Summary</b>"]
    out.append("• Today: " + (f"bought {len(bought)}" if bought else "bought nothing") + ", " + (f"sold {len(sold)}" if sold else "sold nothing") + ".")
    if rows:
        line = f"• Holding {_plural(len(rows), 'stock')}"
        if priced:
            line += f": {up} up, {len(priced) - up} down"
        out.append(line + ".")
        gaps = [r for r in rows if r.get("stop_gap_pct") is not None]
        if gaps:
            c = min(gaps, key=lambda r: r["stop_gap_pct"])
            out.append(f"• Closest to its exit price: {e(c['symbol'])} ({_pct(c['stop_gap_pct'], False)} away).")
    else:
        out.append("• Holding nothing.")
    near, far, total = [], 0, 0
    for s in snap["strategies"]:
        for o in s["orders"]:
            total += 1
            if o["far"]:
                far += 1
            else:
                near.append(o)
    if near:
        names = ", ".join(f"{e(o['symbol'])} (needs {_pct(o['distance_pct'])})" if o.get("distance_pct") is not None else e(o["symbol"])
                          for o in near[:MAX_NEAR_ORDERS])
        out.append(f"• Tomorrow: {_plural(len(near), 'buy order')} within reach: {names}.")
    elif total:
        out.append(f"• Tomorrow: no buy order is close to triggering ({total} waiting, all far away).")
    else:
        out.append("• Tomorrow: no buy orders.")
    return out


def issues(snap: dict) -> List[str]:
    """Plain-language problems in the snapshot: a daily job that did not run or deliver, stale prices, anything in snap['warnings']."""
    e = html.escape
    return [f"{e(h['job'])}: {e(h['detail'])}" for h in snap.get("health", []) if not h["ok"]] + [e(w) for w in snap.get("warnings", [])]


def build_alert(snap: dict, dashboard_url: str = "") -> Optional[str]:
    """The short daily message: only when something is wrong, otherwise None (the owner reads the weekly and monthly reviews)."""
    found = issues(snap)
    if not found:
        return None
    out = [f"<b>⚠️ AlphaPulse needs attention</b>", f"{pd.Timestamp(snap['as_of']).strftime('%a %d %b %Y')}", ""]
    out += [f"• {x}" for x in found]
    if dashboard_url:
        out += ["", f"Details: {html.escape(dashboard_url)}"]
    return chr(10).join(out)


def build_report(snap: dict, dashboard_url: str = "") -> str:
    e = html.escape
    paper = snap.get("mode") != "live"
    as_of = snap["as_of"]
    out = [f"<b>AlphaPulse evening report</b>", f"{pd.Timestamp(as_of).strftime('%a %d %b %Y')} · " +
           ("paper test, no real money is used" if paper else "LIVE mode: orders below need placing at the broker")]

    # Problems first, so they are never missed.
    problems = [h for h in snap.get("health", []) if not h["ok"]]
    if problems or snap.get("warnings"):
        out += ["", "<b>⚠️ Needs attention</b>"]
        out += [f"• {e(h['job'])}: {e(h['detail'])}" for h in problems]
        out += [f"• {e(w)}" for w in snap.get("warnings", [])]

    # What happened today.
    bought, sold, missed = [], [], 0
    for s in snap["strategies"]:
        ls = s.get("last_session") or {}
        for f in ls.get("filled", []):
            bought.append(f"{e(f['symbol'])} at {_rs(f.get('price'))} ({e(_heading(s))})")
        missed += len(ls.get("expired", []))
        for c in s["closed"]:
            if c.get("exit_date") == as_of:
                sold.append(f"{e(c['symbol'])} {_pct(c['net_pct'])} after costs, {e(c['exit_reason'].lower())} ({e(_heading(s))})")
        for c in s.get("sold_unsettled", []):
            gain = f" about {_pct(c['net_pct'])} after costs" if c.get("net_pct") is not None else ""
            why = "" if c.get("exit_reason") in (None, "", "Not recorded") else f", {e(c['exit_reason'].lower())}"
            sold.append(f"{e(c['symbol'])}{gain}{why} ({e(_heading(s))}); final price is confirmed at the next open")

    out += [""] + _summary(snap, bought, sold)

    out += ["", "<b>Today</b>"]
    out += [f"Bought: {b}" for b in bought] or ["Bought: nothing"]
    out += [f"Sold: {x}" for x in sold] or ["Sold: nothing"]
    if missed:
        out.append(f"{_plural(missed, 'buy order')} did not fill (the price never reached the buy price).")

    # Open positions, grouped by strategy.
    holding = [s for s in snap["strategies"] if s["open"]]
    out += ["", f"<b>What you hold ({snap['summary']['open']})</b>"]
    if not holding:
        out.append("Nothing open.")
    else:
        out.append("Exit = if the stock closes below that price, it is sold at the next morning's open.")
    for s in holding:
        tag = "" if s.get("active", True) else " (switched off: no new buys, held until its exit)"
        out += ["", f"<i>{e(_heading(s))}{tag}</i>"]
        for r in s["open"]:
            out += [""] + _position_lines(r)

    # Orders waiting for the next session.
    order_books = [s for s in snap["strategies"] if s["orders"]]
    if order_books:
        nxt = order_books[0]["orders"][0].get("order_date")
        out += ["", f"<b>Buy orders for {_day(nxt)}</b>", "Each one buys only if the price rises to its buy price; otherwise nothing happens."]
        for s in order_books:
            near = [o for o in s["orders"] if not o["far"]][:MAX_NEAR_ORDERS]
            far = [o for o in s["orders"] if o["far"]]
            out += ["", f"<i>{e(_heading(s))}</i>"]
            for o in near:
                line = [f"<b>{e(o['symbol'])}</b>", f"Buys if it trades above {_rs(o['trigger'])} (pays at most {_rs(o['limit'])})"]
                if o.get("last_close") is not None and o.get("distance_pct") is not None:
                    line.append(f"Last close {_rs(o['last_close'])}, needs a rise of {_pct(o['distance_pct'], False)}")
                if not paper and s["key"] in LIVE_CAPABLE:
                    line.append(f"Quantity {int(o['quantity']) if o.get('quantity') else 'n/a'}, stop-loss {_rs(o.get('stop'))}")
                out += [""] + line
            if far:
                out += ["", f"Far away (would need a rise of more than 10%): " + ", ".join(e(o["symbol"]) for o in far)]

    # Scorecard.
    out += ["", f"<b>Results of finished trades (after {snap.get('friction_pct', 1.0):.0f}% costs)</b>"]
    off = [s for s in snap["strategies"] if not s.get("active", True)]
    for s in snap["strategies"]:
        st, v = s["stats"], s["verdict"]
        if not s.get("active", True) or (not st["closed"] and not st["open"]):
            continue
        if st["closed"]:
            res = f"{_plural(st['closed'], 'trade')} finished: {st['wins']} made money, average {_pct(st['avg_net'])} per trade."
        else:
            res = "No trade finished yet."
        judge = "Enough trades to judge." if v["ready"] else f"Too early to judge: needs {v['needed']} finished trades, has {v['have']}."
        out += ["", f"<b>{e(_heading(s))}</b>", res, judge]
    if off:
        out += ["", "Switched off (no new buys): " + ", ".join(e(_heading(s)) for s in off)]
    if dashboard_url:
        out += ["", f"Full details: {e(dashboard_url)}"]
    return "\n".join(out)
