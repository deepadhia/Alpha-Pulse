"""
Which setups may open NEW trades and send entry alerts (2026-12-05).

The owner asked to switch off setups that are not promising, so they stop producing noise.  Switching a setup off:
  * stops new signals, positions and entry alerts for it;
  * keeps everything else the job does (the listing-day scanner still records listing-day highs, which the main strategy's
    orders need; the consolidation scan still refreshes the shared price cache);
  * keeps managing positions it already holds until their normal exit, so their results stay complete.

Evidence (LEARNINGS 17-22, SESSION_HANDOFF 27):
  scanner_intraday  same idea as the main strategy, but the intraday confirmation costs about 1.5 pp per trade and misses most entries
                    the pre-placed orders take; the pre-placed orders (P resting) are the execution path.  Forward: 2 closed, both losses.
  shelf             failed the 2006-22 holdout (+1.56%, CI -1.7..+5.2, 3 of 8 years positive).  Forward: 3 closed, average -3.9%.
  range             mature-IPO bases fail on overhead supply (README v3.4.0 note); never passed a test.  Forward: 1 closed, -5.4%.
  hourly            hourly watchlist breakouts; never passed a test, alert-only noise.
Kept on and not switchable here: the main strategy (P resting orders, the only setup with a 20-year edge) and the Old-IPO test (S3),
the only other setup positive out of sample (2006-22 +4.9%, CI +1.4..+8.6, though only 4 of 9 years positive).

STRATEGIES_OFF (environment / GitHub repository variable): comma list of the keys above.  Unset = the default below.
"none" switches everything back on.
"""
import os

SWITCHABLE = {
    "scanner_intraday": "IPO Listing-High Breakout (intraday alerts)",
    "shelf": "Shelf Breakout",
    "range": "Sideways-Range Breakout",
    "hourly": "Hourly Watchlist Breakout",
}
DEFAULT_OFF = ("scanner_intraday", "shelf", "range", "hourly")


def strategies_off() -> frozenset:
    raw = os.getenv("STRATEGIES_OFF")
    if raw is None or not raw.strip():
        return frozenset(DEFAULT_OFF)
    if raw.strip().lower() == "none":
        return frozenset()
    return frozenset(k.strip().lower() for k in raw.split(",") if k.strip().lower() in SWITCHABLE)


def is_on(key: str) -> bool:
    return key not in strategies_off()


def listing_signal_key(signal_type: str) -> str:
    """Book of a listing-day scanner signal type."""
    return "shelf" if signal_type == "SHELF_BREAKOUT" else "scanner_intraday"
