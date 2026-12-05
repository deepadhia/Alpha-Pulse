# -*- coding: utf-8 -*-
"""
resting_morning_exec.py -- the open-time half of the automatic forward test of policy P's resting orders (see core/resting_exec.py for the model).

  python resting_morning_exec.py              # ~09:16-09:25 IST: first quote after the open
  python resting_morning_exec.py --dry-run    # decide and print, write nothing, send nothing

For every order the system told you to place today (ORDER_GENERATED in the trade ledger) that is still PLACED:
  gap-up open at or above the trigger  -> FILL at the best ASK if within the limit, recorded in `positions` (entry guard + ledger) tagged RESTING_AUTOFILL;
  opened above the limit / ask above the limit / upper circuit with no sellers -> not filled (a ledger note);
  opened below the trigger -> left for the evening job (priced from the minute bars).
For every autofill position whose stop fired on the previous close (the 6:30 PM job closed it at that close): SELL at the best BID of the open-time
quote and replace the decision close with it (EXIT_SETTLED ledger event); no bid / lower circuit defers the sale to the next session.
Every quote is audited (logs, QUOTE_AUDIT) so the measured spread replaces the assumed tiers.  A quote or database failure exits non-zero (fail loud:
no guessed fill); the whole flow is idempotent, so the dispatcher and the cron backup can both start it.
Nothing here places a broker order: it records what the resting orders would have done against the real book.
"""

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="decide and print only: write nothing, send nothing")
    ap.add_argument("--capital", type=float, default=float(os.getenv("RESTING_ORDER_CAPITAL", "100000")))
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    from core import resting_runtime as rt
    from core.resting_jobs import run_morning
    from s3_paper_alerts import enable_exchange_holidays
    from utils import send_telegram_msg

    enable_exchange_holidays()
    now_ist = datetime.now(IST)
    deps = rt.build_deps("resting_morning_exec.py", os.getenv("UPSTOX_ACCESS_TOKEN"), a.capital, dry_run=a.dry_run, now_ist=now_ist)
    rep = run_morning(deps, now_ist)
    text = rt.format_morning_message(rep, now_ist)
    print(text)
    s3_error = _run_s3(now_ist, a.dry_run)
    if rep.get("skipped") or a.dry_run:
        if s3_error:
            raise SystemExit(f"S3 open-time settlement failed: {s3_error}")
        return
    acted = any(rep[k] for k in ("filled", "expired", "sold", "deferred"))
    if acted or rep["waiting"] or rep["exit_waiting"]:
        send_telegram_msg(text, disable_notification=not acted)
    from db import system_audits_col
    from datetime import datetime as _dt
    system_audits_col.update_one({"audit_id": f"resting_morning_{rep['day']}"},
                                 {"$set": dict(audit_type="RESTING_MORNING_EXEC", date=rep["day"], timestamp=_dt.now(timezone.utc), triggered_by="resting_morning_exec.py",
                                               n_filled=len(rep["filled"]), n_expired=len(rep["expired"]), n_sold=len(rep["sold"]), n_deferred=len(rep["deferred"]),
                                               n_pending=len(rep["pending"]), quotes=rep.get("quotes", 0), run_time_ist=now_ist.strftime("%H:%M:%S"))}, upsert=True)
    if s3_error:
        raise SystemExit(f"S3 open-time settlement failed: {s3_error}")


def _run_s3(now_ist, dry_run: bool):
    """The Old-IPO (S3) paper book at the same open: buys and stop sales against the real book (core/s3_open_exec.py).  Returns an error text or None.
    Reported in the evening S3 message (no Telegram here); a heartbeat goes to system_audits S3_MORNING_EXEC."""
    try:
        from core import s3_open_exec as S3O
        r = S3O.run_live(now_ist, dry_run=dry_run)
    except BaseException as e:                      # incl. SystemExit from a missing DB: P is already settled, report and fail the run
        print(f"[s3_open] FAILED: {type(e).__name__}: {e}")
        return f"{type(e).__name__}: {e}"
    print(f"[s3_open] {r['day']}: {r.get('quotes', 0)} quotes for {len(r.get('symbols') or [])} symbols" + (f"; skipped: {r['skipped']}" if r.get("skipped") else "")
          + (" (dry run: nothing written)" if dry_run else ""))
    for line in S3O.morning_lines(r):
        print(f"[s3_open] {line}")
    if not dry_run and not r.get("skipped"):
        from db import system_audits_col
        system_audits_col.update_one({"audit_id": f"s3_morning_{r['day']}"},
                                     {"$set": dict(audit_type="S3_MORNING_EXEC", date=r["day"], timestamp=datetime.now(timezone.utc), triggered_by="resting_morning_exec.py",
                                                   n_filled=len(r["filled"]), n_expired=len(r["expired"]), n_sold=len(r["sold"]), n_deferred=len(r["deferred"]),
                                                   n_left=len(r["left"]), quotes=r.get("quotes", 0), run_time_ist=now_ist.strftime("%H:%M:%S"))}, upsert=True)
    return None


if __name__ == "__main__":
    main()
