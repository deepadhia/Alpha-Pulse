"""
The one evening Telegram report, written from the dashboard snapshot (core/report_snapshot.py) in plain language.

Replaces the three routine evening cards while TELEGRAM_MODE=paper.  Layout follows the owner's chosen style: stock name first, one fact per
line, blank line between stocks, no borders.  Pure function: build_report(snapshot, dashboard_url) -> str (Telegram HTML).
"""
from __future__ import annotations

import html
from typing import List, Optional

import pandas as pd

MAX_NEAR_ORDERS = 5
LIVE_CAPABLE = ("p_resting", "p_scanner")   # the only books that would place broker orders in live mode


def _rs(x) -> str:
    return "n/a" if x is None else f"₹{x:,.2f}"


def _pct(x, signed=True) -> str:
    if x is None:
        return "n/a"
    return f"{x:+.1f}%" if signed else f"{x:.1f}%"


def _day(d: Optional[str]) -> str:
    return pd.Timestamp(d).strftime("%d %b") if d else "n/a"


def _days(n) -> str:
    return "n/a" if n is None else f"{n} day{'s' if n != 1 else ''}"


def _title(s: dict) -> str:
    return f"{s['name']} ({s['variant']})"


def _position_lines(r: dict) -> List[str]:
    e = html.escape
    lines = [f"<b>{e(r['symbol'])}</b>  {('up' if (r['pnl_pct'] or 0) >= 0 else 'down')} {_pct(abs(r['pnl_pct']) if r['pnl_pct'] is not None else None, False)}"
             if r.get("pnl_pct") is not None else f"<b>{e(r['symbol'])}</b>  bought today, first price tomorrow"]
    lines.append(f"Bought {_day(r['entry_date'])} at {_rs(r['entry_price'])}, held {_days(r['days_held'])}")
    if r.get("price") is not None:
        lines.append(f"Last price {_rs(r['price'])} ({_day(r.get('price_date'))})")
    if r.get("stop") is not None:
        where = (f"locks in {_pct(r['stop_vs_entry_pct'])}" if (r.get("stop_vs_entry_pct") or 0) > 0
                 else f"{_pct(abs(r['stop_vs_entry_pct']) if r.get('stop_vs_entry_pct') is not None else None, False)} below entry")
        gap = f", {_pct(r['stop_gap_pct'], False)} below today's price" if r.get("stop_gap_pct") is not None else ""
        lines.append(f"Sell if it closes below {_rs(r['stop'])} ({where}{gap})")
    return lines


def build_report(snap: dict, dashboard_url: str = "") -> str:
    e = html.escape
    paper = snap.get("mode") != "live"
    as_of = snap["as_of"]
    out = [f"<b>AlphaPulse evening report: {pd.Timestamp(as_of).strftime('%a %d %b %Y')}</b>",
           "Paper test: no real money is used." if paper else "Live mode: orders below need placing at the broker."]

    # Problems first, so they are never missed.
    problems = [h for h in snap.get("health", []) if not h["ok"]]
    if problems or snap.get("warnings"):
        out += ["", "<b>⚠️ Needs attention</b>"]
        out += [f"{e(h['job'])}: {e(h['detail'])}" for h in problems]
        out += [e(w) for w in snap.get("warnings", [])]

    # What happened today.
    bought, sold_lines, missed = [], [], 0
    for s in snap["strategies"]:
        ls = s.get("last_session") or {}
        for f in ls.get("filled", []):
            bought.append(f"{e(f['symbol'])} at {_rs(f.get('price'))} ({e(s['name'])})")
        missed += len(ls.get("expired", []))
        for c in s["closed"]:
            if c.get("exit_date") == as_of:
                sold_lines.append(f"{e(c['symbol'])} {_pct(c['net_pct'])} after costs: {e(c['exit_reason'])} ({e(s['name'])})")
    out += ["", "<b>Today</b>"]
    out += [f"Bought: {b}" for b in bought] or ["Bought: nothing"]
    out += [f"Sold: {x}" for x in sold_lines] or ["Sold: nothing"]
    if missed:
        out.append(f"{missed} waiting buy order{'s' if missed != 1 else ''} did not trigger (price stayed below the buy level).")

    # Open positions, grouped by strategy.
    holding = [s for s in snap["strategies"] if s["open"]]
    out += ["", f"<b>Holding now: {snap['summary']['open']} stock{'s' if snap['summary']['open'] != 1 else ''}</b>"]
    if not holding:
        out.append("Nothing open.")
    for s in holding:
        out += ["", f"<i>{e(_title(s))}</i>" + ("" if s.get("active", True) else " · switched off, held to exit")]
        for r in s["open"]:
            out += [""] + _position_lines(r)

    # Orders waiting for the next session.
    order_books = [s for s in snap["strategies"] if s["orders"]]
    if order_books:
        nxt = order_books[0]["orders"][0].get("order_date")
        out += ["", f"<b>Waiting buy orders for {_day(nxt)}</b>", "They buy only if the price rises to the buy level."]
        for s in order_books:
            near = [o for o in s["orders"] if not o["far"]][:MAX_NEAR_ORDERS]
            far = [o for o in s["orders"] if o["far"]]
            out += ["", f"<i>{e(_title(s))}</i>"]
            for o in near:
                dist = f", {_pct(o['distance_pct'], False)} above today's close" if o.get("distance_pct") is not None else ""
                line = [f"<b>{e(o['symbol'])}</b>", f"Buy above {_rs(o['trigger'])} (pay at most {_rs(o['limit'])}){dist}"]
                if not paper and s["key"] in LIVE_CAPABLE:
                    line.append(f"Quantity {int(o['quantity']) if o.get('quantity') else 'n/a'}, stop-loss {_rs(o.get('stop'))}")
                out += [""] + line
            if far:
                names = ", ".join(e(o["symbol"]) for o in far)
                out += ["", f"{len(far)} more far away (over 10% above price): {names}"]

    # Scorecard.
    out += ["", f"<b>Results so far (closed trades, after {snap.get('friction_pct', 1.0):.0f}% costs)</b>"]
    off = [s for s in snap["strategies"] if not s.get("active", True)]
    for s in snap["strategies"]:
        st, v = s["stats"], s["verdict"]
        if not s.get("active", True) or (not st["closed"] and not st["open"]):
            continue
        if st["closed"]:
            res = f"{st['closed']} closed, {st['wins']} won, average {_pct(st['avg_net'])}"
        else:
            res = "no closed trades yet"
        out += ["", f"<b>{e(s['name'])}</b> ({e(s['variant'])})", res,
                f"Verdict after {v['needed']} closed trades: {v['have']} of {v['needed']} done"]
    if off:
        out += ["", "Switched off (no new trades; open ones run to their exit): " + ", ".join(e(s["name"] + (" (intraday alerts)" if s["key"] == "p_scanner" else "")) for s in off)]
    if dashboard_url:
        out += ["", f"Full details: {e(dashboard_url)}"]
    return "\n".join(out)
