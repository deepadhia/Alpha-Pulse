"""
core/period_review.py -- the weekly and monthly Telegram reviews, written from the same snapshot as the evening report and the dashboard
(core/report_snapshot.py), so all three always agree.

Rules (AGENTS.md sections 2 and 10):
  * results are NEVER pooled across strategies (different rules and fill models): every strategy has its own block;
  * every result is net of the snapshot's friction (1% per trade) and labelled paper;
  * profit factor is shown closed-only and including open trades (weekly), plus excluding the top 3 trades (monthly);
  * no verdict wording until a strategy reaches its pre-registered number of closed trades (profit factor is shown only then, three ways);
  * when a strategy holds trades from more than one version, the split is shown.
Compact on purpose (owner, 2026-12-10: "verbose messages are not needed"): one short block per strategy, activity lines only when something happened.
Pure functions: no database, no network.
"""
from __future__ import annotations

import html
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

import pandas as pd

from core.report_snapshot import profit_factor


# ------------------------------------------------------------------------------------------------ periods
def week_bounds(as_of: str) -> Tuple[str, str]:
    """Monday of the week of `as_of` (the last completed session) to `as_of`."""
    d = pd.Timestamp(as_of).date()
    return str(d - timedelta(days=d.weekday())), str(d)


def month_bounds(month: str) -> Tuple[str, str]:
    """'YYYY-MM' -> first and last calendar day."""
    first = pd.Timestamp(f"{month}-01").date()
    nxt = (pd.Timestamp(first) + pd.offsets.MonthBegin(1)).date()
    return str(first), str(nxt - timedelta(days=1))


def previous_month(today: date) -> str:
    first = today.replace(day=1)
    return (first - timedelta(days=1)).strftime("%Y-%m")


# ------------------------------------------------------------------------------------------------ formatting
def _pct(x, signed=True) -> str:
    if x is None:
        return "n/a"
    return f"{x:+.1f}%" if signed else f"{x:.1f}%"


def _pf(x, no_losses=False) -> str:
    if no_losses:
        return "no losses yet"
    return "n/a" if x is None else f"{x:.2f}"


def _day(d: Optional[str]) -> str:
    return pd.Timestamp(d).strftime("%d %b") if d else "n/a"


def _span(start: str, end: str) -> str:
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    return f"{a.strftime('%d %b')} to {b.strftime('%d %b %Y')}"


def _in(d: Optional[str], start: str, end: str) -> bool:
    return bool(d) and start <= d <= end


def pf_ex_top(net: List[float], k: int = 3) -> Optional[float]:
    """Profit factor without the k best trades (None when fewer than k + 1 closed trades)."""
    if len(net) <= k:
        return None
    pf = profit_factor(sorted(net)[:-k])
    return None if pf is None or pf == float("inf") else round(pf, 2)


def version_split(s: dict) -> Optional[str]:
    """'1.1.0: 1 closed, 2 open · 1.2.0: 0 closed, 1 open' when the strategy holds more than one version, else None."""
    counts: Dict[str, List[int]] = {}
    for r in s.get("closed", []):
        counts.setdefault(str(r.get("version") or "unversioned"), [0, 0])[0] += 1
    for r in s.get("open", []):
        counts.setdefault(str(r.get("version") or "unversioned"), [0, 0])[1] += 1
    if len(counts) < 2:
        return None
    return " · ".join(f"{v}: {c} closed, {o} open" for v, (c, o) in sorted(counts.items()))


# ------------------------------------------------------------------------------------------------ blocks
SHORT = {"p_resting": ("Main", "IPO listing-high"), "p_scanner": ("Intraday alerts", "IPO listing-high"), "s3": ("Test", "old-IPO record-high"),
         "shelf": ("Shelf", "breakout"), "range": ("Range", "breakout"), "hourly": ("Hourly", "watchlist")}


def _short(s: dict) -> str:
    return SHORT.get(s.get("key"), (s.get("name", "?"), ""))[0]


SHOW_SWITCHED_OFF = False        # owner, 2026-12-10: shelf, range and intraday-alert books are not wanted in the weekly or monthly message
MAX_CLOSED_LISTED = 10          # newest first; older ones are counted, not listed


def _mark(pnl) -> str:
    return "⚪" if pnl is None else ("🟢" if pnl >= 0 else "🔴")


def _holding_lines(r: dict, new: bool) -> List[str]:
    """Two lines per holding: name and gain; when it was bought, at what price, and the latest price."""
    e = html.escape
    pnl = r.get("pnl_pct")
    price = f"₹{r['entry_price']:,.2f}" if r.get("entry_price") else "n/a"
    now = f" · now ₹{r['price']:,.2f}" if r.get("price") else ""
    return [f"{_mark(pnl)} <b>{e(r['symbol'])}</b>  {_pct(pnl) if pnl is not None else 'no price yet'}",
            f"Bought {_day(r.get('entry_date'))} at {price}{now}" + (" · new" if new else "")]


def _closed_lines(r: dict, in_period: bool, word: str, pending: bool = False) -> List[str]:
    """Two lines per closed trade: name and result after costs; the dates and why it was sold."""
    e = html.escape
    net = r.get("net_pct")
    gain = "price pending" if net is None else _pct(net) + (" so far (final price pending)" if pending else "")
    why = "" if r.get("exit_reason") in (None, "", "Not recorded") else f" · {e(r['exit_reason'].lower())}"
    sold = _day(r.get("exit_date")) if r.get("exit_date") else "sold"
    return [f"{_mark(net)} <b>{e(r['symbol'])}</b>  {gain}",
            f"{_day(r.get('entry_date'))} to {sold}{why}" + (f" · this {word}" if in_period else "")]


def _strategy_block(s: dict, start: str, end: str, monthly: bool, word: str, off: bool = False) -> List[str]:
    """One strategy: a heading, then one line per holding, then one line per closed trade (newest first)."""
    e = html.escape
    st = s["stats"]
    name, what = SHORT.get(s.get("key"), (s.get("name", "?"), ""))
    title = f"<b>{e(name)}</b>" + (f" ({e(what)})" if what else "") + (" · off, no new buys" if off else "")
    opened = list(s.get("open", []))
    # A sale whose final price is not confirmed yet (strategy["sold_unsettled"]) is listed, never counted in totals or results.
    waiting = [r for r in s.get("sold_unsettled", [])]
    closed = sorted(s.get("closed", []), key=lambda r: (r.get("exit_date") or "", r["symbol"]), reverse=True)
    if off and not opened and not any(_in(r.get("exit_date"), start, end) for r in closed) and not waiting:
        return []                                       # nothing to say about an empty, quiet switched-off book
    out = ["", title]

    if opened:
        avg = f", avg {_pct(st['open_avg'])} before costs" if st.get("open_avg") is not None else ""
        if st.get("open_unpriced"):
            avg += f", {st['open_unpriced']} too new to price"
        out += ["", f"Holding {len(opened)}{avg}"]
        for r in opened:
            out += [""] + _holding_lines(r, _in(r.get("entry_date"), start, end))

    v = s.get("verdict") or {}
    rows = [(r, _in(r.get("exit_date"), start, end)) for r in closed]
    if off:
        rows = [(r, f) for r, f in rows if f]           # a switched-off book lists only this period's sales
    if rows or waiting:
        if off:
            head = f"Sold this {word}"
        elif st.get("closed"):
            head = f"Closed {st['closed']} of {v.get('needed')} needed, {st['wins']} won, avg {_pct(st.get('avg_net'))} after costs"
        else:
            head = f"Closed 0 of {v.get('needed')} needed"
        out += ["", head]
        for r, f in rows[:MAX_CLOSED_LISTED]:
            out += [""] + _closed_lines(r, f and not off, word)
        if len(rows) > MAX_CLOSED_LISTED:
            out += ["", f"...and {len(rows) - MAX_CLOSED_LISTED} earlier"]
        for r in waiting:
            out += [""] + _closed_lines(r, _in(r.get("exit_date"), start, end) and not off, word, pending=True)
        if v.get("ready") and not off:
            net_all = [r["net_pct"] for r in closed if r.get("net_pct") is not None]
            ex = pf_ex_top(net_all)
            out.append(f"Profit factor {_pf(st.get('pf_closed'), st.get('pf_closed_no_losses'))} closed, {_pf(st.get('pf_with_open'))} with open"
                       + (f", {_pf(ex)} without best 3" if ex is not None else ""))
    elif not off:
        out += ["", f"Closed 0 of {v.get('needed')} needed"]
    split = version_split(s)
    if split and not off:
        out += ["", f"Versions: {e(split)}"]
    return out


def data_check_summary(audit: Optional[dict]) -> Optional[dict]:
    """The latest weekly data audit (system_audits) reduced to what the review shows.  PERFORMANCE_GATE findings are left out: they pool
    every closed record into one win rate, which this review replaces with per-strategy results."""
    if not audit:
        return None
    f = [x for x in (audit.get("findings") or []) if x.get("section") != "PERFORMANCE_GATE"]
    errors = [x.get("message", "") for x in f if x.get("level") == "ERROR"]
    warns = [x.get("message", "") for x in f if x.get("level") == "WARN"]
    return dict(errors=errors, warnings=warns, fixes=len(audit.get("fixes_applied") or []), audit_id=audit.get("audit_id"))


def build_review(snap: dict, kind: str, start: str, end: str, data_checks: Optional[dict] = None, dashboard_url: str = "") -> str:
    """kind 'weekly' | 'monthly'.  Returns Telegram HTML."""
    e = html.escape
    monthly = kind == "monthly"
    word = "month" if monthly else "week"
    when = pd.Timestamp(start).strftime("%B %Y") if monthly else _span(start, end)
    paper = snap.get("mode") != "live"
    out = [f"<b>AlphaPulse {word}ly: {when}</b>",
           ("Paper test" if paper else "Live") + f", results after {snap.get('friction_pct', 1.0):g}% costs, prices to {_day(snap.get('as_of'))}"]

    problems = [h for h in snap.get("health", []) if not h.get("ok")]
    dc_err = (data_checks or {}).get("errors") or []
    attention = [f"{e(h['job'])}: {e(h['detail'])}" for h in problems] + [e(w) for w in snap.get("warnings", [])]
    attention += [f"Data check: {e(m.replace('❌ ', ''))}" for m in dc_err[:5]]
    if len(dc_err) > 5:
        attention.append(f"...and {len(dc_err) - 5} more data-check errors (see the weekly audit log)")
    if data_checks is not None and data_checks.get("missing") and not monthly:
        attention.append("Weekly data audit did not run in the last 3 days")
    if attention:
        out += ["", "⚠️ <b>Needs attention</b>"] + [f"• {x}" for x in attention]

    active = [s for s in snap.get("strategies", []) if s.get("active")]
    off = [s for s in snap.get("strategies", []) if not s.get("active")]
    for s in active:
        out += _strategy_block(s, start, end, monthly, word)
    if SHOW_SWITCHED_OFF:
        for s in off:
            out += _strategy_block(s, start, end, monthly, word, off=True)

    if not attention:
        w, fx = len((data_checks or {}).get("warnings") or []), (data_checks or {}).get("fixes", 0)
        note = ""
        if w or fx:
            note = " (" + ", ".join(x for x in (f"{w} data warning{'s' if w != 1 else ''}" if w else "", f"{fx} record{'s' if fx != 1 else ''} auto-repaired" if fx else "") if x) + ")"
        out += ["", "No issues." + note]
    if dashboard_url:
        out.append(f"Dashboard: {e(dashboard_url)}")
    return chr(10).join(out)
