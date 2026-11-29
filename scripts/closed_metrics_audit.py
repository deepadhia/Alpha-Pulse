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


def repair_success_diagnostics(audits, audit, apply=False):
    # A successful retry previously left its failure's diagnostics behind.
    # Clear only audit metadata that contradicts its explicit success flags.
    for row in audits.find({"audit_type": "RESTING_ORDERS_ALERT", "exec_ok": True, "withheld": False}):
        if not (row.get("exec_waiting") or row.get("exec_error")):
            continue
        before = {k: row.get(k) for k in ("exec_waiting", "exec_error", "exec_refresh")}
        after = dict(exec_waiting=[], exec_error=None, exec_refresh={})
        print(f"Stale success diagnostics: {row.get('date')}")
        if apply:
            payload = dict(kind="RESTING_AUDIT_METADATA_REPAIR", audit_id=row["audit_id"], before=before, after=after)
            if audit(None, dict(payload, phase="INTENT")) is None:
                raise RuntimeError("metadata repair intent not recorded")
            result = audits.update_one({"_id": row["_id"], "timestamp": row["timestamp"],
                                                   "exec_ok": True, "withheld": False}, {"$set": after})
            if result.matched_count != 1:
                raise RuntimeError("audit changed concurrently; metadata repair stopped")
            if audit(None, dict(payload, phase="APPLIED")) is None:
                raise RuntimeError("metadata completion note failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    from db import positions_col, signals_col, trade_ledger_col, system_audits_col, SCANNER_VERSION
    from core.ledger import append, verify_chain
    if positions_col is None or trade_ledger_col is None:
        raise RuntimeError("MongoDB unavailable")
    errors = verify_chain(trade_ledger_col.find({}).sort("seq", 1))
    if errors:
        raise RuntimeError(f"Ledger verification failed: {errors}")
    print("Ledger hash chain: intact")
    rows = list(positions_col.find({"status": {"$in": ["ACTIVE", "PAPER_ONLY"]}},
                                   {"symbol": 1, "status": 1, "entry_source": 1, "signal_id": 1, "_id": 0}))
    print(f"Open records: {rows}")
    from core.forward_cohorts import missing_active_signals
    signal_symbols = {r["symbol"] for r in signals_col.find({"status": "ACTIVE"}, {"symbol": 1})}
    missing = missing_active_signals([r for r in rows if r["status"] == "ACTIVE"], signal_symbols, trade_ledger_col)
    print(f"Active provenance issues: {sorted(missing)}")
    if missing:
        raise RuntimeError("active records require signal/ledger reconciliation")
    for row in system_audits_col.find({"audit_type": "RESTING_ORDERS_ALERT"},
                                      {"_id": 0, "date": 1, "timestamp": 1, "sent": 1, "withheld": 1, "exec_ok": 1, "exec_waiting": 1}).sort("timestamp", -1).limit(3):
        print(f"P audit: {row}")
    audit = lambda sym, payload: append(trade_ledger_col, "NOTE", sym, payload, "closed_metrics_audit.py", code_version=SCANNER_VERSION)
    changed = repair(positions_col, audit, args.apply)
    print(f"{'Repaired' if args.apply else 'Would repair'}: {len(changed)} closed records")
    print(f"Remaining after apply: {len(repair(positions_col, audit))}" if args.apply else "Read-only audit complete")
    repair_success_diagnostics(system_audits_col, audit, args.apply)
    if verify_chain(trade_ledger_col.find({}).sort("seq", 1)):
        raise RuntimeError("post-audit ledger verification failed")
    print("Post-audit ledger hash chain: intact")



if __name__ == "__main__":
    main()
