"""Audit/repair entry_date drift on position records.

Bug (found 2026-12-05): get_all_positions_df() turns entry_date into a timezone-naive UTC value, the daily stop update saves the
row back through upsert_position(), and make_utc() treats naive values as IST.  Every save moved entry_date 5.5 hours earlier
(ARHAM: accepted 2026-12-01 03:45 UTC, stored 2026-11-30 11:15 UTC after three saves).  upsert_position() now keeps the stored
entry_date of a running trade, so the drift stops; this script restores records that already drifted.

The anchor is the entry_date written to the append-only ledger when the entry was accepted (ENTRY_ACCEPTED, same signal_id).
Records with no such event are reported and left alone.  Read-only unless --apply; --apply writes a ledger NOTE with the old and
new value before and after each change and only touches entry_date (and days_held of open records, recomputed from the anchor).

  python scripts/entry_date_drift_audit.py           # report only
  python scripts/entry_date_drift_audit.py --apply   # restore the ledger value
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOLERANCE_SECONDS = 60
OPEN = ("ACTIVE", "PAPER_ONLY")


def _utc(value):
    if value is None or value == "":
        return None
    ts = pd.Timestamp(value)
    if pd.isna(ts):
        return None
    return (ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")).to_pydatetime()


def accepted_entry_dates(ledger_rows):
    """signal_id -> entry_date (UTC) recorded when the entry was accepted; the latest event wins."""
    out = {}
    for row in ledger_rows:
        payload = row.get("payload") or {}
        sid, when = payload.get("signal_id"), _utc(payload.get("entry_date"))
        if sid and when is not None:
            out[sid] = when
    return out


def find_drift(positions, anchors):
    """Return [(position, stored_utc, anchor_utc)] for records whose stored entry_date differs from the ledger anchor."""
    drifted, unanchored = [], []
    for p in positions:
        sid = p.get("signal_id")
        stored = _utc(p.get("entry_date"))
        if not sid or stored is None:
            continue
        anchor = anchors.get(sid)
        if anchor is None:
            unanchored.append(p.get("symbol"))
            continue
        if abs((stored - anchor).total_seconds()) > TOLERANCE_SECONDS:
            drifted.append((p, stored, anchor))
    return drifted, unanchored


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    from db import positions_col, trade_ledger_col, SCANNER_VERSION
    from core.ledger import append, verify_chain
    if positions_col is None or trade_ledger_col is None:
        raise RuntimeError("MongoDB unavailable")
    if verify_chain(trade_ledger_col.find({}).sort("seq", 1)):
        raise RuntimeError("Ledger verification failed")
    anchors = accepted_entry_dates(trade_ledger_col.find({"event_type": "ENTRY_ACCEPTED"}).sort("seq", 1))
    positions = list(positions_col.find({"signal_id": {"$exists": True}}))
    drifted, unanchored = find_drift(positions, anchors)
    print(f"Positions checked: {len(positions)}; ledger anchors: {len(anchors)}; without anchor: {len(unanchored)}")
    today = datetime.now(timezone.utc).date()
    audit = lambda sym, payload: append(trade_ledger_col, "NOTE", sym, payload, "entry_date_drift_audit.py", code_version=SCANNER_VERSION)
    for p, stored, anchor in drifted:
        hours = (anchor - stored).total_seconds() / 3600.0
        print(f"{p['symbol']:<12} [{p.get('status')}] {p.get('signal_id')}: stored {stored:%Y-%m-%d %H:%M} UTC, "
              f"accepted {anchor:%Y-%m-%d %H:%M} UTC (drift {hours:+.1f} h)")
        if not args.apply:
            continue
        updates = {"entry_date": anchor}
        if p.get("status") in OPEN:
            updates["days_held"] = float((today - anchor.date()).days)
        before = {k: p.get(k) for k in updates}
        payload = dict(kind="ENTRY_DATE_DRIFT_REPAIR", signal_id=p.get("signal_id"), before=before, after=updates)
        if audit(p["symbol"], dict(payload, phase="INTENT")) is None:
            raise RuntimeError("repair intent could not be recorded; nothing written")
        result = positions_col.update_one({"_id": p["_id"], "signal_id": p["signal_id"], "entry_date": p["entry_date"]}, {"$set": updates})
        if result.matched_count != 1:
            raise RuntimeError(f"{p['symbol']}: record changed concurrently; repair stopped")
        if audit(p["symbol"], dict(payload, phase="APPLIED")) is None:
            raise RuntimeError("repair applied but completion note failed; the intent note holds before/after")
    print(f"{'Repaired' if args.apply else 'Would repair'}: {len(drifted)} records")
    if args.apply and verify_chain(trade_ledger_col.find({}).sort("seq", 1)):
        raise RuntimeError("post-repair ledger verification failed")


if __name__ == "__main__":
    main()
