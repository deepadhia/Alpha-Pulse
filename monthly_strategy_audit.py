"""Monthly review: each strategy's month and results so far, from the evening report's snapshot (core/period_review.py).  Never pooled across
strategies.  The review is saved to audit_reports/monthly_audit_YYYY_MM.json before delivery, and the delivery outcome is recorded in it."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))


def run_monthly_audit(send_alert=True, snapshot=None, snapshot_path=None, month=None, force=False, now=None):
    import period_review as R
    now = now or datetime.now(IST)
    snap = snapshot if snapshot is not None else R.load_snapshot(snapshot_path)
    audit_id, start, end, text = R.make_review("monthly", snap, month=month, today=now)
    print(text)
    report = dict(audit_id=audit_id, month=start[:7], start=start, end=end, as_of=snap.get("as_of"), text=text, timestamp=now.isoformat(),
                  delivery="pending" if send_alert else "not_requested")
    output = Path(__file__).parent / "audit_reports"
    output.mkdir(exist_ok=True)
    report_path = output / f"monthly_audit_{start[:4]}_{start[5:7]}.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if send_alert:
        try:
            if not R.send_once(audit_id, "monthly", text, dict(start=start, end=end, as_of=snap.get("as_of")), force):
                raise RuntimeError("Monthly review delivery failed")
        except Exception:
            report["delivery"] = "failed"
            raise
        else:
            report["delivery"] = "sent"
        finally:
            report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Monthly review")
    parser.add_argument("--no-telegram", action="store_true")
    parser.add_argument("--snapshot", help="read this snapshot JSON instead of building one")
    parser.add_argument("--month", help="YYYY-MM (default: the previous month)")
    parser.add_argument("--force", action="store_true")
    a = parser.parse_args()
    run_monthly_audit(not a.no_telegram, snapshot_path=a.snapshot, month=a.month, force=a.force)
