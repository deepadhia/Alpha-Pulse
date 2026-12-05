# -*- coding: utf-8 -*-
"""
dashboard_export.py -- read-only snapshot of every Alpha-Pulse book for the dashboard and the evening report.

  python dashboard_export.py                     # writes dashboard/data.json
  python dashboard_export.py --out some/path.json --print

Reads MongoDB (positions, trade_ledger, system_audits, s3_paper_*, daily_candles_cache); writes nothing to it.
The numbers and rules come from core/report_snapshot.py (same cohort and cost rules as paper_scorecard.py / s3_scorecard.py).
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from core import report_snapshot as rs

ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = ROOT / "dashboard" / "data.json"


def _latest_closes(daily_candles_col, symbols):
    out = {}
    if not symbols:
        return out
    for d in daily_candles_col.find({"symbol": {"$in": sorted(set(symbols))}}, {"_id": 0, "symbol": 1, "candles": {"$slice": -1}}):
        c = (d.get("candles") or [None])[-1]
        close = rs._num((c or {}).get("CLOSE"))
        if c and close:
            out[d["symbol"]] = dict(date=str(c.get("DATE"))[:10], close=close)
    return out


def _s3_marks_from_cache(daily_candles_col, open_positions):
    """Fallback when the latest S3 run did not store its marks: the engine rows on the shared candle cache (can lag one session)."""
    if not open_positions:
        return {}
    import order_sheet as osh
    holdings = {p["symbol"]: p for p in open_positions}
    candles = {}
    for d in daily_candles_col.find({"symbol": {"$in": list(holdings)}}, {"_id": 0, "symbol": 1, "candles": 1}):
        df = pd.DataFrame(d.get("candles") or [])
        if df.empty:
            continue
        df["DATE"] = pd.to_datetime(df["DATE"])
        for c in ("OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"):
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
        candles[d["symbol"]] = df.sort_values("DATE").reset_index(drop=True)
    marks = {}
    for r in osh.s3_position_rows(holdings, candles):
        if r.get("error"):
            continue
        df = candles.get(r["symbol"])
        marks[r["symbol"]] = dict(last_close=r.get("last_close"), pnl_pct=r.get("pnl_pct"), trailing=r.get("trailing"),
                                  max_runup=r.get("max_runup"), price_date=str(df["DATE"].iloc[-1].date()) if df is not None else None)
    return marks


def collect(now=None):
    from db import (daily_candles_col, positions_col, s3_paper_orders_col, s3_paper_positions_col, s3_paper_runs_col,
                    system_audits_col, trade_ledger_col)
    from core.forward_cohorts import split_cohorts
    from core.setup3 import S3_PAPER_COHORT
    from core.versioning import NATIVE_FORWARD_VERSIONS
    if positions_col is None:
        raise SystemExit("MongoDB is not connected")

    groups, _ = split_cohorts(positions_col.find({"_backfilled": {"$ne": True}, "version": {"$in": list(NATIVE_FORWARD_VERSIONS)}}, {"_id": 0}))
    morning = system_audits_col.find_one({"audit_type": "RESTING_MORNING_EXEC"}, {"_id": 0}, sort=[("timestamp", -1)])
    p_evening = system_audits_col.find_one({"audit_type": "RESTING_ORDERS_ALERT"}, {"_id": 0}, sort=[("timestamp", -1)])
    s3_run = s3_paper_runs_col.find_one({}, {"_id": 0}, sort=[("run_date", -1)])

    sessions = [d for d in (rs.ist_date((p_evening or {}).get("data_asof")), rs.ist_date((s3_run or {}).get("data_asof"))) if d]
    as_of = max(sessions) if sessions else datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Orders resting for the next session.
    p_orders = []
    if p_evening and p_evening.get("date"):
        for e in trade_ledger_col.find({"event_type": "ORDER_GENERATED", "payload.order_date": p_evening["date"]}, {"_id": 0}).sort("seq", 1):
            p_orders.append(e["payload"])
        p_orders = list({o["symbol"]: o for o in p_orders}.values())          # a rerun re-logs the same order: keep the latest
    s3_orders = []
    if s3_run and s3_run.get("order_day") is not None:
        s3_orders = list(s3_paper_orders_col.find({"order_date": s3_run["order_day"], "status": "PLACED"}, {"_id": 0}))

    # What happened in the session just settled.
    last = {"p_resting": dict(filled=[], expired=[]), "s3": dict(filled=[], expired=[])}
    for p in positions_col.find({"entry_source": "RESTING_AUTOFILL", "order_date": as_of}, {"_id": 0}):
        last["p_resting"]["filled"].append(dict(symbol=p["symbol"], price=rs._num(p.get("entry_price")), how=p.get("fill_reason")))
    for e in trade_ledger_col.find({"event_type": "NOTE", "payload.kind": "RESTING_ORDER_EXPIRED", "payload.order_date": as_of}, {"_id": 0}):
        last["p_resting"]["expired"].append(dict(symbol=e["symbol"], trigger=rs._num(e["payload"].get("trigger")), reason=e["payload"].get("reason")))
    day = pd.Timestamp(as_of).tz_localize("UTC").to_pydatetime()
    for o in s3_paper_orders_col.find({"order_date": day, "status": {"$in": ["FILLED", "EXPIRED"]}}, {"_id": 0}):
        if o["status"] == "FILLED":
            last["s3"]["filled"].append(dict(symbol=o["symbol"], price=rs._num(o.get("fill_price")), how="modelled from the day's prices"))
        else:
            last["s3"]["expired"].append(dict(symbol=o["symbol"], trigger=rs._num(o.get("trigger")), reason=o.get("expired_reason")))

    s3_positions = list(s3_paper_positions_col.find({}, {"_id": 0}))
    s3_open = [p for p in s3_positions if p.get("status") == "OPEN" and p.get("s3_version") in S3_PAPER_COHORT]
    warnings = []
    s3_marks = {m["symbol"]: m for m in ((s3_run or {}).get("marks") or [])}
    if s3_open and not s3_marks:
        s3_marks = _s3_marks_from_cache(daily_candles_col, s3_open)
        dates = sorted({m.get("price_date") for m in s3_marks.values() if m.get("price_date")})
        if dates and dates[-1] < as_of:
            warnings.append(f"Old-IPO strategy prices are from {dates[-1]} (the shared price cache is one session behind); "
                            "from the next evening run they come straight from that job.")

    open_docs = [d for g in groups.values() for d in g["open"]]
    symbols = [d["symbol"] for d in open_docs] + [o["symbol"] for o in p_orders + s3_orders]
    closes = _latest_closes(daily_candles_col, symbols)
    stop_dates = [rs.ist_date(d.get("updated_at")) for d in open_docs if d.get("updated_at")]
    health = rs.health_rows(morning=morning, p_evening=p_evening, s3_run=s3_run, stop_update_date=max(stop_dates) if stop_dates else None)
    pending = sum(len(g["pending"]) for g in groups.values())
    if pending:
        warnings.append(f"{pending} position(s) waiting for their sale to be settled are left out of the results until settled.")

    return rs.build_snapshot(position_groups=groups, s3_positions=s3_positions, s3_marks=s3_marks, s3_orders_next=s3_orders,
                             p_orders_next=p_orders, last_session=last, closes=closes, health=health, as_of=as_of,
                             mode=os.getenv("TELEGRAM_MODE", "live"), s3_cohort=S3_PAPER_COHORT, generated_at=now, warnings=warnings)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--print", action="store_true", help="also print the JSON")
    a = ap.parse_args(argv)
    snap = collect()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(snap, indent=1, default=str, allow_nan=False)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out} (as of {snap['as_of']}: {snap['summary']['open']} open, {snap['summary']['closed']} closed)")
    if a.print:
        print(text)


if __name__ == "__main__":
    main()
