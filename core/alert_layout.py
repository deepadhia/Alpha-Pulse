"""Small presentation helpers for readable Telegram stock cards."""
import html
import re


def execution_card(item):
    text = str(item)
    symbol, sep, detail = text.partition(": ")
    if not sep:
        return html.escape(text)
    match = re.fullmatch(r"trigger not reached \((?:session )?high ([\d.]+) < (?:trigger )?([\d.]+)\)", detail)
    lines = [f"<b>{html.escape(symbol)}</b>"]
    dated = re.fullmatch(r"(.+) (\d{4}-\d{2}-\d{2})", symbol)
    if dated:
        lines = [f"<b>{html.escape(dated[1])}</b>", f"Session: {dated[2]}"]
    if match:
        lines += ["Status: Not triggered", f"Session high: ₹{float(match[1]):,.2f}", f"Buy trigger: ₹{float(match[2]):,.2f}"]
    else:
        fill = re.fullmatch(r"BUY (\d+) @ ([\d.]+) \((.*)\)", detail)
        pending = re.match(r"opened below the trigger \(([\d.]+) < ([\d.]+)\)", detail)
        if fill:
            basis = "Opening ask" if fill[3].startswith("ask,") else "Modelled from session data"
            lines += ["Action: BUY", f"Quantity: {fill[1]}", f"Fill price: ₹{float(fill[2]):,.2f}", f"Pricing: {basis}"]
        elif pending:
            lines += ["Status: Awaiting session check", f"Opening price: ₹{float(pending[1]):,.2f}", f"Buy trigger: ₹{float(pending[2]):,.2f}"]
        else:
            lines += [html.escape(detail)]
    return "\n".join(lines)
