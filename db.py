import os
import json
import hashlib
from datetime import datetime, timezone, timedelta, date
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from dotenv import load_dotenv
import logging

logger = logging.getLogger(__name__)

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI", "")
client = MongoClient(MONGO_URI, tz_aware=True) if MONGO_URI else None
db = client["ipo_scanner_v2"] if client else None

signals_col = db["signals"] if db is not None else None
positions_col = db["positions"] if db is not None else None
logs_col = db["logs"] if db is not None else None
instrument_keys_col = db["instrument_keys"] if db is not None else None
ipos_col = db["ipos"] if db is not None else None
listing_data_col = db["listing_data"] if db is not None else None
watchlist_col = db["watchlist"] if db is not None else None
system_audits_col = db["system_audits"] if db is not None else None
daily_candles_col = db["daily_candles_cache"] if db is not None else None
market_holidays_col = db["market_holidays"] if db is not None else None
# PAPER_ONLY S3 book (LEARNINGS 20.4): separate from `positions`, which the live scanners manage with policy P's exits
s3_paper_orders_col = db["s3_paper_orders"] if db is not None else None
s3_paper_positions_col = db["s3_paper_positions"] if db is not None else None
s3_paper_runs_col = db["s3_paper_runs"] if db is not None else None
# Append-only trade ledger (core/ledger.py): insert-only, hash-chained; `positions` is overwritten on every re-entry, this is not
trade_ledger_col = db["trade_ledger"] if db is not None else None

# In-process cache — avoids a DB round-trip on every data fetch
_instrument_key_cache: dict = {}

db_metrics = {
    "signals_generated": 0,
    "logs_written": 0,
    "rejections_logged": 0,
    "db_inserts": 0
}

# Versioning and Safeguards
SCANNER_VERSION = "3.8.0"  # v3.8.0: Live partial-day gate elimination (resting-order alignment; AGENTS rule 21)
MAX_DAILY_REJECTIONS = 500
_rejection_guard_warned = False

IST = timezone(timedelta(hours=5, minutes=30))

def increment_metric(metric_name: str, count: int = 1):
    if metric_name in db_metrics:
        db_metrics[metric_name] += count

def make_utc(dt) -> datetime:
    """Ensure a datetime or date is timezone-aware and converted to UTC."""
    if not isinstance(dt, date):
        return dt
    if not isinstance(dt, datetime):
        dt = datetime.combine(dt, datetime.min.time(), tzinfo=timezone.utc)
    else:
        if dt.time() == datetime.min.time():
            # If it's representing local midnight (e.g. from Upstox or YFinance),
            # extract the local calendar date first and normalize to UTC midnight.
            dt = datetime.combine(dt.date(), datetime.min.time(), tzinfo=timezone.utc)
        elif dt.tzinfo is None:
            # Assume naive datetimes originating from the system are IST
            dt = dt.replace(tzinfo=IST)
    return dt.astimezone(timezone.utc)

def generate_log_id(scanner: str, symbol: str, action: str, candle_timestamp, version: str, details: dict = None) -> str:
    """Generate deterministic dedupe hash for logs."""
    import json
    
    # 1. Standardize timestamp to DATE only for daily deduplication
    # This prevents duplicate logs if the scanner runs multiple times a day
    if isinstance(candle_timestamp, date):
        ts_str = candle_timestamp.strftime('%Y-%m-%d')
    else:
        ts_str = str(candle_timestamp)[:10] # Extract YYYY-MM-DD
        
    # 2. Stable Details: Remove volatile metrics (like live price/RSI) from dedupe hash
    # to ensure that "REJECTED_BREAKOUT" doesn't log 10 times if price moves 0.1%
    stable_details = {}
    if details:
        # Include structural metrics but exclude live price/time-sensitive ones
        skip_fields = {"current_price", "timestamp", "price_source", "rsi", "score", "candle_timestamp"}
        stable_details = {k: v for k, v in details.items() if k not in skip_fields}
        
    details_str = json.dumps(stable_details, sort_keys=True)
    raw = f"{scanner}_{symbol}_{action}_{ts_str}_{version}_{details_str}"
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()

def ensure_indexes():
    """Create necessary unique indexes for idempotency."""
    if db is None:
        return
    signals_col.create_index("signal_id", unique=True)
    positions_col.create_index("symbol", unique=True)
    positions_col.create_index([("symbol", 1), ("status", 1)])
    logs_col.create_index("log_id", unique=True)
    logs_col.create_index("timestamp", expireAfterSeconds=2592000) # 30 days TTL
    logs_col.create_index("symbol")
    instrument_keys_col.create_index("ipo_symbol", unique=True)
    instrument_keys_col.create_index("isin")
    ipos_col.create_index("symbol", unique=True)
    listing_data_col.create_index("symbol", unique=True)
    watchlist_col.create_index("symbol", unique=True)
    system_audits_col.create_index("audit_id", unique=True)
    system_audits_col.create_index("timestamp")
    if daily_candles_col is not None:
        daily_candles_col.create_index("symbol", unique=True)
    if market_holidays_col is not None:
        market_holidays_col.create_index("year", unique=True)
    if s3_paper_orders_col is not None and s3_paper_positions_col is not None:
        from core.s3_store import ensure_indexes as _s3_indexes
        _s3_indexes(s3_paper_orders_col, s3_paper_positions_col, s3_paper_runs_col)
    if trade_ledger_col is not None:
        from core.ledger import ensure_indexes as _ledger_indexes
        _ledger_indexes(trade_ledger_col)

def insert_log(scanner: str, symbol: str, action: str, candle_timestamp, details: dict, version: str = SCANNER_VERSION, source: str = "live", log_type: str = "ACCEPTED"):
    global _rejection_guard_warned
    if logs_col is None:
        return
        
    # Safeguard: Prevent runaway rejection logs on free tier
    if log_type == "REJECTED":
        if db_metrics["rejections_logged"] >= MAX_DAILY_REJECTIONS:
            if not _rejection_guard_warned:
                logger.warning(f"⚠️ [Telemetry] Daily rejection limit ({MAX_DAILY_REJECTIONS}) reached. Further rejections will not be logged.")
                _rejection_guard_warned = True
            return
        increment_metric("rejections_logged")
        
    if isinstance(candle_timestamp, str):
        try:
            candle_timestamp = datetime.fromisoformat(candle_timestamp.replace('Z', '+00:00'))
        except ValueError:
            pass

    candle_timestamp = make_utc(candle_timestamp)
    
    log_id = generate_log_id(scanner, symbol, action, candle_timestamp, version, details)
    doc = {
        "log_id": log_id,
        "timestamp": datetime.now(timezone.utc),
        "candle_timestamp": candle_timestamp,
        "symbol": symbol,
        "action": action,
        "scanner": scanner,
        "version": version,
        "log_type": log_type,
        "source": source,
        "details": details,
        "created_at": datetime.now(timezone.utc)
    }
    try:
        logs_col.insert_one(doc)
        increment_metric("db_inserts")
        increment_metric("logs_written")
    except DuplicateKeyError:
        pass # Ignore duplicates to preserve immutability
    except Exception as e:
        logger.error(f"Failed to insert log into MongoDB: {e}")

def upsert_signal(signal_doc: dict):
    if signals_col is None:
        return
        
    if isinstance(signal_doc.get("signal_date"), str):
        try:
            signal_doc["signal_date"] = datetime.strptime(signal_doc["signal_date"], "%Y-%m-%d")
        except ValueError:
            pass
            
    if isinstance(signal_doc.get("signal_date"), date):
        signal_doc["signal_date"] = make_utc(signal_doc["signal_date"])
        
    if isinstance(signal_doc.get("exit_date"), str) and signal_doc.get("exit_date"):
        try:
            signal_doc["exit_date"] = datetime.strptime(signal_doc["exit_date"], "%Y-%m-%d")
        except ValueError:
            pass
            
    if isinstance(signal_doc.get("exit_date"), date):
        signal_doc["exit_date"] = make_utc(signal_doc["exit_date"])
            
    signal_id = signal_doc.get("signal_id")
    if not signal_id:
        return
        
    doc = signal_doc.copy()
    doc.pop("created_at", None)
    doc["updated_at"] = datetime.now(timezone.utc)
    
    try:
        signals_col.update_one(
            {"signal_id": signal_id},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True
        )
        increment_metric("db_inserts")
        increment_metric("signals_generated")
    except Exception as e:
        logger.error(f"Failed to upsert signal {signal_id} into MongoDB: {e}")


def _trade_guard_enabled() -> bool:
    """The entry guard (core/trade_guard.py) is on unless TRADE_GUARD_DISABLED=1 (rollback switch); unit tests skip it unless TRADE_GUARD_FORCE=1."""
    if os.environ.get("TRADE_GUARD_DISABLED") == "1":
        return False
    if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("TRADE_GUARD_FORCE") != "1":
        return False
    return True


def _validate_new_open(position_doc: dict) -> dict:
    try:
        from core.trade_guard import validate_new_entry
        return validate_new_entry(position_doc)
    except Exception as e:                       # a bug in the guard must never block trading or crash a scan
        logger.warning(f"trade guard error (position allowed): {e}")
        return {"hard": [], "warn": []}


def _ledger_view(position_doc: dict) -> dict:
    keys = ("signal_id", "status", "grade", "entry_date", "entry_price", "limit_buy_price", "stop_loss", "trailing_stop",
            "current_price", "exit_date", "exit_price", "exit_reason", "pnl_pct", "version", "_backfilled")
    return {k: position_doc.get(k) for k in keys if k in position_doc}


def _ledger(event_type: str, symbol: str, payload: dict, source: str = "db.upsert_position") -> None:
    if trade_ledger_col is None:
        return
    try:
        from core.ledger import append
        append(trade_ledger_col, event_type, symbol, payload, source, code_version=SCANNER_VERSION,
               local_path=os.environ.get("LEDGER_LOCAL_PATH", os.path.join("logs", "ledger.jsonl")))
    except Exception as e:
        logger.warning(f"ledger write skipped for {event_type} {symbol}: {e}")


def _ledger_position_events(position_doc: dict, existing, opening: bool) -> None:
    """Best-effort ledger entries for the three transitions that matter: open, stop raised, close."""
    symbol = position_doc.get("symbol")
    status = position_doc.get("status", "")
    prev_status = (existing or {}).get("status")
    if opening:
        _ledger("ENTRY_ACCEPTED", symbol, _ledger_view(position_doc))
    elif status in ("CLOSED", "PAPER_CLOSED") and prev_status in ("ACTIVE", "PAPER_ONLY"):
        _ledger("POSITION_CLOSED", symbol, dict(_ledger_view(position_doc), entry_price=position_doc.get("entry_price", (existing or {}).get("entry_price"))))
    elif status in ("ACTIVE", "PAPER_ONLY") and existing is not None:
        old, new = existing.get("trailing_stop"), position_doc.get("trailing_stop")
        try:
            if old is not None and new is not None and float(new) > float(old):
                _ledger("STOP_MOVED", symbol, dict(status=status, old=float(old), new=float(new), current_price=position_doc.get("current_price")))
        except (TypeError, ValueError):
            pass

_STALE_TRADE_FIELDS = (
    "exit_version", "next_day_open", "peak_price_during_trade", "max_runup_pct", "max_drawdown_pct", "pnl_pct", "days_held",
    "archetype", "trap_flags", "trap_score", "algo_takeaway", "winner_traits",
)


def stale_trade_fields(existing_doc: dict) -> list:
    """Field names of a previous trade's document that must not survive into a NEW trade on the same symbol (pure; used on re-entry)."""
    if not existing_doc:
        return []
    return [k for k in existing_doc if k.startswith("shadow_") or k in _STALE_TRADE_FIELDS]


def upsert_position(position_doc: dict):
    if positions_col is None:
        return
        
    if isinstance(position_doc.get("entry_date"), str):
        try:
            position_doc["entry_date"] = datetime.strptime(position_doc["entry_date"], "%Y-%m-%d")
        except ValueError:
            pass
            
    if isinstance(position_doc.get("entry_date"), date):
        position_doc["entry_date"] = make_utc(position_doc["entry_date"])
        
    if isinstance(position_doc.get("exit_date"), str) and position_doc.get("exit_date"):
        try:
            position_doc["exit_date"] = datetime.strptime(position_doc["exit_date"], "%Y-%m-%d")
        except ValueError:
            pass
            
    if isinstance(position_doc.get("exit_date"), date):
        position_doc["exit_date"] = make_utc(position_doc["exit_date"])
            
    symbol = position_doc.get("symbol")
    if not symbol:
        return
        
    position_doc["updated_at"] = datetime.now(timezone.utc)

    status = position_doc.get("status", "")
    existing = None
    existing_full = {}
    try:
        existing_full = positions_col.find_one({"symbol": symbol}, {"_id": 0}) or {}
        existing = {k: existing_full[k] for k in ("status", "trailing_stop", "entry_price") if k in existing_full} if existing_full else None
    except Exception as ex_err:
        logger.warning(f"Could not read existing position for {symbol} (guard and ledger skipped): {ex_err}")
    prev_status = (existing or {}).get("status")
    opening = status in ("ACTIVE", "PAPER_ONLY") and (existing is None or prev_status in ("CLOSED", "PAPER_CLOSED"))
    # entry_date is fixed once a trade is accepted.  Callers that re-save a row read through get_all_positions_df() pass it back
    # as naive UTC, which make_utc() above reads as IST: every daily save moved it 5.5 h earlier (ARHAM drifted 16.5 h in 3 days,
    # PARASHLTH 88 h), inflating days held and firing time stops early.  Keep the stored value for the same trade; a deliberate
    # correction passes _allow_entry_date_change=True (scripts/entry_date_drift_audit.py writes directly with a ledger note).
    allow_entry_change = bool(position_doc.pop("_allow_entry_date_change", False))
    same_trade = position_doc.get("signal_id", existing_full.get("signal_id")) == existing_full.get("signal_id")
    if (not opening and not allow_entry_change and same_trade and "entry_date" in position_doc
            and existing_full.get("entry_date") is not None):
        position_doc.pop("entry_date")
    if opening and not position_doc.get("_backfilled") and _trade_guard_enabled():
        verdict = _validate_new_open(position_doc)
        if verdict["hard"]:
            logger.error(f"REJECTED new position {symbol}: {'; '.join(verdict['hard'])}")
            _ledger("ENTRY_REJECTED", symbol, dict(reasons=verdict["hard"], warnings=verdict["warn"], doc=_ledger_view(position_doc)))
            return False
        if verdict["warn"]:
            logger.warning(f"{symbol}: {'; '.join(verdict['warn'])}")
    
    try:
        if status in ("ACTIVE", "PAPER_ONLY"):
            # Clear stale *exit-cycle* fields from a prior closed trade on reopen /
            # refresh. Do NOT unset live open-book metrics (pnl_pct, days_held,
            # max_runup_pct, max_drawdown_pct) — those are maintained daily and
            # wiping them made weekly shadow-SL audits falsely CRITICAL every week.
            position_doc.pop("exit_reason", None)
            if "lifecycle_state" not in position_doc or position_doc.get("lifecycle_state") in ("CLOSED", "PAPER_CLOSED"):
                position_doc["lifecycle_state"] = "POSITION_ACTIVE"
            unset_fields = [
                "exit_date", "exit_price",
                "outcome_type", "holding_efficiency_pct",
                "time_to_failure_days", "time_to_failure_min",
                "exit_reason",
            ]
            if opening and existing is not None:
                # A re-entry reuses the symbol's document ($set merges), so everything the CLOSED trade accumulated (shadow-stop
                # status and exits, exit version, next-day open, trap archetype, peak, run-up) would otherwise be inherited by the
                # new trade (seen on LGEINDIA 2026-11-05).  Drop it unless this payload sets it again.
                unset_fields += [k for k in stale_trade_fields(existing_full) if k not in position_doc]
            positions_col.update_one(
                {"symbol": symbol},
                [
                    {"$set": position_doc},
                    {"$unset": unset_fields},
                ],
                upsert=True
            )
        else:
            # CLOSED / PAPER_CLOSED: keep exit fields via $set.
            # Partial refreshes (no status): clear sticky exit_reason unless this
            # payload is explicitly closing (has exit_reason / exit_date).
            is_close = status in ("CLOSED", "PAPER_CLOSED") or (
                "exit_reason" in position_doc or "exit_date" in position_doc
            )
            if is_close:
                positions_col.update_one(
                    {"symbol": symbol},
                    {"$set": position_doc},
                    upsert=True
                )
                try:
                    from core.strategy_evidence import record_trade_closure_evidence
                    record_trade_closure_evidence(position_doc, db=db)
                except Exception as ev_err:
                    logger.warning(f"Could not record strategy evidence for {symbol}: {ev_err}")
            else:
                positions_col.update_one(
                    {"symbol": symbol},
                    {"$set": position_doc, "$unset": {"exit_reason": ""}},
                    upsert=True
                )
        increment_metric("db_inserts")
        _ledger_position_events(position_doc, existing, opening)
        return True
    except Exception as e:
        logger.error(f"Failed to upsert position for {symbol} into MongoDB: {e}")
        return False

def signal_exists(signal_id: str) -> bool:
    """Return True if a signal_id already exists in MongoDB."""
    if signals_col is None or not signal_id:
        return False
    try:
        return signals_col.count_documents({"signal_id": signal_id}, limit=1) > 0
    except Exception as e:
        logger.error(f"Failed signal_exists lookup for {signal_id}: {e}")
        return False

def has_signal_today(symbol: str, date_str: str = None) -> bool:
    """Return True if a signal already exists for this symbol today across any scanner or window."""
    if signals_col is None or not symbol:
        return False
    try:
        if not date_str:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        date_pattern = date_str.replace("-", "")
        return signals_col.count_documents({
            "symbol": symbol,
            "$or": [
                {"signal_date": {"$regex": f"^{date_str}"}},
                {"signal_id": {"$regex": f"_{date_pattern}"}}
            ]
        }, limit=1) > 0
    except Exception as e:
        logger.error(f"Failed has_signal_today lookup for {symbol}: {e}")
        return False

def has_active_position(symbol: str) -> bool:
    """Return True for capital allocated or a close decision whose sale is pending."""
    if positions_col is None or not symbol:
        return False
    try:
        from core.portfolio_caps import capital_positions_query
        return positions_col.count_documents({"symbol": symbol, **capital_positions_query()}, limit=1) > 0
    except Exception as e:
        logger.error(f"Failed has_active_position lookup for {symbol}: {e}")
        return False

def has_open_position(symbol: str) -> bool:
    """Return True if the symbol has an open book row (ACTIVE or PAPER_ONLY)."""
    if positions_col is None or not symbol:
        return False
    try:
        return positions_col.count_documents(
            {"symbol": symbol, "status": {"$in": ["ACTIVE", "PAPER_ONLY"]}},
            limit=1,
        ) > 0
    except Exception as e:
        logger.error(f"Failed has_open_position lookup for {symbol}: {e}")
        return False

def get_last_signal_date(symbol: str):
    """Fetch the latest signal_date for a symbol from MongoDB."""
    if signals_col is None or not symbol:
        return None
    try:
        doc = signals_col.find_one(
            {"symbol": symbol},
            {"signal_date": 1, "_id": 0},
            sort=[("signal_date", -1)],
        )
        return doc.get("signal_date") if doc else None
    except Exception as e:
        logger.error(f"Failed get_last_signal_date lookup for {symbol}: {e}")
        return None

def get_active_positions_count() -> int:
    """Return count of active positions from MongoDB."""
    if positions_col is None:
        return 0
    try:
        return positions_col.count_documents({"status": "ACTIVE"})
    except Exception as e:
        logger.error(f"Failed get_active_positions_count: {e}")
        return 0


def upsert_instrument_key(ipo_symbol: str, instrument_key: str, isin: str = None,
                          name: str = None, match_type: str = "exact", exchange: str = "NSE"):
    """Upsert a symbol → instrument_key mapping into the instrument_keys collection."""
    if instrument_keys_col is None:
        return
    doc = {
        "ipo_symbol": ipo_symbol,
        "instrument_key": instrument_key,
        "isin": isin,
        "name": name or ipo_symbol,
        "match_type": match_type,
        "exchange": exchange,
        "updated_at": datetime.now(timezone.utc),
    }
    try:
        instrument_keys_col.update_one(
            {"ipo_symbol": ipo_symbol},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True
        )
        # Invalidate local cache entry so next fetch picks up the new value
        _instrument_key_cache.pop(ipo_symbol, None)
    except Exception as e:
        logger.error(f"Failed to upsert instrument key for {ipo_symbol}: {e}")


def get_instrument_key_mapping() -> dict:
    """Load symbol to instrument_key mapping from MongoDB instrument_keys collection."""
    global _instrument_key_cache
    if _instrument_key_cache:
        return _instrument_key_cache

    if instrument_keys_col is not None:
        try:
            docs = instrument_keys_col.find({}, {"ipo_symbol": 1, "instrument_key": 1, "_id": 0})
            _instrument_key_cache = {d["ipo_symbol"]: d["instrument_key"] for d in docs}
            logger.info(f"[InstrumentKeys] Loaded {len(_instrument_key_cache)} mappings from MongoDB")
            return _instrument_key_cache
        except Exception as e:
            logger.error(f"[InstrumentKeys] MongoDB error: {e}")

    return _instrument_key_cache

def upsert_ipo(symbol: str, listing_date=None, name: str = None, **kwargs):
    """Upsert an IPO symbol record into the ipos collection."""
    if ipos_col is None:
        return
    
    if isinstance(listing_date, str) and listing_date:
        try:
            listing_date = datetime.strptime(listing_date, "%Y-%m-%d")
        except ValueError:
            pass
            
    if isinstance(listing_date, date):
        listing_date = make_utc(listing_date)
        
    doc = {
        "symbol": symbol,
        "listing_date": listing_date,
        "name": name or symbol,
        "updated_at": datetime.now(timezone.utc),
        **kwargs
    }
    doc.pop("created_at", None)
    try:
        ipos_col.update_one(
            {"symbol": symbol},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True
        )
        increment_metric("db_inserts")
    except Exception as e:
        logger.error(f"Failed to upsert IPO {symbol}: {e}")

def upsert_listing_data(symbol: str, data: dict):
    """Upsert listing day metrics into the listing_data collection."""
    if listing_data_col is None:
        return
        
    doc = data.copy()
    doc.pop("created_at", None)
    doc["symbol"] = symbol
    doc["updated_at"] = datetime.now(timezone.utc)
    
    # Cast dates if present
    for date_field in ["listing_date", "last_updated"]:
        if isinstance(doc.get(date_field), str) and doc.get(date_field):
            try:
                # Try common formats
                for fmt in ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S"]:
                    try:
                        doc[date_field] = datetime.strptime(doc[date_field], fmt)
                        break
                    except ValueError:
                        continue
            except Exception:
                pass
        
        if isinstance(doc.get(date_field), date):
            doc[date_field] = make_utc(doc[date_field])
            
    try:
        listing_data_col.update_one(
            {"symbol": symbol},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True
        )
        increment_metric("db_inserts")
    except Exception as e:
        logger.error(f"Failed to upsert listing data for {symbol}: {e}")


def upsert_watchlist(symbol: str, data: dict = None):
    """Upsert a symbol into the watchlist collection."""
    if watchlist_col is None:
        return
    doc = data.copy() if data else {}
    doc.pop("created_at", None)
    doc["symbol"] = symbol
    doc["status"] = doc.get("status", "ACTIVE")
    doc["updated_at"] = datetime.now(timezone.utc)
    try:
        watchlist_col.update_one(
            {"symbol": symbol},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True
        )
    except Exception as e:
        logger.error(f"Failed to upsert watchlist for {symbol}: {e}")


def get_all_positions_df(status: str = None):
    """Return all positions from MongoDB as a pandas DataFrame.

    Args:
        status: Optional filter, e.g. 'ACTIVE' or 'CLOSED'. None returns all.

    Returns:
        pd.DataFrame with position rows, empty DataFrame if unavailable.
    """
    import pandas as pd
    if positions_col is None:
        logger.warning("[DB] positions_col is None — returning empty DataFrame")
        return pd.DataFrame()
    try:
        query = {}
        if status:
            query["status"] = status
        
        CLEAN_COHORT_START = "2026-07-05"

        # 1. Get from positions collection
        pos_docs_raw = list(positions_col.find(query, {"_id": 0}))
        pos_docs = [p for p in pos_docs_raw if str(p.get("entry_date") or p.get("created_at") or "")[:10] >= CLEAN_COHORT_START]
        
        # 2. Get from signals collection (Phase 2.2 migration path)
        # We look for records where lifecycle_state is POSITION_ACTIVE or status is ACTIVE
        sig_query = {}
        if status == "ACTIVE":
            sig_query = {"$or": [{"status": "ACTIVE"}, {"lifecycle_state": "POSITION_ACTIVE"}]}
        elif status == "CLOSED":
            sig_query = {"$or": [{"status": "CLOSED"}, {"lifecycle_state": "CLOSED"}]}
        else:
            sig_query = {}
            
        sig_docs_raw = list(signals_col.find(sig_query, {"_id": 0}))
        sig_docs = [s for s in sig_docs_raw if str(s.get("signal_date") or s.get("created_at") or "")[:10] >= CLEAN_COHORT_START]
        
        # Tag sources to prioritize positions_col records during deduplication
        for d in pos_docs:
            d["_doc_source"] = "position"
        for d in sig_docs:
            d["_doc_source"] = "signal"

        # Combine them
        docs = pos_docs + sig_docs
        
        if not docs:
            return pd.DataFrame(columns=["symbol", "status", "entry_date", "exit_date", "pnl_pct", "grade"])
        
        df = pd.DataFrame(docs)
        
        # Explicit Schema Guarantee & Mapping
        if "lifecycle_state" in df.columns:
            if "status" not in df.columns:
                df["status"] = df["lifecycle_state"]
            else:
                df["status"] = df["status"].fillna(df["lifecycle_state"])
            df["status"] = df["status"].apply(lambda x: "ACTIVE" if x == "POSITION_ACTIVE" else x)
        
        # Deduplicate combined rows by symbol, prioritizing positions collection record
        if not df.empty and "symbol" in df.columns and "_doc_source" in df.columns:
            df["_source_order"] = df["_doc_source"].map({"position": 0, "signal": 1}).fillna(2)
            df = df.sort_values(["symbol", "_source_order"])
            df = df.drop_duplicates(subset=["symbol"], keep="first")
            df = df.drop(columns=["_doc_source", "_source_order"], errors="ignore")
        
        if "signal_date" in df.columns:
            if "entry_date" not in df.columns:
                df["entry_date"] = df["signal_date"]
            else:
                df["entry_date"] = df["entry_date"].combine_first(df["signal_date"])
        
        # Fallback to created_at (v2 schema)
        if "created_at" in df.columns:
            if "entry_date" not in df.columns:
                df["entry_date"] = df["created_at"]
            else:
                df["entry_date"] = df["entry_date"].combine_first(df["created_at"])
        
        # Final safety for missing columns
        if "status" not in df.columns: df["status"] = None
        if "entry_date" not in df.columns: 
            # Deep fallback for backfilled signals missing top-level dates
            if "decision_snapshot" in df.columns:
                def extract_snapshot_ts(x):
                    if isinstance(x, dict) and "snapshot_ts" in x:
                        return x["snapshot_ts"]
                    return None
                df["entry_date"] = df["decision_snapshot"].apply(extract_snapshot_ts)
            else:
                df["entry_date"] = None
            
        # Normalise entry_date to timezone-naive date so callers don't break
        for col in ["entry_date", "exit_date"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], utc=True, errors="coerce").dt.tz_localize(None)
        return df
    except Exception as e:
        logger.error(f"[DB] get_all_positions_df failed: {e}")
        return pd.DataFrame()


def get_all_signals_df(status: str = None):
    """Return all signals from MongoDB as a pandas DataFrame.

    Args:
        status: Optional filter, e.g. 'ACTIVE' or 'CLOSED'. None returns all.

    Returns:
        pd.DataFrame with signal rows, empty DataFrame if unavailable.
    """
    import pandas as pd
    if signals_col is None:
        logger.warning("[DB] signals_col is None — returning empty DataFrame")
        return pd.DataFrame()
    try:
        query = {}
        if status:
            query["status"] = status
        docs = list(signals_col.find(query, {"_id": 0}))
        if not docs:
            return pd.DataFrame(columns=["symbol", "status", "signal_date", "exit_date", "pnl_pct", "grade"])
        df = pd.DataFrame(docs)
        # Normalise signal_date to timezone-naive datetime for callers
        for col in ["signal_date", "exit_date"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], utc=True, errors="coerce").dt.tz_localize(None)
        return df
    except Exception as e:
        logger.error(f"[DB] get_all_signals_df failed: {e}")
        return pd.DataFrame()


def close_signal_in_db(symbol: str, exit_price: float, pnl_pct: float, days_held: int, exit_reason: str):
    """Mark the most-recent ACTIVE or PAPER_ONLY signal for a symbol as CLOSED or PAPER_CLOSED in MongoDB."""
    if signals_col is None:
        return
    try:
        # Find if the most recent signal is PAPER_ONLY or ACTIVE
        last_sig = signals_col.find_one(
            {"symbol": symbol, "status": {"$in": ["ACTIVE", "PAPER_ONLY"]}},
            sort=[("signal_date", -1)]
        )
        is_paper = last_sig and last_sig.get("status") == "PAPER_ONLY"
        target_status = "PAPER_CLOSED" if is_paper else "CLOSED"

        signals_col.update_many(
            {"symbol": symbol, "$or": [
                {"status": "ACTIVE"},
                {"status": "PAPER_ONLY"},
                {"lifecycle_state": "POSITION_ACTIVE"},
            ]},
            {"$set": {
                "status": target_status,
                "lifecycle_state": target_status,
                "exit_date": datetime.now(timezone.utc),
                "exit_price": float(exit_price),
                "pnl_pct": float(pnl_pct),
                "days_held": int(days_held),
                "exit_reason": exit_reason,
                "exit_version": SCANNER_VERSION,
                "updated_at": datetime.now(timezone.utc),
            }},
        )
        # SYNC: Also close the record in positions collection if it exists
        if positions_col is not None:
            positions_col.update_one(
                {"symbol": symbol, "status": {"$in": ["ACTIVE", "PAPER_ONLY"]}},
                {"$set": {
                    "status": target_status,
                    "lifecycle_state": target_status,
                    "exit_date": datetime.now(timezone.utc),
                    "exit_price": float(exit_price),
                    "pnl_pct": float(pnl_pct),
                    "days_held": int(days_held),
                    "exit_reason": exit_reason,
                    "exit_version": SCANNER_VERSION,
                    "updated_at": datetime.now(timezone.utc),
                }}
            )
    except Exception as e:
        logger.error(f"[DB] close_signal_in_db failed for {symbol}: {e}")


def get_active_symbols() -> list:
    """Return list of symbols that have an ACTIVE or PAPER_ONLY position in MongoDB."""
    if positions_col is None:
        return []
    try:
        docs = positions_col.find({"status": {"$in": ["ACTIVE", "PAPER_ONLY"]}}, {"symbol": 1, "_id": 0})
        return [d["symbol"] for d in docs]
    except Exception as e:
        logger.error(f"[DB] get_active_symbols failed: {e}")
        return []


def save_audit_to_db(
    audit_id: str,
    overall_status: str,
    n_errors: int,
    n_warnings: int,
    findings: list,
    performance_snapshot: dict,
    fixes_applied: list = None,
    report_file: str = None,
) -> bool:
    """
    Persist a weekly audit run to the system_audits collection.

    Args:
        audit_id:             Unique identifier e.g. 'audit_20260531_121817'
        overall_status:       'PASS' or 'FAIL'
        n_errors:             Count of ERROR-level findings
        n_warnings:           Count of WARN-level findings
        findings:             Full list of finding dicts from the audit run
        performance_snapshot: Dict with win_rate, avg_pnl, cohort_avg, etc.
        fixes_applied:        List of fix descriptions applied in this run
        report_file:          Absolute path to the saved .txt report file

    Returns:
        True on success, False on failure.
    """
    if system_audits_col is None:
        logger.warning("[DB] system_audits_col is None — audit not saved to DB")
        return False

    doc = {
        "audit_id":            audit_id,
        "timestamp":           datetime.now(timezone.utc),
        "overall_status":      overall_status,
        "n_errors":            n_errors,
        "n_warnings":          n_warnings,
        "findings":            findings,
        "performance_snapshot": performance_snapshot or {},
        "fixes_applied":       fixes_applied or [],
        "report_file":         report_file,
    }

    try:
        system_audits_col.update_one(
            {"audit_id": audit_id},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
        logger.info(f"[DB] Audit {audit_id} saved to system_audits collection")
        return True
    except Exception as e:
        logger.error(f"[DB] save_audit_to_db failed for {audit_id}: {e}")
        return False


def get_cached_candles(symbol: str) -> dict:
    """Fetch cached daily candles for a symbol from MongoDB."""
    if daily_candles_col is None or not symbol:
        return None
    try:
        return daily_candles_col.find_one({"symbol": symbol}, {"_id": 0})
    except Exception as e:
        logger.error(f"[DB] get_cached_candles failed for {symbol}: {e}")
        return None


def upsert_cached_candles(symbol: str, last_completed_date: str, candles: list):
    """Upsert cached daily candles for a symbol into MongoDB daily_candles_cache collection."""
    if daily_candles_col is None or not symbol:
        return
    
    doc = {
        "symbol": symbol,
        "last_completed_date": last_completed_date,
        "candles": candles,
        "updated_at": datetime.now(timezone.utc)
    }
    
    try:
        daily_candles_col.update_one(
            {"symbol": symbol},
            {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
            upsert=True
        )
    except Exception as e:
        logger.error(f"[DB] upsert_cached_candles failed for {symbol}: {e}")


def update_cached_market_cap(symbol: str, market_cap_cr: float):
    """Update only the market_cap_cr field of a symbol's cache document."""
    if daily_candles_col is None or not symbol:
        return
    try:
        daily_candles_col.update_one(
            {"symbol": symbol},
            {"$set": {"market_cap_cr": market_cap_cr, "updated_at": datetime.now(timezone.utc)}},
            upsert=False
        )
    except Exception as e:
        logger.error(f"[DB] update_cached_market_cap failed for {symbol}: {e}")


def get_reentry_watchlist() -> list:
    """Retrieve closed positions from 5 to 30 days ago that have not already triggered a re-entry (5-day cooldown)."""
    if positions_col is None:
        return []
    try:
        now_utc = datetime.now(timezone.utc)
        thirty_days_ago = now_utc - timedelta(days=30)
        five_days_ago = now_utc - timedelta(days=5)
        
        docs = positions_col.find({
            "status": {"$in": ["CLOSED", "PAPER_CLOSED"]},
            "reentry_count": {"$in": [0, None]} # Not already re-entered
        })
        
        valid_docs = []
        for d in docs:
            ex_d = d.get("exit_date")
            if not ex_d:
                continue
            if isinstance(ex_d, str):
                try:
                    ex_d = datetime.fromisoformat(ex_d.replace("Z", "+00:00"))
                except:
                    continue
            if isinstance(ex_d, datetime):
                if ex_d.tzinfo is None:
                    ex_d = ex_d.replace(tzinfo=timezone.utc)
                if thirty_days_ago <= ex_d <= five_days_ago:
                    valid_docs.append(d)
        return valid_docs
    except Exception as e:
        logger.error(f"[DB] get_reentry_watchlist failed: {e}")
        return []


def update_manual_fill_price(symbol: str, fill_price: float, notes: str = "") -> bool:
    """Updates active/paper position and associated signal with actual manual fill price from real-world execution."""
    if positions_col is None:
        return False
    try:
        sym = symbol.upper().strip()
        pos = positions_col.find_one({"symbol": sym, "status": {"$in": ["ACTIVE", "PAPER_ONLY"]}})
        if not pos:
            logger.warning(f"[DB] No open ACTIVE/PAPER_ONLY position found for {sym}")
            return False
        
        orig_entry = float(pos.get("entry_price", fill_price))
        cur_price = float(pos.get("current_price", fill_price))
        pnl_pct = ((cur_price - fill_price) / fill_price * 100.0) if fill_price > 0 else 0.0
        slippage_pct = round(((fill_price - orig_entry) / orig_entry * 100.0), 2) if orig_entry > 0 else 0.0
        
        update_fields = {
            "entry_price": fill_price,
            "real_fill_price": fill_price,
            "original_trigger_price": orig_entry,
            "execution_slippage_pct": slippage_pct,
            "pnl_pct": round(pnl_pct, 2),
            "status": "ACTIVE",
            "execution_type": "MANUAL_FILL",
            "fill_updated_at": datetime.now(timezone.utc),
            "manual_notes": notes
        }
        positions_col.update_one({"_id": pos["_id"]}, {"$set": update_fields})
        
        if signals_col is not None and pos.get("signal_id"):
            signals_col.update_one(
                {"signal_id": pos["signal_id"]},
                {"$set": {
                    "entry_price": fill_price,
                    "real_fill_price": fill_price,
                    "status": "ACTIVE",
                    "execution_slippage_pct": slippage_pct
                }}
            )
        logger.info(f"[DB] Successfully updated manual fill for {sym}: ₹{fill_price:.2f} (Trigger: ₹{orig_entry:.2f}, Slippage: {slippage_pct:>+5.2f}%)")
        return True
    except Exception as e:
        logger.error(f"[DB] update_manual_fill_price failed for {symbol}: {e}")
        return False
