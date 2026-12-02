"""Readable exit cards, with separate source and settlement labels."""
from html import escape
from core.closed_metrics import closed_metrics


def format_exit_card(position, reason=None, compact=False):
    p = dict(position, **closed_metrics(position))
    forward = p.get("entry_source") == "RESTING_AUTOFILL"
    paper = p.get("status") in ("PAPER_ONLY", "PAPER_CLOSED")
    book = "P paper" if forward else "Paper" if paper else "Scanner"
    label = "Paper P&L" if forward else "P&L"
    if forward and p.get("exit_settled"):
        model = p.get("exit_fill_model")
        basis = "opening quote" if model == "quote_bid_open" else "modelled" if model else "pricing unavailable"
        status = f"Settled paper exit ({basis})"
    elif forward:
        status, label = "Pending next-open settlement", "Provisional P&L"
    else:
        status = "Exit signalled"
    days = p.get("days_held")
    try:
        days = int(float(days))
        held = f"{days} day{'s' if days != 1 else ''}"
    except (TypeError, ValueError, OverflowError):
        held = "Unavailable"
    lines = [f"<b>{escape(str(p.get('symbol') or 'Unknown'))}</b>", f"Book: {book}",
             f"Held: {held}", f"Exit status: {status}"]
    for key, field in (("entry_price", "Entry price"), ("exit_price", "Exit price")):
        if p.get(key) is not None and not (compact and key == "entry_price"):
            lines.append(f"{field}: \u20b9{float(p[key]):,.2f}")
    if p.get("pnl_pct") is not None:
        lines.append(f"{label}: {float(p['pnl_pct']):+.2f}%")
    lines.append(f"Reason: {escape(str(reason if reason is not None else p.get('exit_reason') or 'Unavailable'))}")
    if not compact:
        if p.get("outcome_type"):
            lines.append(f"Outcome: {escape(str(p['outcome_type']).replace('_', ' ').title())}")
        lines += ["", "Paper execution; no broker order placed." if forward or paper else "Broker execution requires confirmation."]
    return "\n".join(lines)
