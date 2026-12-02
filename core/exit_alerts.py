"""Readable exit cards, with separate source and settlement labels."""
from html import escape
from math import isfinite
from core.closed_metrics import closed_metrics


def _number(value, positive=False):
    try:
        result = float(value)
        return result if isfinite(result) and (not positive or result > 0) else None
    except (TypeError, ValueError, OverflowError):
        return None


def format_exit_card(position, reason=None, compact=False):
    p = dict(position, **closed_metrics(position))
    forward = p.get("entry_source") == "RESTING_AUTOFILL"
    paper = p.get("status") in ("PAPER_ONLY", "PAPER_CLOSED")
    book = "P paper" if forward else "Paper" if paper else "Scanner"
    label = "Paper P&L" if forward else "P&L"
    if forward and p.get("exit_settled") is True:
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
        held = f"{days} day{'s' if days != 1 else ''}" if days >= 0 else "Unavailable"
    except (TypeError, ValueError, OverflowError):
        held = "Unavailable"
    lines = [f"<b>{escape(str(p.get('symbol') or 'Unknown'))}</b>", f"Book: {book}",
             f"Held: {held}", f"Exit status: {status}"]
    for key, field in (("entry_price", "Entry price"), ("exit_price", "Exit price")):
        if not (compact and key == "entry_price"):
            value = _number(p.get(key), positive=True)
            lines.append(f"{field}: \u20b9{value:,.2f}" if value is not None else f"{field}: Unavailable")
    pnl = _number(p.get("pnl_pct"))
    lines.append(f"{label}: {pnl:+.2f}%" if pnl is not None else f"{label}: Unavailable")
    lines.append(f"Reason: {escape(str(reason if reason is not None else p.get('exit_reason') or 'Unavailable'))}")
    if not compact:
        if p.get("outcome_type"):
            lines.append(f"Outcome: {escape(str(p['outcome_type']).replace('_', ' ').title())}")
        lines += ["", "Paper execution; no broker order placed." if forward or paper else "Broker execution requires confirmation."]
    return "\n".join(lines)
