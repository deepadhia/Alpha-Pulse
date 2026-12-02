"""Monthly book inventory, isolated by version/source; no performance claims."""
from html import escape
from core.forward_cohorts import split_cohorts
from core.session_dates import session_date


def build_review(positions, now):
    valid, missing = [], 0
    for position in positions:
        try:
            entered = session_date(position.get("entry_date")).date().isoformat()
            valid.append(dict(position, entry_date=entered))
        except (TypeError, ValueError):
            missing += 1
    groups, excluded = split_cohorts(valid)
    excluded += missing
    lines = ["<b>AlphaPulse | Monthly book review</b>", "", f"Snapshot: {now.strftime('%d %b %Y, %H:%M IST')}",
             "Scope: Current book records, grouped by rule version and source."]
    for key, group in sorted(groups.items()):
        version, source, setup = key.split(" | ")
        source = "P paper" if source.startswith("PAPER FORWARD") else "Paper scanner" if source == "PAPER SCANNER" else "Scanner"
        lines += ["", f"<b>{escape(version)} · {source}</b>", f"Setup: {escape(setup)}",
                  f"Open: {len(group['open'])}", f"Closed: {len(group['closed'])}",
                  f"Pending settlement or recovery: {len(group['pending'])}"]
    if not groups:
        lines += ["", "No eligible book records."]
    lines += ["", f"Excluded legacy or incomplete records: {excluded}",
              "Book records are not a complete trade history or a profitability verdict.",
              "Broker executions are not verified by this report."]
    return dict(text="\n".join(lines), excluded=excluded,
                cohorts={key: {k: len(v) for k, v in group.items()} for key, group in groups.items()})
