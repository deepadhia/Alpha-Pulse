# -*- coding: utf-8 -*-
"""
period_review.py -- the weekly and monthly Telegram reviews (core/period_review.py), from the same snapshot as the evening report.

  python period_review.py --kind weekly --dry-run                         # print the week's review, send nothing
  python period_review.py --kind weekly --snapshot dashboard/data.json    # use an existing snapshot (the workflows build one first)
  python period_review.py --kind monthly --month 2026-11                   # a given month (default: the previous month)

Sent with priority "report", so it is delivered under TELEGRAM_MODE=paper.  One delivery per period (system_audits WEEKLY_REVIEW / MONTHLY_REVIEW);
--force sends again.  The weekly review includes the latest weekly data audit (weekly_audit_report.py) as "Data checks".
"""
import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import period_review as PR

IST = timezone(timedelta(hours=5, minutes=30))


def load_snapshot(path=None) -> dict:
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    import dashboard_export
    return dashboard_export.collect()


def latest_weekly_audit(system_audits_col, now_utc: datetime):
    """The newest weekly data audit of the last 3 days (audit_id audit_YYYYMMDD_HHMMSS), or None."""
    if system_audits_col is None:
        return None
    rows = system_audits_col.find({"audit_id": {"$regex": "^audit_"}, "timestamp": {"$gte": now_utc - timedelta(days=3)}}).sort("timestamp", -1).limit(1)
    rows = list(rows)
    return rows[0] if rows else None


def make_review(kind: str, snap: dict, month=None, data_checks=None, today=None):
    """(audit_id, start, end, text)."""
    from utils import telegram_mode
    snap["mode"] = telegram_mode()
    if kind == "weekly":
        start, end = PR.week_bounds(snap["as_of"])
        audit_id = f"weekly_review_{start}"
    else:
        month = month or PR.previous_month((today or datetime.now(IST)).date())
        start, end = PR.month_bounds(month)
        audit_id = f"monthly_review_{month}"
    text = PR.build_review(snap, kind, start, end, data_checks=data_checks, dashboard_url=os.getenv("DASHBOARD_URL", ""))
    return audit_id, start, end, text


def send_once(audit_id: str, kind: str, text: str, period: dict, force: bool = False) -> bool:
    """Send with priority 'report' unless this period was already delivered.  Returns True when sent (or already sent)."""
    from db import system_audits_col
    from utils import send_telegram_msg
    if system_audits_col is not None and not force and system_audits_col.find_one({"audit_id": audit_id, "sent": True}):
        print(f"{audit_id} already sent; not repeating it")
        return True
    sent = send_telegram_msg(text, disable_notification=True, priority="report")
    if system_audits_col is not None:
        system_audits_col.update_one({"audit_id": audit_id}, {"$set": dict(audit_id=audit_id, audit_type=f"{kind.upper()}_REVIEW", sent=bool(sent),
                                                                          timestamp=datetime.now(timezone.utc), triggered_by="period_review.py", **period)},
                                     upsert=True)
    return bool(sent)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=("weekly", "monthly"), required=True)
    ap.add_argument("--snapshot", help="read this snapshot JSON instead of building one")
    ap.add_argument("--month", help="YYYY-MM for the monthly review (default: the previous month)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.kind == "monthly":
        import monthly_strategy_audit
        return monthly_strategy_audit.run_monthly_audit(send_alert=not a.dry_run, snapshot_path=a.snapshot, month=a.month, force=a.force)
    snap = load_snapshot(a.snapshot)
    checks = None
    try:
        from db import system_audits_col
        checks = PR.data_check_summary(latest_weekly_audit(system_audits_col, datetime.now(timezone.utc)))
    except Exception as e:                          # the review still goes out; the missing audit is said in the log
        print(f"[weekly_review] data audit not read: {e}")
    audit_id, start, end, text = make_review("weekly", snap, data_checks=checks or dict(missing=True))
    print(text)
    if a.dry_run:
        return
    if not send_once(audit_id, "weekly", text, dict(start=start, end=end, as_of=snap["as_of"]), a.force):
        raise RuntimeError("Weekly review delivery failed")


if __name__ == "__main__":
    main()
