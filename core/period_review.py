"""
core/period_review.py -- the weekly and monthly Telegram reviews, written from the same snapshot as the evening report and the dashboard
(core/report_snapshot.py), so all three always agree.

Rules (AGENTS.md sections 2 and 10):
  * results are NEVER pooled across strategies (different rules and fill models): every strategy has its own block;
  * every result is net of the snapshot's friction (1% per trade) and labelled paper;
  * profit factor is shown closed-only and including open trades (weekly), plus excluding the top 3 trades (monthly);
  * no verdict wording until a strategy reaches its pre-registered number of closed trades;
  * when a strategy holds trades from more than one version, the split is shown.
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
def _strategy_block(s: dict, start: str, end: str, monthly: bool, word: str) -> List[str]:
    e = html.escape
    st = s["stats"]
    bought = sorted([r for r in s.get("open", []) + s.get("closed", []) if _in(r.get("entry_date"), start, end)],
                    key=lambda r: (r.get("entry_date") or "", r["symbol"]))
    sold = sorted([r for r in s.get("closed", []) if _in(r.get("exit_date"), start, end)], key=lambda r: (r.get("exit_date") or "", r["symbol"]))
    out = ["", f"<b>{e(s['name'])}</b> ({e(s['variant'])})", e(s["role"])]

    if not bought and not sold:
        out.append(f"This {word}: no buys or sales.")
    else:
        out.append(f"This {word}: {len(bought)} bought, {len(sold)} sold.")
        for r in bought:
            price = f" at ₹{r['entry_price']:,.2f}" if r.get("entry_price") else ""
            out.append(f"  • Bought {e(r['symbol'])} on {_day(r.get('entry_date'))}{price}")
        for r in sold:
            held = f", held {r['days_held']} days" if r.get("days_held") is not None else ""
            out.append(f"  • Sold {e(r['symbol'])} on {_day(r.get('exit_date'))}: {_pct(r.get('net_pct'))} after costs ({e(r.get('exit_reason') or 'exit')}{held})")
        if sold:
            net = [r["net_pct"] for r in sold if r.get("net_pct") is not None]
            if net:
                out.append(f"  Sales this {word}: total {_pct(sum(net))}, average {_pct(sum(net) / len(net))} per trade")

    if st.get("open"):
        unpriced = st.get("open_unpriced") or 0
        avg = f"average {_pct(st.get('open_avg'))} before costs" if st.get("open_avg") is not None else "no price yet"
        if unpriced and st.get("open_avg") is not None:
            avg += f"; {unpriced} bought too recently to have a price"
        out.append(f"Holding now: {st['open']} ({avg})")
    else:
        out.append("Holding now: nothing")

    if st.get("closed"):
        net_all = [r["net_pct"] for r in s.get("closed", []) if r.get("net_pct") is not None]
        out.append(f"All closed trades so far: {st['closed']}, won {st['wins']} ({_pct(st.get('win_rate'), False)}), "
                   f"average {_pct(st.get('avg_net'))} after costs")
        pf = f"Profit factor: {_pf(st.get('pf_closed'), st.get('pf_closed_no_losses'))} closed only, {_pf(st.get('pf_with_open'))} including open trades"
        if monthly:
            ex = pf_ex_top(net_all)
            pf += f", {_pf(ex)} without the best 3" if ex is not None else ", without the best 3 needs 4+ closed trades"
            out.append(pf)
            out.append(f"Best {_pct(st.get('best'))}, worst {_pct(st.get('worst'))}, average hold {st.get('avg_days') or 'n/a'} days")
        else:
            out.append(pf)
    else:
        out.append("All closed trades so far: none yet")

    v = s.get("verdict") or {}
    if v:
        out.append(f"Verdict: {v.get('have', 0)} of {v.get('needed')} closed trades needed"
                   + (" (enough to judge)" if v.get("ready") else ", too early to judge"))
    split = version_split(s)
    if split:
        out.append(f"By version: {e(split)}")
    return out


def _off_block(off: List[dict], start: str, end: str, word: str) -> List[str]:
    e = html.escape
    if not off:
        return []
    out = ["", "<b>Switched off</b> (no new trades; trades already open run to their normal exit)"]
    for s in off:
        sold = [r for r in s.get("closed", []) if _in(r.get("exit_date"), start, end)]
        line = f"• {e(s['name'])} ({e(s['variant'])}): holding {len(s.get('open', []))}"
        if sold:
            line += "; sold this " + word + ": " + ", ".join(f"{e(r['symbol'])} {_pct(r.get('net_pct'))}" for r in sold)
        out.append(line)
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
    title = (f"<b>AlphaPulse monthly review: {pd.Timestamp(start).strftime('%B %Y')}</b>" if monthly
             else f"<b>AlphaPulse weekly review: {_span(start, end)}</b>")
    paper = snap.get("mode") != "live"
    out = [title, "Paper test: no real money is used." if paper else "Live mode.",
           f"Prices up to the {_day(snap.get('as_of'))} close. Results are after {snap.get('friction_pct', 1.0):g}% costs per trade."]

    problems = [h for h in snap.get("health", []) if not h.get("ok")]
    dc_err = (data_checks or {}).get("errors") or []
    if problems or snap.get("warnings") or dc_err:
        out += ["", "⚠️ <b>Needs attention</b>"]
        out += [f"• {e(h['job'])}: {e(h['detail'])}" for h in problems]
        out += [f"• {e(w)}" for w in snap.get("warnings", [])]
        out += [f"• Data check: {e(m.replace('❌ ', ''))}" for m in dc_err[:5]]
        if len(dc_err) > 5:
            out.append(f"• ...and {len(dc_err) - 5} more data-check errors (see the weekly audit log)")

    active = [s for s in snap.get("strategies", []) if s.get("active")]
    off = [s for s in snap.get("strategies", []) if not s.get("active")]
    for s in active:
        out += _strategy_block(s, start, end, monthly, word)
    out += _off_block(off, start, end, word)

    if data_checks is not None and data_checks.get("missing"):
        out += ["", "Data checks: no weekly data audit in the last 3 days (check the Weekly System Audit workflow)."]
    elif data_checks is not None:
        w, fx = len(data_checks.get("warnings") or []), data_checks.get("fixes", 0)
        parts = []
        if dc_err:
            parts.append(f"{len(dc_err)} error{'s' if len(dc_err) != 1 else ''}")
        if w:
            parts.append(f"{w} warning{'s' if w != 1 else ''}")
        if fx:
            parts.append(f"{fx} record{'s' if fx != 1 else ''} repaired automatically")
        out += ["", "Data checks: " + (", ".join(parts) + " (details in the weekly audit log)" if parts else "all clear")]

    out += ["", "Too few closed trades to judge any strategy until its verdict count is reached; treat these numbers as progress, not proof."]
    if dashboard_url:
        out.append(f"Dashboard: {e(dashboard_url)}")
    return "\n".join(out)
