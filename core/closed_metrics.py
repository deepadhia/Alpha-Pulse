"""Closed-trade metrics come from recorded prices/dates, never later quotes."""
import math
from core.session_dates import session_date


def closed_metrics(position):
    if position.get("status") not in ("CLOSED", "PAPER_CLOSED"):
        return {}
    result = {}
    try:
        entry, exit_price = float(position["entry_price"]), float(position["exit_price"])
        if math.isfinite(entry) and math.isfinite(exit_price) and entry > 0 and exit_price > 0:
            result["pnl_pct"] = (exit_price / entry - 1) * 100
    except (KeyError, TypeError, ValueError):
        pass
    try:
        start, end = session_date(position["entry_date"]), session_date(position["exit_date"])
        days = (end - start).days
        if math.isfinite(days) and days >= 0:
            result["days_held"] = int(days)
    except (KeyError, TypeError, ValueError):
        pass
    return result


def snapshot_metrics(position, current_price, pnl, days, runup, drawdown):
    result = dict(current_price=current_price)
    if position.get("status") in ("ACTIVE", "PAPER_ONLY"):
        result.update(pnl_pct=pnl, days_held=days, max_runup_pct=runup, max_drawdown_pct=drawdown)
    return result
