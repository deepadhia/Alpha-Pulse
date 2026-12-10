# 📋 Changelog — AlphaPulse (IPO-Base-Scanner)

All notable changes, quantitative safeguards, and alerting architecture updates are documented in this file.

---

## [v3.8.18-patch] - 2026-12-10: S3 paper book 1.2.0: sale = next official open, decided on the official close

* Owner asked that an old-IPO (S3) sale be the next day's open price only, entries unchanged. SUNSHINE's displayed stop fell 546.75 -> 541.31 between 8 and 9 Dec because the evening job builds the same-day bar from the last 30-minute candle (607.50 on 8 Dec) and the official daily close (601.45) replaced it the next morning; the trail is recomputed from the bars each run. Measured against Upstox on four held names over five sessions, the two closes differ by up to about 1%.
* S3 paper book 1.2.0 (rule 25; `S3_PAPER_COHORT` now 1.0.0, 1.1.0, 1.2.0, pooled: no S3 position had closed under any version): `core/s3_autofill.py` EXEC_VERSION 4.0.0. `autoclose` records the sale at the sale session's official open with no spread, no real-bid walk and no lower-circuit deferral (`exit_model` official_next_open). The evening 30-minute close is only a provisional alert; the engine reports a sale once the official close of the decision day is in the data, so it is recorded the following evening, at the open it would have been sold at. `mark_pending_exits`, `exit_pending` and the 09:15 S3 sale (`core/s3_open_exec.py`) are removed; the 09:15 job still fills S3 buys against the real ask (unchanged). Paper rules and their fingerprint are unchanged; `SCANNER_VERSION` untouched; policy P's sales are untouched.
* Not changed: the evening marks and the displayed trailing stop still use the provisional bar and can move by up to about 1% when the official close replaces it.

---

## [v3.8.17-patch] - 2026-12-10: problem-only daily Telegram, compact weekly and monthly reviews, unsettled sales no longer vanish

* Owner found the evening report confusing and asked for a message only on an issue plus weekly and monthly reviews. `daily_report.py` now sends a short "needs attention" message only when a job failed or the snapshot has warnings (`DAILY_REPORT_MODE=issues`, default); `always` or `--full` gives the redesigned full evening report. `core/daily_report.py` gained `issues()` and `build_alert()`.
* `core/period_review.py` rewritten compact: two lines per holding and per closed trade, short strategy names, no verdict text, profit factor only at the pre-registered count, switched-off books omitted (`SHOW_SWITCHED_OFF = False`).
* Fix: a stop-loss sale waiting for its final price (`exit_settled` not true) was dropped from every list. The snapshot now carries it as `sold_unsettled` (shown, never counted in results); the old "left out of the results" warning is removed.
* No trading rule, fill model, record or version changed; `SCANNER_VERSION` untouched. Details in SESSION_HANDOFF section 29.

---

## [v3.8.16-patch] - 2026-12-05: weekly and monthly reviews rebuilt; no pooled results

* Owner asked for proper weekly and monthly reviews. Four old messages pooled different books: the weekly audit's "Performance Snapshot" (one win rate over every CLOSED record in `positions`, no cost, no cohort filter), the scanner's Sunday `weekly_summary` and 1st-of-month `monthly_review` (counts, "Live Book Highlights", an unexplained "Evidence Store x/50"), and the monthly inventory (counts only, no S3). None covered the S3 book.
* New `core/period_review.py` + `period_review.py`: one weekly review (Saturday, after the data audit in weekly-audit.yml) and one monthly review of the previous month (1st, monthly-strategy-audit.yml via `monthly_strategy_audit.py`), built from the same snapshot as the evening report and dashboard. Per strategy: what was bought and sold in the period, holdings, all closed trades so far after the 1% cost, profit factor closed-only and including open trades (monthly adds excluding the best 3), verdict progress (20 / 40), a version split when a book holds more than one version; switched-off books in one section; job problems first. Sent with priority "report" (delivered under TELEGRAM_MODE=paper), once per period (system_audits WEEKLY_REVIEW / MONTHLY_REVIEW).
* `weekly_audit_report.py` now messages only failed checks (priority "problem"); its warnings and repairs appear in the weekly review as "Data checks" (its pooled PERFORMANCE_GATE findings are left out). The scanner's `weekly_summary` / `monthly_review` modes call the new reviews; their schedules stay (that job also refreshes the instrument mapping) and the once-per-period record stops repeats. `core/monthly_review.py` removed.
* Snapshot fixes: holdings bought on the latest session (no price yet) are counted (S3 showed 3 of 4); rows carry the version that priced them. Dashboard overview tiles no longer pool a win rate and average across books (they show the main strategy).
* Validation: full suite passes; both reviews previewed read-only on production data (no send).

---

## [v3.8.15-patch] - 2026-12-05: today's-book check and order-book pricing for P; S3 paper book 1.1.0

* Owner asked for the same realistic open-time execution in both paper books. P's `RESTING_VERSION` 1.1.0 -> 1.2.0 (AGENTS rule 41): an open-time quote is used only when it is today's live book (snapshot taken today at or after 09:15 IST and a trade today, from Upstox `last_trade_time`); otherwise WAIT and the evening models price the day. Verified live on Saturday 2026-12-05: the Upstox snapshot carries the fetch time while the book is Friday's (last trade Friday 15:50), so a timestamp-only check (Learning-Lab's) would accept a stale book. A gap-up buy now walks the visible ask levels up to the limit and an open sale walks the visible bids (a 4 Dec audited book had 1 share at the best ask); shares beyond the visible book are priced at the limit / one tick under the last bid and flagged `depth_shortfall`. Records gain fill_best_ask, fill_ask_qty, fill_depth_shortfall, exit_best_bid, exit_bid_qty, exit_depth_shortfall. P's scorecard splits cohorts by resting_version, so 1.2.0 trades are counted apart from the 1.1.0 trades.
* S3 paper book 1.1.0 (AGENTS rule 36: the recorded fill convention changed in v3.8.14 without a version bump). Paper rules and fingerprint are unchanged; the open-time logic is now P's single implementation (`core/s3_open_exec.py` calls `core/resting_exec.py`). `S3_PAPER_COHORT` pools 1.0.0 and 1.1.0: identical signals and exits, and a re-price of three 1.0.0 fills with the new model differed by at most 0.2%. Every record names its fill and exit model.
* SCANNER_VERSION untouched. Validation in SESSION_HANDOFF section 27.

---

## [v3.8.14-patch] - 2026-12-05: release today's execution, reporting and entry-date fixes

* Owner approved deploying the accumulated 5 Dec changes after validation. Preserve accepted entry_date on same-trade updates so naive UTC re-saves cannot shift it backwards and trigger premature time exits. The prior approved production date repairs are documented in SESSION_HANDOFF; this release does not replay those writes or rewrite historical exits.
* Add the shared dashboard/report snapshot and evening report, Telegram delivery modes, and owner-requested switches that stop new intraday/shelf/range/hourly entries while keeping data maintenance and management of existing positions. P resting and S3 remain enabled. Repository variables keep their documented defaults.
* S3 execution is explicitly versioned 3.0.0: fresh-session quote checks, visible bid/ask depth pricing at the open, automatic stop-sale tracking, minute-bar/spread and next-open model fallbacks. P's RESTING_VERSION remains 1.1.0; no change to its decision-price convention. This is paper execution, not verified broker fills; S3 historical fills remain as recorded.
* Dashboard publishing is hard-disabled in the workflow pending separate Access verification. Include the application HTML despite the global *.html ignore rule; generated dashboard/data.json remains ignored and is not committed. The scheduled snapshot/report workflow can run without publishing the site.
* Validation: full suite 636 passed (four dependency warnings), all 12 workflow YAML files parsed. Fixed test isolation (no live DB), outdated exit-emoji assertions, short consolidation fixtures that never reached the tested path, and an empty listing fixture that returned before the intended market-close cleanup. Production rules were not weakened to satisfy the tests. Cached legacy parity: EXACT MATCH, 203 trades in both engines, zero missing/extra/P&L mismatches (858 symbols, 871 listing records). No .env access, production repair, broker order or manual Telegram send performed during this release validation.

---

## [v3.8.13-patch] - 2026-12-02: delivery failure visibility and defensive exit cards

* Reproduced four failures before fixing them. S3 previously returned normally when Telegram returned False; it now records sent=False and raises, so the workflow is visibly failed and remains eligible for retry. Existing order persistence and fill rules are unchanged.
* Exit-card settlement requires an explicit True flag. Missing/NaN flags no longer falsely show settled paper execution. Missing, invalid or non-finite price/return fields render Unavailable instead of crashing or displaying nan/inf; negative holding periods are not presented as valid durations.
* Monthly review JSON is saved before attempting delivery. Delivery outcome (sent/failed/not_requested) is persisted even when Telegram rejects the report or raises; --no-telegram makes no send attempt.
* Validation: 419 selected tests passed, including required core suite and the four originally failing regressions. No .env, production database write, Telegram send or broker action used in verification. Trading rules, prices, sizing and milestone/cohort versions remain unchanged. Next actual delivery has not been independently checked.

---

## [v3.8.12-patch] - 2026-12-02: concise alert cards, missing-date safety and honest monthly inventory

* Owner asked for substantially more readable alerts. Preserve vertical cards and bold symbols; remove decorative borders, technical commands, unsupported fill-tolerance/frequency boilerplate, long per-stock execution caveats and routine refresh telemetry from P messages. Keep quantity, trigger, limit, stop, risk and trigger distance. Detailed refresh diagnostics remain in console output; paper/broker execution distinctions remain explicit.
* Exit cards use short book/status labels. Full alerts retain prices and reason; the daily portfolio shows compact exits from its own session rather than repeating four older exits each day. Scanner records are labelled SCANNER BOOK, not verified LIVE. Fills and unfilled orders are split into stock cards; setup labels avoid LISTING_BREAKOUT enum text in stop updates. Rendered actual templates offline into HTML/Markdown and visually checked a layout image (synthetic fixtures; no messages sent).
* Reproduced SMT's NaTType.normalize exception in the shared date helper. Missing exchange dates now raise ValueError, which closed-metric derivation already handles; valid prices can still be displayed while missing dates are not invented. Invalid candle dates continue to fail validation.
* S3 now selects the last completed trading session (including early/delayed runs), deduplicates against that session and retries stale collection before any fills/orders/message writes. Retries stop when their estimated duration would exceed a 600-second refresh budget. Persistent staleness still withholds new orders; no eligibility, execution-price or exit rule changed.
* Replaced the misleading monthly pooled scorecard with a version/source-isolated book inventory. Removed pooled win rates, historical "proof", the default "zero leaks" assertion, outdated upper-body-gate claims and hardcoded alpha directives. Current symbol-keyed positions cannot establish complete trade history or profitability. Missing-date/legacy rows are excluded explicitly; active/pending/closed counts stay separate.
* S3 fill-day display no longer shows a peak below its current observed return (the pasted VEEGALAND card showed +2.3% P&L and +0.0% peak). This is a presentation lower bound only; the stored execution/exit model and S3 parameters are unchanged.
* Validation: 410 selected tests passed; 70 focused checks (including three additional cases), 25 formatter/operational checks and 25 S3/readability checks (one additional case) passed after final refinements. 414 distinct cases across these runs. No .env access, production database writes, Telegram send or broker action during validation. GitHub CLI authentication is unavailable in this session, so the latest live logs/delivery were not independently verified. Milestone/rule versions and trading formulas remain unchanged.

---

## [v3.8.11-patch] - 2026-11-29: completed-session midnight retries; frozen closed metrics

* Live logs confirm the delayed 26 Nov cron started at 22:38 UTC (27 Nov 04:08 IST), tried settling 27 Nov before it opened and sent a false pause. Automatic runs now select the last completed trading session using the existing 15:45 cutoff and holiday calendar; successful preceding-evening orders hit the same idempotency key. Explicit --today remains available.
* Shadow tracking overwrote closed trades' P&L/duration/peak metrics with post-exit quotes. Closed rows now retain those trade metrics; shadow tracking can still refresh current_price. Exit cards derive return/duration from recorded entry/exit prices/dates rather than later quote metrics. No exit-price or trading-rule change.
* Nightly audit checks RESTING_AUTOFILL against its ENTRY_ACCEPTED ledger record rather than requiring a scanner signal. SFCTECH's confirmed 27 Nov paper fill is not a scanner lifecycle error; a missing ledger entry still fails the check.
* Focused closed-metrics audit defaults to read-only, verifies the ledger chain and reports active books/P audit status. Apply mode and the weekly closed-metric repair cover CLOSED and PAPER_CLOSED, write intent/completion NOTE events containing before/after values, and compare old record fields before updating only pnl_pct/days_held. Invalid prices/dates are not guessed. No broker action or Telegram send.
* Validation: 402 selected tests passed, including required core checks. Midnight session selection and inconsistent displayed returns were reproduced before fixes. Production read-only audit/repair results are recorded separately in the handoff after execution; no claim of complete DB reconciliation from green workflow status alone.
* Production follow-up: read-only run 46293844058 verified the ledger and found three metric corrections. Apply run 46294048688 corrected PARASHLTH (+2.7107%, 9 days), SKYWAYS (-4.3727%, 4 days), and RENTOMOJO duration (23 days; P&L had already been corrected to +0.03% by weekly audit). Six successful P audit records had stale failure diagnostics cleared with backup NOTE events. Read-back showed zero remaining closed-metric corrections and the post-write ledger chain was intact. Later focused tests: 40 passed (404 distinct tests across validation runs). Closed historical peak/drawdown values are not reconstructed by this repair.

---

## [v3.8.10-patch] - 2026-11-25: exit cards identify book and settlement status

* Exit-decision alerts and recent exits share `core/exit_alerts.py`: stock name first, one field per line, no decorative borders. Escape dynamic reason/outcome text.
* Automatic P forward exits identify their separate paper book. Unsettled records show provisional P&L and awaiting-next-open status; settled paper exits distinguish opening-quote pricing from modelled pricing and remain explicitly broker-unverified. Scanner and shelf records do not claim a verified broker sale. The stop-job alert is explicitly an exit decision, not a completed sale.
* No stored record, trading threshold, exit calculation, sizing rule or rule version changed. Validation: 149 selected tests passed, then all seven exit-card tests passed after adding an integration check of the actual scanner alert and portfolio functions (150 distinct tests total). No production database access, `.env` access or Telegram sends were used for validation. Today's GitHub logs remain unverified because browser control stopped on URL identification.

---

## [v3.8.9-patch] - 2026-11-24: guard delayed morning backups; preserve partial settlement reports; release sold slots before buys

* **Delayed morning backups.** Recent GitHub cron backups started after market close while the dispatcher-triggered runs started near 09:15 IST. `run_morning` now checks the existing 09:45 cutoff before fetching or auditing quotes. A late invocation prints `Status: SKIPPED` and leaves session-data settlement to the evening job. It does not overwrite the successful morning heartbeat or send a redundant Telegram alert. The spread reader also excludes previously stored late, future, invalid or wrong-session samples before selecting its five valid opening samples. No historical audit rows or fills are rewritten.
* **Opening sales before buys.** Reproduced a buy being permanently expired for lack of a slot immediately before a successful same-open sale released that slot. Settle sales first, then apply the existing locked cap check to buys. A deferred sale still occupies its slot. This can change which forward orders fill from deployment; earlier results are not repaired or re-labelled.
* **Evening recovery.** Reviewed the unpublished cache bootstrap and settlement retry changes. Missing or empty caches fetch daily history before the normal refresh. Settlement retries up to twice, 60 seconds apart, before withholding orders; completed fills, sales and expiries remain in the final message across partial attempts, while resolved data waits are removed. Persistent failures still withhold new orders and fail the workflow. Tests mock waiting rather than altering production timing via a TESTING environment flag.
* **Provider dates.** Keep Upstox's documented inclusive daily end date and the separate historical/current-session intraday endpoints. Removed the unpublished extra-day assumption and redundant fallback requests. Retained the timezone correction: UTC half-hour rows and aware target dates are converted to IST before session matching. Reference: https://upstox.com/developer/api-documentation/get-historical-candle-data/.
* **Scope.** Entry thresholds, sizing, stop formulas, execution-price conventions, `RESTING_VERSION`, the six milestone versions and S3 paper parameters remain unchanged. These are operational fixes, not new evidence of profitability or broker fills. The external GitHub scheduler delay itself is not fixed; the existing Cloudflare dispatcher remains the primary morning trigger.
* **Validation.** 385 selected tests passed with isolated/mock services, including the required core suite. Cached legacy parity: EXACT MATCH, 203 trades on each side, zero missing/extra/P&L mismatches (858 cached symbols, 871 listing records). Opening-spread contamination, lost retry results and sale/buy ordering were reproduced before their fixes. No `.env`, production database, broker action or Telegram send was used for validation. The next scheduled market run remains unverified.

---

## [v3.8.8-patch] - 2026-11-17: historical catch-up before intraday refresh; clearer paused-order card; correct stop-update grade

* **Refresh defect reproduced.** With a Friday 11-13 cache, the historical response supplies Monday 11-16, but the old gap check still uses Friday and refuses the Tuesday 11-17 intraday fallback. The refresh now accounts for sessions supplied by the daily response. It permits the final completed session only when no earlier trading session remains missing, including when the original cache lag exceeds four calendar days but historical catch-up closes it. Incomplete sessions, genuine historical holes, overlap mismatches and invalid candles remain guarded.
* **P failure alert.** Lead with `P ORDERS PAUSED`, dates, affected symbols and `ORDERS WITHHELD`. Raw exceptions and per-symbol data diagnostics stay in console logs and the audit heartbeat (`exec_error`, `exec_waiting`, `exec_refresh`). Refresh diagnostics are no longer discarded by the evening settlement wrapper. New orders remain blocked until settlement succeeds.
* **SKYWAYS grade label.** The stop-update payload used a stale `grade` from another loop. It now reads the current position's grade. The shared exit calculation already read the current position and is unchanged. Replace the unsupported `ATR Trail` label with `Trailing stop`; this path does not calculate ATR.
* **Owner-selected layout.** Clean vertical cards across P orders, paused P orders, stop updates, portfolio positions and S3: bold stock name on its own line, one field per line, blank space between symbols, no decorative borders. Quantity, price, P&L, stop levels, stop distance, capital risk, grade and holding period are no longer combined on single lines. Stop updates identify paper/scanner/forward records. The ten-order P example is 2,456 HTML characters, within the existing 4,000-character chunk threshold.
* **Rules unchanged.** No entry threshold, stop formula, sizing, paper rule, execution-price convention or milestone version changed. These are data and presentation fixes.
* **Tests.** Reproduced the stale-refresh and grade-label defects before fixing them. Added multi-session catch-up/hole/incomplete-session checks, paused-card checks and vertical layout assertions. Broader selected suite: 374 passed; cached legacy parity EXACT MATCH (203 trades on each side, no mismatches). Real provider responses, production database state and deployment were not accessed in this session.

---

## [v3.8.7-patch] - 2026-11-13 (patch, no milestone bump): vertical formatting with clean card spacing; suppress cache telemetry in S3 Telegram alerts; clarify stop cushion

* **Why.** 1. Position and stop-loss metrics in the Daily Portfolio Report and S3 alerts were squashed horizontally into single lines (`CMP: ... • SL: ...`), making them hard to read on mobile Telegram screens.
  2. Informational cache pipeline warnings (`! last session built from 30-minute candles...`, `! 38 name(s) still on an older bar...`) were cluttering user-facing S3 Telegram order cards.
  3. The EOD portfolio report calculated stop distance relative to current price (`(SL - CMP) / CMP`), displaying misleading negative percentages like `EDELALTS SL: ₹1,630.55 (-17.4%)` that gave the false impression that a -17.4% risk was being taken.
* **1. Vertical layout & spacing (`streamlined_ipo_scanner.py`, `s3_paper_alerts.py`).** Formatted positions, stop loss adjustments, and S3 open positions vertically with indented lines (CMP, Stop Loss, Trailing Stop) and empty-line separation between cards, matching the high-readability layout of Policy P resting orders.
* **2. S3 Telegram alert filtering (`s3_paper_alerts.py`).** Suppressed cache pipeline notes (30-minute fallback, older bar notes, refresh failures) from public Telegram messages while keeping them logged in console and database telemetry.
* **3. EOD portfolio report stop-loss display (`streamlined_ipo_scanner.py`).** Updated `format_alphapulse_portfolio_report()` to display structural risk from entry alongside the current profit cushion: `Stop Loss: ₹{sl} ({sl_risk:+.1f}% from entry · cushion {cushion:.1f}%)`.
* **Tests.** Added test in `test_s3_alerts_scorecard.py` and `test_operational_audit.py` (both pass cleanly). Full regression suite passes.

---

## [v3.8.6-patch] - 2026-11-12 (patch, no milestone bump): operational audit fixes (timezone, completion records, withheld orders, portfolio lock, catch-up recovery, forward cohort isolation)

* **Why.** Comprehensive operational audit (`alpha-pulse-audit.md`, 12 Nov 2026) confirmed six distinct issues affecting settlement reliability, retries, and portfolio enforcement.
* **1. Timezone-safe date boundaries (`core/session_dates.py`).** Normalizes all candle timestamps and target dates to exchange session dates (IST). Fixed in `core/s3_refresh.py`, `core/resting_jobs.py`, and `order_sheet.py`. Resolves `TypeError: Cannot compare tz-naive and tz-aware timestamps`.
* **2. Completion records & retry guard (`resting_order_alerts.py`).** Fixed `n_held=slots_used` (was undefined `held`, raising NameError after sending). `already_sent()` now requires `exec_ok=True` and `ledger_ok=True` to suppress duplicate sends on workflow retries.
* **3. Orders withheld on settlement error (`resting_order_alerts.py`).** If settlement fails or has unresolved gaps, new order generation is halted, a `🚫 ORDERS WITHHELD` alert is sent, and no orders are published or appended to the ledger.
* **4. Shared portfolio cap enforcement (`core/resting_jobs.py`, `core/portfolio_caps.py`).** Acquires `portfolio_commit_lock`, enforces the global 10-slot cap before opening positions, and counts unsettled sales as occupying capital slots (`occupies_capital_slot`).
* **5. Catch-up recovery of unsettled orders (`core/resting_exec.py`, `core/resting_jobs.py`).** `unsettled_orders_through()` discovers all past `PLACED` orders across previous sessions, prices each against its original session, and replays missed closes with `_recover_position()`.
* **6. Forward cohort isolation (`core/forward_cohorts.py`, `streamlined_ipo_scanner.py`, `paper_scorecard.py`).** Isolates `entry_source == 'RESTING_AUTOFILL'` into `📋 P RESTING PAPER FORWARD` in daily reports and scorecards, ensuring simulated fills are never pooled into `LIVE BOOK`.
* **Tests.** Added `test_operational_audit.py` (18 tests). Full suite: 371 passed (0 failures). Parity: EXACT MATCH (211/211).

---

## [v3.8.5-patch] - 2026-11-11 (patch, no milestone bump): evening jobs ran one session behind; alert layout and labels

* **Why.** The owner doubted the day's Telegram alerts. Audit of 2026-11-11: both evening messages said the data was stale ("45 fetched, 0 updated"; S3 "do not trust today's orders") and the S3 orders were not stored. Rules, triggers, limits, stops and sizes recomputed exactly; the DATA was the defect.
* **Root cause 1 (all evening jobs).** Upstox HISTORICAL endpoints (daily, 30-minute, 1-minute) have no bars for the current session (checked 2026-11-11 22:04 IST: 0 bars); the INTRADAY endpoints return the full session (13 half-hour / 375 one-minute bars, OHLC equal to the live quote). The 30-minute fallback in `core/s3_refresh.py` only asked the historical endpoint, so it could never fetch today's bar after the close. Fix: `fetch_upstox_day_from_30m` asks `/v3/historical-candle/intraday/{key}/minutes/30` when the day is today (IST); `core/upstox_quotes.fetch_minute_bars` does the same for 1-minute bars (accepted only when the last bar is 15:25 or later, so a forming session is never priced). Past days never touch the intraday endpoint.
* **Root cause 2 (policy P list).** `order_sheet.refresh_p_candles` did not pass the exchange-holiday predicate, so after a holiday (cache ends Mon 11-09, Tue 11-10 closed, target Wed 11-11) the closed day looked like a skipped session and the 30-minute fallback was skipped. It now passes `s3_paper_alerts._is_holiday` (enabling it when unset).
* **Effect, measured on live data (dry run 2026-11-11 22:1x IST).** Refresh went from 45 fetched / 0 updated to 45 / 45 updated (median bar 11-09 to 11-11) and the P list CHANGED: FUSIONCX (14 candles on the stale data, one short of the 15 the order path needs), HDFIRE and ARMEE became eligible. With 9 free slots (the paper shelf row still counted) GERMAN, ADROITIND and GSPLTRANS fell out; after the slot fix below the list has 10 orders and only ADROITIND and GSPLTRANS (the farthest from their triggers) are left out. A stale list is therefore a wrong list, not only a warning.
* **S3 job (same shared refresh, dry run 2026-11-11).** Before: STALE, 10 names refreshed in the real 18:49 IST run. After: Data 2026-11-11, "Fresh", 194 of 217 names updated, 0 failed (the rest could not be rebuilt as a complete session, fewer than 12 half-hour bars, and stay at the earlier bar by design). To fit 217 names in the time budget, the current-session path skips two calls that cannot return the bar (the earlier-start daily retry and the historical 30-minute URL), and `EXTRA_BUDGET_S` is 480 s (a full refresh took about 260 to 290 s; the S3 workflow limit is 15 minutes).
* **Alert layout.** Policy P and S3 order messages: one block per order (header, Trigger, Limit, Stop alert, Age/R:R each on its own line, blank line between orders). P message adds the distance of each trigger from the last close, a one-line "n of N within 5%" summary and an honest fill-frequency note (replay: about one entry a week). No order is dropped or reordered by the display; orders stay DAY orders that are re-placed each session.
* **Shelf labels (PARASHLTH, 2026-11-11).** A `SHELF_BREAKOUT` is stored with grade LISTING_BREAKOUT and is PAPER_ONLY by policy (`LISTING_SHELF_LIVE_CAPITAL_ENABLED=0`). The EOD report now labels it "Shelf BO (paper-only setup)" (from the `SHELF_` signal id), the shelf alert no longer prints a tier size ("Size 60%") for a paper-only setup, and its tag reads "SHELF SETUP - PAPER ONLY, NOT POLICY P" instead of "PORTFOLIO FULL". Entry rules are UNCHANGED.
* **Open decision (not changed).** The leader-score gate applies only to `BREAKOUT`, not `SHELF_BREAKOUT`: PARASHLTH was rejected at 09:37 as a breakout (score 4 < 5) and admitted at 15:25 as a shelf breakout at +7.9% over the listing high. It affects only the paper book; changing it is a strategy change (new cohort, version bump) and is left to the owner.
* **Stability changes (plumbing only; no entry, exit or sizing rule changed).**
  * **P slots count policy-P trades only.** `core.order_sheet.policy_p_slots_used` = distinct ACTIVE symbols. The evening job counted every ACTIVE and PAPER_ONLY row, so the paper shelf entry PARASHLTH took a P slot and cut the list from 10 to 9. The message now reads "Slots used 0 of 10 (+1 paper-only, no slot)", the cap comes from `SheetConfig` (rule 18), and a PAPER_ONLY symbol is still excluded from new orders ("already held"). Effect on the 2026-11-11 dry run: 10 orders instead of 9 (this changes which orders exist from this date: report the cohort from 2026-11-12 accordingly).
  * **Names left on an older bar are reported.** `refresh_candles` returns `still_old`; `describe` and the P refresh note list them (2026-11-11: 33 of 217 S3 names, e.g. illiquid or long-stale caches). Before, a name whose 30-minute session was incomplete stayed on the older bar without any message.
  * **Retry before sending.** If the P data is still a session behind after the refresh, the job re-runs the refresh up to 2 more times (60 s apart) BEFORE sending or recording anything (`compute_with_retry`). A later re-send was rejected on purpose: a different second list would leave the first list's ORDER_GENERATED events in the insert-only ledger as phantom orders.
  * **S3 withholds orders when stale**, like P ("ORDERS WITHHELD"), instead of listing orders under a "do not trust" banner (none is stored on a stale run).
  * **Considered and not done.** Consulting the archive collections for the per-symbol cooldown: the operational reset of 2026-11-09 was deliberate, so the cooldown sees live positions only (owner decision).
* **Tests.** New `test_evening_freshness.py` (28 tests, including the exact 11-09 to 11-11 holiday case and a test that documents the old bug); full suite passes (exit code 0).
* **Not verified.** A real (non-dry) scheduled run after the fix; the S3 job itself was not re-run (it shares the fixed refresh, its stale flag should clear). GitHub Actions status cannot be read from this machine.

---

## [v3.8.4-patch] - 2026-11-11 (patch, no milestone bump, uncommitted): automatic realistic forward test (quote-based fills and exits, Learning-Lab execution model)

* **Why.** The evening alert only listed orders: nothing recorded a fill, so the forward test could not collect evidence by itself, and the live stop job records the DECISION-day close as the exit price while a real sale happens at the next open. Learning-Lab already fills at the real 09:16 book (best ask / bid, exchange circuit limits); this brings the same standard to policy P's resting orders.
* **Entries (written to the existing `positions` collection through `db.upsert_position`: entry guard + ENTRY_ACCEPTED ledger event; no new collection; row tagged `entry_source=RESTING_AUTOFILL`, its own cohort).** Gap-up (open at or above the trigger): FILL at the real best ASK of the first quote after the open if within the limit (model `quote_ask_open`); not filled when the open or ask is above the limit or at the upper circuit with no sellers. Trigger reached later in the session: priced from the session's 1-minute bars, price max(trigger-minute open, trigger) plus the stock's MEASURED half spread (median of its audited open-time quotes) or, when none exists, the liquidity-tier model (`minute_bar_measured_spread` / `minute_bar_tier_spread`); not filled when above the limit or on an all-session upper-circuit lock. No minute bars: the replay's daily rule, labelled (`daily_bar_replay_rule`).
* **Exits.** The 6:30 PM stop job is unchanged and still closes the row at the decision-day close. The next morning the realised sale replaces it: best BID of the open-time quote (`quote_bid_open`); no bid / lower circuit defers to the next session; without a quote the next daily open less the modelled spread (`daily_open_tier_spread`). `exit_price_decision` keeps the decision price, `pnl_pct` is recomputed, an `EXIT_SETTLED` ledger event (new type) records both. The fill day's own close is checked against the initial stop in the evening (the stop job skips 0-day positions).
* **Orders and outcomes live in the trade ledger** (ORDER_GENERATED, then a position with `signal_id RESTING_<SYMBOL>_<date>` or a `RESTING_ORDER_EXPIRED` note); every open-time quote is audited in `logs` (QUOTE_AUDIT, bid, ask, half spread, circuit limits).
* **Files.** `core/resting_exec.py` (pure decisions), `core/resting_jobs.py` (flow, injected dependencies), `core/resting_runtime.py` (live DB / Upstox wiring, report), `core/upstox_quotes.py` (quotes and 1-minute candles), `resting_morning_exec.py` + `.github/workflows/resting-morning-exec.yml` (dispatcher slot 03:45 UTC, backup cron 03:50 UTC), evening settlement added to `resting_order_alerts.py`. **Redeploy the worker (`npx wrangler deploy` in `cloudflare-dispatcher/`) for the new 03:45 UTC entry.**
* **Verified.** Tests `test_resting_exec.py` (30), `test_resting_jobs.py` (19): gap-up fill, below-trigger pending, above-limit, ask above limit, upper circuit without sellers, lower circuit without bids deferring, late quote not used as the open book, quote outage failing loud, duplicate starts, entry-guard refusal, already-held symbol, holiday, re-entry not inheriting the old exit state. Live API check (2026-11-11 14:06 IST): quotes returned bid, ask and circuit limits; 1-minute bars reproduced PARASHLTH's 09 Nov trigger at 14:40. End-to-end on real data (6 sessions, 55 orders from the real order sheet, real minute bars): 2 fills, the same two as the replay's daily rule (RENTOMOJO at +0.09% over trigger vs the replay's +0.30%); 3 orders waited for a missing daily bar instead of being guessed.
* **Limits.** The quote is the first after the open that the runner can take (GitHub start and install take minutes, not exactly 09:16; the quote time is audited and a quote after 09:45 IST is not treated as the open book). Entries triggered during the session (about 86% in the replay) use real prices but a measured, not live, spread. Mid-session quotes of 5 names (14:07 IST, not the open) showed half spreads of 1.6 to 14 bps, below the assumed 25 to 90 bps tiers: a sample of 5 at one time, not a calibration. Fills are what the real book would have given a resting order; no broker order is placed. The live scanner could still open the same symbol on its own alert (the autofill refuses a symbol already ACTIVE; the reverse case is not guarded).

---

## [v3.8.3-patch] - 2026-11-11 (research only, uncommitted): realistic-fill overlay (Learning-Lab spread / impact model, circuits, limit check)

* **What.** `core/realistic_friction.py` (port of Learning-Lab `cost_model.py`: liquidity-tiered spread, tick floor, square-root impact; plus tick rounding, the stop-limit LIMIT check after the spread, heuristic upper-circuit entry block, lower-circuit exit deferral, statutory charges on whole-share value) and `research_realistic_fills.py` (re-prices the SAME 230 policy-P replay trades, paired, symbol-cluster bootstrap). No engine, scanner or rule changed; `--verify-legacy` is unaffected. Tests: `test_realistic_friction.py` (12).
* **Result (tier REPLAY, ASSUMED spread/impact values, `reports/2026-11-11/realistic_fills.txt`).** Primary (Rs 1,00,000, mult 1.0, Rs 20/order): realistic net +4.47% per trade on 228 taken vs replay +4.32% (paired +0.15pp, CI +0.13..+0.17); PF closed / incl. open / ex-top-3 1.93 / 2.21 / 1.42 vs 1.87 / 2.14 / 1.37. Rs 50,000 with Rs 20/order: +3.80%, PF 1.68 / 1.93 / 1.23; mult 2.0 at Rs 50,000: +3.29%, PF 1.54 / 1.78 / 1.09. Zero upper-circuit blocks and zero extra lower-circuit deferrals (no single-price bar on any entry or exit bar; 7 of 6,722 holding-window bars). The flat 1.0% + 0.3% replay cost is NOT optimistic at Rs 1 lakh; fixed charges make Rs 50,000 worse.
* **Honest note on the first run.** `reports/2026-11-11/realistic_fills_run1_short_history_bug.txt` is the first output: it required 5 prior sessions for the liquidity inputs, the engine enters from bar 3, so 48 early entries fell back to the worst-case default (300 bps) and were wrongly "not taken". Fixed (3 sessions) before drawing conclusions; the corrected run is the reported one.
* **Limits.** Tiers, impact coefficient and the 4.5% single-price lock rule are assumptions; daily bars cannot show an intraday lock or the real spread at a breakout trigger. It does not measure real fills: only the forward test does.

---

## [v3.8.2-patch] - 2026-11-11 (patch, no milestone bump, uncommitted): automatic evening resting-order alert (policy P)

* **Why.** The validated entry path (pre-placed stop-limit buys, AGENTS rules 13 and 21) only existed when the owner ran `python order_sheet.py --capital N --log` by hand. On 2026-11-09 nothing was sent, so the forward test of that path could not start by itself.
* **What was added (additive; no rule changed).** `resting_order_alerts.py` runs the same functions as the manual sheet (`order_sheet.resting_candidates`, `core.order_sheet.build_resting_entries`, `Params()`), for the next NSE session (weekends and exchange holidays skipped), and sends ONE Telegram message (same bot and chat; prefix "P RESTING ORDERS"; silent when there are no orders). Each order is recorded as an `ORDER_GENERATED` ledger event (source `resting_order_alerts.py`); one heartbeat per order day is stored in `system_audits` (`audit_type RESTING_ORDERS_ALERT`). Data 2 or more sessions old WITHHOLDS the orders (same rule as the manual sheet, loud message, retried by the second start); 1 session behind is a note.
* **Scheduling.** `.github/workflows/resting-order-alerts.yml` (cron 13:50 UTC = 19:20 IST, Mon-Fri; `workflow_dispatch` with `dry_run`), plus the Cloudflare dispatcher slot `13:45` UTC in `cloudflare-dispatcher/src/index.js`; the second start exits when a fresh alert for that order day was already sent. **You must redeploy the worker (`npx wrangler deploy` in `cloudflare-dispatcher/`)** for the dispatcher slot; the GitHub cron works once pushed. Account value for sizing: repository variable `RESTING_ORDER_CAPITAL` (default 100000).
* **Not automated.** Placing the stop-limit buys at the broker. Fills and exits of the forward test are recorded automatically since v3.8.4 (real-book quotes and minute bars); `python trade_ledger.py fill` is only for a REAL broker fill that differs. A fill is the forward-test event; this job is plumbing, not evidence of edge (AGENTS rule 11).
* **Known limit.** Same population as the manual sheet: IPOs with fewer than 15 sessions of history are never eligible (`preview_resting_entry`), so young names the live scanner can trade are not covered.
* **Retry safety (added before the first real run).** The ledger is insert-only, so a retry after a failed Telegram send must not append the same order twice: `ledger_has_order` skips an order already recorded by this job for that order day and symbol. A ledger write that fails is no longer silent: the message gets a warning line and the heartbeat stores `ledger_ok` / `ledger_error`; a failed lookup is raised, not guessed.
* **Tests:** `test_resting_order_alerts.py` (15 cases: freshness lag, message, escaping, heartbeat and ledger idempotency). Dry run against the live database printed 9 orders for 2026-11-12 with data as of 2026-11-09 (mid-session run, so 1 session behind); nothing was sent or written. `SCANNER_VERSION` untouched.

---

## [v3.8.1-patch] - 2026-11-11 (patch, no milestone bump, uncommitted): env-gated replay-style leader score (default OFF, live behaviour unchanged)

* **Finding.** First v3.8.0 session (2026-11-11, scans 09:15-11:15 IST): 0 signals. PARASHLTH (09:37), SONA (10:53) and SFCTECH (10:54) crossed the listing high (`would_have_triggered=True`) and were rejected as `low_leader_score` (4 < 5). The leader score is the one entry gate v3.8.0 left on same-moment inputs: its volume term uses volume so far today (`listing_day_breakout_scanner.py` `vol_vs_avg`), and its breakout-strength term (+2 at listing high +1%) uses the scan-moment price, while the replay (`core/honest_backtest.cross_signal_at`, `causal=True`) scores the resting order at its fill (max(open, trigger)) with the prior completed bar's volume.
* **What the check showed (evidence tier: research, one morning).** For the three names the causal volume ratio is 0.29 / 0.92 / 0.37, so the volume term scores 0 under either rule; the volume change alone would NOT have let them through. The breakout-strength term is the likelier cause but is unproven: the old rejection log did not store score components.
* **Change.** New flag `LISTING_LEADER_SCORE_CAUSAL_VOLUME` (default `0`, workflow default `0`, `.env.template`). When `1`: (1) the volume term uses `_causal_volume_ratio(df)` (last completed session / baseline before it, same rule as the replay); (2) for `BREAKOUT` signals, `_resting_score_price` lifts the price seen by the strength term to the trigger (listing high + `LISTING_MIN_POST_CONFIRM_MOVE_PCT`, 1.5%) only when the day high has reached the trigger, so no signal is created where a resting order would not have filled. The threshold (5), `_leader_score` itself and every other gate are unchanged.
* **Logging (always on).** `low_leader_score` rejections now store `metrics.vol_ratio` (ratio used) and `metrics.score`.
* **Not a cohort change while OFF.** Turning it ON changes entry selection: record the date, treat later trades as their own cohort (AGENTS section 2), and do not pool them. Flip with the repo variable `LISTING_LEADER_SCORE_CAUSAL_VOLUME=1`; rollback is `0`.
* **Tests:** `test_leader_causal_volume.py` (9 cases); replay, order and re-entry suites pass. Not run: `run_honest_backtest.py --verify-legacy` (no engine file touched).

---

## [v3.8.0] - 2026-11-09 (milestone bump): Live partial-day gate elimination (resting-order alignment; AGENTS rule 21)

* **Why.** Replay (evidence tier: REPLAY, not live) from 1-minute historical tick bars (LEARNINGS 17, `reports/2026-10-17/minute_q1_q4_output.txt`) showed that partial-day intraday gates (150k volume floor on volume-so-far, 60-minute confirmation hold, forming-candle upper 50% check) rejected winners: the 150k volume floor rejected 46% of good trades (+7.7% mean net); the 60-minute hold plus 3.5% cap cost -5.49pp per signal (paired CI -8.56..-2.64) versus pre-placed resting stop-limit entries; the forming-candle check rejected 13% of good trades with no measurable benefit (+4.93% rejected vs +5.41% kept). Pre-placed resting orders (`order_sheet.py`) have no same-day volume gate because orders are placed before open.
* **What changed in `listing_day_breakout_scanner.py`.**
  1. `LISTING_INTRADAY_VOLUME_FLOOR_ENABLED = False` (was True; eliminates morning rejection before 150k shares trade).
  2. `LISTING_INTRADAY_VOLUME_SPIKE_GATE_ENABLED = False` (was True; relative volume surge is not enforced on partial-day bars).
  3. `LISTING_CONFIRMATION_MINUTES = 0` (was 60; signals trigger directly on crossing the listing high instead of waiting 60 minutes in PENDING observation).
  4. `LISTING_INTRADAY_CANDLE_BODY_GATE_ENABLED = False` (mid-session close-location check on unclosed forming candles disabled; EOD close-based exits at 18:30 IST continue to protect against completed supply traps).
* **CI.** `.github/workflows/listing-day-breakout.yml` and `.env.template` defaults changed to match (confirmation 0, three gate flags 0); previously the workflow forced the old values and overrode the code defaults.
* **Cohort.** 3.8.0 changes entry timing, so it is a separate cohort for scorecards (AGENTS section 2).
* **Rollbacks (env-reversible).**
  - Re-enable volume floor: `LISTING_INTRADAY_VOLUME_FLOOR_ENABLED=1`
  - Re-enable volume surge check: `LISTING_INTRADAY_VOLUME_SPIKE_GATE_ENABLED=1`
  - Re-enable 60m confirmation hold: `LISTING_CONFIRMATION_MINUTES=60`
  - Re-enable intraday candle body check: `LISTING_INTRADAY_CANDLE_BODY_GATE_ENABLED=1`
* **Version sync across all 6 touchpoints:** `master_audit.EXPECTED_VERSION`, `streamlined_ipo_scanner.py`, `listing_day_breakout_scanner.py`, `hourly_breakout_scanner.py`, `db.py`, and `README.md` all bumped atomically to `3.8.0`. `core/versioning.py` updated with `3.8.0` in `NATIVE_FORWARD_VERSIONS` and `TRUSTED_RECORD_VERSIONS`.
* **Database operational reset:** Full JSON disaster backup to `backups/20261109_191940/`, server-side archival to `*_archive_20261109`, and operational tables cleared (`positions`, `signals`, `signals_v2`, `strategy_evidence`, etc.) to launch a pristine native v3.8.0 forward cohort.

---

## [v3.7.4] - 2026-11-07 (patch, no milestone bump, uncommitted): X1 shadow, a PAPER_ONLY forward test of policy P without its time-based exits

* **Why.** The 2006-2022 holdout test (LEARNINGS 22.1) found one exit idea with the same sign in both eras: switching P's time-based exits off (dead-money 14 d / 10-session velocity gate, stagnant, volume exhaustion, long-underwater; the stop and the trailing ratchet stay). Paired gain +3.17pp per trade pooled (CI +1.55..+4.98), but the pre-registered holdout bar was missed (+1.23pp, CI -0.14..+2.79), so it is NOT live.
* **What was added (additive, read-only).** `core/px1_shadow.py` (rules, fixed verdict thresholds, `PX1_SHADOW_VERSION = "1.0.0"`, `PX1_START_DATE = "2026-11-09"`, rules fingerprint), `px1_shadow.py` (CLI: reads the candle cache from MongoDB or a research pickle, writes nothing, sends nothing), `test_px1_shadow.py` (13 tests). Method: a deterministic forward replay; every entry of the live-rules engine on or after the start date is re-run with X1 exits (same procedure as `research_alpha_lab.rerun_exits`; parity run on the 2022-26 replay: 230 of 230 entries identical to 0.0pp) and the paired gain is judged by the rules in the module docstring (INSUFFICIENT below 40 pairs; then SUPPORTED / CONTINUE / REJECTED).
* **Not touched:** every scanner, `positions`, `signals`, the S3 book, `db.py`, `SCANNER_VERSION`, alerts. No new collection. Rollback: delete the three files.
* **Limits (also in the module docstring):** entries are the replay's idealised ones; slot competition is ignored (longer holds occupy slots; only the replay accounts for that); an IPO older than 60 days is only kept fresh by `refresh_stale_caches.py`, the CLI warns when a held name is stale.
* **First read (2026-11-07, research view from 2026-07-05, NOT the registered sample):** 34 pairs, mean gain -0.02pp (CI -0.89..+0.96): no help and no harm in the last four months. The registered sample starts 2026-11-09.

---

## [v3.7.3] - 2026-11-06 (patch, no milestone bump, uncommitted): S3 exchange holidays and duplicate-start guard

* **Exchange holidays in the S3 job.** `next_session` / `previous_session` (`s3_paper_alerts.py`) skipped only weekends, so on Mon 2026-11-09 the evening job would have stored orders for Tue 11-10 (NSE closed), flagged the data STALE (it expected a 11-10 candle) and left the order "waiting" for ten days. `enable_exchange_holidays()` (called by `s3_paper_alerts.py` and `order_sheet.py`) now uses `utils.get_dynamic_nse_holidays`; a holiday or weekend run date is skipped; without a holiday source it falls back to weekends only and says so. Default (no call) is unchanged, so the unit tests stay offline.
* **30-minute fallback after a holiday.** `core/s3_refresh._skipped_session_gap` counted the holiday as a missed session, so the first session after a holiday never used the fallback; it takes an optional holiday predicate now (a failing predicate never hides a gap).
* **Orders on a day with no session.** `core/s3_autofill.autofill` closes a PLACED order at once (EXPIRED, "no session candle ... exchange holiday?") when newer candles exist but the order date has none, instead of waiting ten days.
* **Duplicate starts.** `.github/workflows/s3-paper-alerts.yml` has a `concurrency` group (no cancel), so the 13:15 UTC dispatcher start and the 13:20 UTC cron start cannot run at the same time; the second one finds today's heartbeat and exits.
* **Re-entry volume gates were partial-day against whole-day (live behaviour change, re-entry path only).** The liquidity floor (150k shares, Rs 1 Cr) and the 1.5x surge gate compared the volume traded so far today with full-day numbers. Measured on 23,710 IPO sessions (days 5-60, `data_minute/`), a typical session has traded 16% of its volume by 09:45 and 35% by 10:45, so a genuine 1.7x day read as 0.6x and was rejected unless the scan ran late. New `core/intraday_volume.py` holds the measured median cumulative-volume profile (every 15 minutes, interpolated, floored at 15% so the earliest minutes are stricter, never looser; 1.0 after 15:30). The floor now tests the projected day volume and the surge gate tests volume so far against 20-day average x share of the day gone (`reentry_volume_metrics` in `listing_day_breakout_scanner.py`). The thresholds themselves (150k, Rs 1 Cr, 1.5x) are unchanged; the stored `volume_spike` is now time-adjusted. After 15:30 behaviour is identical to before. Spread caveat: the 25th-75th percentile band at 10:45 is 24-47%, so this removes a systematic bias, it does not make an early reading exact. **Rollback:** `LISTING_REENTRY_TIME_ADJUST_VOLUME=0`. The main breakout path (separate gates, see AGENTS rule 21) is untouched.
* **Tests:** `test_s3_autofill_cache.py` (+6), `test_reentry_fixes.py` (+6).

---

## [v3.7.2] - 2026-11-06 (patch, no milestone bump, uncommitted): the open items of v3.7.1 (stale caches, S3 auto fills, S3 data and scheduling, IST stamps)

* **Stale candle caches.** `core/cache_refresh.py` + `refresh_stale_caches.py` (dry run by default, `--apply` writes): rebuild the shared `daily_candles_cache` document of IPOs up to 400 days old whose cache stopped growing, from the listing date with the current key, only if the new frame passes `validate_frame` (valid bars, starts at the listing date, ends at the last session). Applied on 2026-11-06: 30 of 31 rebuilt (the 19 repaired-key symbols were only part of it; AZADIND's daily `overlap_mismatch` is gone); ELCIDIN is refused on purpose (its history really ends 2026-10-29). `repair_instrument_keys.py --apply` now rebuilds the caches of the symbols it repairs (the scanners only refetch IPOs inside their 60-day window). GNRL, a new dead key (ISIN INE207H01018 -> INE207H01026), was repaired and its cache rebuilt.
* **S3 paper fills are recorded automatically.** `core/s3_autofill.py`, called by `s3_paper_alerts.py` each evening: every PLACED order is settled against its session bar with the replay's rule (filled when high >= trigger and open <= limit, at max(open, trigger)); the recorded price adds 0.3% slippage (the replay's), capped at the limit, and every auto position stores `auto_filled` and `fill_model`. Otherwise the order becomes EXPIRED with the reason. An order stored after its session opened is never valid (no look-ahead). Idempotent, `--no-autofill` skips it, `s3_paper.py fill` still works for real fills. No paper RULE changed (`paper_rules_fingerprint()` and `S3_PAPER_VERSION` untouched). First settlement of the old orders (dry run 2026-11-06): 6 expired (none had reached its trigger; SWARAJ vanished because it fell away from its pivot, not because it filled), 2 waiting for a candle, 0 fills. The message gains "PAPER FILLS RECORDED" and "ORDERS THAT DID NOT FILL" sections.
* **S3 evening data.** Upstox serves one date range with an older newest bar than another (2026-11-06: from 10-28 ended 11-04, from 11-02 and 10-01 included 11-05). `core/s3_refresh.py` now retries once with an earlier start and, if the session is still missing, builds it from the 30-minute candles (open/high/low/close identical to the daily candle, volume within 0.001% on the check; only for a single missing session and only with a full 09:15-15:15 session). The alert states how many names were built that way. The optional extra calls stop after 240 s (`EXTRA_BUDGET_S`), held positions are refreshed first and always get them.
* **S3 scheduling.** The GitHub cron started the 2026-11-04 run 7 hours late. The Cloudflare dispatcher now also starts the workflow at 13:15 UTC (**you must redeploy the worker: `npx wrangler deploy` in `cloudflare-dispatcher/`**), the cron stays as a backup, and a second start exits when today's alert was already sent with fresh data (`s3_store.run_already_sent`; `--force` overrides). Weekend runs are skipped.
* **Stored times.** The listing scanner stamped `signal_date` / `entry_date` with `datetime.now()` (UTC on the runner) while `db.make_utc` treats naive values as IST, so stored times were 5.5 h early. It now stamps `_now_ist()` (also `signal_id` date and the `signal_time` strings). Old rows are NOT rewritten (the IST calendar date of them is right). **Side effect to know:** `days_held` is derived from the UTC date of `entry_date`, so entries made before 11:00 IST are no longer counted one day too long.
* **Tests:** `test_s3_autofill_cache.py` (33). Standard suite 349 passed.

---

## [v3.7.1] - 2026-11-06 (patch, no milestone bump, uncommitted): re-entry path and daily report fixes (found by auditing the 2026-11-05 LGEINDIA alert)

* **Re-entry had no age cap.** LGEINDIA (listed 2025-10-14) was re-entered at 387 days, and stored `days_since_listing` 208 (a bar count from a hardcoded 2026-01-01 start). The re-entry loop now rejects IPOs older than `REENTRY_MAX_DAYS_SINCE_LISTING` (default = the breakout cap, 60; env `LISTING_REENTRY_MAX_DAYS_SINCE_LISTING`, set it large to roll back) or with no listing date, and writes the real calendar age. Rejections log `REENTRY_IPO_TOO_OLD`. **Behaviour change:** older closed names no longer re-enter.
* **Re-entry fired below its trigger.** The condition was `day_high > peak or live > peak`, so a breakout that had touched the peak and faded back under it still alerted ("Extension +-0.1%"). Now it requires `live > peak`.
* **Re-entry upper-50% candle gate was broken.** It read the last row of `fetch_data`, which with a fresh cache is a synthetic row whose LOW equals the live price (close-location 0, rejecting every pullback, or skipped at the high). It now uses today's real session low from the live quote (`get_live_day_low`, recorded by `get_live_price`); if the quote carries no low the gate is reported as not evaluated in the alert and the signal rationale instead of silently passing. Volume average, 10-day range and circuit days use completed sessions only (today's forming bar no longer sits inside its own average).
* **Re-entry alert:** the winner score is computed (was a hardcoded 0/5, stored as `STANDARD`), the "Limit Max" shown equals the limit stored in the database (was live x 1.02 vs stored max(live, peak) x 1.02), and the extension prints with its sign.
* **Re-entry inherited the old trade's fields.** `upsert_position` merges into the symbol's document, so the new ACTIVE LGEINDIA row kept `shadow_status_*: CLOSED`, `shadow_exit_*`, `exit_version`, `next_day_open`, trap archetype/flags, peak and run-up from the closed trade. On a re-open those are now `$unset` unless the new payload sets them (`db.stale_trade_fields`). The existing LGEINDIA document was NOT edited.
* **Daily report:** the clock used `datetime.now()` on a UTC runner and labelled it IST (13:06 for 18:36); it now uses `_now_ist()`. The winner badge shows /5 for live rows (5 criteria) and /4 for `_backfilled` rows (old 4-criteria scheme); backfilled rows carry a package tag and a footer note, since the "Clean Cohort" paper book was made only of backfilled rows.
* **Not changed:** entry or exit rules of the main listing path, S3, policy P, `SCANNER_VERSION`. The items left open here are closed in v3.7.2.
* **Tests:** `test_reentry_fixes.py` (26, incl. a mocked run of the whole re-entry block); 316 tests in the standard suite pass.

---

## [v3.7.0] — 2026-11-04 (MILESTONE bump, all six touchpoints, uncommitted): trusted-records release: entry guard, append-only trade ledger, reconciler, fresher and safer order sheet

* **Finding that led here:** a read-only audit of the 28 stored positions (`reconcile_trades.py`) flagged 24. Of 9 native rows, 8 are flagged: 4 weekend entry dates and AEROPLANE/KNACK on the 2026-10-02 holiday (the listing scanner stamps `entry_date = datetime.now()` and `FORCE_OFFLINE_SCAN` bypasses the market-open check), STEAMHOUSE filled 3.8% above the day's high (stale listing high, 26% over it), ADVANCE below the day's low. Backfilled rows: 8 entries above the day's high, 2 stored profits that do not match the stored prices. `positions` is keyed by symbol, so a re-entry overwrites the previous trade.
* **Entry guard** `core/trade_guard.py` (pure): a NEW position is refused when the entry date is not an NSE trading day or is in the future, the stop is missing or not below entry, initial risk is above 12.5%, or (listing scanner) the entry is more than 8% over the listing high / shelf pivot. Wired in two places: `listing_day_breakout_scanner._commit_trade_to_db_unlocked` (before the signal is stored or alerted) and `db.upsert_position` (backstop for all three scanners; it now returns True/False). `_backfilled` rows are exempt. Rollback: `TRADE_GUARD_DISABLED=1`. Unit tests skip it unless `TRADE_GUARD_FORCE=1`. Rejections are written to the ledger. No entry or exit RULE changed; only impossible records are blocked.
* **Trade ledger** `core/ledger.py`, collection `trade_ledger`, mirror `logs/ledger.jsonl`: insert-only, hash-chained events (ORDER_GENERATED, ENTRY_ACCEPTED, ENTRY_REJECTED, MANUAL_FILL, STOP_MOVED, POSITION_CLOSED, MANUAL_SELL, NOTE); `python trade_ledger.py verify` detects an edited or removed row. `db.upsert_position` writes open / stop-raised / close events; `order_sheet.py --log` writes ORDER_GENERATED. `python trade_ledger.py fill SYMBOL PRICE` records your real broker fill and refuses a price above the order's limit or below its trigger, or on a non-trading day.
* **Reconciler:** `python reconcile_trades.py [--all] [--since D]` (read-only; exit 1 when a native row is flagged).
* **Order sheet:** the pre-market policy-P sheet now merges the completed sessions the shared candle cache lacks (in memory only, `core/s3_refresh.py`; `--no-refresh` to skip), withholds orders when the data is 2 or more sessions old (`--allow-stale` overrides), prints a note at 1 session, and logs `data_asof` and `capital` with each order. Also fixed: `order_sheet.py --help` crashed (a bare `%` in a help string).
* **Version:** `SCANNER_VERSION` / `EXPECTED_VERSION` 3.6.0 -> 3.7.0 in all six touchpoints (master_audit, three scanners, db.py, README badge and footer) so that rows can be separated by version: new rows are stamped 3.7.0 only once this code runs in production (rows already stored keep 3.5.0 / 3.6.0 and are not rewritten). `core/versioning.py`: 3.7.0 joins the native forward cohort (entry rules unchanged) and `TRUSTED_RECORD_VERSIONS = ("3.7.0",)` marks the guarded cohort. `python trades_by_version.py` reports positions per version.
* **Not changed:** scanner entry/exit rules, S3, the honest-backtest engine. **Tests:** `test_trade_guard_ledger.py` (32). **Not run:** `test_regression_fixes.py`, `run_honest_backtest.py --verify-legacy` (no engine file was touched).

---

## [v3.6.3] — 2026-10-31 (patch, no milestone bump, uncommitted): live-scanner volume-gate flags, log-field fix, instrument-key repair, fixture cleanup

* **Finding that led here:** in the 9 days to 2026-10-30 the listing scanner logged 15,279 rejected breakouts and 15,162 (99%) were `BREAKOUT_VOLUME_BELOW_FLOOR`, the 150,000-share floor on volume SO FAR TODAY (median 19% of the floor at rejection); no new policy-P signal since 2026-10-09 while the resting-order sheet listed 17 eligible names. Replay evidence (LEARNINGS 17, AGENTS rule 21): the floor rejects about 40% of trades incl. 46% of the winners; the replayed policy P has no same-day volume gate.
* **Two env flags, DEFAULT ON = behaviour unchanged** (`listing_day_breakout_scanner.py`, passed by `listing-day-breakout.yml` from repository variables): `LISTING_INTRADAY_VOLUME_FLOOR_ENABLED` (the 150k floor) and `LISTING_INTRADAY_VOLUME_SPIKE_GATE_ENABLED` (strict mode's "volume so far >= 1.8x average" rejection, `volume_spike_failed`). Both must be `0` for a morning breakout on low volume to pass: with only the floor off the spike gate still rejects it. Rollback: set the variable(s) back to `1` (or delete them). Not touched: the 60-minute PENDING hold, the upper-50% close-location gate, the re-entry liquidity floor (`LIQUIDITY_BELOW_FLOOR`), and the entry cap. With both off, expect more live signals, bounded by the 10 x 10% slot cap; forward results then carry the same version tag, so note the switch date when reading the scorecard.
* **`would_have_triggered` log field fixed (v2):** it used to mean only "live high > listing high", so it flagged every old IPO above its listing high (317 symbols in 30 days incl. NESTLEIND, HYUNDAI). It now also requires age 1..`LISTING_MAX_DAYS_SINCE_LISTING` and the live high within `MAX_ENTRY_ABOVE_HIGH_PCT` of the listing high. New rows carry `would_have_triggered_v: 2` and `days_since_listing`; rows before this change are v1 and must not be used to count missed signals.
* **Instrument keys:** `core/instrument_keys.py` and `repair_instrument_keys.py` (dry run by default, `--apply` writes only verified repairs, old key kept as `previous_instrument_key`). `update_upstox_mapping.py` now probes a new key before storing it. Cause of the http 400: NSE issued new ISINs (e.g. INE566M01017 -> INE566M01025) and the stored keys were never re-checked. A full probe of 885 stored keys found 19 dead ones (866 ok), all repairable and all APPLIED on 2026-10-31: DBEIL, ABINFRA, RNBDENIMS, PASHUPATI, KMEW, MWL, LEMERITE, AHCL, BUILDPRO, TAALTECH, TCC, BANSALWIRE, BLSE, JLHL, KIRLPNU, NARMADA, POCL, CORDELIA, AZADIND (the 18 "stale keys" in the notes plus KMEW; the old keys are in `previous_instrument_key`). The cached candles of those symbols stop at the date the old key died and are unadjusted for the ISIN change; the scanners refetch the full history on their next run (the cache is stale), and the S3 refresh refuses to splice when the overlapping close differs by more than 1%. Rerun `python repair_instrument_keys.py` (dry run) now and then to catch new ones.
* **Fixture cleanup:** the three `COMMIT_CLEAN_TEST` documents (1 in `positions`, 2 in `signals`) were copied to `test_rows_archive` (with `_archived_from`, `_original_id`) and removed from the live collections.
* **Tests:** `test_instrument_keys.py` (probe, repair planning, flag defaults and env switching, `_would_have_triggered`). The flag branches inside `check_listing_day_breakout` are not covered by a behavioural test (the function needs live prices); they are two one-line conditions.

---

## [v3.6.2] — 2026-10-31 (patch, no milestone bump, uncommitted): S3 alert data-freshness fix (plumbing only, no rule change)

* **Bug:** every S3 alert run 2026-10-23..30 was flagged STALE. The shared `daily_candles_cache` holds sessions up to D-1 at 18:50 IST on day D (`fetch_data` treats D-1 as fresh all day; the 18:30 run fetches only policy-P holdings), so the S3 job computed orders without day D's high, stored no order (stale gate), and a stop alert would have used the previous close.
* **Fix:** `core/s3_refresh.py` fetches the missing COMPLETED daily bars from Upstox for held S3 positions and watched names whose last close is >= 75% of their post-listing high, merges them in memory only (no write to the shared cache, nothing touches policy P), skips a symbol if the overlap close disagrees by > 1% (split/bonus) or a bar is invalid, and leaves failures stale so the STALE flag stays honest. `order_sheet.s3_collect(refresh=...)` judges `data_asof` on those names and caps it by any held position's own last candle. `s3_paper_alerts.py` wires it (heartbeat gains `n_refreshed`, `n_refresh_failed`); the workflow now passes `UPSTOX_ACCESS_TOKEN`.
* **Not changed:** S3 paper rules and `paper_rules_fingerprint()` (so `S3_PAPER_VERSION` stays 1.0.0 and the forward sample is not split), policy P, scanners, `SCANNER_VERSION`. `python order_sheet.py` (manual sheet) still uses the cached candles without the refresh.
* **Verified:** `test_s3_refresh.py` (17) plus the 51 existing S3 tests pass; dry run against live data reported data as of 2026-10-30, no STALE, 202 of 206 names refreshed (AZADIND, BUILDPRO: Upstox http 400, the known bad instrument keys).

---

## [v3.6.1] — 2026-10-22 (patch, no milestone bump, nothing committed): S3 paper book 1.0.0 (PAPER_ONLY) and research

* **No milestone bump:** `SCANNER_VERSION` / `EXPECTED_VERSION` stay `3.6.0` (the six touchpoints are untouched). Nothing here changes policy P, a scanner, a gate, a stop, a slot cap or a live order. Policy P still replays 228 trades at +5.22% and `run_honest_backtest.py --verify-legacy` still prints EXACT MATCH.
* **New, versioned separately: S3 paper book 1.0.0** (`core/setup3.py`: `S3_PAPER_VERSION = "1.0.0"`, `S3_PAPER_COHORT`, `paper_rules_fingerprint()`; every stored order, position and heartbeat carries `s3_version` and `rules_fp`; `test_s3_paper.py` fails if a paper rule changes without a version bump). Rules: resting stop-limit BUY at the highest high since listing +1.5% (limit +2.5%), IPOs 61-400 days old, 20-session mean turnover <= Rs 25 Cr, X1 exits (stop and trailing ratchet only, no time-based exits), one position per symbol, 30-bar cooldown, 10 x 10% paper slots. **PAPER_ONLY, unproven**: replay evidence in `LEARNINGS.md` sections 20-20.5; judged by `s3_scorecard.py` (no verdict below 40 closed paper trades).
* **Storage:** MongoDB only, in three new collections `s3_paper_orders`, `s3_paper_positions`, `s3_paper_runs` (`core/s3_store.py`, handles and indexes in `db.py`), deliberately not the policy-P `positions` collection. Record fills and exits with `s3_paper.py fill|exit|list|orders`.
* **Alerts:** `s3_paper_alerts.py` plus `.github/workflows/s3-paper-alerts.yml` (13:20 UTC Mon-Fri): same Telegram bot and chat as the rest of the system, message prefix "S3 PAPER", silent unless something needs action, reports data freshness, writes a daily heartbeat. The workflow runs only once pushed.
* **order_sheet.py:** a separate "S3 PAPER BOOK" section (default on, `--no-s3` hides, `--no-s3-store` prints without storing); `core/order_sheet.format_resting_entries` gained optional `title` and `footer` arguments (default text unchanged).
* **Research (no live change):** `research_setup3.py` (S3: primary with P exits fails the account bar, X1 exits pass), `research_setup2_x1.py` (S2 with X1 exits still fails), `research_w50_deep.py`, `research_early_strength.py` (S4 fails the year rule), `research_few_quality.py` (volatility filter hurts; low turnover is the carried-forward secondary), `research_s3_validation.py` (parity 0 mismatches, out-of-time, permutation, replication, cost stress, capacity: all pass; this is replay validation, not proof). Outputs in `reports/2026-10-22/`.
* **Tests:** `test_setup3.py` (9), `test_s3_paper.py` (29), `test_s3_alerts_scorecard.py` (13); full suite passes.
* **Known and pre-existing:** `python order_sheet.py --help` raises a formatting error (a literal "%" in the `--hard-cap` help text); running the sheet is unaffected.

---

## [v3.6.0] — 2026-10-21 (MILESTONE bump: hardened execution release; entry rules unchanged)

* **Why a milestone bump:** the uncommitted hardening of v3.5.5-v3.5.7 changes how capital is allocated and exited live (flat 10 x 10% slots instead of 5/7, close-based stop alerts,
  atomic portfolio commit lock, fail-safe corporate-action guard, shelf and hourly signals PAPER_ONLY by default, resting-order tooling). Rows written after deployment are tagged `3.6.0`
  so the slot-cap regime can be separated from the 5/7-slot `3.5.0` rows. **No entry rule, exit rule, gate or stop was changed by the bump itself.**
* **Synchronized touchpoints (all six, one change):** `master_audit.EXPECTED_VERSION`, `SCANNER_VERSION` in the three scanners and `db.py`, README badge (and footer).
* **Cohort integrity:** new `core/versioning.py` (`NATIVE_FORWARD_VERSIONS = ("3.5.0", "3.6.0")`, cutoff 2026-09-29). `analyze_positions_performance.py`, `monthly_strategy_audit.py` and
  `core/strategy_evidence.py` now use it, so the native forward scorecard does not go empty after the bump. Guarded by `test_versioning.py` (touchpoints match; cohort includes the current version).
* **Docs fixed:** `SYSTEM_KNOWLEDGE.md` listed `DEAD_MONEY_DAYS_IPO` as 20; the code default is 14.
* **Research only, no live change:** second setup S2 (pivot breakout below the listing high) was tested and rejected (`LEARNINGS.md` section 18).

---

## [v3.5.7] — 2026-10-17 (patch, no milestone bump, nothing committed)

### Shadow score (LOGGED ONLY) and minute-bar research (see `LEARNINGS.md` section 17, `reports/2026-10-17/`)
* **Added:** `core/shadow_score.py` (feature formulas, market state, model train/load/score; scikit-learn optional), `train_shadow_model.py`, `shadow_score.py`
  (post-session scoring and forward report), `test_shadow_score.py` (7 tests, including a check that the features reproduce `research_event_model.events()` exactly).
* **Changed (additive, behaviour-neutral):** `order_sheet.py` adds `listing_day_volume` to the listing projection and a `shadow` field to each logged resting order
  (features known before the open, status `awaiting_gap`).  A test asserts the placed orders and skip notes are identical with and without it; any exception in the hook is swallowed.
* **Not changed:** any scanner gate, exit, stop, slot cap, entry rule, or which orders are generated.  The live volume floor, close-location gate, 60-minute hold and +3.5% chase cap are unchanged (replay evidence in LEARNINGS 17.3; decision pending with the owner).
* **Scraped research data (local only, gitignored):** `fetch_ipo_meta.py` collects issue size, issue price and subscription multiples from Trendlyne public monthly pages (52 requests, 2 s apart, robots.txt respected); `research_ipo_meta_signal.py` tests them (LEARNINGS 17.9: no signal).
* **Research tooling:** `fetch_minute_bars.py` (resumable Upstox V3 1-minute download, local files only), `research_*` scripts listed in LEARNINGS 17, `.gitignore` entries `data_minute/` and `models/`.

---

## [v3.5.6] — 2026-10-14 (patch, no milestone bump)

### 🎯 Execution and stop-style research (see `LEARNINGS.md` section 12, `reports/2026-10-14/`)
* **Corrections:** the "live-faithful" engine assumed an intraday stop; live stops are close-based (6:30 PM scan, sell next open).
  Entry gates also used same-day volume, which a pre-placed order cannot know. Both are now selectable and measured (`causal=True`,
  `exit_fill="eod_next_open"`); legacy parity is still EXACT.
* **Findings (paired, symbol-cluster bootstrap):** a pre-placed stop-limit entry beats buying after the alert by +1.3 to +1.9pp per
  trade (every year); the live close-based stop beats an intraday resting stop by +2.0pp (every year); no pre-registered quality
  filter, exit variant, risk-sized position or drawdown throttle is adoptable. Policy P profit factor: 1.67 closed-only, 2.45 with
  open runners at MTM, 1.14 without the top three trades.
* **Tooling (additive, scanner untouched):** `order_sheet.py` defaults to close-based stop alerts with an optional disaster GTT and
  prints pre-market resting entry orders from the backtest's own gates (`preview_resting_entry`); `--log` writes
  `logs/resting_orders.jsonl`. Engine: `simulate_symbol_cross`, `include_open`, `cat_stop_pct`, `breakeven_*`; portfolio sim:
  `risk_budget_pct`, `dd_half_pct`, `dd_halt_pct` (all default off). New: `research_alpha_lab.py`, `research_risk_profile.py`,
  `test_alpha_lab.py`, `research_tail_capture.py`, `research_dead_money.py`, `research_small_account.py`.
* **Small-account study (research only, 2026-10-15):** Rs 50k to Rs 1 lakh, 10 slots x 10%: no account fell to 50% in 41 real 12-month windows or 250 resampled histories per cell (structural bound: one trade costs about 1.2% of the account, worst replayed 1.7%). A losing first year is still likely (real windows 41-49%, resampled 18-32%); Rs 50k pays 1.78% round-trip charges on Rs 5,000 positions vs 1.15% at Rs 10,000. 10 x 10% takes 48 of 52 signals a year; 5 x 20% takes 34 and risks a 30% drawdown in 5-15% of histories.
* **Quality vs quantity, PF target (reporting only):** every pre-registered quality rule lowered out-of-sample PF (kept 1.80-2.14 vs 2.28 for all trades; the rejected trades had PF 2.5-4.0), so no selection rule is added. Policy P PF is 2.45 incl. open runners (90% interval 1.67-3.43), 1.67 closed-only (1.02-2.50), 1.14 without the top 3. `paper_scorecard.py` now prints a profit-factor monitor (`core.scorecard.pf_report`, `--pf-target`); the STOP / CONTINUE / SCALE decision is unchanged.
* **Dead-money study (research only):** 36% of trades end as dead money (-4.6% each, 14% of capital-days) in every pattern tested; no pattern separates it from the outliers that follow. The shelf breakout, modelled under the corrected entry and stop assumptions, is positive but weaker than the listing-high breakout (+3.4% vs +5.3% net, 44% vs 36% dead money) and stays PAPER_ONLY. Rotating capital out of dead-looking positions was worse in every scenario (it sold SIGNATURE +138%, SHUKRAPHAR +51%). Engine additions are default-off: `simulate_symbol_cross(setup="shelf")`, `PortfolioConfig.rotate_after_days`.
* **Tail study (research only):** 10.6% of trades (+25% or more) produce 77% of gross profit and no entry feature predicts them (AUC 0.39-0.59), so no quality filter is added. Re-entry, pyramiding and conviction sizing did not clear the bar. `DEAD_MONEY_RUNUP_IPO=0` (keep positive sleepers past day 14) is a reversible bounded bet (+1.18pp per trade, CI -0.13..+3.11, driven by 2 runners); default unchanged.
* **Doc fix:** the shelf "62.8% win rate" is a peak-run-up measure, not a realized result (honest backtest: -2.36% net, PAPER_ONLY).
* **Slot caps 5/7 -> 10/10 (live behaviour change, requested 2026-10-14):** one flat cap of 10 positions, 10% equal weight, defined once in
  `core/portfolio_caps.py` and read by the three scanners and `order_sheet.py`. Replay: about 5-8pp less max drawdown at equal or higher CAGR in
  three of four fill scenarios, neutral under today's chase-style fills; no change to any single trade's expectancy. Applies to NEW signals only
  (stored PAPER_ONLY rows are not promoted). Rollback: `MAX_ACTIVE_POSITIONS=5` and `HARD_ACTIVE_POSITIONS=7`. Tests: `test_portfolio_caps.py`.

---

## [v3.5.5] — 2026-10-12 (patch, no milestone bump)

### 🛡️ Parity Audit, Fail-Safe Guards & Honest Backtest (see `HARDENING_REPORT.md`)
* **Audit result:** `run_latest_rules_backtest.py` (PF 2.27) did not follow the live rules. With a live-faithful
  engine (`run_honest_backtest.py`, legacy parity EXACT) the same history gives 79 trades, PF 1.24, +0.79% gross
  per trade. The "verified" v3.5.4 figures above describe the legacy backtest, not live behaviour.
* **Shared exit rules:** `core/exit_rules.py` is now the single definition used by `stop_loss_update_scan`, the honest
  backtest and the tests (behaviour identical, proven on 40,000 random states).
* **Fail-safe Corporate Action Guard:** only split/bonus-ratio drops pause a position; other large drops run the normal stop.
* **Atomic slot commit:** `core/locks.py` mutex around count -> cap -> insert; lock failure stores PAPER_ONLY.
* **Capital policy:** `SHELF_BREAKOUT` and hourly `INTRADAY` signals are PAPER_ONLY by default
  (`LISTING_SHELF_LIVE_CAPITAL_ENABLED`, `HOURLY_LIVE_CAPITAL_ENABLED`).
* **New tooling:** `order_sheet.py` (resting-stop levels, whole-share sizing), `core/risk_guard.py` (drawdown kill-switch),
  `paper_scorecard.py` (pre-registered STOP/CONTINUE/SCALE rules), research scripts (`research_*.py`).

### 🔎 Review of the audit (2026-10-13, documentation and research only, no scanner change)
* **Correction:** the audit engine was biased against the strategy: end-of-day gating with next-open fills rejects strong
  breakout days (MVELECTRO missed by 0.15 points on the 3.5% extension cap), trades still open at the end of the data are
  dropped (KSHINTL +183%), and IPOs with fewer than 10 candles are skipped (MANIKA, STEAMHOUSE, WEWORK, LGEINDIA).
* **Corrected estimate (listing breakouts, intraday-crossing fills, 1% costs):** N=177, +2.45% net at a +1.5% fill (PF 1.59),
  +0.57% at +1% worse, -0.93% at +2% worse. Native fills average +3.2% above the listing high, so realistic net is about 0%.
  Weakly positive to break-even, not proven. Payoff profile: 39% win, +13.4% avg win, -7.2% avg loss, ~38 trades a year.
* **New:** `research_intraday_proxy.py`, `research_live_parity.py`, `reports/2026-10-13/`; `LEARNINGS.md` sections 7-11
  (live-capital roadmap and gates); `AGENTS.md` section 7 rules 8-11.

---

## [v3.5.4] — 2026-10-10

### 🎯 IPO Discovery Lifecycle Realignment & Structural Volatility Cushion
* **IPO Discovery Horizon Realignment (<= 60 Calendar Days):**
  * Realigned the listing breakout lifecycle from legacy 730-day (2-year) ceiling to a disciplined **60-calendar-day window** across `listing_day_breakout_scanner.py` (`MAX_DAYS_SINCE_LISTING_FOR_BREAKOUT = 60`, `LISTING_TIER_A_MAX_AGE_DAYS = 60`, `LISTING_TIER_APLUS_MAX_AGE_DAYS = 60`, `LISTING_TIER_B_MAX_AGE_DAYS = 60`).
  * Eliminates 150+ stale, secondary-market zombie IPOs (100–700 days old) that historically degraded system performance (25.9% to 28.0% win rate).
  * Validated via continuous parameter sensitivity sweep showing a stable plateau from 15d to 60d (PF 1.78) and walk-forward out-of-sample stability in 2025–2026.
* **Structural Volatility Cushion Enforcement (>= 5.0% Listing Day Range):**
  * Added `LISTING_MIN_RANGE_CUSHION_PCT = 5.0%` in `_assign_breakout_tier()`.
  * Structurally disqualifies compressed, flat listing days (< 5.0% range) that lack price discovery and institutional participation.
  * Proven to scale average returns monotonically from +2.8% to +15.5% and Profit Factor from 1.73 to 4.77.
* **Synchronized Dynamic Backtest Engine (`run_latest_rules_backtest.py`):**
  * Directly imports and binds to live production constants (`lscan.MAX_DAYS_SINCE_LISTING_FOR_BREAKOUT`, `lscan.LISTING_MIN_RANGE_CUSHION_PCT`).
  * Enforces exact single-writer execution order, local swing low stop loss, 14-day velocity gate, and 2-stage trailing stops.
  * Verified multi-year performance across 848 listings (2022–2026):
    * **196 Trades | 45.41% Win Rate | +4.48% Avg Return | 2.27 Profit Factor**
    * **`SHELF_BREAKOUT`**: N=140 | 47.9% Win Rate | +3.81% Avg | 2.17 PF
    * **`LISTING_BREAKOUT`**: N=56 | 39.3% Win Rate | +6.16% Avg | 2.46 PF
    * Gross Gains +1,571.3% vs Gross Losses -692.9%, maximum single loss strictly capped at -12.00%.

---

## [v3.5.3] — 2026-10-08

### 🛡️ Session-Boundary Lifecycle Hardening & Execution Invariants (Approach A)
* **Intraday Cutoff Guard (14:30 IST):**
  * Enforced `LISTING_PENDING_CUTOFF_TIME = dt_time(14, 30)` IST in `listing_day_breakout_scanner.py`.
  * Blocks any new 60-minute pending observation window when fewer than 60 minutes remain before the 15:30:00 IST close (`pending_cutoff_exceeded`). Eliminates partial, unverifiable intraday breakouts.
* **Strict Market Hours Boundary & After-Hours Protection:**
  * Top-level guard in `scan_listing_day_breakouts()` immediately halts candidate scanning outside 09:15–15:30 IST, runs EOD pending state cleanup/purging, and terminates cleanly in ~1 second.
  * Closes the after-hours vulnerability where post-market dispatcher runs (16:15 IST) could evaluate candidates against empty pending dictionaries.
  * Added defense-in-depth guard in `commit_trade_to_db()` strictly refusing live `ACTIVE` position commits outside market hours.
* **Universal Real-Time Auto-Eviction:**
  * Coupled `_log_listing_rejection()` directly to `_eject_pending()`. Any candidate in observation failing any quality gate (liquidity, volume ratio, upper-wick selling exhaustion, pivot hold) is instantly evicted.
  * Added real-time MongoDB `$unset` to `_eject_pending()` so dropped candidates are removed from `db.pending_states` immediately without waiting for scan loop termination.
* **Atomic State Mutual Exclusivity:**
  * `commit_trade_to_db()` atomically executes an `$unset` on `db.pending_states` upon trade entry, guaranteeing that a candidate is never simultaneously `pending` and `active`.
* **Confirmation Engine Parity:**
  * Added `'BASE_BREAKOUT'` to the pending confirmation tuple alongside `'BREAKOUT'` and `'SHELF_BREAKOUT'`.
* **Telegram Dispatcher Integrity Fix (utils.py):**
  * Fixed `NameError: name 'sys' is not defined` in `send_telegram_msg()` introduced in commit `77c9799`.
  * Added missing `import sys` to `utils.py`.
  * Added regression test `test_utils_telegram_dispatcher_integrity` to `test_regression_fixes.py` to prevent dispatch regressions.
* **Test Suite & Verification:**
  * Added `test_approach_a_pending_engine_and_cutoff_guards` covering all 5 boundary invariants to `test_regression_fixes.py`.
  * Verified 100% green test suite (37/37 passing).

---

## [v3.5.2] — 2026-10-05

### 🚀 High Shelf / Wave 2 Breakout Engine (`SHELF_BREAKOUT`)
* **Inculcated Secondary Base Breakouts in Main Listing Engine:**
  * Updated `listing_day_breakout_scanner.py` with `_detect_high_shelf_breakout()` to eliminate the coverage dead zone on Days 3–30 post-listing.
  * Replaces the artificial hard rejection at `entry_above_high_pct > 3.5%` with a strict local consolidation shelf validation.
  * Empirically validated across 2024–2026 IPO universe ($N=145$ setups): **62.8% win rate (peak runup $\ge 10\%$)** and **+18.04% average peak runup** (e.g. `MILKYMIST` +50% peak runup on Day 6).
* **Six Quantitative Anti-Forcing & Anti-Chasing Guardrails:**
  * **Anti-Chasing Pivot Ceiling:** Enforces `entry <= shelf_high * 1.05` (must enter within $\le 5.0\%$ of base pivot).
  * **Base Tightness Guardrail:** Requires prior 3 to 8 bars to form a tight base (`PRNG <= 18.0%`) with base floor $\ge 88\%$ of listing high.
  * **Upper 50% Candle Body Gate:** Breakout candle must close in top half of daily range (`(Close - Low) / (High - Low) >= 50%`), eliminating upper wick traps.
  * **Institutional Liquidity Floor:** Requires volume spike $\ge 1.8	imes$ or daily institutional turnover $\ge ₹5.0	ext{ Cr}$.
  * **60-Minute Observation Hold:** Intraday candidate held in `PENDING` queue; dropped if price slips below pivot or $>2.5\%$ from high.
  * **Structural Stop Loss:** Anchored at shelf support floor with strict $12\%$ maximum drawdown cap.
* **Testing & Regression Suite:**
  * Added `test_high_shelf_breakout_qualification` to `test_regression_fixes.py`.
  * Verified 100% green test suite across 34/34 unit tests.

---

## [v3.5.1] — 2026-10-04

### 🛡️ Production Hardening, Velocity Speed Gate & Cohort Isolation
* **Velocity Speed Gate Overhaul & Trading Session Engine:**
  * Updated `streamlined_ipo_scanner.py` and `run_latest_rules_backtest.py` to enforce `(days_held >= 14 or trading_sessions >= 10) and pnl <= 0.0%`.
  * Eliminated the `new_max_runup < 3.5%` loophole that trapped underwater trades (`ARCIL` at -3.90% with Day 3 peak +4.3%) into holding through dead money towards full stop loss.
  * Added dynamic NSE holiday & weekend trading session counter `count_trading_days(start_date, end_date)` in `utils.py`.
  * Added full unit and regression test coverage in `test_regression_fixes.py` (33/33 tests passing, 100% green).
* **Strict Multi-Cohort Database Isolation:**
  * Identified that 20/22 database positions were historical backfills (`_backfilled: True`) stamped with `version: 3.5.0` despite entering under legacy rules (e.g. 42–46% upper wicks).
  * Upgraded `listing_day_breakout_scanner.py`, `streamlined_ipo_scanner.py`, and `hourly_breakout_scanner.py` to explicitly stamp `_backfilled: False` on all new live/paper positions and signals.
  * Tagged historical backfill scripts (`historical_backfill.py`) with `_backfilled: True`.
  * Upgraded `core/strategy_evidence.py` to classify and tag `is_native_v350` and `_backfilled` cohorts.
* **Portfolio & Strategy Audit Upgrades:**
  * Re-architected `analyze_positions_performance.py` into 4 cleanly isolated reporting sections: (1) Pure Native v3.5.0 Live Production Scorecard, (2) Backfilled Active Trades, (3) Paper-Only Overflow Portfolio, and (4) Realized Exits.
  * Updated `monthly_strategy_audit.py` to report the Native Forward v3.5.0 Scorecard separately from historical benchmarks.

---

## [v3.5.0] — 2026-09-27

### 🛡️ Quantitative Risk & Re-Entry Safeguards
* **Peak-Gated 14-Day Velocity Speed Gate:**
  * Updated `streamlined_ipo_scanner.py` to only exit at Day 14 if `days_held >= 14 and pnl <= 0.0 and new_max_runup < 3.5%`.
  * Protects developing base-builders (`SUDEEPPHRM`, `AEROPLANE`) from premature knife-edge chops while swiftly eliminating true dead money (`JNPR`, `SAATVIKGL`).
* **5-Day Re-Entry Cooldown Quarantine:**
  * Updated `db.py:get_reentry_watchlist()` to enforce `5d <= days_since_exit <= 30d`.
  * Eliminates 100% of next-day whipsaw churn loops where an exited position was immediately re-bought on Day 1.
* **Institutional Volume Surge Floor on Re-Entries:**
  * Updated `listing_day_breakout_scanner.py` to enforce `volume_spike >= 1.50x` on all re-entry attempts.
  * Rejects low-volume retail drift, ensuring re-entries participate strictly in genuine institutional accumulation.
* **Database & Position Hygiene:**
  * Reconciled `AEROPLANE` as a single, continuous, active trade from 11 Sep 2026 (`+2.61%` P&L, 15d held).
  * Purged duplicate Friday re-entry signals and cleaned strategy evidence telemetry.

---

## [v3.5.0] — 2026-09-26

### 📱 Unified Telegram Alert Suite & EOD Consolidation
* **Consolidated Stop Loss Alerts:**
  * Added `format_consolidated_sl_updates()` in `streamlined_ipo_scanner.py` to batch all daily trailing stop movements into a single clean `🛑 STOP LOSS ADJUSTMENTS` card.
* **Unified Daily Portfolio & Risk Report:**
  * Added `format_alphapulse_portfolio_report()` consolidating:
    * Live Positions with Trade Setup Types (`Listing BO`, `Standard`, `Grade B`, `Intraday`).
    * Paper / Forward Research Positions with Winner Traits Scores (`💎 Score: 4/4 🔥`).
    * Shadow Multi-Stop Sandbox Tracking (8%, 10%, 12% stops) with Active Counterfactual Runners (`LOTUSDEV` +45.2%).
    * Top 5 Shadow Performers & Defensive Loss Cuts.
    * Recent Exits chronologically sorted by exit date.
* **Real-Time Intraday Breakout Formatting:**
  * Updated `hourly_breakout_scanner.py:format_intraday_alert()` with exact trigger execution distance and `>3.5%` overextension warnings.
* **Day-0 Chronology Safeguard:**
  * Verified that Day-0 positions (`days_held <= 0`) are exempt from trailing stop moves and time stops to protect structural entry floors.

---

## [v3.4.0] — 2026-08-29

### 🧬 Setup DNA & Strategy Evidence Engine
* Implemented `diagnose_trade.py` and persistent `strategy_evidence` MongoDB collection for real-time post-trade forensics.
* Added Upper 50% Candle Body Gate (`(CLOSE - LOW) / (HIGH - LOW) >= 0.50`) to reject upper wick supply traps.
* Added 8% Anti-Chasing Extension Guard.
