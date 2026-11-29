# -*- coding: utf-8 -*-
"""
resting_order_alerts.py -- the AUTOMATIC evening alert of policy P's resting entry orders (AGENTS rules 13 and 21).

Before this job the pre-market orders only existed when the owner ran `python order_sheet.py --capital N --log` by hand, so on a day it was
not run nothing was sent and the forward test of the validated entry path never started.  This job does the same computation on a schedule:

  python resting_order_alerts.py              # evening run: builds tomorrow's orders, sends ONE Telegram message, records them in the trade ledger
  python resting_order_alerts.py --dry-run    # compute and print only: send nothing, write nothing
  python resting_order_alerts.py --capital 100000   # account value for the 10 x 10% sizing (default env RESTING_ORDER_CAPITAL or 100000)

What it does (nothing about the rules changes; it calls the same functions as order_sheet.py):
  1. Order day = the next NSE session after the run date (weekends and exchange holidays skipped).
  2. Eligible IPOs: order_sheet.resting_candidates(order_day, Params(), refresh=True), i.e. core.honest_backtest.preview_resting_entry on completed
     sessions only (the shared candle cache lags one session; the names near their listing high are refreshed from Upstox in memory).
  3. Sizing: core.order_sheet.build_resting_entries (10 slots of 10 percent, whole shares), slots already used = ACTIVE / PAPER_ONLY positions.
  4. Freshness: data older than the last completed session by 2 or more sessions WITHHOLDS the orders (same rule as order_sheet.py); 1 session
     is reported as a note.  A stale or withheld run is sent as a loud warning and does not count as sent, so a later start retries.
  5. Records each order as an ORDER_GENERATED event in the append-only trade ledger (source resting_order_alerts.py) so fills can be reconciled
     (`python trade_ledger.py fill SYMBOL PRICE`), and writes one heartbeat per order day to system_audits (audit_type RESTING_ORDERS_ALERT).

Not done by this job: placing orders at the broker (you place the stop-limit buys), recording fills (you run trade_ledger.py fill), S3 (own job).
Evidence tier: a run of this job is PLUMBING for the forward test.  It says nothing about edge (AGENTS rule 11).
"""

import argparse
import html
import os
from datetime import datetime, timedelta, timezone

import pandas as pd
from core.session_dates import session_date
from core import s3_refresh

PREFIX = "P RESTING ORDERS"
AUDIT_TYPE = "RESTING_ORDERS_ALERT"
SOURCE = "resting_order_alerts.py"


REFRESH_RETRIES = 2             # extra refresh attempts when the data is still a session behind
REFRESH_RETRY_WAIT_S = 60


def compute_with_retry(compute, lag_of, retries: int = REFRESH_RETRIES, wait_s: float = REFRESH_RETRY_WAIT_S, sleep=None, log=print):
    """
    compute() -> result; lag_of(result) -> sessions behind.  Re-runs compute while the data is behind (lag of 1 or more), at most `retries` more times,
    and returns the last result.  A transient Upstox failure then does not decide the day's order list.
    """
    import time
    sleep = sleep or time.sleep
    res = compute()
    for attempt in range(1, retries + 1):
        lag = lag_of(res)
        if lag == 0:
            break
        log(f"[data is {lag} session(s) behind: retry {attempt} of {retries} in {wait_s:.0f}s]")
        sleep(wait_s)
        res = compute()
    return res


def session_lag(data_asof, expected, is_trading_day) -> int:
    """Completed sessions between the median candle date (data_asof) and the last completed session (expected); 99 when unknown."""
    if data_asof is None:
        return 99
    return max(0, sum(1 for d in pd.date_range(session_date(data_asof) + pd.Timedelta(days=1), session_date(expected))
                      if is_trading_day(d.date())))


def _slot_cap() -> int:
    """The policy P slot cap, read from the single source of truth (core/portfolio_caps via SheetConfig; AGENTS rule 18), never hard-coded here."""
    from core.order_sheet import SheetConfig
    return int(SheetConfig().hard_cap)


NEAR_TRIGGER_PCT = 5.0         # an order whose trigger is within this distance of the last close can plausibly fill in one session


def distance_pct(trigger: float, last_close) -> "float | None":
    """Percent the last close must rise to reach the trigger (negative when the close is already above it); None when unknown."""
    try:
        lc = float(last_close)
    except (TypeError, ValueError):
        return None
    return (float(trigger) / lc - 1.0) * 100.0 if lc > 0 else None


def build_message(entries: list, skipped: list, order_day: pd.Timestamp, data_asof, expected: pd.Timestamp, lag: int,
                  warnings=None, n_held: int = 0, capital: float = 0.0, refresh_note: str = None, extra_lines: list = None,
                  last_closes: dict = None, n_paper: int = 0) -> dict:
    """
    Pure message builder (Telegram HTML, all dynamic text escaped).  Returns dict(text, n_orders, withheld, actionable).
    withheld = the data is 2 or more sessions old: no order is listed and the run is not recorded as sent.
    last_closes (symbol -> last completed close) adds the distance to each trigger and a one-line summary; no order is dropped or reordered by it.
    """
    e = html.escape
    last_closes = last_closes or {}
    withheld = lag >= 2
    asof_s = str(pd.Timestamp(data_asof).date()) if data_asof is not None else "n/a"
    lines = [
        f"<b>{PREFIX}</b>", "",
        f"Orders for: {order_day.strftime('%d %b %Y')}",
        f"Data: {asof_s}",
        f"Data status: {'STALE' if withheld else ('1 session behind' if lag == 1 else 'Fresh')}",
        f"Capital: ₹{capital:,.0f}",
        f"Slots used: {n_held} of {_slot_cap()}",
        f"Paper-only positions: {n_paper} (no P slot)",
    ]
    lines += list(extra_lines or [])           # today's automatic forward-test fills / exits / expiries (core.resting_runtime.format_exec_lines)
    if withheld:
        lines += ["", f"🚫 <b>ORDERS WITHHELD</b>: the candle data is {('many' if lag >= 99 else lag)} session(s) older than {expected.date()}. "
                      f"Orders built on stale data can name the wrong levels. Nothing was recorded; the job will retry."]
    elif entries:
        dists = {x.symbol: distance_pct(x.trigger, last_closes.get(x.symbol)) for x in entries}
        known = [d for d in dists.values() if d is not None]
        if known:
            near = sum(1 for d in known if d <= NEAR_TRIGGER_PCT)
            nearest = min(dists, key=lambda s: dists[s] if dists[s] is not None else 1e9)
            lines += ["", f"Orders within {NEAR_TRIGGER_PCT:.0f}% of trigger: {near} of {len(entries)}",
                      f"Nearest: {e(nearest)} ({dists[nearest]:+.1f}%)"]
        lines += ["", "🛒 <b>PLACE BEFORE THE OPEN</b> (stop-limit BUY, validity DAY, re-place each session):"]
        for x in entries:
            d = dists.get(x.symbol)
            # one short line per fact and a blank line between orders: a Telegram phone screen reads this as separate cards, not one block
            lines += [
                "",
                f"<b>{e(x.symbol)}</b>",
                "Action: BUY",
                f"Quantity: {x.quantity}",
                f"Trigger: ₹{x.trigger:,.2f}",
                f"Limit: ₹{x.limit:,.2f}",
                f"Stop alert: ₹{x.stop_alert:,.2f}",
                f"Capital at risk: {x.risk_pct_of_capital:.2f}%",
                f"IPO age: {x.age} days",
                f"R:R: {x.rr:.2f}",
            ]
            if d is not None:
                lines.append(f"Trigger distance: {d:+.1f}% from last close")
        lines += ["", "Expected activity: replay averaged about one new entry a week; this is not a forecast.",
                  "Execution tracking: paper forward using quotes, minute bars and measured or modelled spreads.",
                  "Broker corrections: use trade_ledger.py fill / sell only for a real fill or sale that differs.",
                  "Fill check: within +0.5% of the trigger."]
    else:
        lines += ["", "💤 <i>No eligible resting orders for the next session.</i>"]
    if skipped and not withheld:
        lines += ["", "⏭️ <b>Skipped:</b> " + "; ".join(e(str(s)) for s in skipped[:6])]
    if lag == 1 and not withheld:
        lines += ["", f"ℹ️ <i>Data is as of {asof_s}, one session behind {expected.date()} (the shared cache lags by design; names near their listing high "
                      f"were refreshed). Trigger levels do not change, but eligibility ignores {expected.date()}'s bar for the other names.</i>"]
    if refresh_note:
        lines.append(f"ℹ️ <i>{e(refresh_note)}</i>")
    for w in (warnings or []):
        lines.append(f"  ! {e(str(w))}")
    return dict(text="\n".join(lines), n_orders=0 if withheld else len(entries), withheld=withheld,
                actionable=bool(withheld or entries))


def already_sent(audits_col, order_day: pd.Timestamp) -> bool:
    """True when a FRESH (not stale, not withheld) alert for this order day was already sent: the second start must not repeat it."""
    try:
        doc = audits_col.find_one({"audit_id": f"resting_orders_{order_day.date()}"})
    except Exception:
        return False
    return bool(doc and doc.get("sent") and not doc.get("withheld")
                and doc.get("exec_ok", True) and doc.get("ledger_ok", True))


def ledger_has_order(ledger_col, symbol: str, order_day: pd.Timestamp) -> bool:
    """
    True when this job already recorded an ORDER_GENERATED event for `symbol` and `order_day`.  The ledger is insert-only (AGENTS rule 32), so a retry
    after a failed Telegram send must not append the same order again.  A lookup that fails counts as "not recorded" only when the collection is
    missing; any other error is raised so the run fails loudly instead of risking a duplicate.
    """
    if ledger_col is None:
        return False
    return ledger_col.find_one({"event_type": "ORDER_GENERATED", "source": SOURCE, "symbol": symbol,
                                "payload.order_date": str(order_day.date())}) is not None


def record_run(audits_col, order_day: pd.Timestamp, **fields) -> None:
    if fields.get("exec_ok") is True:
        fields.setdefault("exec_waiting", [])
        fields.setdefault("exec_error", None)
        fields.setdefault("exec_refresh", {})
    doc = dict(audit_type=AUDIT_TYPE, date=str(order_day.date()), timestamp=datetime.now(timezone.utc), triggered_by=SOURCE, **fields)
    audits_col.update_one({"audit_id": f"resting_orders_{order_day.date()}"}, {"$set": doc}, upsert=True)


def settlement_failure_message(order_day, run_day, report: dict) -> str:
    """A short action card; the traceback and refresh diagnostics stay in the job logs."""
    e = html.escape
    missing = report.get("waiting", []) + report.get("exit_waiting", [])
    symbols = sorted({str(line).split(":", 1)[0] for line in missing})
    lines = ["<b>P ORDERS PAUSED</b>", "",
             f"<b>Orders for:</b> {pd.Timestamp(order_day).strftime('%d %b %Y')}",
             f"<b>Session being checked:</b> {pd.Timestamp(run_day).strftime('%d %b %Y')}", ""]
    if missing:
        lines += ["<b>Reason:</b> complete price data or recovery checks are pending.", "",
                  f"<b>Affected names ({len(symbols)})</b>"]
        lines += [e(symbol) for symbol in symbols]
    else:
        lines += ["<b>Reason:</b> the settlement job encountered an error. Review its execution log."]
    if report.get("filled") or report.get("sold") or report.get("day0_stops"):
        lines += ["", "<b>Already recorded before the pause</b>",
                  f"Paper-forward fills: {len(report.get('filled', []))}",
                  f"Sales: {len(report.get('sold', []))}",
                  f"Stop decisions: {len(report.get('day0_stops', []))}"]
    lines += ["", "🚫 <b>ORDERS WITHHELD</b>", "No new P buy orders were generated by this run.",
              "Orders resume only after settlement succeeds."]
    return "\n".join(lines)


def evening_execution(run_day: pd.Timestamp, capital: float, dry_run: bool) -> dict:
    """
    The automatic forward test, evening half (core/resting_jobs.run_evening): price the orders that did not fill at the open from the day's 1-minute
    bars, check the fill day's close against the initial stop, settle exits the open-time job could not.  Candles of the names involved are refreshed in
    memory so the run day's bar is there.
    """
    import s3_paper_alerts as S3A
    from core import resting_runtime as rt, s3_refresh
    from core.resting_jobs import run_evening
    from db import get_instrument_key_mapping
    token = os.getenv("UPSTOX_ACCESS_TOKEN")
    now_ist = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30)))
    deps0 = rt.build_deps(SOURCE, token, capital, dry_run=dry_run, now_ist=now_ist)
    needed = rt.symbols_needed(deps0, run_day.date())
    mapping = get_instrument_key_mapping()
    candles = {}
    for s in needed:
        df = rt.daily_from_cache(s)
        if (df is None or df.empty) and token:
            key = mapping.get(s)
            if key:
                raw, _ = s3_refresh.fetch_upstox_daily(s, key, token, run_day - pd.Timedelta(days=120), run_day)
                if raw:
                    df = s3_refresh.parse_upstox_candles(raw)
        if df is not None and not df.empty:
            candles[s] = df
    _frep = None
    if candles:
        candles, _frep = s3_refresh.refresh_candles(candles, set(), needed, s3_refresh.last_complete_date(now_ist, run_day), token,
                                                     mapping, is_holiday=S3A._is_holiday)
    deps = rt.build_deps(SOURCE, token, capital, dry_run=dry_run, now_ist=now_ist, candles=candles)
    report = run_evening(deps, run_day.date())
    if _frep is not None:
        diagnostics = s3_refresh.describe(_frep)
        for line in diagnostics:
            print(f"[settlement refresh] {line}")
        report["refresh"] = _frep
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital", type=float, default=float(os.getenv("RESTING_ORDER_CAPITAL", "100000")))
    ap.add_argument("--dry-run", action="store_true", help="print only: send nothing, write nothing")
    ap.add_argument("--today", default=None, help="override the run date (YYYY-MM-DD), for testing")
    ap.add_argument("--force", action="store_true", help="run even if a fresh alert for the order day was already sent")
    a = ap.parse_args(argv)
    try:
        import sys
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")     # emoji in the message must not crash a Windows console run
    except Exception:
        pass

    import order_sheet as osh
    from core.honest_backtest import Params
    from core.order_sheet import SheetConfig, build_resting_entries
    from core.trade_guard import default_is_trading_day, previous_trading_day
    from s3_paper_alerts import enable_exchange_holidays, next_session, _closed
    from db import positions_col, system_audits_col, trade_ledger_col, SCANNER_VERSION
    from utils import send_telegram_msg

    if positions_col is None or system_audits_col is None:
        raise SystemExit("MongoDB is not connected")
    if not enable_exchange_holidays():
        print("WARNING: NSE holiday list unavailable, only weekends are skipped when picking the order day")
    # A delayed cron may start after IST midnight, before the new session opens.
    # Settle the last COMPLETED trading session, not the new calendar date.
    if a.today:
        run_day = session_date(a.today)
    else:
        run_day = s3_refresh.last_complete_date(datetime.now(timezone.utc))
        for _ in range(60):
            if default_is_trading_day(run_day.date()):
                break
            run_day -= pd.Timedelta(days=1)
        else:
            raise RuntimeError("no completed trading session found in calendar")
    if _closed(run_day) and not a.force:
        print(f"{run_day.date()} is a weekend or an exchange holiday: no session to report (use --force to run anyway)")
        return
    order_day = next_session(run_day)
    if not a.dry_run and not a.force and already_sent(system_audits_col, order_day):
        print(f"Resting-order alert for {order_day.date()} was already sent with fresh data; nothing to do (use --force to run again)")
        return

    # automatic forward test first: fills and exits settled today change which names are held, so they must precede tomorrow's order list
    import time
    from core import resting_runtime as rt
    exec_exc, exec_rep = None, {}
    completed = {k: [] for k in ("filled", "expired", "sold", "deferred", "day0_stops", "pending", "notes")}
    retries = 0 if a.dry_run else REFRESH_RETRIES
    for attempt in range(1 + retries):
        exec_exc = None
        try:
            latest = evening_execution(run_day, a.capital, a.dry_run)
            # Writes from an earlier partial attempt are idempotent, so a retry's
            # report omits them. Preserve completed work while replacing waits.
            for key, items in completed.items():
                for item in latest.get(key, []):
                    if item not in items:
                        items.append(item)
            exec_rep = dict(latest, **completed)
            if exec_rep.get("waiting") or exec_rep.get("exit_waiting"):
                raise RuntimeError("settlement has unresolved data or recovery gaps")
            break
        except Exception as e:
            exec_exc = e
            if attempt < retries:
                print(f"[settlement retry {attempt + 1} of {retries} in {REFRESH_RETRY_WAIT_S}s: {e}]")
                time.sleep(REFRESH_RETRY_WAIT_S)
    exec_lines = rt.format_exec_lines(exec_rep, "after the close")
    if exec_exc is not None:
        print(f"[settlement failed] {type(exec_exc).__name__}: {exec_exc}")
        for line in exec_rep.get("waiting", []) + exec_rep.get("exit_waiting", []):
            print(f"[settlement waiting] {line}")
        text = settlement_failure_message(order_day, run_day, exec_rep)
        print(text)
        if not a.dry_run:
            sent = send_telegram_msg(text, disable_notification=False)
            record_run(system_audits_col, order_day, sent=bool(sent), withheld=True, n_orders=0,
                       capital=a.capital, exec_ok=False, exec_error=f"{type(exec_exc).__name__}: {exec_exc}", ledger_ok=True,
                       exec_waiting=exec_rep.get("waiting", []) + exec_rep.get("exit_waiting", []),
                       exec_refresh={k: v for k, v in (exec_rep.get("refresh") or {}).items() if k != "selected"})
        raise exec_exc
    cfg = SheetConfig(capital=a.capital)
    from core.order_sheet import policy_p_slots_used
    held_docs = list(positions_col.find({"status": {"$in": ["ACTIVE", "PAPER_ONLY", "CLOSED", "PAPER_CLOSED"]}},
                                     {"_id": 0, "symbol": 1, "status": 1, "entry_source": 1, "exit_settled": 1}))
    slots_used = policy_p_slots_used(held_docs)                    # policy P slots only: a PAPER_ONLY row (shelf, overflow) is not a P trade
    n_paper = len({d["symbol"] for d in held_docs if d.get("status") == "PAPER_ONLY"})
    expected = pd.Timestamp(previous_trading_day(order_day.date()))
    # A run that is still a session behind after the refresh is retried BEFORE anything is sent or recorded: re-sending later would leave the first
    # list's ORDER_GENERATED events in the insert-only ledger as phantom orders if the lists differ (2026-11-11 audit).
    cands, notes, data_asof, rep = compute_with_retry(
        lambda: osh.resting_candidates(order_day, Params(), with_asof=True, refresh=True),
        lambda r: session_lag(r[2], expected, default_is_trading_day), retries=0 if a.dry_run else REFRESH_RETRIES)
    lag = session_lag(data_asof, expected, default_is_trading_day)
    refresh_note = None
    if rep is not None:
        refresh_note = (f"candle refresh: {len(rep['selected'])} name(s) near their listing high, {rep['fetched']} fetched, "
                        f"{rep['updated']} updated, {len(rep['failed'])} failed"
                        + (f", {len(rep['still_old'])} still on an older bar" if rep.get("still_old") else "")
                        + (f"; {rep['note']}" if rep.get("note") else ""))
        print(f"[{refresh_note}]")
    entries, skipped, warnings = ([], [], []) if lag >= 2 else build_resting_entries(cands, slots_used=slots_used, cfg=cfg)
    last_closes = {c["symbol"]: c.get("last_close") for c in cands}
    msg = build_message(entries, skipped, order_day, data_asof, expected, lag, warnings, slots_used, a.capital, refresh_note, extra_lines=exec_lines,
                        last_closes=last_closes, n_paper=n_paper)
    print(msg["text"])
    if a.dry_run:
        if exec_exc is not None:
            raise exec_exc
        return

    ledger_error = None
    if entries and not msg["withheld"]:
        asof_s = str(pd.Timestamp(data_asof).date()) if data_asof is not None else None
        try:
            from core.ledger import append as ledger_append, ensure_indexes as ledger_indexes
            if trade_ledger_col is not None:
                ledger_indexes(trade_ledger_col)
            n_new = 0
            for x in entries:
                if ledger_has_order(trade_ledger_col, x.symbol, order_day):
                    continue                    # a retry (e.g. after a failed Telegram send) must not duplicate the order in the insert-only ledger
                ev = ledger_append(trade_ledger_col, "ORDER_GENERATED", x.symbol,
                                   dict(order_date=str(order_day.date()), data_asof=asof_s, capital=a.capital, **x.__dict__),
                                   SOURCE, code_version=SCANNER_VERSION)
                if ev is None:
                    raise RuntimeError(f"ledger append returned nothing for {x.symbol}")
                n_new += 1
            print(f"recorded {n_new} new ORDER_GENERATED event(s) in the trade ledger ({len(entries) - n_new} already recorded)")
        except Exception as led_err:
            ledger_error = f"{type(led_err).__name__}: {led_err}"
            print(f"(ledger not fully written: {ledger_error})")
            # the orders still go out (they are what you act on), but the gap must be visible, not silent
            msg["text"] += "\n⚠️ <b>Ledger not fully written</b> (" + html.escape(ledger_error) + "); a fill cannot be reconciled until this is fixed."

    sent = send_telegram_msg(msg["text"], disable_notification=not msg["actionable"])
    record_run(system_audits_col, order_day, sent=bool(sent), withheld=msg["withheld"], n_orders=msg["n_orders"], n_held=slots_used,
               capital=a.capital, data_asof=(pd.Timestamp(data_asof).to_pydatetime() if data_asof is not None else None), lag=lag,
               ledger_ok=ledger_error is None, ledger_error=ledger_error,
               exec_ok=exec_exc is None, exec_error=(f"{type(exec_exc).__name__}: {exec_exc}" if exec_exc is not None else None))
    if exec_exc is not None:
        raise exec_exc                          # fail the workflow run so the failure is visible; the alert above was still sent
    if not sent or ledger_error is not None:
        raise RuntimeError(ledger_error or "Telegram send failed; order alert will retry")


if __name__ == "__main__":
    main()
