# -*- coding: utf-8 -*-
"""
core/s3_autofill.py

Automatic paper fills for the PAPER_ONLY S3 book (2026-11-06).

Why: S3 orders are stored every evening (s3_paper_orders) but a paper POSITION only existed after someone ran `python s3_paper.py fill`.  Nobody did:
s3_paper_positions stayed empty, so the forward sample the whole S3 evaluation waits for (core/s3_scorecard.py: no verdict below 40 closed trades) could
not start, and a name like SWARAJ simply vanished from the order list after its trigger day.

What: for every PLACED order whose session has a completed candle, decide from that bar whether the resting stop-limit BUY would have filled, using the
SAME rule as the replay (core/setup3.setup3_signal): filled when high >= trigger and open <= limit, at max(open, trigger).  The recorded paper price adds
AUTO_FILL_SLIP_PCT (the replay's 0.3% slippage) and is capped at the limit.  Otherwise the order is marked EXPIRED with the reason.  An order is valid
only if it was stored BEFORE that session opened (an order generated or re-run later the same day is not a pre-placed order: no look-ahead).
Nothing here changes a paper rule (core.setup3.paper_rules_fingerprint is untouched); the fill price convention is stored on every auto fill.
"""

from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

import pandas as pd

from core import s3_store

# Execution model of the paper fills and sales (2026-12-05).  1.0.0 = daily-bar rule (+0.3% slip), exits recorded by hand (none were).
# 2.0.0 = the same realistic model as policy P's resting orders (core/resting_exec.py): entries from the session's 1-minute bars plus the
# stock's half spread (measured from its own open-time quotes when any exist, else the liquidity-tier model), rounded to the tick, no fill
# above the limit or on an upper-circuit lock; the daily rule only when minute bars are unavailable.  Exits recorded AUTOMATICALLY: when the
# engine's close-based stop fires, the sale is the next open less the modelled spread; a lower-circuit lock defers it to the next session.
# 3.0.0 (2026-12-05) = real bid / ask: at 09:15 IST resting_morning_exec.py also settles S3 (core/s3_open_exec.py): gap-up buys and stop sales
# against the real visible book (walked level by level; stale quotes refused); every quote is audited, so a buy that crosses its trigger later in
# the day is priced with that morning's MEASURED spread of the same stock.  The models above remain only as fallbacks when no fresh quote was taken.
EXEC_VERSION = "3.0.0"

AUTO_FILL_SLIP_PCT = 0.3                      # same slippage as the replay (setup3_signal slip_pct default)
SESSION_OPEN_UTC = timedelta(hours=3, minutes=45)   # 09:15 IST
MAX_ORDER_AGE_DAYS = 10                       # an order whose candle never shows up within this window is closed out, not left PLACED forever
FILL_MODEL = f"auto: max(open, trigger) + {AUTO_FILL_SLIP_PCT}% slip, capped at the limit; filled if high >= trigger and open <= limit"


def _aware(dt) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, pd.Timestamp):
        dt = dt.to_pydatetime()
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def decide(order: dict, bar: Optional[dict], slip_pct: float = AUTO_FILL_SLIP_PCT) -> dict:
    """
    One order against its session bar (dict with OPEN, HIGH).  Returns dict(action, price, reason) with action FILL | EXPIRE | WAIT.
    WAIT = no bar yet (data lag); the caller decides when to give up.
    """
    od = _aware(order.get("order_date"))
    created = _aware(order.get("created_at"))
    if created is not None and od is not None and created >= od + SESSION_OPEN_UTC:
        return dict(action="EXPIRE", price=None, reason="stored after the session opened: not a pre-placed order")
    if bar is None:
        return dict(action="WAIT", price=None, reason="no candle for the order date yet")
    trig, lim = float(order["trigger"]), float(order["limit"])
    o, h = float(bar["OPEN"]), float(bar["HIGH"])
    if h < trig:
        return dict(action="EXPIRE", price=None, reason=f"trigger not reached (high {h:.2f} < trigger {trig:.2f})")
    if o > lim:
        return dict(action="EXPIRE", price=None, reason=f"opened above the limit ({o:.2f} > {lim:.2f})")
    entry = max(o, trig)
    if entry > lim:
        return dict(action="EXPIRE", price=None, reason=f"entry {entry:.2f} above the limit {lim:.2f}")
    price = round(min(entry * (1.0 + slip_pct / 100.0), lim), 2)
    return dict(action="FILL", price=price, reason=f"high {h:.2f} >= trigger {trig:.2f}, open {o:.2f}")


def _bar_on(df: Optional[pd.DataFrame], day) -> Optional[dict]:
    if df is None or df.empty:
        return None
    d = pd.to_datetime(df["DATE"])
    d = d.dt.tz_localize(None) if d.dt.tz is not None else d
    day = pd.Timestamp(day)
    day = day.tz_localize(None) if day.tzinfo else day
    hit = df[d.dt.normalize() == day.normalize()]
    if hit.empty:
        return None
    r = hit.iloc[-1]
    return dict(OPEN=float(r["OPEN"]), HIGH=float(r["HIGH"]), LOW=float(r["LOW"]), CLOSE=float(r["CLOSE"]))


def _has_newer_bar(df: Optional[pd.DataFrame], day) -> bool:
    """True when the frame holds a bar dated after `day`."""
    if df is None or df.empty:
        return False
    d = pd.to_datetime(df["DATE"])
    d = d.dt.tz_localize(None) if d.dt.tz is not None else d
    day = pd.Timestamp(day)
    day = day.tz_localize(None) if day.tzinfo else day
    return bool((d.dt.normalize() > day.normalize()).any())


def _before(df: pd.DataFrame, day) -> pd.DataFrame:
    d = pd.to_datetime(df["DATE"])
    d = d.dt.tz_localize(None) if d.dt.tz is not None else d
    day = pd.Timestamp(day)
    day = day.tz_localize(None) if day.tzinfo else day
    return df[d.dt.normalize() < day.normalize()]


def _prev_close(df: Optional[pd.DataFrame], day) -> Optional[float]:
    if df is None or df.empty:
        return None
    b = _before(df, day)
    return float(b["CLOSE"].iloc[-1]) if len(b) else None


def realistic_entry(order: dict, df: pd.DataFrame, bar: dict, day, minute_bars: Optional[Callable] = None,
                    measured_hs: Optional[Callable] = None) -> dict:
    """The order priced like policy P's resting orders (core.resting_exec.settle_intraday_entry).  Adds `note` when minute bars failed."""
    from core import resting_exec as X
    sym = order["symbol"]
    note, mdf = None, None
    if minute_bars is not None:
        try:
            mdf = minute_bars(sym, day)
        except Exception as e:                    # a bars outage must not turn into a guessed fill: the daily rule, and say so
            note = f"minute bars unavailable ({type(e).__name__}); daily rule used"
    else:
        note = "no minute-bar source; daily rule used"
    trig = float(order["trigger"])
    tier = X.tier_half_spread_bps(df, len(_before(df, day)), trig, float(order.get("quantity") or 1) * trig)
    hs = measured_hs(sym, day) if measured_hs is not None else None
    d = X.settle_intraday_entry(order, mdf, bar, _prev_close(df, day), hs, tier)
    d["note"] = note
    return d


def autofill(orders_col, positions_col, candles: Dict[str, pd.DataFrame], today, slip_pct: float = AUTO_FILL_SLIP_PCT, apply: bool = True,
             minute_bars: Optional[Callable] = None, measured_hs: Optional[Callable] = None, realistic: bool = True) -> dict:
    """
    Settle every PLACED order against the candles.  `today` = the run date (orders older than MAX_ORDER_AGE_DAYS without a candle are closed out).
    realistic=True prices fills with the policy-P model (EXEC_VERSION 2.0.0); False keeps the old daily rule (tests / comparison).
    Returns dict(filled, expired, waiting, skipped, notes) of human-readable strings; with apply=False nothing is written.
    """
    out = dict(filled=[], expired=[], waiting=[], skipped=[], notes=[])
    placed = sorted(orders_col.find({"status": "PLACED"}), key=lambda d: (_aware(d["order_date"]), d["symbol"]))
    for o in placed:
        sym, od = o["symbol"], s3_store.to_utc_midnight(o["order_date"])
        key = {"order_date": o["order_date"], "symbol": sym}
        bar = _bar_on(candles.get(sym), od)
        dec = decide(o, bar, slip_pct)
        # The pre-placement check (no look-ahead) stays first; a priceable order is then settled with the realistic model.
        # Only an order whose session reached the trigger needs pricing (below the trigger it expires either way: no minute-bar call).
        if (realistic and dec["action"] in ("FILL", "EXPIRE") and bar is not None and bar["HIGH"] >= float(o["trigger"])
                and not str(dec.get("reason", "")).startswith("stored after")):
            dec = realistic_entry(o, candles[sym], bar, od, minute_bars, measured_hs)
            if dec.get("note"):
                out["notes"].append(f"{sym}: {dec['note']}")
            if dec["action"] == "WAIT":
                out["waiting"].append(f"{sym} {od.date()}: {dec['reason']}")
                continue
        age = (pd.Timestamp(today).normalize() - pd.Timestamp(od).tz_localize(None).normalize()).days
        if dec["action"] == "WAIT" and _has_newer_bar(candles.get(sym), od):
            # a later session is in the data but this date is not: the exchange was closed (holiday) or the day is missing for good.  A DAY order
            # cannot fill without a session, so close it now instead of leaving it "waiting" for ten days.
            dec = dict(action="EXPIRE", price=None, reason=f"no session candle on {od.date()} (exchange holiday?); newer candles exist")
        if dec["action"] == "WAIT":
            if age > MAX_ORDER_AGE_DAYS:
                dec = dict(action="EXPIRE", price=None, reason=f"no candle for {od.date()} after {age} days")
            else:
                out["waiting"].append(f"{sym} {od.date()}")
                continue
        label = f"{sym} {od.date()}"
        if dec["action"] == "EXPIRE":
            out["expired"].append(f"{label}: {dec['reason']}")
            if apply:
                orders_col.update_one(key, {"$set": {"status": "EXPIRED", "expired_reason": dec["reason"], "updated_at": datetime.now(timezone.utc)}})
            continue
        qty = int(o.get("quantity") or 0)
        if apply:
            try:
                if realistic:
                    ft = dec.get("fill_time")
                    extra = dict(auto_filled=True, exec_version=EXEC_VERSION, fill_model=dec.get("model"), fill_reason=dec.get("reason"),
                                 fill_half_spread_bps=dec.get("half_spread_bps"), fill_time=(str(pd.Timestamp(ft)) if ft is not None else None),
                                 fill_vs_trigger_pct=round((dec["price"] / float(o["trigger"]) - 1.0) * 100.0, 3))
                else:
                    extra = dict(auto_filled=True, fill_model=FILL_MODEL, fill_slip_pct=slip_pct)
                s3_store.open_position(positions_col, orders_col, sym, od, dec["price"], qty or None, extra=extra)
            except ValueError as e:
                out["skipped"].append(f"{label}: {e}")
                orders_col.update_one(key, {"$set": {"status": "SKIPPED", "expired_reason": str(e), "updated_at": datetime.now(timezone.utc)}})
                continue
        out["filled"].append(f"{label}: BUY {qty} @ {dec['price']:.2f} ({dec['reason']}" + (f"; {dec['model']}" if dec.get("model") else "") + ")")
    return out


def _bars_from(df: Optional[pd.DataFrame], day) -> List[pd.Timestamp]:
    """Session dates on or after `day` in the frame, oldest first."""
    if df is None or df.empty:
        return []
    d = pd.to_datetime(df["DATE"])
    d = d.dt.tz_localize(None) if d.dt.tz is not None else d
    day = pd.Timestamp(day)
    day = day.tz_localize(None) if day.tzinfo else day
    return sorted(x.normalize() for x in d if x.normalize() >= day.normalize())


def _last_bar_day(df: Optional[pd.DataFrame]):
    if df is None or df.empty:
        return None
    d = pd.to_datetime(df["DATE"])
    d = d.dt.tz_localize(None) if d.dt.tz is not None else d
    return d.max().normalize()


def mark_pending_exits(positions_col, rows: List[dict], candles: Dict[str, pd.DataFrame], apply: bool = True) -> List[str]:
    """
    A holding whose close-based stop fired on its last session (engine row OPEN with alert=True) is to be sold at the next open: store
    exit_pending = dict(decision_day, decision_close, trailing, reason, deferred_days 0) so the 09:15 job (core/s3_open_exec.py) sells it at the real
    bid.  An existing exit_pending is never overwritten (the morning job owns its deferral count).
    """
    out = []
    for r in rows:
        if r.get("error") or r.get("status") != "OPEN" or not r.get("alert"):
            continue
        sym = r["symbol"]
        pos = positions_col.find_one({"symbol": sym, "status": "OPEN"})
        if pos is None or pos.get("exit_pending"):
            continue
        dd = _last_bar_day(candles.get(sym))
        if dd is None:
            continue
        pend = dict(decision_day=s3_store.to_utc_midnight(dd), decision_close=float(r.get("last_close") or 0.0) or None,
                    trailing=float(r.get("trailing") or 0.0) or None, reason="Stop Loss", deferred_days=0)
        if apply:
            positions_col.update_one({"symbol": sym, "status": "OPEN"}, {"$set": {"exit_pending": pend}})
        out.append(f"{sym}: stop fired on the {dd.date()} close; to be sold at the next open")
    return out


def autoclose(positions_col, rows: List[dict], candles: Dict[str, pd.DataFrame], apply: bool = True) -> dict:
    """
    Record the sale of every OPEN position the engine reports as EXITED (its close-based stop fired; the sale is at the next open).
    Priced with core.resting_exec.settle_exit_from_daily: that session's open less the modelled spread; a lower-circuit lock defers the sale to
    the next session with data.  Returns dict(sold, deferred, waiting) of human-readable strings; with apply=False nothing is written.
    """
    from core import resting_exec as X
    out = dict(sold=[], deferred=[], waiting=[])
    for r in rows:
        if r.get("error") or r.get("status") != "EXITED":
            continue
        sym = r["symbol"]
        pos = positions_col.find_one({"symbol": sym, "status": "OPEN"})
        if pos is None:
            continue
        df = candles.get(sym)
        pend = pos.get("exit_pending") or {}
        first = pd.Timestamp(r["exit_date"])
        first = first.tz_localize(None) if first.tzinfo else first
        n_morning = int(pend.get("deferred_days") or 0)
        sale_days = _bars_from(df, first)
        # the 09:15 job saw a lower-circuit book on the first n sale sessions: the sale cannot be on any of them
        sale_days = [d for d in sale_days if d > first.normalize()][n_morning - 1:] if n_morning else sale_days
        if not sale_days:
            out["waiting"].append(f"{sym}: no session data for the sale on {str(r['exit_date'])[:10]} yet")
            continue
        qty = float(pos.get("quantity") or 1)
        deferred = []
        sold = False
        for day in sale_days:
            bar = _bar_on(df, day)
            tier = X.tier_half_spread_bps(df, len(_before(df, day)), bar["OPEN"], qty * bar["OPEN"])
            dec = X.settle_exit_from_daily(bar, _prev_close(df, day), tier)
            if dec["action"] == "DEFER":
                deferred.append(str(day.date()))
                continue
            if dec["action"] != "SELL":
                break
            if apply:
                s3_store.close_position(positions_col, sym, day, dec["price"], str(r.get("exit_reason") or "stop"))
                positions_col.update_one({"symbol": sym, "entry_date": pos["entry_date"], "status": "CLOSED"}, {"$set": dict(exit_model=dec["model"], exit_half_spread_bps=dec.get("half_spread_bps"),
                                                                            exit_price_engine=r.get("exit_price"), exit_deferred_days=n_morning + len(deferred),
                                                                            exit_exec_version=EXEC_VERSION, exit_pending=None,
                                                                            exit_reason_detail="no fresh open-time quote: next open less the modelled spread")})
            pnl = (dec["price"] / float(pos["entry_price"]) - 1.0) * 100.0
            out["sold"].append(f"{sym}: SELL {int(qty)} @ {dec['price']:.2f} on {day.date()} ({r.get('exit_reason')}; P&L {pnl:+.1f}%)")
            sold = True
            break
        if not sold and deferred:
            out["deferred"].append(f"{sym}: lower-circuit lock on {', '.join(deferred)}; the sale waits for the next session")
    return out
