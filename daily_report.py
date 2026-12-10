# -*- coding: utf-8 -*-
"""
daily_report.py -- the daily Telegram check.  By default (DAILY_REPORT_MODE=issues) it sends a short message ONLY when something is wrong
(a job that did not run or deliver, stale prices); a quiet day sends nothing.  Routine results come in the weekly and monthly reviews
(period_review.py).  DAILY_REPORT_MODE=always sends the full evening report every session (core/daily_report.build_report).

  python daily_report.py --dry-run          # print only
  python daily_report.py                    # send (priority "report": passes TELEGRAM_MODE=paper) and record it
  python daily_report.py --snapshot dashboard/data.json   # use an existing snapshot instead of reading MongoDB

Sending is recorded in system_audits (audit_type DAILY_REPORT, one row per session), so a second start the same evening does not repeat it.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from core.daily_report import build_alert, build_report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--snapshot", help="read this snapshot JSON instead of building one")
    ap.add_argument("--full", action="store_true", help="use the full evening report whatever DAILY_REPORT_MODE says (with --dry-run to just read it)")
    ap.add_argument("--force", action="store_true", help="send even if today's report was already sent")
    a = ap.parse_args(argv)

    if a.snapshot:
        snap = json.loads(Path(a.snapshot).read_text(encoding="utf-8"))
    else:
        import dashboard_export
        snap = dashboard_export.collect()
    from utils import telegram_mode
    snap["mode"] = telegram_mode()          # the mode this run sends under, not the one the snapshot was built under
    url = os.getenv("DASHBOARD_URL", "")
    full = a.full or os.getenv("DAILY_REPORT_MODE", "issues").strip().lower() == "always"
    text = build_report(snap, url) if full else build_alert(snap, url)
    if text is None:
        print(f"No issues for {snap['as_of']}; nothing sent (weekly and monthly reviews carry the routine results).")
        return
    print(text)
    if a.dry_run:
        return

    from db import system_audits_col
    from utils import send_telegram_msg
    audit_id = f"daily_report_{snap['as_of']}"
    if system_audits_col is not None and not a.force and system_audits_col.find_one({"audit_id": audit_id, "sent": True}):
        print(f"{audit_id} already sent; not repeating it")
        return
    sent = send_telegram_msg(text, disable_notification=True, priority="report")
    if system_audits_col is not None:
        system_audits_col.update_one({"audit_id": audit_id}, {"$set": dict(audit_id=audit_id, audit_type="DAILY_REPORT", date=snap["as_of"], sent=bool(sent),
                                                                          timestamp=datetime.now(timezone.utc), triggered_by="daily_report.py")},
                                     upsert=True)
    if not sent:
        raise RuntimeError("Evening report delivery failed")


if __name__ == "__main__":
    main()
