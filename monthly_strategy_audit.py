"""Monthly book review. Operational inventory only; no pooled performance claims."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from core.monthly_review import build_review


def run_monthly_audit(send_alert=True):
    from db import positions_col
    from utils import send_telegram_msg
    if positions_col is None:
        raise RuntimeError("MongoDB is not connected")
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    report = build_review(list(positions_col.find({})), now)
    print(report["text"])
    report["timestamp"] = now.isoformat()
    report["delivery"] = "pending" if send_alert else "not_requested"
    output = Path(__file__).parent / "audit_reports"
    output.mkdir(exist_ok=True)
    report_path = output / f"monthly_audit_{now:%Y_%m}.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if send_alert:
        try:
            if not send_telegram_msg(report["text"], disable_notification=True):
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
    parser = argparse.ArgumentParser(description="Monthly book review")
    parser.add_argument("--no-telegram", action="store_true")
    run_monthly_audit(not parser.parse_args().no_telegram)
