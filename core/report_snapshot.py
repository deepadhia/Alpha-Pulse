"""
One plain-language picture of every Alpha-Pulse book, shared by the dashboard (dashboard_export.py) and the evening report
(daily_report.py), so both always show the same numbers.  Pure functions: the caller loads the records, nothing here touches
MongoDB, Telegram or the network.

Performance follows paper_scorecard.py exactly: native forward cohort (core.forward_cohorts.split_cohorts), net = pnl_pct minus
the 1% round-trip cost (core.scorecard.GateConfig), unsettled sales excluded.  S3 uses its own collections and cohort.
Nothing here gives a verdict before the pre-registered trade count (20 closed trades; 40 for S3).
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

import pandas as pd

FRICTION_PCT = 1.0
FAR_ORDER_PCT = 10.0          # orders further than this above the last close are listed as "far away"
IST = "Asia/Kolkata"

_SCANNER_FILLS = dict(level="not realistic yet", entry="The scanner's price at alert time (a snapshot during the 15-minute scan); no spread.",
                      exit="The closing price of the day the stop broke, not the next open.")

# Order matters: this is the order of the dashboard and the report.
STRATEGIES: Dict[str, dict] = {
    "p_resting": dict(
        name="IPO Listing-High Breakout",
        variant="pre-placed orders",
        role="Main strategy",
        tagline="Buys a new IPO when it breaks above its listing-day high, using a buy order placed the evening before.",
        rules=[
            "IPOs up to 60 days after listing.",
            "Buy order rests just above the listing-day high (+1.5%), never paying more than +2.5%.",
            "Stop-loss 12% below entry; it is raised as the price rises (trailing stop).",
            "Sells if the trade has made no progress after 14 days (10 sessions).",
            "Paper test: fills use the real opening price or 1-minute prices; no broker order is sent.",
        ],
        fills=dict(level="realistic", entry="Gaps above the buy level: the real 09:15 ask, walking the order book up to the limit (today's book only). "
                                             "Crosses it later: the 1-minute bar where it crossed plus the stock's real measured spread.",
                   exit="Sold at the next 09:15 open against the real bids, walking the order book (lower-circuit days wait)."),
        needed=20,
    ),
    "p_scanner": dict(
        name="IPO Listing-High Breakout",
        variant="intraday alerts",
        role="Scanner signals",
        tagline="Same idea, but the scanner watches during market hours and alerts after a confirmation wait.",
        rules=[
            "Same stock rules and exits as the main strategy.",
            "Entry comes after an intraday confirmation, which history shows costs about 1.5% per trade versus pre-placed orders.",
            "Broker fills are not verified: these are the scanner's own records.",
        ],
        fills=dict(level="not realistic yet", entry="The scanner's own price at alert time; no broker fill is checked.",
                   exit="The closing price of the day the stop broke, not the next open."),
        needed=20,
    ),
    "s3": dict(
        name="Old-IPO Record-High Breakout",
        variant="experimental",
        role="Research test",
        tagline="Buys an IPO 61-400 days old when it breaks its highest price since listing; quiet stocks only.",
        rules=[
            "IPOs 61 to 400 days after listing, average daily turnover at most Rs 25 Cr.",
            "Buy order rests just above the highest price since listing (+1.5%).",
            "Stop-loss 12% below entry, then trailing; no time-based exit, so winners can run for months.",
            "Paper only: buys and sells are priced from real 1-minute and daily prices plus the spread.",
        ],
        fills=dict(level="realistic", entry="Opens above the buy level: the real ask at 09:15, walking the order book up to the limit. Crosses it later in the day: "
                                             "the 1-minute bar where it crossed plus that morning's real spread of the same stock. No fill above the limit or on an "
                                             "upper-circuit day. Buys before 7 Dec 2026 used estimated prices.",
                   exit="Sold automatically at the real bid at the next 09:15 open (lower-circuit days wait); estimated only if that quote is missing."),
        needed=40,
    ),
    "shelf": dict(
        name="Shelf Breakout",
        variant="paper only",
        role="Observation",
        tagline="An IPO already above its listing high pauses in a tight range (the shelf), then breaks out of it on heavy volume.",
        rules=[
            "IPO days 3 to 30, already more than 3.5% above the listing-day high.",
            "Tight range for a few days, breakout with volume at least 1.5x normal and turnover at least Rs 10 Cr.",
            "Failed the historical test, so it is tracked on paper only.",
        ],
        fills=_SCANNER_FILLS,
        needed=20,
    ),
    "range": dict(
        name="Sideways-Range Breakout",
        variant="paper only",
        role="Observation",
        tagline="An IPO moves sideways for 10-20 days, then breaks out of the range on volume.",
        rules=[
            "Older IPOs breaking out of a 10 to 20 day sideways range.",
            "Mature bases often fail on overhead supply, so it is tracked on paper only.",
        ],
        fills=_SCANNER_FILLS,
        needed=20,
    ),
    "hourly": dict(
        name="Hourly Watchlist Breakout",
        variant="paper only",
        role="Observation",
        tagline="Hourly scan of watchlist names for an intraday breakout.",
        rules=["Never passed a historical test; alert-only."],
        fills=_SCANNER_FILLS,
        needed=20,
    ),
}

# Book key -> core/strategy_switches.py key (books without one are always on).
SWITCH_KEY = {"p_scanner": "scanner_intraday", "shelf": "shelf", "range": "range", "hourly": "hourly"}


# ---------------------------------------------------------------------------------------------------------- helpers

def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def ist_date(x) -> Optional[str]:
    """Calendar date in India of a stored timestamp (aware = as given, naive = UTC, midnight = that date)."""
    if x is None or x == "":
        return None
    try:
        ts = pd.Timestamp(x)
    except (TypeError, ValueError):
        return None
    if pd.isna(ts):
        return None
    if ts.tzinfo is None:
        if ts == ts.normalize():
            return ts.strftime("%Y-%m-%d")
        ts = ts.tz_localize("UTC")
    return ts.tz_convert(IST).strftime("%Y-%m-%d")


def days_between(a: Optional[str], b: Optional[str]) -> Optional[int]:
    if not a or not b:
        return None
    return int((pd.Timestamp(b) - pd.Timestamp(a)).days)


def plain_exit_reason(reason) -> str:
    r = str(reason or "")
    low = r.lower()
    if not r:
        return "Not recorded"
    if "stop loss" in low or low.startswith("stop"):
        return "Stop-loss hit"
    if "velocity" in low or "dead money" in low:
        return "No progress within 14 days"
    if "stagnant" in low:
        return "No progress within 40 days"
    if "underperforming" in low:
        return "Still losing after the time limit"
    if "volume" in low:
        return "Volume dried up while flat"
    if "trail" in low:
        return "Trailing stop hit"
    return r


def strategy_of(doc: dict) -> str:
    """Book of a `positions` record."""
    if doc.get("entry_source") == "RESTING_AUTOFILL":
        return "p_resting"
    sid = str(doc.get("signal_id") or "")
    if sid.startswith("INTRADAY_"):
        return "hourly"
    status = doc.get("status")
    if status in ("PAPER_ONLY", "PAPER_CLOSED"):
        return "shelf" if sid.startswith("SHELF_") else "range"
    return "p_scanner"


def profit_factor(net: List[float]) -> Optional[float]:
    gains = sum(x for x in net if x > 0)
    losses = -sum(x for x in net if x < 0)
    if losses <= 0:
        return None if gains <= 0 else float("inf")
    return gains / losses


def stats(closed_net: List[float], open_net: List[float], closed_days: List[int]) -> dict:
    n = len(closed_net)
    wins = sum(1 for x in closed_net if x > 0)
    pf_closed = profit_factor(closed_net) if n else None
    pf_all = profit_factor(closed_net + open_net) if (closed_net or open_net) else None
    fin = lambda v: None if v is None else (None if v == float("inf") else round(v, 2))
    return dict(
        closed=n, wins=wins, losses=n - wins,
        win_rate=round(100.0 * wins / n, 1) if n else None,
        avg_net=round(sum(closed_net) / n, 2) if n else None,
        total_net=round(sum(closed_net), 2) if n else 0.0,
        best=round(max(closed_net), 2) if n else None,
        worst=round(min(closed_net), 2) if n else None,
        pf_closed=fin(pf_closed), pf_closed_no_losses=(pf_closed == float("inf")),
        pf_with_open=fin(pf_all),
        avg_days=round(sum(closed_days) / len(closed_days), 1) if closed_days else None,
        open=len(open_net),
        open_avg=round(sum(open_net) / len(open_net) + FRICTION_PCT, 2) if open_net else None,   # open P&L shown gross, like the cards
    )


def equity_curve(closed_rows: List[dict]) -> List[dict]:
    """Cumulative net % (equal-sized trades, simple sum) by exit date."""
    out, cum = [], 0.0
    for r in sorted(closed_rows, key=lambda r: (r.get("exit_date") or "", r["symbol"])):
        cum += r["net_pct"]
        out.append(dict(date=r.get("exit_date"), symbol=r["symbol"], cum_net=round(cum, 2)))
    return out


def verdict(needed: int, closed: int) -> dict:
    return dict(needed=needed, have=closed, ready=closed >= needed,
                label=(f"{closed} of {needed} closed trades: too early to judge" if closed < needed else
                       f"{closed} closed trades: enough for the pre-registered verdict"))


# ---------------------------------------------------------------------------------------------------------- rows

def record_version(doc: dict) -> Optional[str]:
    """The version that priced the trade: P resting fill rules, the S3 paper book, else the scanner milestone."""
    return doc.get("resting_version") or doc.get("s3_version") or doc.get("version")


def open_row(doc: dict, as_of: str, closes: Dict[str, dict]) -> dict:
    sym = doc["symbol"]
    entry = _num(doc.get("entry_price"))
    price, price_date = _num(doc.get("current_price")), ist_date(doc.get("updated_at"))
    c = closes.get(sym)
    if c and c.get("close") is not None and (price_date is None or c["date"] >= price_date):
        price, price_date = c["close"], c["date"]          # official close when the cache is at least as fresh
    stop = _num(doc.get("trailing_stop")) or _num(doc.get("stop_loss"))
    entry_day = ist_date(doc.get("entry_date"))
    pnl = (price / entry - 1.0) * 100.0 if price and entry else _num(doc.get("pnl_pct"))
    return dict(
        symbol=sym, entry_date=entry_day, entry_price=entry, price=price, price_date=price_date,
        pnl_pct=None if pnl is None else round(pnl, 2),
        peak_pct=round(max(_num(doc.get("max_runup_pct")) or 0.0, pnl or 0.0), 2),
        stop=None if stop is None else round(stop, 2),
        stop_gap_pct=round((price - stop) / price * 100.0, 2) if price and stop else None,
        stop_vs_entry_pct=round((stop / entry - 1.0) * 100.0, 2) if stop and entry else None,
        days_held=days_between(entry_day, as_of),
        quantity=_num(doc.get("quantity")),
        setup=doc.get("grade"), version=record_version(doc),
    )


def closed_row(doc: dict) -> dict:
    entry_day, exit_day = ist_date(doc.get("entry_date")), ist_date(doc.get("exit_date"))
    pnl = _num(doc.get("pnl_pct"))
    return dict(
        symbol=doc["symbol"], entry_date=entry_day, exit_date=exit_day,
        entry_price=_num(doc.get("entry_price")), exit_price=_num(doc.get("exit_price")),
        pnl_pct=None if pnl is None else round(pnl, 2),
        net_pct=None if pnl is None else round(pnl - FRICTION_PCT, 2),
        days_held=days_between(entry_day, exit_day),
        exit_reason=plain_exit_reason(doc.get("exit_reason")), version=record_version(doc),
    )


def s3_open_row(pos: dict, mark: Optional[dict], as_of: str) -> dict:
    entry_day = ist_date(pos.get("entry_date"))
    entry = _num(pos.get("entry_price"))
    m = mark or {}
    price = _num(m.get("last_close"))
    pnl = _num(m.get("pnl_pct"))
    stop = _num(m.get("trailing"))
    return dict(
        symbol=pos["symbol"], entry_date=entry_day, entry_price=entry, price=price,
        price_date=m.get("price_date"), pnl_pct=None if pnl is None else round(pnl, 2),
        peak_pct=round(max(_num(m.get("max_runup")) or 0.0, pnl or 0.0), 2),
        stop=None if stop is None else round(stop, 2),
        stop_gap_pct=round((price - stop) / price * 100.0, 2) if price and stop else None,
        stop_vs_entry_pct=round((stop / entry - 1.0) * 100.0, 2) if stop and entry else None,
        days_held=days_between(entry_day, as_of), quantity=_num(pos.get("quantity")), setup=pos.get("klass"), version=record_version(pos),
    )


def order_row(o: dict, closes: Dict[str, dict]) -> dict:
    sym = o["symbol"]
    trig = _num(o.get("trigger"))
    c = (closes.get(sym) or {}).get("close")
    dist = round((trig / c - 1.0) * 100.0, 2) if trig and c else None
    return dict(symbol=sym, order_date=ist_date(o.get("order_date")), trigger=trig, limit=_num(o.get("limit")),
                stop=_num(o.get("stop_alert")), quantity=_num(o.get("quantity")), last_close=c, distance_pct=dist,
                far=bool(dist is not None and dist > FAR_ORDER_PCT))


# ---------------------------------------------------------------------------------------------------------- snapshot

def build_snapshot(*, position_groups: Dict[str, dict], s3_positions: Iterable[dict], s3_marks: Dict[str, dict],
                   s3_orders_next: Iterable[dict], p_orders_next: Iterable[dict], last_session: Dict[str, dict],
                   closes: Dict[str, dict], health: List[dict], as_of: str, mode: str = "live",
                   s3_cohort: Iterable[str] = ("1.0.0",), generated_at: Optional[datetime] = None,
                   warnings: Optional[List[str]] = None, switched_off: Optional[Iterable[str]] = None) -> dict:
    """
    position_groups: output of split_cohorts on `positions` (native forward only).
    s3_positions:    s3_paper_positions records.        s3_marks: symbol -> latest engine row (last_close, pnl_pct, trailing, max_runup).
    *_orders_next:   resting orders for the next session (S3 orders collection; P ledger ORDER_GENERATED payloads).
    last_session:    strategy key -> dict(filled=[...], expired=[...]) for the session just settled.
    closes:          symbol -> dict(date, close) official closes from the candle cache.
    """
    books = {k: dict(closed=[], open=[], pending=[]) for k in STRATEGIES}
    for _, group in position_groups.items():
        for bucket in ("closed", "open", "pending"):
            for doc in group.get(bucket, []):
                key = strategy_of(doc)
                if bucket == "pending":
                    books[key]["pending"].append(closed_row(doc))   # sold, final price not yet confirmed: shown, never counted
                elif bucket == "closed":
                    books[key]["closed"].append(closed_row(doc))
                else:
                    books[key]["open"].append(open_row(doc, as_of, closes))

    s3_cohort = set(s3_cohort)
    for pos in s3_positions:
        if pos.get("s3_version") not in s3_cohort:
            continue
        if pos.get("status") == "OPEN":
            books["s3"]["open"].append(s3_open_row(pos, s3_marks.get(pos["symbol"]), as_of))
        elif pos.get("status") == "CLOSED":
            books["s3"]["closed"].append(closed_row(pos))

    orders = {"p_resting": [order_row(o, closes) for o in p_orders_next], "s3": [order_row(o, closes) for o in s3_orders_next]}

    if switched_off is None:
        from core.strategy_switches import strategies_off
        switched_off = strategies_off()
    switched_off = set(switched_off)
    strategies = []
    for key, meta in STRATEGIES.items():
        b = books[key]
        closed = [r for r in b["closed"] if r["net_pct"] is not None]
        open_net = [r["pnl_pct"] - FRICTION_PCT for r in b["open"] if r["pnl_pct"] is not None]
        st = stats([r["net_pct"] for r in closed], open_net, [r["days_held"] for r in closed if r["days_held"] is not None])
        # every holding counts as held, also one bought on the latest session that has no price yet (its P&L is not in the average)
        st.update(open=len(b["open"]), open_unpriced=len(b["open"]) - len(open_net))
        strategies.append(dict(
            key=key, **meta, paper=key != "p_scanner", active=SWITCH_KEY.get(key) not in switched_off,
            stats=st, verdict=verdict(meta["needed"], st["closed"]), equity=equity_curve(closed),
            open=sorted(b["open"], key=lambda r: (r["entry_date"] or "", r["symbol"])),
            closed=sorted(closed, key=lambda r: (r["exit_date"] or "", r["symbol"]), reverse=True),
            pending_settlement=len(b["pending"]), sold_unsettled=b["pending"],
            orders=sorted(orders.get(key, []), key=lambda r: (r["distance_pct"] is None, r["distance_pct"] or 0.0)),
            last_session=last_session.get(key, dict(filled=[], expired=[])),
        ))

    # Active books first; a switched-off book stays listed only while it has history or holdings (open ones run to their exit).
    strategies = [x for x in strategies if x["active"]] + [x for x in strategies if not x["active"] and (x["open"] or x["closed"])]
    all_closed = [r for s in strategies for r in s["closed"]]
    all_open = [r for s in strategies for r in s["open"]]
    wins = sum(1 for r in all_closed if r["net_pct"] > 0)
    return dict(
        generated_at=(generated_at or datetime.now(timezone.utc)).isoformat(),
        as_of=as_of, mode=mode, friction_pct=FRICTION_PCT,
        summary=dict(open=len(all_open), closed=len(all_closed), wins=wins,
                     avg_net=round(sum(r["net_pct"] for r in all_closed) / len(all_closed), 2) if all_closed else None,
                     real_money=mode == "live" and any(not s["paper"] and s["open"] for s in strategies)),
        strategies=strategies, health=health, warnings=list(warnings or []),
    )


def health_rows(*, morning: Optional[dict], p_evening: Optional[dict], s3_run: Optional[dict], stop_update_date: Optional[str]) -> List[dict]:
    """Did each daily job run for the latest session, and did it deliver?  Judged against the newest session any job reports."""
    rows = []
    dates = []

    def add(job, when, day, ok, detail):
        rows.append(dict(job=job, last_run=when, session=day, ok=ok, detail=detail))
        if day:
            dates.append(day)

    if morning:
        add("Morning fills (09:15)", ist_time(morning.get("timestamp")), morning.get("date"), True,
            f"{morning.get('quotes', 0)} prices checked, {morning.get('n_filled', 0)} bought, {morning.get('n_sold', 0)} sold")
    if p_evening:
        ok = bool(p_evening.get("sent")) and bool(p_evening.get("exec_ok", True)) and not p_evening.get("withheld")
        add("Evening orders, main strategy (19:20)", ist_time(p_evening.get("timestamp")), ist_date(p_evening.get("data_asof")), ok,
            (f"{p_evening.get('n_orders', 0)} orders for {p_evening.get('date')}, {p_evening.get('n_held', 0)} held"
             if ok else "orders withheld or not delivered: check the job log"))
    if s3_run:
        ok = bool(s3_run.get("sent")) and not s3_run.get("stale")
        add("Evening update, old-IPO strategy (18:50)", ist_time(s3_run.get("updated_at") or s3_run.get("created_at")),
            ist_date(s3_run.get("data_asof")), ok,
            f"{s3_run.get('n_open', 0)} open, {s3_run.get('n_orders', 0)} orders" if ok else "data stale or message not delivered")
    if stop_update_date:
        add("Stop-loss update (18:30)", None, stop_update_date, True, "open positions re-priced and stops checked")
    newest = max(dates) if dates else None
    for r in rows:
        if r["ok"] and newest and r["session"] and r["session"] < newest and not r["job"].startswith("Morning"):
            r["ok"] = False
            r["detail"] = f"last run covers {r['session']}, newer session {newest} exists"
    return rows


def ist_time(x) -> Optional[str]:
    if x is None:
        return None
    try:
        ts = pd.Timestamp(x)
    except (TypeError, ValueError):
        return None
    if pd.isna(ts):
        return None
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
    return ts.tz_convert(IST).strftime("%d %b %H:%M IST")
