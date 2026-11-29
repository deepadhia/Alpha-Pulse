"""Audit/repair only closed return and duration; never prices, stops or orders."""
import argparse
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.closed_metrics import closed_metrics


def repair(positions, audit, apply=False):
    changed = []
    for p in positions.find({"status": {"$in": ["CLOSED", "PAPER_CLOSED"]}}):
        updates = {}
        for key, value in closed_metrics(p).items():
            try:
                old = float(p[key])
                same = math.isfinite(old) and abs(old - value) < 0.0001
            except (KeyError, TypeError, ValueError):
                same = False
            if not same:
                updates[key] = round(value, 4) if key == "pnl_pct" else value
        if not updates:
            continue
        before = {k: p.get(k) for k in updates}
        print(f"{p['symbol']} [{p['status']}]: {before} -> {updates}")
        if apply:
            # Preserve the old values in the append-only ledger before any write.
            payload = dict(kind="CLOSED_METRICS_REPAIR", signal_id=p.get("signal_id"), before=before, after=updates)
            if audit(p["symbol"], dict(payload, phase="INTENT")) is None:
                raise RuntimeError("repair intent could not be recorded; no metric write attempted")
            query = {k: p[k] for k in ("_id", "status", "entry_price", "exit_price")}
            for key in ("signal_id", "entry_date", "exit_date", *updates):
                query[key] = p[key] if key in p else {"$exists": False}
            result = positions.update_one(query, {"$set": updates})
            if not result.matched_count:
                raise RuntimeError(f"{p['symbol']}: record changed concurrently; repair stopped")
            if audit(p["symbol"], dict(payload, phase="APPLIED")) is None:
                raise RuntimeError("repair applied but completion note failed; preserved intent contains before/after values")
        changed.append(p["symbol"])
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    from db import positions_col, trade_ledger_col, system_audits_col, SCANNER_VERSION
    from core.ledger import append, verify_chain
    if positions_col is None or trade_ledger_col is None:
        raise RuntimeError("MongoDB unavailable")
    errors = verify_chain(trade_ledger_col.find({}).sort("seq", 1))
    if errors:
        raise RuntimeError(f"Ledger verification failed: {errors}")
    print("Ledger hash chain: intact")
    rows = list(positions_col.find({"status": {"$in": ["ACTIVE", "PAPER_ONLY"]}},
                                   {"symbol": 1, "status": 1, "entry_source": 1, "_id": 0}))
    print(f"Open records: {rows}")
    for row in system_audits_col.find({"audit_type": "RESTING_ORDERS_ALERT"},
                                      {"_id": 0, "date": 1, "timestamp": 1, "sent": 1, "withheld": 1, "exec_ok": 1, "exec_waiting": 1}).sort("timestamp", -1).limit(3):
        print(f"P audit: {row}")
    audit = lambda sym, payload: append(trade_ledger_col, "NOTE", sym, payload, "closed_metrics_audit.py", code_version=SCANNER_VERSION)
    changed = repair(positions_col, audit, args.apply)
    print(f"{'Repaired' if args.apply else 'Would repair'}: {len(changed)} closed records")
    print(f"Remaining after apply: {len(repair(positions_col, audit))}" if args.apply else "Read-only audit complete")


if __name__ == "__main__":
    main()
