"""Orchestration layer that persists source, canonical, and aggregated market data."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, as_completed, wait
from contextlib import nullcontext
from datetime import datetime, timezone
import logging
import os
from threading import RLock, Semaphore, Thread
from time import monotonic

import pandas as pd
import requests

from app.core.capabilities import DataState
from app.core.config import APP_CONFIG
from app.data.aggregator import aggregate_option_chain, annotate_chain_freshness
from app.data.connectors import CONNECTOR_TYPES
from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.manager import CONNECTORS
from app.data.metadata import METADATA
from app.data.repository import MarketRepository
from app.data.schemas import add_dte, canonicalize_observations, empty_trades, enrich_trade_notional, enrich_usd_notional, expiry_to_dte, option_parts
from app.services.candle_sources import (
    BINANCE_INTERVALS as _BINANCE_INTERVALS,
    BYBIT_INTERVALS as _BYBIT_INTERVALS,
    OKX_INTERVALS as _OKX_INTERVALS,
    binance_candles,
    bybit_candles,
    okx_candles,
)
from app.services.market_frames import (
    attach_previous_chain_metrics,
    cached_underlying_frame,
    canonical_candles as _canonical_candles,
    deduplicate_trades as _deduplicate_trades,
    repair_catalog_underlyings as _repair_catalog_underlyings,
    repair_normalized_price_conventions as _repair_normalized_price_conventions,
    timestamp_coverage as _coverage,
)
from app.services.market_models import CandleHistory, InstrumentCatalog, MarketSnapshot, PublicQuotes
from app.services.option_history import persist_oi_volume_snapshots


LOG = logging.getLogger(__name__)
FLOW_DEBUG = os.getenv("OPTIONS_CRYPTO_FLOW_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}
DISCOVERY_DEBUG = os.getenv("OPTIONS_CRYPTO_DISCOVERY_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


_catalog_cache: dict[tuple[str, ...], tuple[float, InstrumentCatalog]] = {}
_CATALOG_CACHE_SECONDS = 30.0
_catalog_refreshing: set[tuple[str, ...]] = set()
_catalog_refresh_guard = RLock()
_chain_cache: dict[tuple[str, tuple[str, ...], str], tuple[float, MarketSnapshot]] = {}
_chain_cache_sizes: dict[tuple[str, tuple[str, ...]], int] = {}
_CHAIN_CACHE_MAX_ENTRIES = 32
_CHAIN_CACHE_MAX_BYTES = 96 * 1024**2
_chain_locks: dict[tuple[str, tuple[str, ...], str], RLock] = {}
_chain_lock_guard = RLock()
_chain_refreshing: set[tuple[str, tuple[str, ...], str]] = set()
_chain_refresh_guard = RLock()
_market_refresh_guard = RLock()
_market_refreshing = False
_market_refresh_thread: Thread | None = None
_market_refresh_started_at = 0.0
_market_refresh_cursor = 0
_market_refresh_last_started_at: str | None = None
_market_refresh_last_completed_at: str | None = None
_market_refresh_last_batch: list[str] = []
_market_refresh_discovered_assets: list[str] = []
_market_refresh_last_success: dict[str, str] = {}
_market_refresh_last_error: dict[str, str] = {}
_MARKET_REFRESH_SECONDS = 60.0
_MARKET_REFRESH_BATCH_SIZE = 6
_market_snapshot_guard = RLock()
_market_publication_guard = RLock()
_market_snapshot_cache: dict[tuple[tuple[str, ...], str], tuple[float, MarketSnapshot]] = {}
_MARKET_SNAPSHOT_CACHE_SECONDS = 30.0
_flow_chain_fragments: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}
_flow_enrichment_refresh_at: dict[tuple[str, str], float] = {}
_FLOW_CHAIN_FRAGMENT_SECONDS = 300.0
_market_flow_cache: dict[tuple[str, ...], tuple[float, pd.DataFrame]] = {}
_market_flow_guard = RLock()
_market_flow_revision = 0
_market_flow_publication_guard = RLock()
_market_flow_indexes_hydrated: set[tuple[str, ...]] = set()
# Collector publication atomically replaces this frame as soon as a factual
# print refresh succeeds.  The browser also polls every 15 seconds, so a
# 15-second TTL made both clocks collide and forced a disk reload on nearly
# every visible refresh. Keep the last immutable frame in memory between
# collector cycles; freshness still advances immediately on publication.
_MARKET_FLOW_CACHE_SECONDS = 300.0
# The hot shared tape feeds browser views capped at 3k rows. Twenty thousand
# balanced factual prints retain ample multi-asset depth while avoiding a full
# 50k-row deduplicate/sort on every one-second WebSocket batch. Older prints
# remain in the append-only compact history and are not deleted by this bound.
# The browser consumes bounded views and durable history is appended separately.
# Keeping ten thousand balanced prints in RAM is ample for live-flow analytics
# while making the once-per-batch merge comfortably sub-second on laptops.
_MARKET_FLOW_HOT_ROWS = 10_000
_NON_UNDERLYING_ASSETS = {"", "USD", "USDC", "USDT"}
# The browser refreshes visible data every 15 seconds. Keep a completed chain
# long enough that routine polling never blocks on a full seven-venue fan-out.
_CHAIN_CACHE_SECONDS = 30.0
# A chain kept in memory is a delivery optimisation, not an offline source.
# Reuse only very recent venue observations; after this budget a background
# refresh must really contact the venues instead of repeatedly recycling the
# same five-minute snapshot.
_CHAIN_SOURCE_FRESH_SECONDS = 30.0
_LIVE_OBSERVATION_SECONDS = 120.0
_DELAYED_OBSERVATION_SECONDS = 600.0
_spot_history_cache: dict[tuple[tuple[str, ...], str, int], tuple[float, pd.DataFrame]] = {}
_SPOT_HISTORY_CACHE_SECONDS = 30.0
_binance_spot_refresh_at: dict[str, float] = {}
_quote_cache: tuple[float, PublicQuotes] | None = None
_quote_lock = RLock()
_quote_refreshing = False
_quote_refresh_thread: Thread | None = None
# Header quotes are a tiny read model. They must never make a visible module
# wait for three independent Internet round-trips. The API serves the last
# factual observation immediately and refreshes it in the background.
_QUOTE_CACHE_SECONDS = 15.0
_candle_cache: dict[tuple[str, str, int], tuple[float, CandleHistory]] = {}
_candle_locks: dict[tuple[str, str, int], RLock] = {}
_candle_lock_guard = RLock()
_candle_refreshing: set[tuple[str, str]] = set()
_candle_refresh_guard = RLock()
_CANDLE_CACHE_SECONDS = 60.0
_CANDLE_PRICE_REFERENCE_MAX_RATIO = 4.0
_CANDLE_MIN_ROWS = {"5m": 9_000, "1d": 90}
_candle_refresh_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="candles")
_history_persist_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="market-history")
_history_persist_slots = Semaphore(2)  # ponytail: one active and one queued snapshot; producers wait instead of dropping observations.
_history_persist_guard = RLock()
_history_persist_jobs: dict[int, dict[str, object]] = {}
_trade_cache: dict[tuple[str, tuple[str, ...]], tuple[float, pd.DataFrame]] = {}
_trade_history_floor: dict[tuple[str, tuple[str, ...]], int] = {}
_trade_refreshing: set[tuple[str, tuple[str, ...]]] = set()
_trade_refresh_guard = RLock()
# A flow request must never wait for a seven-venue HTTP fan-out once factual
# observations exist locally.  Fifteen seconds matches the visible polling
# cadence; an expired snapshot is still returned while a daemon refreshes it.
_TRADE_CACHE_SECONDS = 15.0

_MARKET_TRADE_REQUIRED_COLUMNS = {
    "exchange", "instrument", "underlying", "timestamp", "price", "size",
}


def _usable_market_trades(frame: pd.DataFrame) -> pd.DataFrame:
    """Return canonical factual prints and reject partial cache watermarks.

    ``market_trades`` is a materialized view, not a venue-health table.  An
    obsolete launcher once replaced it with rows containing only venue and
    timestamp.  Those rows made every flow module fail during aggregation.
    Validate the semantic schema at the cache boundary so a damaged alias is
    rebuilt from compact per-underlying indexes instead of being published.
    """
    if frame.empty or not _MARKET_TRADE_REQUIRED_COLUMNS.issubset(frame.columns):
        return frame.iloc[0:0].copy()
    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    price = pd.to_numeric(frame["price"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
    size = pd.to_numeric(frame["size"], errors="coerce").replace([float("inf"), -float("inf")], float("nan")).abs()
    valid = (
        timestamps.notna()
        & price.gt(0)
        & size.gt(0)
        & frame["exchange"].fillna("").astype(str).str.strip().ne("")
        & frame["instrument"].fillna("").astype(str).str.strip().ne("")
        & frame["underlying"].fillna("").astype(str).str.strip().str.upper().ne("")
    )
    return frame.loc[valid].copy()


def _concat_observations(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Concatenate facts while retaining all-null fields required downstream."""
    nonempty = [frame for frame in frames if not frame.empty]
    if not nonempty:
        return pd.DataFrame()
    if len(nonempty) == 1:
        return nonempty[0].reset_index(drop=True)
    columns = list(dict.fromkeys(column for frame in nonempty for column in frame.columns))
    combined = pd.concat([frame.dropna(axis=1, how="all") for frame in nonempty], ignore_index=True)
    return combined.reindex(columns=columns)


def _publish_flow_chain_fragment(exchange: str, symbol: str, frame: pd.DataFrame) -> None:
    """Make a fetched venue chain available to live prints before full aggregation."""
    if frame.empty:
        return
    now = monotonic()
    with _market_snapshot_guard:
        _flow_chain_fragments[(exchange, symbol)] = (now, frame)
        for key, (stored_at, _) in list(_flow_chain_fragments.items()):
            if now - stored_at > _FLOW_CHAIN_FRAGMENT_SECONDS:
                _flow_chain_fragments.pop(key, None)


def flow_enrichment_chain(base: pd.DataFrame, venues: list[str], trades: pd.DataFrame | None = None) -> pd.DataFrame:
    """Overlay fresh and exact retained contracts on the last complete RAW chain."""
    now = monotonic()
    selected = set(venues)
    with _market_snapshot_guard:
        fragments = [frame for (exchange, _), (stored_at, frame) in _flow_chain_fragments.items()
                     if exchange in selected and now - stored_at <= _FLOW_CHAIN_FRAGMENT_SECONDS]
    frames = [base, *fragments]
    if trades is not None and not trades.empty and {"exchange", "instrument", "underlying"}.issubset(trades.columns):
        printed = trades[["exchange", "instrument", "underlying"]]
        printed = printed.loc[~printed.astype(str).duplicated()]
        wanted = pd.MultiIndex.from_arrays([
            printed["exchange"].fillna("").astype(str).str.strip().str.upper(),
            printed["instrument"].fillna("").astype(str).str.strip().str.upper(),
        ])
        # Only exact printed contracts can be used by the downstream joins.
        # Filter before copying/concatenating whole multi-asset venue chains.
        frames = [frame.loc[pd.MultiIndex.from_arrays([
            frame["exchange"].fillna("").astype(str).str.strip().str.upper(),
            frame["instrument"].fillna("").astype(str).str.strip().str.upper(),
        ]).isin(wanted)] if not frame.empty else frame for frame in frames]
        known = set()
        for frame in frames:
            if not frame.empty:
                known.update(zip(
                    frame["exchange"].fillna("").astype(str).str.upper(),
                    frame["instrument"].fillna("").astype(str).str.upper(),
                ))
        missing = printed.loc[[
            (str(exchange).upper(), str(instrument).upper()) not in known
            for exchange, instrument in zip(printed["exchange"], printed["instrument"])
        ]]
        repository = MarketRepository() if not missing.empty else None
        for (exchange, underlying), rows in missing.groupby(["exchange", "underlying"]):
            if str(exchange).lower() not in selected:
                continue
            retained = repository.lookup_index_frame("normalized", str(exchange).lower(), "option_chain", "underlying", str(underlying))
            if not retained.empty and "instrument" in retained:
                wanted = set(rows["instrument"].astype(str).str.upper())
                matched = retained.loc[retained["instrument"].astype(str).str.upper().isin(wanted)]
                if not matched.empty:
                    frames.append(matched)
            schedule_flow_enrichment_refresh(str(exchange), str(underlying))
    if len(frames) == 1:
        return frames[0]
    merged = _concat_observations(frames)
    if merged.empty:
        return merged
    merged["_flow_observed_at"] = pd.to_datetime(
        merged.get("timestamp", pd.Series(pd.NaT, index=merged.index)), errors="coerce", utc=True
    )
    return merged.sort_values("_flow_observed_at", kind="stable", na_position="first").drop_duplicates(
        ["exchange", "instrument"], keep="last"
    ).drop(columns="_flow_observed_at")


def _publish_market_flow_cache(
    venue_key: tuple[str, ...], frame: pd.DataFrame, *, base_frame: pd.DataFrame | None = None,
) -> None:
    """Atomically publish a feed and refresh every existing RAW subset.

    The collector owns a multi-venue snapshot, while browser modules can ask
    for any venue subset.  Previously those subset entries lived forever and
    kept showing an older print even after the full feed advanced.
    """
    global _market_flow_revision
    frame = _usable_market_trades(frame)
    if frame.empty:
        return
    normalized_key = tuple(sorted(dict.fromkeys(str(venue).lower() for venue in venue_key)))
    available = set(normalized_key)
    # Never execute pandas filtering while holding the publication lock. The
    # REST collector may publish a 50k-row frame, and previously every live
    # WebSocket batch could queue behind that CPU work for several seconds.
    # ponytail: one tape commit lock; shard only on measured contention.
    # API reads never acquire it. Rebase only when the base tape advanced.
    with _market_flow_publication_guard:
        with _market_flow_guard:
            current = _market_flow_cache.get(normalized_key)
            subsets = {
                subset: value for subset, value in _market_flow_cache.items()
                if subset != normalized_key and set(subset).issubset(available)
            }
        rebases = [current[1]] if current is not None and current[1] is not base_frame else []
        # A cold subset reader can advance without changing the parent.
        # Preserve those facts before replacing its view from this parent.
        rebases.extend(value[1] for value in subsets.values()
                       if current is None or value[0] > current[0])
        if rebases:
            frame = balanced_recent_trades(
                _deduplicate_trades(_concat_observations([*rebases, frame]), copy=False),
                _MARKET_FLOW_HOT_ROWS, minimum_per_underlying=250,
            )
        scoped_frames: dict[tuple[str, ...], pd.DataFrame] = {}
        if "exchange" in frame and subsets:
            exchanges = frame["exchange"].fillna("").astype(str).str.lower()
            for subset in subsets:
                scoped_frames[subset] = frame.loc[exchanges.isin(subset)].reset_index(drop=True)
        else:
            scoped_frames = {subset: frame for subset in subsets}
        observed_at = monotonic()
        with _market_flow_guard:
            _market_flow_revision += 1
            _market_flow_cache[normalized_key] = (observed_at, frame)
            for subset, scoped in scoped_frames.items():
                if subset in _market_flow_cache:
                    _market_flow_cache[subset] = (observed_at, scoped)


def market_flow_revision() -> int:
    """Identify every committed publisher, including REST outside the live hub."""
    with _market_flow_guard:
        return _market_flow_revision


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _price_is_underlying(exchange: str, frame: pd.DataFrame) -> bool | pd.Series:
    """Return the native premium convention for each venue observation.

    Deribit and OKX both expose inverse and stable-margined option families.
    Stable-margined contracts are already quoted in USD-like units and must not
    be multiplied by spot a second time.
    """
    if exchange == "okx":
        instrument = frame.get("instrument", pd.Series("", index=frame.index)).astype(str).str.upper()
        settlement = frame.get("settlement_currency", pd.Series("", index=frame.index)).astype(str).str.upper()
        stable_margined = instrument.str.contains("_UM-", regex=False) | settlement.isin({"USD", "USDC", "USDT"})
        return ~stable_margined
    if exchange != "deribit":
        return False
    quote = frame.get("quote_currency", pd.Series("", index=frame.index)).astype(str).str.upper()
    stable_quoted = quote.isin({"USD", "USDC", "USDT"}) | frame.get(
        "instrument", pd.Series("", index=frame.index)
    ).astype(str).str.upper().str.contains("_USDC-")
    return ~stable_quoted


def _price_basis_for_mixed_chain(frame: pd.DataFrame) -> bool | pd.Series:
    """Return row-level native premium conventions for persisted mixed-venue rows."""
    if frame.empty or "exchange" not in frame.columns:
        return False
    basis = pd.Series(False, index=frame.index, dtype=bool)
    exchanges = frame["exchange"].fillna("").astype(str).str.lower()
    for exchange in exchanges.dropna().unique():
        row_index = exchanges[exchanges == exchange].index
        venue_basis = _price_is_underlying(exchange, frame.loc[row_index])
        if isinstance(venue_basis, pd.Series):
            basis.loc[row_index] = venue_basis.reindex(row_index).fillna(False).astype(bool)
        else:
            basis.loc[row_index] = bool(venue_basis)
    return basis


def _enrich_missing_chain_spots(frame: pd.DataFrame) -> pd.DataFrame:
    """Use the same-refresh factual median spot when one venue omits it."""
    if frame.empty or not {"underlying", "underlying_price"}.issubset(frame.columns):
        return frame
    result = frame.copy()
    spot = pd.to_numeric(result["underlying_price"], errors="coerce")
    roots = result["underlying"].fillna("").astype(str).str.upper()
    observed = pd.DataFrame({"underlying": roots, "spot": spot}).loc[spot.gt(0)]
    medians = observed.groupby("underlying")["spot"].median() if not observed.empty else pd.Series(dtype=float)
    missing = spot.isna() | spot.le(0)
    inherited = roots.map(medians)
    filled = missing & inherited.notna() & inherited.gt(0)
    result.loc[filled, "underlying_price"] = inherited.loc[filled]
    if not filled.any():
        return result
    if "spot_source" not in result:
        result["spot_source"] = None
    result.loc[filled, "spot_source"] = "same_refresh_cross_venue_median"
    enriched = enrich_usd_notional(
        result.loc[filled].copy(),
        price_is_underlying=_price_basis_for_mixed_chain(result.loc[filled]),
    )
    for column in enriched.columns:
        if column not in result:
            result[column] = None
        result.loc[filled, column] = enriched[column]
    return result


def _drain_raw(connector: object) -> list[dict[str, object]]:
    drain = getattr(connector, "drain_raw_events", None)
    if callable(drain):
        return drain()
    events = list(getattr(connector, "raw_events", []))
    getattr(connector, "raw_events", []).clear()
    return events


def _raw_event_debug_summary(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """Describe public REST/WS payloads without dumping unbounded responses."""
    summaries: list[dict[str, object]] = []
    for event in events[:3]:
        payload = event.get("payload")
        payload_keys = sorted(str(key) for key in payload)[:20] if isinstance(payload, dict) else []
        if isinstance(payload, list):
            item_count = len(payload)
        elif isinstance(payload, dict):
            nested_rows = next((value for value in payload.values() if isinstance(value, list)), None)
            item_count = len(nested_rows) if nested_rows is not None else 1
        else:
            item_count = 0
        summaries.append({
            "url": event.get("url"),
            "params": event.get("params", {}),
            "received_at": event.get("received_at"),
            "payload_type": type(payload).__name__,
            "payload_keys": payload_keys,
            "item_count": item_count,
        })
    return summaries


def _public_connector(exchange: str):
    connector = CONNECTORS.public(exchange)
    if not isinstance(connector, CONNECTOR_TYPES[exchange]):
        CONNECTORS.reset(exchange)
        connector = CONNECTORS.public(exchange)
    return connector


def load_public_quotes(assets: tuple[str, ...] = ("BTC", "ETH", "SOL")) -> PublicQuotes:
    """Load lightweight Internet-first index prices with a persisted fallback."""
    global _quote_cache
    normalized_assets = tuple(dict.fromkeys(asset.upper() for asset in assets))
    now = monotonic()
    with _quote_lock:
        if _quote_cache is not None and now - _quote_cache[0] < _QUOTE_CACHE_SECONDS:
            return _quote_cache[1]

    repository = MarketRepository()
    providers = ("deribit", "okx", "bybit")
    observed: dict[str, list[float]] = {asset: [] for asset in normalized_assets}
    successful: list[str] = []
    failures: list[str] = []

    def fetch(exchange: str) -> tuple[str, dict[str, float], list[dict[str, object]]]:
        connector = CONNECTOR_TYPES[exchange]({})
        values: dict[str, float] = {}
        try:
            for asset in normalized_assets:
                value = connector.get_underlying_quote(asset)
                if value is not None and value > 0:
                    values[asset] = float(value)
            return exchange, values, _drain_raw(connector)
        finally:
            connector.close()

    with ThreadPoolExecutor(max_workers=len(providers), thread_name_prefix="public-quotes") as executor:
        futures = {executor.submit(fetch, exchange): exchange for exchange in providers}
        for future in as_completed(futures):
            exchange = futures[future]
            try:
                _, values, raw_events = future.result()
                if values:
                    successful.append(exchange)
                    for asset, value in values.items():
                        observed[asset].append(value)
                    repository.write_raw(exchange, "underlying_quotes", raw_events)
                else:
                    failures.append(f"{exchange.title()}: no public index prices")
            except Exception as error:
                failures.append(f"{exchange.title()}: {type(error).__name__}")

    quotes: dict[str, float | None] = {
        asset: (float(pd.Series(values).median()) if values else None)
        for asset, values in observed.items()
    }
    cached = repository.latest_frame("normalized", "all", "underlying_quotes")
    used_cache = False
    if not cached.empty and {"underlying", "price"}.issubset(cached.columns):
        cached_lookup = cached.drop_duplicates("underlying", keep="last").set_index("underlying")["price"]
        for asset in normalized_assets:
            if quotes[asset] is None and asset in cached_lookup.index and pd.notna(cached_lookup.loc[asset]):
                quotes[asset] = float(cached_lookup.loc[asset])
                used_cache = True

    updated_at = _now()
    live_rows = [
        {"timestamp": updated_at, "underlying": asset, "price": value, "source_count": len(observed[asset])}
        for asset, value in quotes.items() if value is not None and observed[asset]
    ]
    if live_rows:
        repository.write_frame("normalized", "all", "underlying_quotes", pd.DataFrame(live_rows))
    missing = [asset for asset, value in quotes.items() if value is None]
    state = DataState.PARTIAL_HISTORY if failures or used_cache or missing else DataState.LIVE
    scope = "PUBLIC · LOCAL CACHE" if used_cache else "PUBLIC"
    snapshot = PublicQuotes(quotes, tuple(sorted(successful)), tuple(failures), state, scope, updated_at)
    with _quote_lock:
        _quote_cache = (monotonic(), snapshot)
    return snapshot


def _refresh_public_quotes_in_background(assets: tuple[str, ...]) -> None:
    """Refresh the shared quote read model once without blocking HTTP clients."""
    global _quote_refreshing, _quote_refresh_thread

    def refresh() -> None:
        global _quote_refreshing
        try:
            if not CONNECTORS.stopping:
                load_public_quotes(assets)
        except Exception:
            LOG.exception("Background public quote refresh failed")
        finally:
            with _quote_lock:
                _quote_refreshing = False

    with _quote_lock:
        if CONNECTORS.stopping or _quote_refreshing:
            return
        _quote_refreshing = True
        _quote_refresh_thread = Thread(target=refresh, name="public-quotes-refresh", daemon=True)
        _quote_refresh_thread.start()


def load_public_quotes_cached_first(assets: tuple[str, ...] = ("BTC", "ETH", "SOL")) -> PublicQuotes:
    """Return factual quotes immediately and revalidate stale values off-thread.

    The synchronous :func:`load_public_quotes` remains the collector primitive.
    This delivery-oriented variant is used by the HTTP header endpoint so a
    slow venue can never stall the analytical page currently on screen.
    """
    global _quote_cache
    normalized_assets = tuple(dict.fromkeys(asset.upper() for asset in assets))
    now = monotonic()
    with _quote_lock:
        cached_entry = _quote_cache
    if cached_entry is not None:
        age = now - cached_entry[0]
        if age >= _QUOTE_CACHE_SECONDS:
            _refresh_public_quotes_in_background(normalized_assets)
        return cached_entry[1]

    repository = MarketRepository()
    persisted = repository.latest_frame("normalized", "all", "underlying_quotes")
    quotes: dict[str, float | None] = {asset: None for asset in normalized_assets}
    updated_at = ""
    if not persisted.empty and {"underlying", "price"}.issubset(persisted.columns):
        frame = persisted.copy()
        frame["underlying"] = frame["underlying"].astype(str).str.upper()
        frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
        lookup = frame.dropna(subset=["price"]).drop_duplicates("underlying", keep="last").set_index("underlying")["price"]
        for asset in normalized_assets:
            if asset in lookup.index:
                quotes[asset] = float(lookup.loc[asset])
        timestamps = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
        if not timestamps.empty:
            updated_at = timestamps.max().isoformat().replace("+00:00", "Z")
    has_values = any(value is not None for value in quotes.values())
    snapshot = PublicQuotes(
        quotes,
        (),
        (),
        DataState.PARTIAL_HISTORY if has_values else DataState.SYNCHRONIZING,
        "PUBLIC · LOCAL CACHE" if has_values else "PUBLIC · SYNCHRONIZING",
        updated_at,
    )
    with _quote_lock:
        if _quote_cache is None:
            _quote_cache = (now, snapshot)
        else:
            snapshot = _quote_cache[1]
    _refresh_public_quotes_in_background(normalized_assets)
    return snapshot


def _request_json(url: str, params: dict[str, str]) -> object:
    """Fetch a public response without leaking provider details to callers."""
    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    return response.json()


def _bybit_candles(symbol: str, interval: str, limit: int, **kwargs) -> tuple[pd.DataFrame, list[object]]:
    return bybit_candles(symbol, interval, limit, _request_json, **kwargs)


def _okx_candles(symbol: str, interval: str, limit: int, **kwargs) -> tuple[pd.DataFrame, list[object]]:
    return okx_candles(symbol, interval, limit, _request_json, **kwargs)


def _binance_candles(symbol: str, interval: str, limit: int, **kwargs) -> tuple[pd.DataFrame, list[object]]:
    return binance_candles(symbol, interval, limit, _request_json, **kwargs)


def _candle_cache_lock(cache_key: tuple[str, str, int]) -> RLock:
    """Serialize writers sharing one persisted symbol/interval alias."""
    lock_key = (cache_key[0], cache_key[1], 0)
    with _candle_lock_guard:
        return _candle_locks.setdefault(lock_key, RLock())


def _candle_updated_at(frame: pd.DataFrame) -> str:
    """Use the latest factual candle time, never the cache-read time."""
    return _coverage(frame)[1] or _now()


def _merge_candle_history(existing: pd.DataFrame, incoming: pd.DataFrame, interval: str, requested: int) -> pd.DataFrame:
    """Upsert factual candles without letting a short request truncate RV history."""
    combined = pd.concat([existing, incoming], ignore_index=True) if not existing.empty else incoming.copy()
    if combined.empty or "timestamp" not in combined:
        return combined
    combined["_timestamp"] = pd.to_datetime(combined["timestamp"], errors="coerce", utc=True)
    combined = combined.dropna(subset=["_timestamp"]).sort_values("_timestamp")
    combined = combined.drop_duplicates("_timestamp", keep="last").drop(columns="_timestamp")
    return combined.tail(max(len(existing), requested, _CANDLE_MIN_ROWS.get(interval, requested))).reset_index(drop=True)


def _candle_history_state(frame: pd.DataFrame, interval: str, requested: int) -> DataState:
    """Classify retained bars by factual coverage and freshness, not cache provenance."""
    timestamps = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
    required = requested
    if len(timestamps) < required:
        return DataState.PARTIAL_HISTORY
    cadence = pd.Timedelta(minutes=5) if interval == "5m" else pd.Timedelta(days=1)
    gaps = timestamps.sort_values().diff().dropna()
    fresh = pd.Timestamp.now(tz="UTC") - timestamps.max() <= cadence * 3
    continuous = gaps.empty or float((gaps <= cadence * 1.5).mean()) >= 0.98
    return DataState.LIVE if fresh and continuous else DataState.PARTIAL_HISTORY


def _candle_reference_price(symbol: str) -> float | None:
    """Return a factual spot reference for candle sanity checks when available."""
    try:
        value = load_public_quotes_cached_first((symbol.upper(),)).quotes.get(symbol.upper())
    except Exception:
        return None
    price = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    return float(price) if pd.notna(price) and float(price) > 0 else None


def _validate_public_candle_frame(
    frame: pd.DataFrame,
    symbol: str,
    interval: str,
    *,
    reference_price: float | None,
) -> None:
    """Reject relabelled or cross-underlying public candle payloads.

    Provider adapters canonicalize rows using the requested symbol.  That is
    not enough protection when an upstream/cache path returns BTC-valued rows
    under an ETH/SOL label.  Compare the last retained close to an independent
    factual quote when one exists; otherwise keep the validation to explicit
    symbol/interval columns and never synthesize a replacement.
    """
    if frame.empty:
        return
    normalized_symbol = symbol.upper()
    if "symbol" in frame:
        symbols = frame["symbol"].dropna().astype(str).str.upper().unique().tolist()
        mismatches = [value for value in symbols if value != normalized_symbol]
        if mismatches:
            raise RuntimeError(
                f"{normalized_symbol} public candles contain rows for {', '.join(sorted(mismatches))}."
            )
    if "interval" in frame:
        intervals = frame["interval"].dropna().astype(str).unique().tolist()
        mismatches = [value for value in intervals if value != interval]
        if mismatches:
            raise RuntimeError(
                f"{normalized_symbol} public candles contain {', '.join(sorted(mismatches))} intervals while {interval} was requested."
            )
    if reference_price is None or reference_price <= 0 or "close" not in frame:
        return
    ordered = frame.copy()
    if "timestamp" in ordered:
        ordered["_timestamp"] = pd.to_datetime(ordered["timestamp"], errors="coerce", utc=True)
        ordered = ordered.sort_values("_timestamp")
    closes = pd.to_numeric(ordered["close"], errors="coerce").dropna()
    if closes.empty:
        return
    last_close = float(closes.iloc[-1])
    if last_close <= 0:
        return
    ratio = max(last_close, reference_price) / max(min(last_close, reference_price), 1e-12)
    if ratio > _CANDLE_PRICE_REFERENCE_MAX_RATIO:
        raise RuntimeError(
            f"{normalized_symbol} public candle close {last_close:.2f} is inconsistent with factual quote {reference_price:.2f}; refusing cross-underlying candles."
        )


def _load_public_candles_network_first(
    symbol: str,
    interval: str = "5m",
    limit: int = 720,
    *,
    force_refresh: bool = False,
) -> CandleHistory:
    """Load real public OHLCV bars and persist them for temporary offline use."""
    normalized_symbol = symbol.upper()
    if interval not in _BYBIT_INTERVALS:
        raise ValueError(f"Unsupported candle interval: {interval}")
    bounded_limit = max(50, min(int(limit), 50_000))
    cache_key = (normalized_symbol, interval, bounded_limit)
    with _candle_cache_lock(cache_key):
        now = monotonic()
        cached_memory = _candle_cache.get(cache_key)
        if not force_refresh and cached_memory is not None and now - cached_memory[0] < _CANDLE_CACHE_SECONDS:
            snapshot = cached_memory[1]
            return CandleHistory(
                snapshot.candles.copy(), snapshot.symbol, snapshot.interval, snapshot.source,
                snapshot.state, snapshot.updated_at, snapshot.attempted_sources, snapshot.failed_sources,
            )

        repository = MarketRepository()
        dataset = f"spot_candles_{normalized_symbol.lower()}_{interval}"
        reference_price = _candle_reference_price(normalized_symbol)
        failures: list[str] = []
        attempted_sources: list[str] = []
        failed_sources: list[str] = []
        providers = (("BYBIT", _bybit_candles), ("OKX", _okx_candles), ("BINANCE", _binance_candles))
        for source, loader in providers:
            attempted_sources.append(source)
            try:
                persisted = repository.latest_frame("normalized", "all", dataset)
                if not persisted.empty and "source" in persisted:
                    persisted = persisted.loc[persisted.source.astype(str).eq(source)]
                fetch_limit = bounded_limit
                fresh_limit = 100
                if not persisted.empty:
                    last = pd.to_datetime(persisted.timestamp, utc=True, errors="coerce").max()
                    cadence = pd.Timedelta(minutes=5) if interval == "5m" else pd.Timedelta(days=1) if interval == "1d" else None
                    if cadence is not None and pd.notna(last):
                        fresh_limit = min(bounded_limit, max(100, int((pd.Timestamp.now(tz="UTC") - last) / cadence) + 2))
                        if len(persisted) >= bounded_limit:
                            fetch_limit = fresh_limit
                if bounded_limit > 20_000 and interval == "5m" and len(persisted) < bounded_limit:
                    if repository._cache_size_bytes() >= APP_CONFIG.local_cache_max_bytes:
                        raise RuntimeError("Historical download paused: local cache disk quota reached.")
                    # Checkpoint each page; a later cycle resumes at the oldest retained candle.
                    def checkpoint(page):
                        nonlocal persisted
                        _validate_public_candle_frame(page, normalized_symbol, interval, reference_price=None)
                        persisted = _merge_candle_history(persisted, page, interval, bounded_limit)
                        repository.write_frame("normalized", "all", dataset, persisted)
                    fresh, raw_pages = loader(normalized_symbol, interval, fresh_limit)
                    _validate_public_candle_frame(fresh, normalized_symbol, interval, reference_price=reference_price)
                    checkpoint(fresh)
                    earliest = pd.to_datetime(persisted.timestamp, utc=True).min()
                    frame, older_pages = loader(normalized_symbol, interval, max(1, bounded_limit - len(persisted)),
                                                before=int(earliest.timestamp() * 1000) - 1, on_page=checkpoint)
                    raw_pages.extend(older_pages)
                    frame = persisted
                else:
                    frame, raw_pages = loader(normalized_symbol, interval, fetch_limit)
                if frame.empty:
                    failures.append(f"{source}: empty")
                    failed_sources.append(source)
                    continue
                _validate_public_candle_frame(frame, normalized_symbol, interval, reference_price=reference_price)
                repository.write_raw(source.lower(), dataset, raw_pages)
                retained = _merge_candle_history(persisted, frame, interval, bounded_limit)
                repository.write_frame("normalized", "all", dataset, retained)
                visible = retained.tail(bounded_limit).reset_index(drop=True)
                state = _candle_history_state(visible, interval, bounded_limit)
                snapshot = CandleHistory(
                    visible, normalized_symbol, interval, source, state, _candle_updated_at(visible),
                    tuple(attempted_sources), tuple(failed_sources),
                )
                _candle_cache[cache_key] = (now, snapshot)
                return CandleHistory(
                    visible.copy(), normalized_symbol, interval, source, state, snapshot.updated_at,
                    snapshot.attempted_sources, snapshot.failed_sources,
                )
            except (requests.RequestException, RuntimeError, ValueError, TypeError, KeyError) as error:
                failures.append(f"{source}: {error}")
                failed_sources.append(source)

        persisted = repository.latest_frame("normalized", "all", dataset)
        if not persisted.empty:
            try:
                persisted = persisted.sort_values("timestamp").tail(bounded_limit).reset_index(drop=True)
                if any("quota" in failure for failure in failures):
                    persisted.attrs["history_limit_reason"] = "Historical download paused: local cache disk quota reached."
                _validate_public_candle_frame(persisted, normalized_symbol, interval, reference_price=reference_price)
                source = str(persisted.get("source", pd.Series(["LOCAL CACHE"])).iloc[-1])
                snapshot = CandleHistory(
                    persisted, normalized_symbol, interval, f"{source} · LOCAL CACHE",
                    _candle_history_state(persisted, interval, bounded_limit),
                    _candle_updated_at(persisted), tuple(attempted_sources), tuple(failed_sources),
                )
                _candle_cache[cache_key] = (now, snapshot)
                return CandleHistory(
                    persisted.copy(), normalized_symbol, interval, snapshot.source, snapshot.state, snapshot.updated_at,
                    snapshot.attempted_sources, snapshot.failed_sources,
                )
            except RuntimeError as error:
                failures.append(f"LOCAL CACHE: {error}")
        raise RuntimeError("No public candle provider or local cache is available. " + " | ".join(failures))


def _refresh_public_candles(cache_key: tuple[str, str, int]) -> None:
    """Replace a persisted view online without delaying the active chart."""
    try:
        if CONNECTORS.stopping:
            return
        # Keep the last valid snapshot visible while the providers are queried.
        # Removing it first caused charts to flicker or wait on slow networks.
        cached = _candle_cache.get(cache_key)
        # A disk restore needs revalidation; online results retain the existing TTL.
        disk_only = cached is None or "LOCAL CACHE" in cached[1].source.upper()
        _load_public_candles_network_first(*cache_key, force_refresh=disk_only)
    except RuntimeError:
        # The already persisted factual bars remain the valid offline view.
        pass
    finally:
        with _candle_refresh_guard:
            _candle_refreshing.discard((cache_key[0], cache_key[1]))


def _schedule_candle_refresh(cache_key: tuple[str, str, int]) -> None:
    refresh_identity = (cache_key[0], cache_key[1])
    with _candle_refresh_guard:
        if CONNECTORS.stopping or refresh_identity in _candle_refreshing:
            return
        _candle_refreshing.add(refresh_identity)
    _candle_refresh_executor.submit(_refresh_public_candles, cache_key)


def _retained_public_candles(
    normalized_symbol: str,
    interval: str,
    bounded_limit: int,
    *,
    now: float,
) -> CandleHistory | None:
    cache_key = (normalized_symbol, interval, bounded_limit)
    cached_memory = _candle_cache.get(cache_key)
    if cached_memory is not None and now - cached_memory[0] < _CANDLE_CACHE_SECONDS:
        snapshot = cached_memory[1]
        try:
            _validate_public_candle_frame(
                snapshot.candles,
                normalized_symbol,
                interval,
                reference_price=_candle_reference_price(normalized_symbol),
            )
            return CandleHistory(
                snapshot.candles.copy(), snapshot.symbol, snapshot.interval, snapshot.source,
                snapshot.state, snapshot.updated_at, snapshot.attempted_sources, snapshot.failed_sources,
            )
        except RuntimeError as error:
            _candle_cache.pop(cache_key, None)
            LOG.warning("Discarding inconsistent in-memory candle cache for %s %s: %s", normalized_symbol, interval, error)

    repository = MarketRepository()
    dataset = f"spot_candles_{normalized_symbol.lower()}_{interval}"
    reference_price = _candle_reference_price(normalized_symbol)
    persisted = repository.latest_frame("normalized", "all", dataset, candle_limit=bounded_limit)
    if persisted.empty:
        return None
    persisted = persisted.sort_values("timestamp").tail(bounded_limit).reset_index(drop=True)
    try:
        _validate_public_candle_frame(persisted, normalized_symbol, interval, reference_price=reference_price)
        source = str(persisted.get("source", pd.Series(["LOCAL CACHE"])).iloc[-1])
        snapshot = CandleHistory(
            persisted, normalized_symbol, interval,
            f"{source} · LOCAL CACHE", _candle_history_state(persisted, interval, bounded_limit),
            _candle_updated_at(persisted),
        )
        _candle_cache[cache_key] = (now, snapshot)
        return CandleHistory(
            persisted.copy(), normalized_symbol, interval, snapshot.source, snapshot.state, snapshot.updated_at,
            snapshot.attempted_sources, snapshot.failed_sources,
        )
    except RuntimeError as error:
        LOG.warning("Skipping inconsistent persisted candle cache for %s %s: %s", normalized_symbol, interval, error)
        return None


def load_public_candles_cache_first(
    symbol: str,
    interval: str = "5m",
    limit: int = 720,
    *,
    refresh_on_miss: bool = True,
    refresh_retained: bool = False,
) -> CandleHistory:
    """Return retained factual candles only and refresh missing data asynchronously.

    Latency-sensitive analytics such as the volatility index must not wait for
    three sequential public candle providers when no retained spot history
    exists yet. They receive an explicit empty SYNCHRONIZING snapshot while the
    regular online refresh is scheduled through the same single-flight path as
    visible candle charts. The historical ``load_public_candles`` API remains
    synchronous for callers that intentionally want a network fallback.
    """
    normalized_symbol = symbol.upper()
    if interval not in _BYBIT_INTERVALS:
        raise ValueError(f"Unsupported candle interval: {interval}")
    bounded_limit = max(50, min(int(limit), 50_000))
    cache_key = (normalized_symbol, interval, bounded_limit)
    retained = _retained_public_candles(normalized_symbol, interval, bounded_limit, now=monotonic())
    if retained is not None:
        if refresh_retained:
            _schedule_candle_refresh(cache_key)
        return retained
    if refresh_on_miss:
        _schedule_candle_refresh(cache_key)
    source = "LOCAL CACHE MISS · REFRESHING" if refresh_on_miss else "LOCAL CACHE MISS"
    return CandleHistory(pd.DataFrame(), normalized_symbol, interval, source, DataState.SYNCHRONIZING, _now())


def load_public_candles(symbol: str, interval: str = "5m", limit: int = 720) -> CandleHistory:
    """Return persisted factual OHLCV immediately and revalidate online.

    Chart navigation must not wait for three sequential Internet providers.
    SQLite stores deterministic candle facts, so the latest retained window is
    painted first and a daemon refreshes it from the public venue afterwards.
    """
    normalized_symbol = symbol.upper()
    if interval not in _BYBIT_INTERVALS:
        raise ValueError(f"Unsupported candle interval: {interval}")
    bounded_limit = max(50, min(int(limit), 50_000))
    cache_key = (normalized_symbol, interval, bounded_limit)
    now = monotonic()
    retained = _retained_public_candles(normalized_symbol, interval, bounded_limit, now=now)
    if retained is not None:
        _schedule_candle_refresh(cache_key)
        return retained

    return _load_public_candles_network_first(normalized_symbol, interval, bounded_limit)


def local_spot_history(exchanges: tuple[str, ...] | list[str], underlying: str, limit: int = 48) -> pd.DataFrame:
    """Return a compact factual underlying-price history.

    Prefer the append/upsert candle store.  The legacy implementation reopened
    up to ``limit`` Parquet snapshots for every venue on every cache miss; on a
    fragmented lake this took tens of seconds and duplicate React effects could
    queue many identical scans.  A latest-chain fallback still provides genuine
    observed venue medians when a new asset has no candle history yet.
    """
    normalized_exchanges = tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges)))
    cache_key = (normalized_exchanges, underlying.upper(), limit)
    cached = _spot_history_cache.get(cache_key)
    now = monotonic()
    if cached is not None and now - cached[0] < _SPOT_HISTORY_CACHE_SECONDS:
        return cached[1].copy()

    repository = MarketRepository()
    dataset = f"spot_candles_{underlying.lower()}_1d"
    candles = repository.latest_frame("normalized", "all", dataset)
    if not candles.empty and {"timestamp", "close"}.issubset(candles.columns):
        history = candles.sort_values("timestamp").tail(limit).copy()
        history = history.rename(columns={"close": "spot", "volume": "notional"})
        if "notional" not in history:
            history["notional"] = float("nan")
        history = history[["timestamp", "spot", "notional"]].reset_index(drop=True)
        _spot_history_cache[cache_key] = (now, history.copy())
        return history

    observations: list[dict[str, object]] = []
    for exchange in normalized_exchanges:
        frame = repository.latest_frame("normalized", exchange, "option_chain")
        if frame.empty or not {"timestamp", "underlying_price"}.issubset(frame.columns):
            continue
        rows = frame[frame.get("underlying", pd.Series(index=frame.index, dtype=str)).astype(str).str.upper().eq(underlying.upper())]
        if rows.empty:
            continue
        timestamp = pd.to_datetime(rows["timestamp"], errors="coerce", utc=True).max()
        spot_values = pd.to_numeric(rows["underlying_price"], errors="coerce").dropna()
        spot = spot_values.median() if not spot_values.empty else float("nan")
        notional = pd.to_numeric(rows.get("volume_notional_usd"), errors="coerce").sum(min_count=1)
        if pd.notna(timestamp) and pd.notna(spot):
            observations.append({"timestamp": timestamp, "spot": spot, "notional": notional})
    if not observations:
        history = pd.DataFrame(columns=["timestamp", "spot", "notional"])
    else:
        history = pd.DataFrame(observations).sort_values("timestamp")
        history = history.groupby("timestamp", as_index=False).agg(spot=("spot", "median"), notional=("notional", "sum"))
    _spot_history_cache[cache_key] = (now, history.copy())
    return history


def _binance_flow_spot_history(trades: pd.DataFrame) -> pd.DataFrame:
    """Read factual closed candles and refresh the one-minute history off-thread."""
    if trades.empty or "exchange" not in trades or "underlying" not in trades:
        return pd.DataFrame(columns=["underlying", "timestamp", "spot", "source"])
    roots = sorted(trades.loc[
        trades["exchange"].astype(str).str.lower().eq("binance"), "underlying"
    ].dropna().astype(str).str.upper().unique())
    frames: list[pd.DataFrame] = []
    for root in roots:
        for interval, limit, delay in (("1m", 400, 1), ("5m", 400, 5)):
            snapshot = load_public_candles_cache_first(root, interval, limit, refresh_on_miss=False)
            candles = snapshot.candles
            if interval == "1m" and (candles.empty or pd.to_datetime(candles["timestamp"], utc=True).max() < pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=2)):
                now = monotonic()
                if now >= _binance_spot_refresh_at.get(root, 0.0):
                    _binance_spot_refresh_at[root] = now + 60.0
                    _schedule_candle_refresh((root, "1m", 400))
            if candles.empty or not {"timestamp", "close"}.issubset(candles.columns):
                continue
            frame = candles[["timestamp", "close"]].rename(columns={"close": "spot"}).copy()
            # OHLCV timestamps mark the *opening* of a bar. Its close is not
            # observable by an earlier option print.
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True) + pd.Timedelta(minutes=delay)
            frame["underlying"] = root
            frame["source"] = str(snapshot.source)
            frames.append(frame)
    return pd.concat(frames, ignore_index=True, sort=False).drop_duplicates(["underlying", "timestamp"], keep="first") if frames else pd.DataFrame(
        columns=["underlying", "timestamp", "spot", "source"]
    )


def enrich_flow_trades(trades: pd.DataFrame, chain: pd.DataFrame | None = None, *, copy: bool = True) -> pd.DataFrame:
    """Convert factual prints; copy=False requires exclusive frame ownership."""
    if trades.empty:
        return trades.copy() if copy else trades
    result = enrich_trade_notional(
        trades, chain, spot_history=_binance_flow_spot_history(trades), copy=copy,
    )
    if {"exchange", "underlying", "instrument"}.issubset(result.columns):
        missing = result["exchange"].astype(str).str.lower().eq("binance") & pd.to_numeric(
            result.get("open_interest", pd.Series(float("nan"), index=result.index)), errors="coerce"
        ).isna()
        if missing.any():
            try:
                connector = _public_connector("binance")
            except ConnectorError:
                return canonicalize_observations(result, copy=False)
            for root, rows in result.loc[missing].groupby("underlying"):
                instruments = rows["instrument"].dropna().astype(str)
                expiries = {option_parts(instrument, str(root))["expiry"] for instrument in instruments.unique()}
                try:
                    observed = connector.open_interest_snapshot(str(root).upper(), expiries)
                except ConnectorError:
                    continue  # optional OI must not discard factual prints
                if not observed:
                    continue
                values = instruments.map(lambda instrument: observed.get(instrument, (float("nan"), pd.NaT))[0])
                timestamps = instruments.map(lambda instrument: observed.get(instrument, (float("nan"), pd.NaT))[1])
                result.loc[instruments.index, "open_interest"] = values
                result.loc[instruments.index, "open_interest_observed_at"] = timestamps
                multiplier = pd.to_numeric(result.loc[instruments.index, "contract_multiplier"], errors="coerce")
                result.loc[instruments.index, "open_interest_underlying"] = values * multiplier
    # enrich_trade_notional owns result; do not recopy the retained journal.
    return canonicalize_observations(result, copy=False)


def _cached_chain_age_seconds(frame: pd.DataFrame) -> float | None:
    """Return the factual age of a cached venue observation."""
    if frame.empty or "timestamp" not in frame:
        return None
    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dropna()
    if timestamps.empty:
        return None
    return max(0.0, (datetime.now(timezone.utc) - timestamps.max().to_pydatetime()).total_seconds())


def _observed_at(frame: pd.DataFrame) -> str:
    """Return the newest factual venue timestamp carried by a frame."""
    if frame.empty or "timestamp" not in frame:
        return _now()
    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dropna()
    return timestamps.max().isoformat() if not timestamps.empty else _now()


def _snapshot_delivery(
    mode: str,
    frame: pd.DataFrame,
    *,
    failures: list[str] | tuple[str, ...] = (),
    used_stale_fallback: bool = False,
    multi_ticker: bool = False,
) -> tuple[str, DataState, str]:
    """Describe freshness independently from the cache delivery mechanism.

    Every factual observation is persisted before publication. Calling every
    such response ``LOCAL CACHE`` made a snapshot collected seconds ago look
    offline. The label now reflects observation age; local storage is named
    only when it is genuinely serving as an old outage fallback.
    """
    updated_at = _observed_at(frame)
    try:
        age = max(
            0.0,
            (
                datetime.now(timezone.utc)
                - pd.to_datetime(updated_at, utc=True).to_pydatetime()
            ).total_seconds(),
        )
    except (TypeError, ValueError):
        age = float("inf")
    prefix = f"{mode.upper()} · MULTI-TICKER" if multi_ticker else mode.upper()
    # A current observation remains live even when one venue is temporarily
    # missing and its last known rows are carried forward.  Treat that as a
    # partial-venue live snapshot; ``DELAYED`` is reserved for observations
    # whose factual timestamps are themselves old.
    partial = bool(failures) or used_stale_fallback
    if "is_stale" in frame.columns and len(frame) > 0:
        stale_rows = int(frame["is_stale"].astype("boolean").fillna(True).sum())
        current_rows = int(len(frame) - stale_rows)
        if stale_rows and current_rows:
            return f"{prefix} · PARTIAL STALE COVERAGE", DataState.PARTIAL_HISTORY, updated_at
        if stale_rows and not current_rows:
            return f"{prefix} · CACHE FALLBACK", DataState.PARTIAL_HISTORY, updated_at
    if age <= _LIVE_OBSERVATION_SECONDS:
        suffix = "LIVE · PARTIAL VENUES" if partial else "LIVE"
        # Coverage degradation is carried by ``failures`` and by the scope
        # suffix.  The factual rows themselves are current and therefore LIVE.
        return f"{prefix} · {suffix}", DataState.LIVE, updated_at
    if age <= _DELAYED_OBSERVATION_SECONDS:
        return f"{prefix} · DELAYED", DataState.PARTIAL_HISTORY, updated_at
    return f"{prefix} · CACHE FALLBACK", DataState.PARTIAL_HISTORY, updated_at


def _fetch_live_chain(exchange: str, symbol: str) -> tuple[pd.DataFrame, object, float]:
    """Fetch and normalize one venue without mutating the shared repository."""
    started = monotonic()
    connector = _public_connector(exchange)
    frame = connector.get_option_chain(symbol)
    raw_payload = _drain_raw(connector)
    normalized = canonicalize_observations(
        add_dte(
            enrich_usd_notional(frame, price_is_underlying=_price_is_underlying(exchange, frame)),
            now=pd.Timestamp(_observed_at(frame)),
        )
    )
    return normalized, raw_payload, (monotonic() - started) * 1000


def _load_chain_uncached(
    symbol: str,
    exchanges: list[str],
    mode: str,
    session_id: str,
    live_timeout_seconds: float = 8.0,
    *,
    update_venue_health: bool = False,
    force_live: bool = False,
) -> MarketSnapshot:
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    failures: list[str] = []
    successful_exchanges: list[str] = []
    fresh_network_exchanges: list[str] = []
    fallback_exchanges: list[str] = []
    stale_cache: dict[str, pd.DataFrame] = {}
    pending: dict[str, Future[tuple[pd.DataFrame, object, float]]] = {}
    executor = ThreadPoolExecutor(max_workers=max(1, min(8, len(exchanges))), thread_name_prefix="chain-venue")
    try:
        for exchange in exchanges:
            cached = cached_underlying_frame(repository, exchange, "option_chain", symbol)
            age = _cached_chain_age_seconds(cached)
            if not force_live and age is not None and age < _CHAIN_SOURCE_FRESH_SECONDS:
                frames.append(cached)
                successful_exchanges.append(exchange)
                fresh_network_exchanges.append(exchange)
                if update_venue_health:
                    METADATA.set_venue_status(exchange, DataState.LIVE)
                continue
            stale_cache[exchange] = cached
            # Do not replace a previously established LIVE/STALE source state
            # with SYNCHRONIZING for the duration of every foreground refresh.
            # That transient write made the global health badge oscillate as
            # unrelated pages loaded a chain.  A venue absent from metadata is
            # already represented as SYNCHRONIZING by the health reducer.
            pending[exchange] = executor.submit(_fetch_live_chain, exchange, symbol)

        completed, unfinished = wait(
            set(pending.values()),
            timeout=max(0.1, min(10.0, live_timeout_seconds)),
        ) if pending else (set(), set())

        for exchange in exchanges:
            future = pending.get(exchange)
            if future is None:
                continue
            if CONNECTORS.stopping:
                # Finish the accepted venue atomically, not every queued reply.
                # The final factual tape writer owns the remaining drain budget.
                break
            started = monotonic()
            if future in completed:
                try:
                    frame, raw_payload, latency_ms = future.result()
                    # An empty/malformed reply cannot replace a retained factual chain.
                    if frame.empty:
                        raise RuntimeError(f"No listed option contracts returned for {symbol}")
                    if "expiry" not in frame:
                        raise ValueError("Option cohort is missing its expiry identity")
                    repository.write_raw(exchange, "option_chain", raw_payload)
                    previous = stale_cache.get(exchange, pd.DataFrame())
                    frame = attach_previous_chain_metrics(frame, previous)
                    repository.write_frame("normalized", exchange, "option_chain", frame)
                    try:
                        persist_oi_volume_snapshots(
                            annotate_chain_freshness(frame), mode="RAW", venues=[exchange],
                        )
                    except Exception:
                        LOG.warning("OI venue history persistence failed venue=%s symbol=%s", exchange, symbol, exc_info=True)
                    _publish_flow_chain_fragment(exchange, symbol, frame)
                    first_ts, last_ts = _coverage(frame)
                    METADATA.record_coverage(
                        exchange, "option_chain", symbol,
                        first_ts=first_ts, last_ts=last_ts, row_count=len(frame), state=DataState.LIVE,
                    )
                    if update_venue_health:
                        METADATA.set_venue_status(exchange, DataState.LIVE, latency_ms=latency_ms)
                    frames.append(frame)
                    successful_exchanges.append(exchange)
                    fresh_network_exchanges.append(exchange)
                    continue
                except Exception as error:  # source-specific failure is surfaced below
                    failure_message = str(error)
            else:
                future.cancel()
                failure_message = f"venue exceeded the {min(10.0, live_timeout_seconds):.1f}s request budget"

            failures.append(f"{exchange.title()}: {failure_message}")
            cached = stale_cache.get(exchange, pd.DataFrame())
            if not cached.empty:
                frames.append(cached)
                successful_exchanges.append(exchange)
                fallback_exchanges.append(exchange)
                if update_venue_health:
                    METADATA.set_venue_status(exchange, DataState.STALE, error=failure_message, latency_ms=(monotonic() - started) * 1000)
            else:
                if update_venue_health:
                    METADATA.set_venue_status(exchange, DataState.FAILED, error=failure_message, latency_ms=(monotonic() - started) * 1000)
    finally:
        # A timed-out HTTP worker may finish in the background, but the API
        # response is never held open waiting for it.
        executor.shutdown(wait=False, cancel_futures=True)
    # Only the normalized frames feed the next stage. Completed Futures also
    # own the already-persisted raw replies; release them before concatenation.
    del pending, completed, unfinished, stale_cache
    future = raw_payload = previous = cached = None
    if not frames:
        raise RuntimeError("No configured exchange returned an option chain. " + " | ".join(failures))
    raw = _enrich_missing_chain_spots(
        annotate_chain_freshness(_repair_normalized_price_conventions(_concat_observations(frames)))
    )
    raw.attrs["fresh_exchanges"] = tuple(sorted(fresh_network_exchanges))
    published_at = _now()
    generation_id = f"chain-{published_at}-{len(raw)}"
    requested_venues = tuple(exchanges)
    fresh_venues = tuple(sorted(set(fresh_network_exchanges)))
    retained_venues = tuple(sorted(set(fallback_exchanges)))
    failed_venues = tuple(sorted(set(exchanges).difference(successful_exchanges)))
    scope, state, updated_at = _snapshot_delivery(
        mode, raw, failures=failures,
        used_stale_fallback=bool(fallback_exchanges),
    )
    raw = add_dte(raw, now=pd.Timestamp(updated_at))
    raw_snapshot = MarketSnapshot(
        raw, scope.replace("AGGREGATED", "RAW", 1), tuple(successful_exchanges), tuple(failures), state, updated_at,
        requested_venues, fresh_venues, retained_venues, failed_venues,
        generation_id, published_at,
    )
    if mode == "AGGREGATED":
        result = derive_aggregated_chain_snapshot(raw_snapshot)
        repository.write_frame("aggregated", "all", "option_chain", result.chain)
        return result
    return raw_snapshot


def _persisted_chain_snapshot(symbol: str, exchanges: list[str], mode: str, *, current_only: bool = False) -> MarketSnapshot | None:
    """Build an immediately usable snapshot from the most recent real cache.

    Startup must not be held hostage by a slow or temporarily unavailable
    venue.  This path only reads normalized observations that were previously
    received from a venue; it never fabricates rows.  A live Internet refresh
    is scheduled separately and atomically replaces this snapshot when ready.
    """
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    cached_exchanges: list[str] = []
    for exchange in exchanges:
        frame = cached_underlying_frame(repository, exchange, "option_chain", symbol)
        if current_only:
            frame = _unexpired_retained_market_chain(frame)
        if frame.empty:
            continue
        frames.append(frame)
        cached_exchanges.append(exchange)
    if not frames:
        return None

    raw = annotate_chain_freshness(_repair_normalized_price_conventions(_concat_observations(frames)))
    normalized = _enrich_missing_chain_spots(raw)
    normalized = enrich_usd_notional(
        normalized, price_is_underlying=_price_basis_for_mixed_chain(normalized)
    )
    normalized_mode = mode.upper()
    scope, state, updated_at = _snapshot_delivery(
        normalized_mode,
        normalized,
        used_stale_fallback=any(
            (_cached_chain_age_seconds(frame) or float("inf"))
            > _LIVE_OBSERVATION_SECONDS
            for frame in frames
        ),
    )
    normalized = add_dte(normalized, now=pd.Timestamp(updated_at))
    raw_snapshot = MarketSnapshot(
        normalized, scope.replace("AGGREGATED", "RAW", 1), tuple(cached_exchanges), (), state, updated_at,
        tuple(exchanges), (), tuple(cached_exchanges),
        tuple(sorted(set(exchanges).difference(cached_exchanges))),
        f"chain-cache-{updated_at}-{len(normalized)}", updated_at,
    )
    return derive_aggregated_chain_snapshot(raw_snapshot) if normalized_mode == "AGGREGATED" else raw_snapshot


def derive_aggregated_chain_snapshot(raw_snapshot: MarketSnapshot) -> MarketSnapshot:
    """Derive the AGGREGATED chain from one factual RAW observation.

    This is the canonical RAW→AGG publication path used by cache refresh and
    latency-sensitive analytics. Scope/state/timestamp are delegated to the
    same delivery helper as a direct AGGREGATED load so stale fallback and
    partial-refresh failures cannot drift between callers.
    """
    aggregated_chain = aggregate_option_chain(
        raw_snapshot.chain, now=pd.Timestamp(raw_snapshot.updated_at or _observed_at(raw_snapshot.chain)),
    )
    # AGG is a derivative of this exact RAW generation, not a later
    # observation. Recomputing delivery after aggregation made a near-expiry
    # RAW snapshot appear stale solely because aggregation consumed CPU.
    scope = str(raw_snapshot.scope).replace("RAW", "AGGREGATED", 1)
    state = raw_snapshot.state
    updated_at = raw_snapshot.updated_at
    return MarketSnapshot(
        aggregated_chain,
        scope,
        raw_snapshot.exchanges,
        raw_snapshot.failures,
        state,
        updated_at,
        raw_snapshot.requested_venues,
        raw_snapshot.fresh_venues,
        raw_snapshot.retained_venues,
        raw_snapshot.failed_venues,
        raw_snapshot.generation_id,
        raw_snapshot.published_at,
        raw_snapshot,
    )


def _cached_chain_snapshot(key: tuple[str, tuple[str, ...], str]) -> tuple[float, MarketSnapshot] | None:
    with _chain_lock_guard:
        cached = _chain_cache.get(key)
        if cached is not None:
            for mode in ("RAW", "AGGREGATED"):
                pair_key = (*key[:2], mode)
                if pair_key in _chain_cache:
                    _chain_cache[pair_key] = _chain_cache.pop(pair_key)
        return cached


def _cache_chain_snapshots(
    symbol: str, venues: tuple[str, ...], raw: MarketSnapshot, aggregated: MarketSnapshot | None,
) -> None:
    # Count the actual components once; AGG's RAW reference is not another copy.
    frames = {id(snapshot.chain): snapshot.chain for snapshot in (raw, aggregated) if snapshot is not None}
    retained_bytes = sum(int(frame.memory_usage(index=True, deep=True).sum()) for frame in frames.values())
    with _chain_lock_guard:
        cached_at = monotonic()
        for mode, snapshot in (("RAW", raw), ("AGGREGATED", aggregated)):
            key = (symbol, venues, mode)
            _chain_cache.pop(key, None)
            if snapshot is not None:
                _chain_cache[key] = (cached_at, snapshot)
        _chain_cache_sizes[(symbol, venues)] = retained_bytes
        for scope in list(_chain_cache_sizes):
            if not any((*scope, mode) in _chain_cache for mode in ("RAW", "AGGREGATED")):
                _chain_cache_sizes.pop(scope)
        while len(_chain_cache) > _CHAIN_CACHE_MAX_ENTRIES or sum(_chain_cache_sizes.values()) > _CHAIN_CACHE_MAX_BYTES:
            scope = next(iter(_chain_cache))[:2]
            for mode in ("RAW", "AGGREGATED"):
                _chain_cache.pop((*scope, mode), None)
            _chain_cache_sizes.pop(scope, None)


def refresh_chain_snapshot(
    symbol: str,
    exchanges: list[str],
    mode: str,
    session_id: str,
    live_timeout_seconds: float = 10.0,
    *,
    update_venue_health: bool = False,
) -> MarketSnapshot:
    """Force one Internet-aware refresh and atomically publish the result."""
    normalized_symbol = symbol.upper()
    normalized_mode = mode.upper()
    # Cache identity must not depend on the caller's venue ordering. The
    # collector, analytical endpoints and browser may enumerate the same
    # venues in different orders; without a canonical key they maintained
    # parallel snapshots and the UI could keep reading an older chain.
    normalized_exchanges = sorted(dict.fromkeys(exchange.lower() for exchange in exchanges))
    requested_at = monotonic()
    key = (normalized_symbol, tuple(normalized_exchanges), "RAW")
    with _chain_lock_guard:
        lock = _chain_locks.setdefault(key, RLock())
    with lock:
        # A collector and an analytical refresh share the completed generation.
        cached = _cached_chain_snapshot((*key[:2], normalized_mode))
        if cached and cached[0] >= requested_at:
            return cached[1]
        raw_snapshot = _load_chain_uncached(
            normalized_symbol,
            normalized_exchanges,
            "RAW",
            session_id,
            live_timeout_seconds=live_timeout_seconds,
            update_venue_health=update_venue_health,
            force_live=True,
        )
        if CONNECTORS.stopping and normalized_mode == "RAW":
            # Source observations are already durable. Keep the previous coherent
            # cache pair rather than starting an unrequested derivative at exit.
            return raw_snapshot
        # Quote consumers need not wait for AGG repricing or the trade REST phase.
        from app.services.collector import MARKET_COLLECTOR
        if MARKET_COLLECTOR.after_chain is not None:
            try:
                MARKET_COLLECTOR.after_chain(normalized_symbol, raw_snapshot)
            except Exception:
                LOG.warning("Option-chain publication callback failed", exc_info=True)
        aggregated_snapshot = derive_aggregated_chain_snapshot(raw_snapshot)
        _cache_chain_snapshots(normalized_symbol, tuple(normalized_exchanges), raw_snapshot, aggregated_snapshot)
        return raw_snapshot if normalized_mode == "RAW" else aggregated_snapshot


def _refresh_chain_in_background(
    key: tuple[str, tuple[str, ...], str],
    symbol: str,
    exchanges: list[str],
    mode: str,
    session_id: str,
) -> None:
    """Refresh one chain key without delaying the current HTTP response."""
    try:
        if session_id == "live-flow-enrichment" and len(exchanges) == 1:
            # Publish only this venue's normalized fragment, not a second
            # global collection or an unused AGG derivative.
            frame, _, _ = _fetch_live_chain(exchanges[0], symbol)
            _publish_flow_chain_fragment(exchanges[0], symbol, frame)
        else:
            refresh_chain_snapshot(symbol, exchanges, mode, session_id, live_timeout_seconds=10.0)
    except Exception:
        # The current persisted or in-memory snapshot remains valid. Venue
        # failures are already recorded by the connector/metadata layer and
        # must not terminate the background worker with an unhandled traceback.
        pass
    finally:
        with _chain_refresh_guard:
            _chain_refreshing.discard(key)


def _schedule_chain_refresh(
    key: tuple[str, tuple[str, ...], str],
    symbol: str,
    exchanges: list[str],
    mode: str,
    session_id: str,
    *,
    allow_owned: bool = False,
) -> None:
    from app.services.collector import MARKET_COLLECTOR
    status = MARKET_COLLECTOR.status()
    owned_symbols = {*status.get("symbols", ()), *status.get("universe_refresh", {}).get("discovered_assets", ())}
    targeted_flow = session_id == "live-flow-enrichment" and len(exchanges) == 1
    if (not allow_owned and not targeted_flow and status.get("running") and status.get("writer") and symbol.upper() in owned_symbols
            and {venue.lower() for venue in exchanges}.issubset(status.get("venues", ()))):
        return  # Also during startup: never compete with the owner's first refresh.
    # A refresh publishes both modes; RAW and AGG readers share one flight.
    key = (symbol.upper(), tuple(sorted(exchange.lower() for exchange in exchanges)), "RAW")
    with _chain_refresh_guard:
        if key in _chain_refreshing:
            return
        _chain_refreshing.add(key)
    Thread(
        target=_refresh_chain_in_background,
        args=(key, symbol, list(exchanges), mode, session_id),
        name=f"chain-refresh-{symbol.lower()}-{mode.lower()}",
        daemon=True,
    ).start()


def schedule_flow_enrichment_refresh(exchange: str, symbol: str) -> None:
    """Refresh a missing trade's exact venue chain without blocking publication."""
    normalized_exchange = exchange.strip().lower()
    normalized_symbol = symbol.strip().upper()
    if not normalized_exchange or not normalized_symbol:
        return
    key = (normalized_symbol, (normalized_exchange,), "RAW")
    cached = _cached_chain_snapshot(key)
    if cached and monotonic() - cached[0] < _CHAIN_CACHE_SECONDS:
        return
    now = monotonic()
    pair = (normalized_exchange, normalized_symbol)
    with _market_snapshot_guard:
        fragment = _flow_chain_fragments.get(pair)
        if fragment and now - fragment[0] < _CHAIN_CACHE_SECONDS:
            return
        if now - _flow_enrichment_refresh_at.get(pair, -float("inf")) < _CHAIN_CACHE_SECONDS:
            return
        for old_pair, started_at in list(_flow_enrichment_refresh_at.items()):
            if now - started_at >= _FLOW_CHAIN_FRAGMENT_SECONDS:
                _flow_enrichment_refresh_at.pop(old_pair, None)
        _flow_enrichment_refresh_at[pair] = now
    _schedule_chain_refresh(
        key, normalized_symbol, [normalized_exchange], "RAW", "live-flow-enrichment",
    )


def load_chain(
    symbol: str,
    exchanges: list[str],
    mode: str,
    session_id: str,
    live_timeout_seconds: float = 8.0,
    *,
    refresh_retained: bool = False,
    revalidate_async: bool = False,
) -> MarketSnapshot:
    """Return cached real data immediately and refresh it in the background.

    Browser reloads and independent modules can request the same chain at the
    same instant. Routine polling never waits for the multi-venue Internet
    fan-out, while the first installation still performs a synchronous fetch
    when no persisted real observation exists yet.
    ``revalidate_async`` refreshes a stale collector view without a disk rescan;
    ``refresh_retained`` preserves the explicit synchronous durable recovery.
    """
    normalized_symbol = symbol.upper()
    normalized_mode = mode.upper()
    normalized_exchanges = sorted(dict.fromkeys(exchange.lower() for exchange in exchanges))
    published = _collector_market_snapshot(tuple(normalized_exchanges), normalized_mode, symbol=normalized_symbol)
    if published is not None:
        observed = pd.to_datetime(published.updated_at, utc=True, errors="coerce")
        if (refresh_retained or revalidate_async) and (pd.isna(observed) or (pd.Timestamp.now(tz="UTC") - observed).total_seconds() > _CHAIN_SOURCE_FRESH_SECONDS):
            if refresh_retained:
                # Keep the existing synchronous recovery for consumers that request it.
                try:
                    durable = _persisted_chain_snapshot(normalized_symbol, normalized_exchanges, normalized_mode, current_only=True)
                except (OSError, ValueError, RuntimeError):
                    durable = None
                if durable is not None:
                    durable_observed = pd.to_datetime(durable.updated_at, utc=True, errors="coerce")
                    if pd.notna(durable_observed) and (pd.isna(observed) or durable_observed > observed):
                        published, observed = durable, durable_observed
            if pd.isna(observed) or (pd.Timestamp.now(tz="UTC") - observed).total_seconds() > _CHAIN_SOURCE_FRESH_SECONDS:
                key = (normalized_symbol, tuple(normalized_exchanges), normalized_mode)
                _schedule_chain_refresh(key, normalized_symbol, normalized_exchanges, normalized_mode, session_id, allow_owned=True)
        return published
    key = (normalized_symbol, tuple(normalized_exchanges), normalized_mode)
    with _chain_lock_guard:
        lock = _chain_locks.setdefault(key, RLock())
    with lock:
        cached = _cached_chain_snapshot(key)
        if cached and revalidate_async:
            # A just-restored cache may still contain yesterday's market clocks.
            observed = pd.to_datetime(cached[1].updated_at, utc=True, errors="coerce")
            if pd.isna(observed) or (pd.Timestamp.now(tz="UTC") - observed).total_seconds() > _CHAIN_SOURCE_FRESH_SECONDS:
                _schedule_chain_refresh(key, normalized_symbol, normalized_exchanges, normalized_mode, session_id, allow_owned=True)
            return cached[1]
        if cached and monotonic() - cached[0] < _CHAIN_CACHE_SECONDS:
            return cached[1]

        # A completed in-memory result remains safe to display while its next
        # Internet refresh runs. This prevents a loading screen every 15 s.
        if cached:
            _schedule_chain_refresh(key, normalized_symbol, normalized_exchanges, normalized_mode, session_id)
            return cached[1]

        # RAW is the sole factual generation. Always derive and cache AGG
        # from it together so callers cannot observe unrelated generations.
        persisted = _persisted_chain_snapshot(normalized_symbol, normalized_exchanges, "RAW")
        if persisted is not None:
            aggregated = derive_aggregated_chain_snapshot(persisted)
            _cache_chain_snapshots(normalized_symbol, tuple(normalized_exchanges), persisted, aggregated)
            if revalidate_async:
                _schedule_chain_refresh(key, normalized_symbol, normalized_exchanges, normalized_mode, session_id, allow_owned=True)
            else:
                _schedule_chain_refresh(key, normalized_symbol, normalized_exchanges, normalized_mode, session_id)
            return persisted if normalized_mode == "RAW" else aggregated

        raw_snapshot = _load_chain_uncached(
            normalized_symbol, normalized_exchanges, "RAW", session_id,
            live_timeout_seconds=live_timeout_seconds,
        )
        aggregated = derive_aggregated_chain_snapshot(raw_snapshot)
        _cache_chain_snapshots(normalized_symbol, tuple(normalized_exchanges), raw_snapshot, aggregated)
        return raw_snapshot if normalized_mode == "RAW" else aggregated


def _persisted_instrument_catalog(exchanges: list[str]) -> InstrumentCatalog | None:
    """Build the global search index from replaceable local venue aliases."""
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    quotes: dict[str, float | None] = {}
    successful: list[str] = []
    updated: list[pd.Timestamp] = []
    failures: list[str] = []
    for exchange in exchanges:
        frame = repository.latest_frame("normalized", exchange, "instrument_catalog")
        if frame.empty and frame.attrs.get("coverage_complete") is True:
            continue
        if frame.empty or not {"instrument", "underlying", "expiry", "strike", "option_type"}.issubset(frame.columns):
            frame = repository.latest_frame("normalized", exchange, "option_chain")
        if frame.empty:
            continue
        frames.append(frame)
        successful.append(exchange)
        if frame.attrs.get("coverage_complete") is not True:
            failures.append(f"{exchange}: INCOMPLETE_INSTRUMENT_CATALOG")
        if "catalog_observed_at" in frame:
            updated.extend(pd.to_datetime(frame["catalog_observed_at"], errors="coerce", utc=True).dropna().tolist())
        if "timestamp" in frame:
            updated.extend(pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dropna().tolist())
    if not frames:
        return None
    combined = _repair_catalog_underlyings(_concat_observations(frames))
    columns = ("exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency", "underlying_price", "catalog_observed_at")
    catalog = combined.loc[:, [column for column in columns if column in combined.columns]].copy()
    catalog = catalog.dropna(subset=["instrument", "underlying"]).drop_duplicates(["exchange", "instrument"], keep="last")
    catalog = catalog.sort_values([column for column in ("underlying", "exchange", "expiry", "strike", "instrument") if column in catalog.columns], na_position="last").reset_index(drop=True)
    for underlying in sorted(catalog["underlying"].dropna().astype(str).str.upper().unique()):
        rows = catalog.loc[catalog["underlying"].astype(str).str.upper().eq(underlying)]
        price_column = rows["underlying_price"] if "underlying_price" in rows else pd.Series(dtype="float64")
        values = pd.to_numeric(price_column, errors="coerce").dropna()
        quotes[underlying] = float(values.median()) if not values.empty else None
    observed_at = max(updated).isoformat() if updated else _now()
    age_seconds = max(0.0, (datetime.now(timezone.utc) - pd.to_datetime(observed_at, utc=True).to_pydatetime()).total_seconds())
    state = DataState.LIVE if not failures and age_seconds <= _DELAYED_OBSERVATION_SECONDS else DataState.PARTIAL_HISTORY
    return InstrumentCatalog(catalog, quotes, tuple(successful), tuple(failures), state, observed_at)


def _refresh_instrument_catalog(cache_key: tuple[str, ...], exchanges: list[str], session_id: str) -> None:
    try:
        snapshot = _load_instrument_catalog_uncached(exchanges, session_id)
        _catalog_cache[cache_key] = (monotonic(), snapshot)
    except Exception:
        pass
    finally:
        with _catalog_refresh_guard:
            _catalog_refreshing.discard(cache_key)


def _schedule_catalog_refresh(cache_key: tuple[str, ...], exchanges: list[str], session_id: str) -> None:
    with _catalog_refresh_guard:
        if cache_key in _catalog_refreshing:
            return
        _catalog_refreshing.add(cache_key)
    Thread(target=_refresh_instrument_catalog, args=(cache_key, list(exchanges), session_id), name="catalog-refresh", daemon=True).start()


def load_instrument_catalog(exchanges: list[str], session_id: str) -> InstrumentCatalog:
    """Return the local search index immediately and refresh venues off-path."""
    cache_key = tuple(sorted(exchanges))
    cached = _catalog_cache.get(cache_key)
    if cached and monotonic() - cached[0] < _CATALOG_CACHE_SECONDS:
        return cached[1]
    if cached:
        _schedule_catalog_refresh(cache_key, exchanges, session_id)
        return cached[1]
    persisted = _persisted_instrument_catalog(exchanges)
    if persisted is not None:
        _catalog_cache[cache_key] = (monotonic(), persisted)
        _schedule_catalog_refresh(cache_key, exchanges, session_id)
        return persisted
    snapshot = _load_instrument_catalog_uncached(exchanges, session_id)
    _catalog_cache[cache_key] = (monotonic(), snapshot)
    return snapshot


def _load_instrument_catalog_uncached(exchanges: list[str], session_id: str) -> InstrumentCatalog:
    """Discover every listed option contract from public venue metadata."""
    repository = MarketRepository()
    cache_key = tuple(sorted(exchanges))

    frames: list[pd.DataFrame] = []
    quote_frames: list[pd.DataFrame] = []
    failures: list[str] = []
    successful: set[str] = set()
    assets_by_exchange: dict[str, set[str]] = {}

    def persist_discovery(exchange: str, frame: pd.DataFrame) -> pd.DataFrame:
        complete = frame.attrs.get("coverage_complete") is True
        frame = frame.assign(catalog_observed_at=_now())
        incomplete = f"{exchange}: INCOMPLETE_INSTRUMENT_CATALOG"
        failures[:] = [failure for failure in failures if failure != incomplete]
        if not complete:
            failures.append(incomplete)
            previous = repository.latest_frame("normalized", exchange, "instrument_catalog")
            if not previous.empty:
                frame = pd.concat([previous, frame], ignore_index=True, sort=False).drop_duplicates(
                    ["exchange", "instrument"], keep="last")
        frame.attrs["coverage_complete"] = complete
        repository.write_frame("normalized", exchange, "instrument_catalog", frame, full_replace=complete)
        return frame

    def discover(exchange: str) -> tuple[str, pd.DataFrame, Exception | None]:
        try:
            return exchange, _public_connector(exchange).list_instruments(), None
        except Exception as error:  # Preserve the provider-specific failure for diagnostics.
            return exchange, pd.DataFrame(), error

    # Venue metadata calls are independent and some providers paginate several
    # thousand contracts. Parallel discovery prevents one slow exchange from
    # delaying every other venue and the global search index.
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(exchanges)))) as executor:
        discoveries = [executor.submit(discover, exchange) for exchange in exchanges]
        for future in as_completed(discoveries):
            exchange, frame, error = future.result()
            connector = _public_connector(exchange)
            repository.write_raw(exchange, "instrument_catalog", _drain_raw(connector))
            if error is None:
                frame = persist_discovery(exchange, frame)
                successful.add(exchange)
                assets_by_exchange[exchange] = set(frame["underlying"].dropna().astype(str).str.upper()) if "underlying" in frame else set()
                if not frame.empty:
                    frames.append(frame)
                if DISCOVERY_DEBUG:
                    LOG.info(
                        "instrument-discovery venue=%s contracts=%d underlyings=%d assets=%s",
                        exchange,
                        len(frame),
                        len(assets_by_exchange[exchange]),
                        sorted(assets_by_exchange[exchange]),
                    )
                continue

            if error is not None:
                failures.append(f"{exchange.title()}: {error}")
                LOG.warning("Instrument discovery failed venue=%s error=%s", exchange, type(error).__name__)
            cached = repository.latest_frame("normalized", exchange, "instrument_catalog")
            cached_chain = repository.latest_frame("normalized", exchange, "option_chain")
            if cached.empty or not {"instrument", "underlying"}.issubset(cached.columns):
                cached = cached_chain
            if not cached.empty:
                frames.append(cached)
                successful.add(exchange)
                assets_by_exchange[exchange] = set(cached["underlying"].dropna().astype(str).str.upper()) if "underlying" in cached else set()
            if not cached_chain.empty:
                quote_frames.append(cached_chain)

    # Bybit's V5 option discovery endpoint explicitly defaults to BTC when
    # ``baseCoin`` is omitted. Seed it from the dynamically discovered option
    # universe (plus any persisted Bybit roots) so the global catalogue does
    # not silently collapse that venue to BTC. This is intentionally done
    # after the independent fan-out: no ticker whitelist is introduced and a
    # Bybit-specific provider quirk remains isolated to its connector.
    bybit_connector = _public_connector("bybit") if "bybit" in exchanges else None
    seed_bybit = getattr(bybit_connector, "list_instruments_for_underlyings", None)
    candidate_assets = sorted({
        asset
        for assets in assets_by_exchange.values()
        for asset in assets
        if asset and asset not in _NON_UNDERLYING_ASSETS
    })
    if callable(seed_bybit) and candidate_assets:
        try:
            seeded_bybit = seed_bybit(candidate_assets)
            if not seeded_bybit.empty or seeded_bybit.attrs.get("coverage_complete") is True:
                repository.write_raw("bybit", "instrument_catalog", _drain_raw(bybit_connector))
                seeded_bybit = persist_discovery("bybit", seeded_bybit)
                frames = [frame for frame in frames if not frame.get("exchange", pd.Series(dtype=str)).eq("bybit").all()]
                frames.append(seeded_bybit)
                successful.add("bybit")
                assets_by_exchange["bybit"] = set(
                    seeded_bybit["underlying"].dropna().astype(str).str.upper()
                )
        except Exception as error:
            failures.append(f"Bybit expanded discovery: {error}")
            LOG.warning(
                "Expanded Bybit instrument discovery failed error=%s",
                type(error).__name__,
            )

    # Instrument discovery above is already authoritative for search.  Fetch
    # live quotes only for the top-bar assets instead of multiplying every
    # discovered asset by every venue (which caused long startup stalls).
    quote_assets = ("BTC", "ETH", "SOL")
    for underlying in quote_assets:
        for exchange in exchanges:
            if underlying not in assets_by_exchange.get(exchange, set()):
                continue
            connector = _public_connector(exchange)
            try:
                observed = connector.get_option_chain(underlying)
                repository.write_raw(exchange, "option_chain", _drain_raw(connector))
                if not observed.empty:
                    quote_frames.append(observed)
                    successful.add(exchange)
                    break
            except Exception:
                continue

    if frames:
        combined = _repair_catalog_underlyings(_concat_observations(frames))
        columns = ("exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency", "underlying_price", "catalog_observed_at")
        catalog = combined.loc[:, [column for column in columns if column in combined.columns]].copy()
        catalog = catalog.dropna(subset=["instrument", "underlying"]).drop_duplicates(["exchange", "instrument"], keep="last")
        catalog = catalog.sort_values([column for column in ("underlying", "exchange", "expiry", "strike", "instrument") if column in catalog.columns], na_position="last").reset_index(drop=True)
        assets = sorted(catalog["underlying"].dropna().astype(str).str.upper().unique())
        quotes: dict[str, float | None] = {underlying: None for underlying in assets}
        observed = pd.concat(quote_frames, ignore_index=True) if quote_frames else combined
        if "underlying_price" in observed.columns:
            quote_frame = pd.DataFrame({"underlying": observed["underlying"].astype(str).str.upper(), "price": pd.to_numeric(observed.get("underlying_price"), errors="coerce")})
            for underlying, value in quote_frame.dropna().groupby("underlying")["price"].median().items():
                quotes[str(underlying)] = float(value)
    else:
        catalog = pd.DataFrame(columns=["exchange", "instrument", "underlying", "expiry", "source_expiry", "strike", "option_type", "quote_currency", "settlement_currency", "underlying_price"])
        quotes = {}

    # A partial venue set is still a live catalog when the successful venues
    # were queried now.  ``failures`` remains explicit for provenance.
    state = DataState.PARTIAL_HISTORY if successful and failures else DataState.LIVE if successful else DataState.FAILED
    snapshot = InstrumentCatalog(catalog, quotes, tuple(sorted(successful)), tuple(failures), state, _now())
    if DISCOVERY_DEBUG:
        LOG.info(
            "instrument-discovery stage=published contracts=%d underlyings=%d venues=%s failures=%d",
            len(catalog),
            int(catalog["underlying"].nunique()) if "underlying" in catalog else 0,
            sorted(successful),
            len(failures),
        )
    return snapshot


def _filter_trade_window(
    frame: pd.DataFrame,
    symbol: str,
    exchanges: list[str],
    since: int | None,
    *,
    limit: int | None = 50_000,
    copy: bool = True,
) -> pd.DataFrame:
    """Apply a factual scope; copy=False requires exclusive frame ownership."""
    scope = pd.Series(True, index=frame.index)
    if symbol.upper() != "ALL" and "underlying" in frame:
        scope &= frame["underlying"].astype(str).str.upper().eq(symbol.upper())
    if "exchange" in frame:
        scope &= frame["exchange"].astype(str).str.lower().isin(exchanges)
    result = frame if scope.all() else frame.loc[scope]
    if since is not None and "timestamp" in result:
        timestamps = pd.to_datetime(result["timestamp"], errors="coerce", utc=True)
        recent = timestamps.ge(pd.to_datetime(since, unit="ms", utc=True))
        if not recent.all():
            result = result.loc[recent]
    result = result.copy() if copy or result is not frame else result

    # Normalize signed native amounts before charts aggregate them. This also
    # repairs retained Gate observations written by older builds.
    if "size" in result:
        native_size = pd.to_numeric(result["size"], errors="coerce")
        side = result.get("side", pd.Series("", index=result.index)).fillna("").astype(str)
        gate = result.get("exchange", pd.Series("", index=result.index)).astype(str).str.lower().eq("gate")
        missing_side = side.str.strip().eq("") & gate & native_size.notna() & native_size.ne(0)
        result.loc[missing_side & native_size.gt(0), "side"] = "BUY"
        result.loc[missing_side & native_size.lt(0), "side"] = "SELL"
        result["size"] = native_size.abs()

    # Deribit BASE_USDC options are premium-quoted in stablecoin, not in the
    # underlying. Recompute stale cached premia that were multiplied by spot by
    # older builds; otherwise one print can flatten every other chart bar.
    if {"exchange", "instrument", "price", "size"}.issubset(result.columns):
        stable_deribit = result["exchange"].astype(str).str.lower().eq("deribit") & result["instrument"].astype(str).str.upper().str.contains("_USDC-")
        if stable_deribit.any():
            result.loc[stable_deribit, "price_currency"] = "USD"
            converted = enrich_trade_notional(result.loc[stable_deribit])
            for column in ("price_usd", "premium_usd", "legacy_price_usd", "legacy_premium_usd"):
                if column in converted:
                    result.loc[stable_deribit, column] = converted[column]
    result = _deduplicate_trades(result, copy=False)
    if "timestamp" in result:
        result.sort_values("timestamp", inplace=True)
    if limit is not None:
        result = result.tail(limit)
    result.reset_index(drop=True, inplace=True)
    return result


def _persisted_trades(symbol: str, exchanges: list[str], since: int | None) -> pd.DataFrame:
    """Read bounded append-only trade history without touching the network."""
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    for exchange in exchanges:
        retained: list[pd.DataFrame] = []
        if since is not None and hasattr(repository, "read_sampled_frames"):
            retained = repository.read_sampled_frames("normalized", exchange, "trades", since, limit=512)
        elif hasattr(repository, "read_recent_frames"):
            retained = repository.read_recent_frames("normalized", exchange, "trades", limit=96)
        if retained:
            frames.extend(retained)
            continue
        cached = cached_underlying_frame(repository, exchange, "trades", symbol)
        if not cached.empty:
            frames.append(cached)
    frames = [frame for frame in frames if not frame.empty and not frame.isna().all(axis=None)]
    if not frames:
        return pd.DataFrame()
    return _filter_trade_window(_concat_observations(frames), symbol, exchanges, since)


def _latest_persisted_trades(symbol: str, exchanges: list[str], since: int | None) -> pd.DataFrame:
    """Read only the newest file per venue for a fast process cold start.

    Full retained history is intentionally assembled by the background refresh.
    Reading hundreds of hourly Parquet files before first paint made a restart
    look disconnected even though a valid recent snapshot was already on disk.
    """
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    for exchange in exchanges:
        cached = cached_underlying_frame(repository, exchange, "trades", symbol)
        if not cached.empty:
            frames.append(cached)
    frames = [frame for frame in frames if not frame.empty and not frame.isna().all(axis=None)]
    if not frames:
        return pd.DataFrame()
    return _filter_trade_window(_concat_observations(frames), symbol, exchanges, since)


def _refresh_trades_uncached(
    symbol: str,
    exchanges: list[str],
    session_id: str,
    chain: pd.DataFrame | None = None,
    since: int | None = None,
    live_timeout_seconds: float = 12.0,
    hydrate_history: bool = True,
) -> pd.DataFrame:
    """Fetch independent venues concurrently and persist each native result."""
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    failures: list[str] = []
    fresh_exchanges: list[str] = []
    checked_exchanges: list[str] = []
    trade_coverage: dict[str, dict[str, object]] = {}
    deadline = monotonic() + max(.1, min(20., live_timeout_seconds))

    def fetch(exchange: str) -> tuple[str, pd.DataFrame]:
        connector = _public_connector(exchange)
        if chain is None:
            native_chain = connector.get_option_chain(symbol)
            chain_frame = add_dte(enrich_usd_notional(native_chain, price_is_underlying=_price_is_underlying(exchange, native_chain)))
            repository.write_raw(exchange, "option_chain", _drain_raw(connector))
        else:
            chain_frame = chain.loc[chain["exchange"].astype(str).str.lower().eq(exchange)].copy()
        budget = getattr(connector, 'request_deadline', None)
        try:
            with budget(deadline) if callable(budget) else nullcontext():
                native_trades = connector.get_trades(symbol, since=since) if since is not None else connector.get_trades(symbol)
        except Exception:
            # Preserve received facts even if later pagination exhausts its budget.
            repository.write_raw(exchange, 'trades', _drain_raw(connector))
            raise
        raw_trade_events = _drain_raw(connector)
        if FLOW_DEBUG:
            LOG.info(
                "flow-ingestion stage=raw venue=%s symbol=%s events=%d summaries=%s",
                exchange, symbol, len(raw_trade_events), _raw_event_debug_summary(raw_trade_events),
            )
        repository.write_raw(exchange, "trades", raw_trade_events)
        del raw_trade_events
        if FLOW_DEBUG:
            native_columns = [column for column in ("exchange", "underlying", "instrument", "timestamp", "price", "size", "side") if column in native_trades]
            LOG.info(
                "flow-ingestion stage=native venue=%s symbol=%s rows=%d sample=%s",
                exchange, symbol, len(native_trades), native_trades.loc[:, native_columns].head(3).to_dict("records"),
            )
        frame = enrich_flow_trades(native_trades, chain_frame)
        frame.attrs.update(native_trades.attrs)
        if FLOW_DEBUG:
            canonical_columns = [column for column in ("exchange", "underlying", "instrument", "timestamp", "price", "size", "side", "premium_usd") if column in frame]
            LOG.info(
                "flow-ingestion stage=canonical venue=%s symbol=%s rows=%d usd_convertible=%d sample=%s",
                exchange,
                symbol,
                len(frame),
                int(pd.to_numeric(frame.get("premium_usd"), errors="coerce").notna().sum()) if "premium_usd" in frame else 0,
                frame.loc[:, canonical_columns].head(3).to_dict("records"),
            )
        repository.write_frame("normalized", exchange, "trades", frame)
        return exchange, frame

    executor = ThreadPoolExecutor(
        max_workers=min(8, max(1, len(exchanges))),
        thread_name_prefix="public-trades",
    )
    try:
        futures = {executor.submit(fetch, exchange): exchange for exchange in exchanges}
        completed, unfinished = wait(
            set(futures), timeout=max(0.1, min(20.0, live_timeout_seconds))
        )
        for future in completed:
            exchange = futures[future]
            try:
                _, frame = future.result()
                checked_exchanges.append(exchange)
                trade_coverage[exchange] = {
                    "complete": frame.attrs.get("coverage_complete") is True,
                    "since": frame.attrs.get("coverage_start_ms"),
                    "until": frame.attrs.get("coverage_end_ms"),
                    "reason": frame.attrs.get("coverage_reason", "RECENT_PAGE_ONLY"),
                }
                if not frame.empty:
                    frames.append(frame)
                    fresh_exchanges.append(exchange)
            except Exception as error:
                failures.append(f"{exchange.title()}: {error}")
                LOG.warning("Option trade refresh failed venue=%s symbol=%s error=%s", exchange, symbol, type(error).__name__)
        for future in unfinished:
            exchange = futures[future]
            future.cancel()
            failures.append(
                f"{exchange.title()}: venue exceeded the "
                f"{min(20.0, live_timeout_seconds):.1f}s trade request budget"
            )
            LOG.warning(
                "Option trade refresh timed out venue=%s symbol=%s", exchange, symbol
            )
    finally:
        # Slow provider sockets may finish harmlessly in their worker, but a
        # single unhealthy venue must never hold the complete market cycle.
        executor.shutdown(wait=False, cancel_futures=True)

    # Interactive range expansion may hydrate retained history. Continuous
    # collection must not rescan hundreds of Parquet fragments every cycle;
    # merge its fresh page with the already materialised memory/latest alias.
    if CONNECTORS.stopping:
        retained = pd.DataFrame()  # Fresh pages are already durable; a closing view needs no replay.
    elif hydrate_history:
        retained = _persisted_trades(symbol, exchanges, since)
    else:
        trade_key = (symbol.upper(), tuple(sorted(exchanges)))
        with _trade_refresh_guard:
            current = _trade_cache.get(trade_key)
        retained = (
            _filter_trade_window(current[1], symbol, exchanges, since)
            if current is not None
            else _latest_persisted_trades(symbol, exchanges, since)
        )
    if not retained.empty:
        frames.append(retained)
    if not frames and not checked_exchanges:
        raise RuntimeError("No configured exchange returned trades. " + " | ".join(failures))
    result = _filter_trade_window(_concat_observations(frames), symbol, exchanges, since) if frames else pd.DataFrame()
    # The collector must distinguish a successful venue refresh from a
    # retained-cache fallback. Without this provenance an entirely failed
    # network cycle was reported as fresh merely because yesterday's rows were
    # still available on disk.
    result.attrs["fresh_exchanges"] = tuple(sorted(fresh_exchanges))
    result.attrs["checked_exchanges"] = tuple(sorted(checked_exchanges))
    result.attrs["trade_coverage"] = trade_coverage
    return result


def _refresh_trades_in_background(
    key: tuple[str, tuple[str, ...]],
    symbol: str,
    exchanges: list[str],
    session_id: str,
    chain: pd.DataFrame | None,
    since: int | None,
) -> None:
    try:
        refreshed = _refresh_trades_uncached(symbol, exchanges, session_id, chain=chain, since=since)
        if CONNECTORS.stopping:
            return
        with _trade_refresh_guard:
            # Preserve a wider retained window if a narrower refresh, started
            # earlier, completes after the user has expanded the chart range.
            current_floor = _trade_history_floor.get(key)
            current_cache = _trade_cache.get(key)
            if (
                since is not None
                and current_floor is not None
                and current_floor < since
                and current_cache is not None
            ):
                refreshed = _filter_trade_window(
                    pd.concat([current_cache[1], refreshed], ignore_index=True),
                    symbol,
                    exchanges,
                    current_floor,
                )
            _trade_cache[key] = (monotonic(), refreshed)
            if since is not None:
                _trade_history_floor[key] = min(_trade_history_floor.get(key, since), since)
    except Exception as error:
        # A stale factual snapshot remains more useful than a request failure.
        LOG.warning("Background option trade refresh failed symbol=%s error=%s", symbol, type(error).__name__)
    finally:
        with _trade_refresh_guard:
            _trade_refreshing.discard(key)


def _schedule_trade_refresh(
    key: tuple[str, tuple[str, ...]],
    symbol: str,
    exchanges: list[str],
    session_id: str,
    chain: pd.DataFrame | None,
    since: int | None,
) -> None:
    with _trade_refresh_guard:
        if key in _trade_refreshing:
            return
        _trade_refreshing.add(key)
    Thread(
        target=_refresh_trades_in_background,
        args=(key, symbol, list(exchanges), session_id, chain, since),
        name=f"trade-refresh-{symbol.lower()}",
        daemon=True,
    ).start()


def load_trades(symbol: str, exchanges: list[str], session_id: str, chain: pd.DataFrame | None = None, since: int | None = None) -> pd.DataFrame:
    """Return trades cache-first and refresh all requested venues asynchronously."""
    normalized_exchanges = sorted(dict.fromkeys(exchange.lower() for exchange in exchanges))
    key = (symbol.upper(), tuple(normalized_exchanges))
    now = monotonic()
    with _trade_refresh_guard:
        memory = _trade_cache.get(key)
    if memory is not None:
        # The cache key intentionally ignores the requested window so 15-second
        # polling can reuse one factual dataset.  If the user widens 1D to 10D,
        # hydrate the older retained Parquet observations once; otherwise the
        # fresh 1D cache would make every longer range look identical.
        with _trade_refresh_guard:
            attempted_floor = _trade_history_floor.get(key)
        if since is not None and attempted_floor is not None and since < attempted_floor:
            # A wider chart range can require thousands of retained Parquet
            # observations. Never block the HTTP request on that hydration;
            # keep the current factual window visible while the worker expands
            # history and atomically replaces the cache.
            with _trade_refresh_guard:
                _trade_history_floor[key] = since
            _schedule_trade_refresh(key, symbol, normalized_exchanges, session_id, chain, since)
        result = _filter_trade_window(memory[1], symbol, normalized_exchanges, since)
        if now - memory[0] >= _TRADE_CACHE_SECONDS:
            _schedule_trade_refresh(key, symbol, normalized_exchanges, session_id, chain, since)
        return result

    persisted = _latest_persisted_trades(symbol, normalized_exchanges, since)
    if not persisted.empty:
        with _trade_refresh_guard:
            _trade_cache[key] = (now, persisted)
            if since is not None:
                _trade_history_floor[key] = since
        _schedule_trade_refresh(key, symbol, normalized_exchanges, session_id, chain, since)
        return persisted

    # True cold start: one parallel Internet refresh establishes the first
    # factual snapshot. Every subsequent poll is immediate and cache-first.
    refreshed = _refresh_trades_uncached(symbol, normalized_exchanges, session_id, chain=chain, since=since)
    with _trade_refresh_guard:
        _trade_cache[key] = (monotonic(), refreshed)
        if since is not None:
            _trade_history_floor[key] = since
    return refreshed


def load_flow_snapshot(symbol: str, exchanges: list[str], session_id: str, since: int | None = None) -> tuple[MarketSnapshot, pd.DataFrame]:
    """Fetch one consistent RAW chain/trade refresh without duplicate chain requests."""
    chain_snapshot = load_chain(symbol, exchanges, "RAW", session_id)
    trades = load_trades(symbol, list(chain_snapshot.exchanges), session_id, chain=chain_snapshot.chain, since=since)
    return chain_snapshot, trades


def load_complete_flow_snapshot(
    symbol: str,
    exchanges: list[str],
    session_id: str,
    since: int,
) -> tuple[MarketSnapshot, pd.DataFrame]:
    """Return the complete retained event window plus the unflushed hot tape.

    The API caches published windows and single-flights these scans. This
    worker must not retain a second cache of large overlapping windows keyed
    by their moving start time. Totals and cursor pages include every retained
    hourly partition plus the unflushed hot tape before deduplication.
    """
    if CONNECTORS.stopping:
        raise RuntimeError("Flow history reconstruction cancelled during shutdown")
    normalized_exchanges = sorted(dict.fromkeys(exchange.lower() for exchange in exchanges))
    # Live Flow is a read model over the shared market tape. Loading a
    # symbol-specific chain here can start a synchronous multi-venue refresh
    # on a cold process and hold the first flow request for a minute. The
    # shared snapshot is already cache-first and contains the same hot trades;
    # `_filter_trade_window` applies the requested symbol after journal merge.
    snapshot, hot = load_market_flow_snapshot(normalized_exchanges, session_id, since)

    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    read_errors: list[str] = []
    partitions_read = 0
    for exchange in normalized_exchanges:
        retained = (repository.read_trade_events(exchange, since, cancelled=lambda: CONNECTORS.stopping) if symbol.upper() == "ALL"
                    else repository.read_trade_events(exchange, since, symbol=symbol, cancelled=lambda: CONNECTORS.stopping))
        read_errors.extend(str(error) for error in retained.attrs.get("read_errors", ()))
        partitions_read += int(retained.attrs.get("partitions_read", 0) or 0)
        if not retained.empty:
            frames.append(retained)
        del retained
    if CONNECTORS.stopping:
        raise RuntimeError("Flow history reconstruction cancelled during shutdown")
    if not hot.empty:
        frames.append(hot)
    combined = _concat_observations(frames) if frames else pd.DataFrame()
    frames.clear()
    del hot
    result = _filter_trade_window(combined, symbol, normalized_exchanges, since, limit=None, copy=False)
    del combined
    if CONNECTORS.stopping:
        raise RuntimeError("Flow history reconstruction cancelled during shutdown")
    result = enrich_flow_trades(result, snapshot.chain, copy=False)
    result.attrs.update({
        "window_complete": not read_errors,
        "read_errors": tuple(read_errors),
        "partitions_read": partitions_read,
        "completeness_scope": "retained_event_journal_plus_hot_tape",
    })
    return snapshot, result


def refresh_flow_snapshot(
    symbol: str,
    exchanges: list[str],
    session_id: str,
    since: int | None = None,
    *,
    trade_exchanges: list[str] | None = None,
    update_venue_health: bool = True,
    publish_chain_early: bool = False,
    publish_chain_exchanges: list[str] | None = None,
) -> tuple[MarketSnapshot, pd.DataFrame]:
    """Perform the collector's Internet refresh and atomically replace caches.

    Browser requests deliberately use :func:`load_flow_snapshot`, which is
    cache-first. The process-level collector must not use that same read path:
    doing so used to republish yesterday's rows and record a false success.
    """
    normalized_exchanges = sorted(dict.fromkeys(exchange.lower() for exchange in exchanges))
    chain_snapshot = refresh_chain_snapshot(
        symbol,
        normalized_exchanges,
        "RAW",
        session_id,
        live_timeout_seconds=8.0,
        update_venue_health=update_venue_health,
    )
    if not CONNECTORS.stopping and publish_chain_early and chain_snapshot.chain.attrs.get("fresh_exchanges"):
        # A slow trade REST call must not hold back already-observed contract
        # quotes needed to enrich the live WebSocket tape at startup.
        publish_market_chain_observations(
            publish_chain_exchanges or normalized_exchanges, [chain_snapshot.chain]
        )
    if CONNECTORS.stopping:
        trades = empty_trades()
        trades.attrs.update(fresh_exchanges=(), checked_exchanges=())
        return chain_snapshot, trades
    normalized_trade_exchanges = (
        normalized_exchanges
        if trade_exchanges is None
        else [
            exchange for exchange in normalized_exchanges
            if exchange in {value.lower() for value in trade_exchanges}
        ]
    )
    normalized_trade_exchanges = [
        exchange for exchange in normalized_trade_exchanges
        if exchange not in CONNECTOR_TYPES or CONNECTOR_TYPES[exchange].capabilities().trades
    ]
    if normalized_trade_exchanges:
        trades = _refresh_trades_uncached(
            symbol,
            normalized_trade_exchanges,
            session_id,
            chain=chain_snapshot.chain,
            since=since,
            hydrate_history=False,
        )
    else:
        trades = empty_trades()
        trades.attrs["fresh_exchanges"] = ()
        trades.attrs["checked_exchanges"] = ()
    trade_key = (symbol.upper(), tuple(normalized_exchanges))
    if trade_exchanges is None:
        with _trade_refresh_guard:
            _trade_cache[trade_key] = (monotonic(), trades)
            if since is not None:
                _trade_history_floor[trade_key] = since
    return chain_snapshot, trades


def publish_market_flow_observations(
    exchanges: list[str], trades: pd.DataFrame, *, persist: bool = True
) -> None:
    """Publish fresh priority trades to the shared market-wide feed."""
    trades = _usable_market_trades(trades)
    if trades.empty:
        return
    venue_key = tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges)))
    with _market_flow_guard:
        previous = _market_flow_cache.get(venue_key)
    combined = _concat_observations([
        *([previous[1]] if previous is not None else []),
        trades,
    ])
    if combined.empty:
        return
    combined = _deduplicate_trades(combined)
    combined = balanced_recent_trades(
        combined, _MARKET_FLOW_HOT_ROWS, minimum_per_underlying=250
    )
    if persist:
        MarketRepository().write_frame("derived", "all", "market_trades", combined)
    _publish_market_flow_cache(venue_key, combined, base_frame=previous[1] if previous is not None else None)


def publish_realtime_market_flow_observations(
    exchanges: list[str], trades: pd.DataFrame, *, persist: bool = False
) -> dict[str, float]:
    """Merge WebSocket option prints into every compatible shared feed.

    A real-time hub normally covers a subset of venues while the REST
    collector owns the complete venue key. Publishing only the subset cache
    would leave browser reads on the complete key unchanged. This helper
    updates the subset and every already-materialised superset atomically,
    without rewriting the compact disk alias for each individual print.
    """
    timings: dict[str, float] = {}
    phase_started = monotonic()
    incoming = _usable_market_trades(trades)
    timings["validate_seconds"] = monotonic() - phase_started
    if incoming.empty:
        return timings
    realtime_key = tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges)))
    phase_started = monotonic()
    with _market_flow_guard:
        compatible = [
            (key, value[1])
            for key, value in _market_flow_cache.items()
            if set(realtime_key).intersection(key)
        ]
    timings["compatible_cache_count"] = float(len(compatible))
    timings["cache_lookup_seconds"] = monotonic() - phase_started
    if not compatible:
        compatible = [(realtime_key, pd.DataFrame())]
    else:
        # A full multi-venue cache already fans out to every existing RAW
        # subset in `_publish_market_flow_cache`. Merging the same 50k-row tape
        # independently into the parent and all of its subsets multiplied CPU
        # time by the number of venue filters. Keep only maximal, incomparable
        # parents here; their normal publication refreshes all descendants.
        compatible = [
            (key, frame)
            for key, frame in compatible
            if not any(set(key) < set(other_key) for other_key, _ in compatible)
        ]
        # A partial startup cache must not discard prints from a new venue.
        uncovered = tuple(
            venue for venue in realtime_key
            if not any(venue in key for key, _ in compatible)
        )
        if uncovered:
            compatible.append((uncovered, pd.DataFrame()))
    timings["parent_cache_count"] = float(len(compatible))
    published: dict[tuple[str, ...], pd.DataFrame] = {}
    phase_started = monotonic()
    for key, previous in compatible:
        allowed = set(key)
        scoped = incoming.loc[
            incoming["exchange"].astype(str).str.lower().isin(allowed)
        ]
        if scoped.empty:
            continue
        combined = _deduplicate_trades(_concat_observations([previous, scoped]))
        published[key] = balanced_recent_trades(
            combined, _MARKET_FLOW_HOT_ROWS, minimum_per_underlying=250
        )
    timings["merge_seconds"] = monotonic() - phase_started
    phase_started = monotonic()
    bases = dict(compatible)
    for key, frame in published.items():
        _publish_market_flow_cache(key, frame, base_frame=bases[key])
    timings["published_cache_count"] = float(len(published))
    timings["publish_cache_seconds"] = monotonic() - phase_started
    # Keep symbol-scoped views (Contract Look-Up, Overview drill-downs) on the
    # same live tape. Updating their in-memory age also prevents an immediate
    # duplicate REST request after every frontend navigation.
    phase_started = monotonic()
    with _trade_refresh_guard:
        for key, cached in list(_trade_cache.items()):
            symbol, allowed_venues = key
            scoped = incoming.loc[
                incoming["underlying"].astype(str).str.upper().eq(symbol)
                & incoming["exchange"].astype(str).str.lower().isin(allowed_venues)
            ]
            if scoped.empty:
                continue
            combined = _deduplicate_trades(_concat_observations([cached[1], scoped]))
            _trade_cache[key] = (
                monotonic(), combined.tail(_MARKET_FLOW_HOT_ROWS).reset_index(drop=True)
            )
    timings["symbol_cache_seconds"] = monotonic() - phase_started
    if persist and published:
        largest = max(published, key=len)
        MarketRepository().write_frame(
            "derived", "all", "market_trades", published[largest]
        )
    timings["total_seconds"] = sum(
        value for key, value in timings.items() if key.endswith("_seconds")
    )
    return timings


def attach_retained_realtime_side_volumes(trades: pd.DataFrame) -> pd.DataFrame:
    """Attach observed side-volume splits from the retained in-memory tape.

    A WebSocket batch is usually about one second wide, so its side split is
    too jumpy to represent the live-flow table's retained observation window.
    Use the already-published market-flow cache when possible and fall back to
    the current delta only when no retained tape exists yet.
    """

    from app.services.flow import attach_observed_side_volumes

    incoming = _usable_market_trades(trades)
    if incoming.empty or not {"exchange", "instrument", "size"}.issubset(incoming.columns):
        return trades
    exchanges = set(incoming["exchange"].astype(str).str.lower())
    instruments = set(incoming["instrument"].astype(str).str.upper())
    with _market_flow_guard:
        retained_candidates = [
            (key, cached[1])
            for key, cached in _market_flow_cache.items()
            if exchanges.intersection(key) and not cached[1].empty
        ]
    if not retained_candidates:
        result = attach_observed_side_volumes(incoming)
        result["quote_volume_basis"] = "OBSERVED_PRINTS_DELTA_BATCH"
        result["side_premium_basis"] = "OBSERVED_PRINTS_DELTA_BATCH"
        return result
    # A full multi-venue feed and its browser-created subset caches usually
    # point at the same prints. Concatenating every one of those 10k-row frames
    # for each one-second WebSocket batch made publication progressively stall
    # for minutes. Keep only maximal cache scopes, then filter to the handful of
    # instruments present in the delta before concatenation and deduplication.
    maximal_candidates = [
        (key, frame)
        for key, frame in retained_candidates
        if not any(set(key) < set(other_key) for other_key, _ in retained_candidates)
    ]
    retained_frames: list[pd.DataFrame] = []
    for _key, frame in maximal_candidates:
        if not {"exchange", "instrument"}.issubset(frame.columns):
            continue
        scoped = frame.loc[
            frame["exchange"].astype(str).str.lower().isin(exchanges)
            & frame["instrument"].astype(str).str.upper().isin(instruments)
        ]
        if not scoped.empty:
            retained_frames.append(scoped)
    retained = _deduplicate_trades(_concat_observations([*retained_frames, incoming]))
    if retained.empty or not {"exchange", "instrument"}.issubset(retained.columns):
        result = attach_observed_side_volumes(incoming)
        result["quote_volume_basis"] = "OBSERVED_PRINTS_DELTA_BATCH"
        result["side_premium_basis"] = "OBSERVED_PRINTS_DELTA_BATCH"
        return result
    retained = retained.loc[
        retained["exchange"].astype(str).str.lower().isin(exchanges)
        & retained["instrument"].astype(str).str.upper().isin(instruments)
    ]
    if retained.empty:
        result = attach_observed_side_volumes(incoming)
        result["quote_volume_basis"] = "OBSERVED_PRINTS_DELTA_BATCH"
        result["side_premium_basis"] = "OBSERVED_PRINTS_DELTA_BATCH"
        return result
    observed = attach_observed_side_volumes(retained)
    split_columns = [
        column for column in (
            "exchange", "instrument", "bid_volume", "ask_volume", "neutral_volume",
            "bid_premium_usd", "ask_premium_usd", "neutral_premium_usd",
        )
        if column in observed.columns
    ]
    key_columns = ["_retained_exchange_key", "_retained_instrument_key"]
    lookup = observed[split_columns].copy()
    lookup[key_columns[0]] = lookup["exchange"].astype(str).str.lower()
    lookup[key_columns[1]] = lookup["instrument"].astype(str).str.upper()
    lookup = lookup.drop_duplicates(key_columns, keep="last").drop(columns=["exchange", "instrument"])
    result = trades.drop(
        columns=[
            column for column in (
                "bid_volume", "ask_volume", "neutral_volume",
                "bid_premium_usd", "ask_premium_usd", "neutral_premium_usd",
                "quote_volume_basis", "side_premium_basis",
            )
            if column in trades.columns
        ],
        errors="ignore",
    ).copy()
    result[key_columns[0]] = result.get("exchange", pd.Series("", index=result.index)).astype(str).str.lower()
    result[key_columns[1]] = result.get("instrument", pd.Series("", index=result.index)).astype(str).str.upper()
    result = result.merge(lookup, on=key_columns, how="left").drop(columns=key_columns, errors="ignore")
    result["quote_volume_basis"] = "OBSERVED_PRINTS_RETAINED_WINDOW"
    result["side_premium_basis"] = "OBSERVED_PRINTS_RETAINED_WINDOW"
    return result


def persist_realtime_market_flow_snapshot(
    pending: pd.DataFrame | None = None, *, market_checkpoint: dict[str, int] | None = None,
) -> int:
    """Journal live events by venue, then persist one compact shared alias.

    The live hub calls this from its single background persistence worker. The
    in-memory publication path therefore remains independent from Parquet I/O,
    while restarts recover both the complete hourly journal and the bounded
    fast-start alias. Event journals are written first so an alias failure can
    never silently discard prints. A quiescent final drain includes its pending
    native batch without publishing or enriching a new screen generation.
    """

    with _market_flow_guard:
        revision = _market_flow_revision
        cache_is_durable = market_checkpoint is not None and market_checkpoint.get("revision") == revision
        if cache_is_durable and (pending is None or pending.empty):
            return market_checkpoint["rows"]
        entries = [(frozenset(key), value[0], value[1])
                   for key, value in _market_flow_cache.items() if not value[1].empty]
    # A coherent parent already includes its older/equal-clock descendants.
    # Incomparable feeds and newer subsets still contain independent facts.
    candidates = [frame for key, observed_at, frame in entries
                  if not any(key < other_key and observed_at <= other_at
                             for other_key, other_at, _ in entries)]
    if pending is not None and not pending.empty:
        candidates.append(pending)
    if not candidates:
        if market_checkpoint is not None:
            market_checkpoint.update(revision=revision, rows=0)
        return 0
    # Keep the common single-parent path zero-copy; merge only independent
    # snapshots, outside the reader lock and with exclusive result ownership.
    snapshot = candidates[0] if len(candidates) == 1 else _deduplicate_trades(
        _concat_observations(candidates), copy=False,
    )
    del entries, candidates
    repository = MarketRepository()
    # Only a successful receipt for this exact cache revision permits a delta.
    journal = pending if cache_is_durable else snapshot
    if "exchange" in journal:
        for exchange, venue_rows in journal.groupby(
            journal["exchange"].astype(str).str.lower(), sort=True
        ):
            if exchange:
                repository.write_frame(
                    "normalized",
                    str(exchange),
                    "trades",
                    venue_rows.reset_index(drop=True),
                    # A periodic REST overlay deliberately contains late rows
                    # behind the normal incremental watermark. The hourly
                    # event journal is idempotent by event id, so writing the
                    # complete retained window recovers those facts safely.
                    full_trade_event_window=True,
                    event_journal_only=lambda: CONNECTORS.stopping,
                )
    compact = (balanced_recent_trades(snapshot, _MARKET_FLOW_HOT_ROWS, minimum_per_underlying=250)
               if len(snapshot) > _MARKET_FLOW_HOT_ROWS else snapshot)
    repository.write_frame("derived", "all", "market_trades", compact)
    if market_checkpoint is not None:
        market_checkpoint.update(revision=revision, rows=len(snapshot))
    return len(snapshot)


def enrich_realtime_option_trades(trades: pd.DataFrame) -> pd.DataFrame:
    """Attach canonical units to WebSocket prints using the latest chain.

    Missing conversion inputs remain missing. The function never invents a
    contract multiplier or an underlying price; the next chain refresh can
    enrich later observations with the factual venue metadata.
    """
    if trades.empty:
        return trades
    exchanges = set(trades.get("exchange", pd.Series(dtype="object")).astype(str).str.lower())
    chain_frames: list[pd.DataFrame] = []
    with _market_snapshot_guard:
        snapshots = [entry[1] for entry in _market_snapshot_cache.values()]
    for snapshot in snapshots:
        chain = getattr(snapshot, "chain", pd.DataFrame())
        if chain.empty or "exchange" not in chain:
            continue
        scoped = chain.loc[chain["exchange"].astype(str).str.lower().isin(exchanges)]
        if not scoped.empty:
            chain_frames.append(scoped)
    chain = _concat_observations(chain_frames)
    if not chain.empty:
        chain = chain.drop_duplicates(["exchange", "instrument"], keep="last")
    chain = flow_enrichment_chain(chain, list(exchanges), trades)
    return enrich_flow_trades(trades, chain)


def balanced_recent_trades(
    trades: pd.DataFrame,
    limit: int,
    *,
    minimum_per_underlying: int = 50,
) -> pd.DataFrame:
    """Keep the newest prints without allowing liquid roots to erase others.

    Live option venues can emit thousands of BTC prints while a smaller listed
    underlying produces only a handful.  A plain ``head(limit)`` consequently
    made the market-wide feed look as if only BTC/ETH/SOL existed.  Reserve a
    bounded number of the newest factual prints for every observed underlying,
    then fill the remaining capacity with the globally newest observations.
    No synthetic rows are introduced.
    """
    if trades.empty or limit <= 0:
        return trades.head(0).copy()
    ordered = trades.copy()
    if "timestamp" in ordered:
        ordered = ordered.sort_values(
            "timestamp",
            ascending=False,
            key=lambda values: pd.to_datetime(values, errors="coerce", utc=True),
        )
    ordered = ordered.reset_index(drop=True)
    if "underlying" not in ordered:
        return ordered.head(limit).reset_index(drop=True)
    keys = ordered["underlying"].fillna("").astype(str).str.upper()
    usable = keys.ne("")
    underlyings = keys.loc[usable].drop_duplicates()
    if len(underlyings) <= 1:
        return ordered.head(limit).reset_index(drop=True)
    if len(underlyings) >= limit:
        selected = ordered.loc[usable].drop_duplicates("underlying", keep="first")
        if "timestamp" in selected:
            selected = selected.sort_values("timestamp", ascending=False)
        return selected.head(limit).reset_index(drop=True)

    quota = max(1, min(int(minimum_per_underlying), limit // len(underlyings)))
    reserved = ordered.loc[usable].groupby(keys.loc[usable], sort=False).head(quota)
    remaining_capacity = max(0, limit - len(reserved))
    remainder = ordered.drop(index=reserved.index).head(remaining_capacity)
    result = pd.concat([reserved, remainder], ignore_index=True)
    if "timestamp" in result:
        result = result.sort_values(
            "timestamp",
            ascending=False,
            key=lambda values: pd.to_datetime(values, errors="coerce", utc=True),
        )
    return result.head(limit).reset_index(drop=True)


def _catalog_venues_by_asset(exchanges: list[str], session_id: str) -> dict[str, list[str]]:
    """Return only genuine option underlyings and the venues listing them."""
    catalog = load_instrument_catalog(exchanges, session_id)
    if catalog.instruments.empty or not {"exchange", "underlying"}.issubset(catalog.instruments.columns):
        return {}
    rows = catalog.instruments[["exchange", "underlying"]].dropna().copy()
    rows["exchange"] = rows["exchange"].astype(str).str.lower()
    rows["underlying"] = rows["underlying"].astype(str).str.upper()
    rows = rows.loc[~rows["underlying"].isin(_NON_UNDERLYING_ASSETS)]
    result: dict[str, list[str]] = {}
    for asset, group in rows.groupby("underlying"):
        venues = sorted(set(group["exchange"]).intersection(exchanges))
        if venues:
            result[str(asset)] = venues
    return result


def _recent_multi_asset_frames(
    repository: MarketRepository,
    exchanges: list[str],
    dataset: str,
    assets_by_venue: dict[str, set[str]],
    snapshots_per_asset: int,
    file_limit: int = 192,
) -> pd.DataFrame:
    """Read bounded, newest-first snapshots without loading the full data lake.

    Polling writes many overlapping Parquet files.  Retaining only a few newest
    snapshots for each underlying gives the mixed feed temporal depth while
    preventing thousands of historical BTC-only files from dominating memory.
    """
    pieces: list[pd.DataFrame] = []
    for exchange in exchanges:
        if CONNECTORS.stopping:
            raise RuntimeError("Retained market reconstruction cancelled during shutdown")
        wanted = assets_by_venue.get(exchange, set())
        # Current chains are upserted in SQLite across all underlyings. Reading
        # hundreds of legacy Parquet snapshots here both ignores those updates
        # and materializes the entire historical tail before the loop can stop.
        if dataset == "option_chain" and snapshots_per_asset == 1:
            state_reader = getattr(getattr(repository, "state_store", None), "contract_state", None)
            reader = getattr(repository, "latest_frame", None)
            current = (state_reader(exchange, dataset) if callable(state_reader)
                       else reader("normalized", exchange, dataset) if callable(reader) else pd.DataFrame())
            if not current.empty and "underlying" in current:
                roots = current["underlying"].astype(str).str.upper()
                admissible = ~roots.isin(_NON_UNDERLYING_ASSETS)
                if wanted:
                    admissible &= roots.isin(wanted)
                pieces.append(current.loc[admissible].copy())
                continue
        counts: dict[str, int] = {}
        for frame in repository.read_recent_frames("normalized", exchange, dataset, limit=file_limit):
            if CONNECTORS.stopping:
                raise RuntimeError("Retained market reconstruction cancelled during shutdown")
            if frame.empty or "underlying" not in frame.columns:
                continue
            underlyings = frame["underlying"].astype(str).str.upper()
            for asset in underlyings.dropna().unique():
                asset = str(asset)
                if asset in _NON_UNDERLYING_ASSETS or (wanted and asset not in wanted):
                    continue
                if counts.get(asset, 0) >= snapshots_per_asset:
                    continue
                rows = frame.loc[underlyings.eq(asset)].copy()
                if rows.empty:
                    continue
                pieces.append(rows)
                counts[asset] = counts.get(asset, 0) + 1
            if wanted and all(counts.get(asset, 0) >= snapshots_per_asset for asset in wanted):
                break
    if not pieces:
        return pd.DataFrame()
    combined = pd.concat(pieces, ignore_index=True)
    if dataset == "option_chain" and snapshots_per_asset == 1:
        combined = _unexpired_retained_market_chain(combined)
    return _repair_normalized_price_conventions(combined)


def _indexed_multi_asset_trades(
    repository: MarketRepository,
    exchanges: list[str],
    chain: pd.DataFrame,
    since: int,
) -> pd.DataFrame:
    """Hydrate the mixed feed from compact per-underlying latest indexes.

    These aliases are maintained whenever a normalized venue trade snapshot is
    written.  Reading them is bounded by the number of listed venue/underlying
    pairs and avoids both a full lake scan and a slow Internet fan-out during
    process startup.
    """
    if chain.empty or not {"exchange", "underlying"}.issubset(chain.columns):
        return pd.DataFrame()
    pairs = chain[["exchange", "underlying"]].dropna().copy()
    pairs["exchange"] = pairs["exchange"].astype(str).str.lower()
    pairs["underlying"] = pairs["underlying"].astype(str).str.upper()
    pairs = pairs.loc[
        pairs["exchange"].isin(exchanges)
        & ~pairs["underlying"].isin(_NON_UNDERLYING_ASSETS)
    ].drop_duplicates()
    frames: list[pd.DataFrame] = []
    for exchange, underlying in pairs.itertuples(index=False, name=None):
        index_reader = getattr(repository, "lookup_index_frame", None)
        cached = (
            index_reader(
                "normalized", str(exchange), "trades", "underlying", str(underlying)
            )
            if callable(index_reader)
            else cached_underlying_frame(
                repository, str(exchange), "trades", str(underlying)
            )
        )
        if cached.empty:
            continue
        filtered = _filter_trade_window(
            cached, str(underlying), [str(exchange)], since
        )
        if not filtered.empty:
            frames.append(filtered)
    combined = _concat_observations(frames)
    return _deduplicate_trades(combined) if not combined.empty else combined


def _frame_venues(frames: list[pd.DataFrame]) -> tuple[str, ...]:
    venues: set[str] = set()
    for frame in frames:
        if "fresh_exchanges" in frame.attrs:
            declared = frame.attrs["fresh_exchanges"]
            venues.update(str(venue).lower() for venue in declared)
        elif not frame.empty and "exchange" in frame:
            venues.update(frame["exchange"].dropna().astype(str).str.lower())
    return tuple(sorted(venues))


def _persisted_market_raw_frame(
    repository: MarketRepository, venue_key: tuple[str, ...]
) -> pd.DataFrame:
    """Restore only venue-preserving LKG observations for the requested scope."""
    reader = getattr(repository, "latest_frame", None)
    if not callable(reader):
        return pd.DataFrame()
    raw = reader("derived", "all", "market_option_chain_raw")
    if raw.empty:
        return raw
    raw = _repair_catalog_underlyings(_repair_normalized_price_conventions(raw))
    if "exchange" in raw:
        raw = raw.loc[raw["exchange"].astype(str).str.lower().isin(venue_key)].copy()
    return raw


def _merge_market_raw_frames(*frames: pd.DataFrame) -> pd.DataFrame:
    """Deterministically union factual RAW rows without shrinking LKG coverage."""
    raw = _concat_observations(list(frames))
    if raw.empty:
        return raw
    raw = raw.loc[
        ~raw.get("underlying", pd.Series("", index=raw.index))
        .astype(str).str.upper().isin(_NON_UNDERLYING_ASSETS)
    ].copy()
    if "expired" in raw:
        expired = raw["expired"].astype(str).str.strip().str.lower().isin({"1", "true", "yes"})
        raw = raw.loc[~expired].copy()
    keys = [column for column in ("exchange", "instrument", "timestamp") if column in raw]
    if len(keys) == 3:
        # One RAW row represents the latest factual state of a venue contract.
        # A same-timestamp tie is resolved from the row content, not arrival
        # order, so replaying a bounded rebuild cannot change the result.
        columns = sorted(raw.columns)
        raw["_raw_observed_at"] = pd.to_datetime(raw["timestamp"], errors="coerce", utc=True)
        tied = raw.duplicated(["exchange", "instrument", "_raw_observed_at"], keep=False)
        raw["_raw_tie_breaker"] = ""
        if tied.any():
            # Identical LKG/durable copies need no wide tie string. Compare
            # one canonical column at a time before materializing conflicts.
            tie_keys = pd.MultiIndex.from_frame(raw.loc[tied, ["exchange", "instrument", "_raw_observed_at"]])
            first = ~tie_keys.duplicated()
            positions = pd.RangeIndex(len(tie_keys))[first].to_numpy()[tie_keys[first].get_indexer(tie_keys)]
            different = pd.Series(False, index=pd.RangeIndex(len(tie_keys))).to_numpy()
            for column in columns:
                values = raw.loc[tied, column].fillna("")
                dtype = values.dtype
                values = (values.astype(str) if dtype.kind in "mM" or str(dtype).lower() in {"float16", "float32"}
                          else values.map(str)).to_numpy()
                different |= values != values[positions]
            tied.loc[tied] = tie_keys.isin(tie_keys[different])
        if tied.any():
            tie_values = raw.loc[tied, columns].fillna("")
            for column in columns:
                dtype = tie_values[column].dtype
                # Keep pandas' date/duration and narrow-float formatting:
                # scalar str() may add midnight or expose float32 rounding.
                if dtype.kind in "mM" or str(dtype).lower() in {"float16", "float32"}:
                    tie_values[column] = tie_values[column].astype(str)
            raw.loc[tied, "_raw_tie_breaker"] = pd.Series(
                ("\x1f".join(map(str, row)) for row in tie_values.itertuples(index=False, name=None)),
                index=tie_values.index,
            )
            del tie_values
        raw = raw.sort_values(
            ["exchange", "instrument", "_raw_observed_at", "_raw_tie_breaker"],
            kind="stable", na_position="first",
        )
        raw = raw.drop_duplicates(["exchange", "instrument"], keep="last").drop(
            columns=["_raw_observed_at", "_raw_tie_breaker"]
        )
    raw["normalization_revision"] = 2
    return annotate_chain_freshness(raw).reset_index(drop=True)


def _unexpired_retained_market_chain(
    frame: pd.DataFrame, *, now: pd.Timestamp | None = None
) -> pd.DataFrame:
    """Keep recent LKG contracts, never old observations as current OI."""
    if frame.empty or "expiry" not in frame:
        return frame
    observed_now = now if now is not None else pd.Timestamp.now(tz="UTC")
    expiry_fields = [column for column in ("expiry", "source_expiry") if column in frame]
    dte = add_dte(frame[expiry_fields], now=observed_now)["dte"]
    # Invalid/missing expiry is not evidence of expiration and remains factual.
    keep = dte.isna() | dte.gt(0)
    if "timestamp" in frame:
        age_seconds = (observed_now - pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)).dt.total_seconds()
        keep &= age_seconds.le(24 * 60 * 60)
    return frame.loc[keep].copy()


def _publish_market_chain_snapshots(
    repository: MarketRepository,
    venue_key: tuple[str, ...],
    raw_chain: pd.DataFrame,
    *,
    fresh_venues: tuple[str, ...],
    retained_venues: tuple[str, ...],
    cache_label: str,
) -> tuple[MarketSnapshot, MarketSnapshot]:
    """Persist then atomically expose one coherent RAW→AGG generation."""
    # Sparse cold-start chains can lose entirely-null normalized columns when
    # factual frames are concatenated. Keep the schema, not invented values.
    raw_chain = _enrich_missing_chain_spots(raw_chain)
    normalized_columns = (
        "bid_usd", "ask_usd", "mark_usd", "last_usd",
        "oi_notional_usd", "volume_notional_usd", "mark_iv",
    )
    missing = [column for column in normalized_columns if column not in raw_chain]
    if missing:
        raw_chain = raw_chain.assign(**{column: float("nan") for column in missing})
    observed_exchanges = _frame_venues([raw_chain])
    retained = tuple(sorted(set(retained_venues).intersection(venue_key).difference(fresh_venues)))
    failed = tuple(sorted(set(venue_key).difference(fresh_venues).difference(retained)))
    failures = tuple(failed)
    fallback = cache_label.upper() != "LIVE" or bool(retained)
    raw_scope, raw_state, updated_at = _snapshot_delivery(
        "RAW", raw_chain, failures=failures, multi_ticker=True, used_stale_fallback=fallback,
    )
    raw_chain = add_dte(raw_chain, now=pd.Timestamp(updated_at)).reset_index(drop=True)
    # A retained-only or incomplete refresh is a useful factual snapshot, but
    # it must never be represented as a complete READY generation.
    if (retained or failed) and raw_state is DataState.LIVE:
        raw_state = DataState.PARTIAL_HISTORY
    published_at = _now()
    generation_id = f"market-{published_at}-{len(raw_chain)}"
    raw_snapshot = MarketSnapshot(
        raw_chain, raw_scope, observed_exchanges, failures,
        raw_state, updated_at, venue_key, fresh_venues, retained, failed,
        generation_id, published_at,
    )
    aggregated_snapshot = derive_aggregated_chain_snapshot(raw_snapshot)
    aggregated_snapshot.chain["normalization_revision"] = 2
    # Disk is written before either in-memory alias becomes visible. Readers
    # can therefore observe an old coherent generation or the new one, never
    # RAW without its matching AGG derivative.
    repository.write_frame("derived", "all", "market_option_chain_raw", raw_snapshot.chain)
    repository.write_frame("derived", "all", "market_option_chain_aggregated", aggregated_snapshot.chain)
    cached_at = monotonic()
    with _market_snapshot_guard:
        _market_snapshot_cache[(venue_key, "RAW")] = (cached_at, raw_snapshot)
        _market_snapshot_cache[(venue_key, "AGGREGATED")] = (cached_at, aggregated_snapshot)
    jobs, job_key = _history_persist_jobs, id(raw_snapshot)
    retained_bytes = sum(int(snapshot.chain.memory_usage(index=True, deep=True).sum())
                         for snapshot in (raw_snapshot, aggregated_snapshot))
    with _history_persist_guard:
        jobs[job_key] = {"state": "WAITING", "since": monotonic(), "bytes": retained_bytes}

    def persist_history() -> None:
        with _history_persist_guard:
            jobs[job_key]["state"] = "ACTIVE"
        try:
            # The history writer rejects each ticker containing retained rows;
            # other venues must not prevent a fully fresh ticker from maturing.
            persist_oi_volume_snapshots(raw_snapshot.chain, mode="RAW", venues=venue_key)
            persist_oi_volume_snapshots(aggregated_snapshot.chain, mode="AGGREGATED", venues=venue_key)
        except Exception:
            LOG.warning("OI volume history persistence failed", exc_info=True)

    slots = _history_persist_slots
    slots.acquire()
    with _history_persist_guard:
        jobs[job_key]["state"] = "QUEUED"

    def completed(_: object) -> None:
        with _history_persist_guard:
            jobs.pop(job_key, None)
        slots.release()

    try:
        future = _history_persist_executor.submit(persist_history)
    except BaseException:
        completed(None)
        raise
    future.add_done_callback(completed)
    return raw_snapshot, aggregated_snapshot


def _publish_market_chain_observations(
    exchanges: list[str],
    frames: list[pd.DataFrame],
    *,
    cache_label: str = "LIVE",
) -> MarketSnapshot | None:
    """Merge newly collected venue chains into the multi-ticker snapshots.

    The long-tail collector used to retain only its trades.  Its option-chain
    frame was discarded, leaving Options Screener and OI Explorer permanently
    dominated by the three priority roots even though discovery knew about
    every listed contract.  This publication step is shared by both priority
    and rotating assets and atomically updates RAW and AGGREGATED views.
    """
    venue_key = tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges)))
    fresh_frames = []
    for frame in frames:
        declared = frame.attrs.get("fresh_exchanges")
        if declared is None:
            fresh_frames.append(frame)
        elif declared and "exchange" in frame:
            fresh_frames.append(frame.loc[frame["exchange"].astype(str).str.lower().isin(declared)])
    with _market_snapshot_guard:
        previous_entry = _market_snapshot_cache.get((venue_key, "RAW"))
    repository = MarketRepository()

    def preserve_inputs() -> MarketSnapshot | None:
        received = _concat_observations(fresh_frames)
        if not received.empty:
            if "exchange" not in received or received["exchange"].isna().any():
                raise ValueError("Cannot preserve chain observations without their source venue")
            for exchange, rows in received.groupby("exchange", sort=True):
                repository.write_frame("normalized", str(exchange).lower(), "option_chain", rows)
        # Restart reads these normalized states; no half RAW/AGG generation
        # or fresh timestamp is published over the last complete derivative.
        return previous_entry[1] if previous_entry is not None else None

    if CONNECTORS.stopping:
        return preserve_inputs()
    # A restart begins with an empty process cache.  The durable RAW alias is
    # therefore the last-known-good baseline, never the derived AGG alias.
    # The publisher's coherent in-memory generation already contains the
    # durable baseline. Restore from disk only at startup; re-unioning both
    # copies made every warm refresh compare the full catalogue twice.
    persisted = _persisted_market_raw_frame(repository, venue_key) if previous_entry is None else pd.DataFrame()
    baseline = _unexpired_retained_market_chain(_concat_observations([
        *([previous_entry[1].chain] if previous_entry is not None else []),
        persisted,
    ]))
    raw_chain = _merge_market_raw_frames(baseline, _concat_observations(fresh_frames))
    if CONNECTORS.stopping:
        return preserve_inputs()
    if raw_chain.empty:
        return None
    fresh = _frame_venues(fresh_frames)
    retained = tuple(sorted(set(_frame_venues([baseline])).difference(fresh)))
    del persisted, baseline
    raw_snapshot, _ = _publish_market_chain_snapshots(
        repository, venue_key, raw_chain,
        fresh_venues=fresh,
        retained_venues=retained,
        cache_label=cache_label,
    )
    if DISCOVERY_DEBUG:
        LOG.info(
            "market-chain stage=published contracts=%d underlyings=%d venues=%s",
            len(raw_chain),
            int(raw_chain["underlying"].nunique()) if "underlying" in raw_chain else 0,
            list(raw_snapshot.exchanges),
        )
    return raw_snapshot


def publish_market_chain_observations(
    exchanges: list[str], frames: list[pd.DataFrame]
) -> MarketSnapshot | None:
    """Publish freshly collected priority chains to all shared modules."""
    if CONNECTORS.stopping:
        # Saving sources does not need the expensive derived-publication lock.
        return _publish_market_chain_observations(exchanges, frames, cache_label="LIVE")
    with _market_publication_guard:
        return _publish_market_chain_observations(exchanges, frames, cache_label="LIVE")


def _refresh_multi_asset_worker(exchanges: list[str], session_id: str, since: int) -> None:
    global _market_refresh_cursor, _market_refreshing
    global _market_refresh_last_completed_at, _market_refresh_discovered_assets
    global _market_refresh_last_batch
    try:
        if CONNECTORS.stopping:
            return
        venues_by_asset = _catalog_venues_by_asset(exchanges, session_id)
        with _market_refresh_guard:
            _market_refresh_discovered_assets = sorted(venues_by_asset)
        priority_assets = [asset for asset in ("BTC", "ETH", "SOL") if asset in venues_by_asset]
        remaining_assets = sorted(set(venues_by_asset).difference(priority_assets))
        if remaining_assets:
            start = _market_refresh_cursor % len(remaining_assets)
            rotated = remaining_assets[start:] + remaining_assets[:start]
            batch = rotated[:_MARKET_REFRESH_BATCH_SIZE]
            _market_refresh_cursor = (start + len(batch)) % len(remaining_assets)
        else:
            batch = []
        with _market_refresh_guard:
            _market_refresh_last_batch = list(batch)
        def refresh_tail_asset(asset: str) -> tuple[pd.DataFrame, pd.DataFrame]:
            try:
                if CONNECTORS.stopping:
                    return pd.DataFrame(), pd.DataFrame()
                snapshot, trades = refresh_flow_snapshot(
                    asset,
                    venues_by_asset[asset],
                    session_id,
                    since=since,
                    # Coverage of one long-tail underlying must not redefine
                    # the health of an otherwise connected exchange.  The
                    # priority collector and central WebSocket hub own the
                    # venue-level health signal.
                    update_venue_health=False,
                )
                with _market_refresh_guard:
                    _market_refresh_last_success[asset] = datetime.now(timezone.utc).isoformat()
                    _market_refresh_last_error.pop(asset, None)
                return snapshot.chain, trades
            except Exception as error:
                with _market_refresh_guard:
                    _market_refresh_last_error[asset] = type(error).__name__
                LOG.warning("Long-tail market refresh failed symbol=%s error=%s", asset, type(error).__name__)
                return pd.DataFrame(), pd.DataFrame()

        # BTC/ETH/SOL are refreshed once by MarketCollector. This worker owns
        # only the rotating long tail; the old duplicate priority fan-out
        # doubled network traffic and wrote overlapping snapshots twice per
        # cycle without improving freshness.
        if batch:
            tail_chains: list[pd.DataFrame] = []
            tail_trades: list[pd.DataFrame] = []
            with ThreadPoolExecutor(
                # Two workers still overlap venue I/O, but do not let a
                # catalogue refresh monopolise Python while users navigate.
                max_workers=min(2, len(batch)), thread_name_prefix="multi-market"
            ) as executor:
                futures = [executor.submit(refresh_tail_asset, asset) for asset in batch]
                for future in as_completed(futures):
                    chain_frame, trade_frame = future.result()
                    if not chain_frame.empty:
                        tail_chains.append(chain_frame)
                    if not trade_frame.empty:
                        tail_trades.append(trade_frame)
            if CONNECTORS.stopping:
                return  # Source pages are durable; do not republish them into the closing tape.
            # ponytail: at most six chains; publish incrementally only if tail latency requires it.
            # Venue facts/fragments are already durable and usable for enrichment.
            # Rebuild the full RAW/AGG pair once, not under the shared lock per asset.
            if tail_chains:
                publish_market_chain_observations(exchanges, tail_chains)
            if tail_trades:
                publish_market_flow_observations(
                    exchanges, _concat_observations(tail_trades)
                )
    finally:
        with _market_refresh_guard:
            _market_refreshing = False
            _market_refresh_last_completed_at = datetime.now(timezone.utc).isoformat()


def _schedule_multi_asset_refresh(exchanges: list[str], session_id: str, since: int) -> None:
    global _market_refreshing, _market_refresh_started_at, _market_refresh_last_started_at
    global _market_refresh_thread
    if CONNECTORS.stopping:
        return
    with _market_refresh_guard:
        now = monotonic()
        if CONNECTORS.stopping or _market_refreshing or now - _market_refresh_started_at < _MARKET_REFRESH_SECONDS:
            return
        _market_refreshing = True
        _market_refresh_started_at = now
        _market_refresh_last_started_at = datetime.now(timezone.utc).isoformat()
        _market_refresh_thread = Thread(
            target=_refresh_multi_asset_worker,
            args=(list(exchanges), session_id, since),
            name="multi-market-refresh",
            daemon=True,
        )
        _market_refresh_thread.start()


def wait_for_market_refreshes(timeout: float) -> None:
    """After producer stop, finish observed publications before Python exits."""
    deadline = monotonic() + max(0., timeout)
    with _market_refresh_guard:
        universe = _market_refresh_thread
    with _quote_lock:
        quotes = _quote_refresh_thread
    for thread in (universe, quotes):
        if thread is not None:
            thread.join(timeout=max(0., deadline - monotonic()))
            if thread.is_alive():
                raise TimeoutError(f"{thread.name} still publishing at shutdown deadline")
    from app.services.volatility_history import wait_for_history_replays
    wait_for_history_replays(max(0., deadline - monotonic()))


def schedule_multi_asset_refresh(
    exchanges: list[str], session_id: str, since: int
) -> None:
    """Schedule collection explicitly from the background collector.

    HTTP view functions deliberately do not call this function: reading a
    dashboard must remain a bounded cache operation even on cold startup.
    """
    _schedule_multi_asset_refresh(exchanges, session_id, since)


def history_persistence_status() -> dict[str, object]:
    """Report queue pressure without retaining frames or walking them on reads."""
    with _history_persist_guard:
        jobs = [job.copy() for job in _history_persist_jobs.values()]
    return {
        "active": sum(job["state"] == "ACTIVE" for job in jobs),
        "queued": sum(job["state"] == "QUEUED" for job in jobs),
        "waiting_producers": sum(job["state"] == "WAITING" for job in jobs),
        "oldest_age_seconds": max((monotonic() - float(job["since"]) for job in jobs), default=0.0),
        # Shared backing arrays/strings may be counted twice; not unique RSS.
        "referenced_frame_bytes_estimate": sum(int(job["bytes"]) for job in jobs),
    }


def multi_asset_refresh_status() -> dict[str, object]:
    """Return bounded long-tail discovery/refresh telemetry for diagnostics."""
    with _market_refresh_guard:
        return {
            "running": _market_refreshing,
            "refresh_interval_seconds": _MARKET_REFRESH_SECONDS,
            "batch_size": _MARKET_REFRESH_BATCH_SIZE,
            "cursor": _market_refresh_cursor,
            "discovered_assets": list(_market_refresh_discovered_assets),
            "last_batch": list(_market_refresh_last_batch),
            "last_started_at": _market_refresh_last_started_at,
            "last_completed_at": _market_refresh_last_completed_at,
            "last_success": dict(_market_refresh_last_success),
            "last_error": dict(_market_refresh_last_error),
            "history_persistence": history_persistence_status(),
        }


def _hydrate_market_flow_indexes_worker(
    venue_key: tuple[str, ...], chain: pd.DataFrame, since: int
) -> None:
    """Merge compact per-underlying indexes without blocking an HTTP read."""
    try:
        indexed = _indexed_multi_asset_trades(
            MarketRepository(), list(venue_key), chain, since
        )
        if indexed.empty:
            return
        with _market_flow_guard:
            cached = _market_flow_cache.get(venue_key)
            current = cached[1] if cached is not None else pd.DataFrame()
        hydrated = balanced_recent_trades(
            _deduplicate_trades(_concat_observations([current, indexed])),
            _MARKET_FLOW_HOT_ROWS,
            minimum_per_underlying=250,
        )
        _publish_market_flow_cache(venue_key, hydrated)
    except Exception:
        # The retained market-wide snapshot remains usable. A later collector
        # cycle will retry the factual venue indexes.
        return


def _schedule_market_flow_index_hydration(
    venue_key: tuple[str, ...], chain: pd.DataFrame, since: int
) -> None:
    with _market_flow_guard:
        if venue_key in _market_flow_indexes_hydrated:
            return
        current_entry = _market_flow_cache.get(venue_key)
        current = current_entry[1] if current_entry is not None else pd.DataFrame()
        # A diversified mixed snapshot already contains the compact indexes'
        # useful result. Re-reading every venue/underlying alias would only
        # duplicate rows and create avoidable CPU, RAM and disk pressure.
        if not current.empty and "underlying" in current:
            roots = current["underlying"].dropna().astype(str).str.upper()
            roots = roots.loc[~roots.isin(_NON_UNDERLYING_ASSETS)]
            if roots.nunique() >= 5:
                _market_flow_indexes_hydrated.add(venue_key)
                return
        # Mark as scheduled before starting the daemon to prevent every browser
        # poll from launching the same disk reads concurrently.
        _market_flow_indexes_hydrated.add(venue_key)
    Thread(
        target=_hydrate_market_flow_indexes_worker,
        args=(venue_key, chain, since),
        name="market-flow-index-hydration",
        daemon=True,
    ).start()


def cached_market_raw_chain(exchanges: list[str]) -> MarketSnapshot | None:
    """Read the published RAW generation without starting venue collection."""
    key = (tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges))), "RAW")
    with _market_snapshot_guard:
        cached = _market_snapshot_cache.get(key)
    # Expiry triggers reconstruction, not deletion of factual enrichment.
    return cached[1] if cached else None


def _collector_market_snapshot(venue_key: tuple[str, ...], mode: str, *, symbol: str | None = None) -> MarketSnapshot | None:
    """Project a source selection from the writer's generation without disk writes."""
    from app.services.collector import MARKET_COLLECTOR
    status = MARKET_COLLECTOR.status()
    collector_key = tuple(sorted(status.get("venues", ())))
    if not (status.get("running") and status.get("writer") and set(venue_key).issubset(collector_key)):
        return None
    if symbol is not None:
        # Hybrid collection refreshes venue subsets, not the full per-symbol
        # alias. The published global generation is the coherent parent.
        source = _collector_market_snapshot(venue_key, "RAW")
        if source is not None and "underlying" in source.chain:
            with _chain_lock_guard:
                existing = _chain_cache.get((symbol, venue_key, mode))
            if existing is not None and existing[1].generation_id == source.generation_id:
                return existing[1]
            rows = source.chain.loc[source.chain["underlying"].astype(str).str.upper().eq(symbol)]
            if not rows.empty:
                # A completed symbol refresh can lead the slower global publication.
                observed = pd.to_datetime(rows.get("timestamp"), errors="coerce", utc=True)
                if existing is not None and isinstance(observed, pd.Series):
                    cached_observed = pd.to_datetime(existing[1].updated_at, errors="coerce", utc=True)
                    latest = observed.max()
                    if pd.notna(cached_observed) and pd.notna(latest) and cached_observed > latest:
                        return existing[1]
                scope, state, observed_at = _snapshot_delivery(
                    "RAW", rows, failures=source.failures, used_stale_fallback=bool(source.retained_venues),
                )
                if (source.retained_venues or source.failures) and state is DataState.LIVE:
                    state = DataState.PARTIAL_HISTORY
                raw = MarketSnapshot(add_dte(rows, now=pd.Timestamp(observed_at)).reset_index(drop=True), scope, _frame_venues([rows]), source.failures,
                                     state, observed_at, venue_key, source.fresh_venues, source.retained_venues,
                                     source.failed_venues, source.generation_id, source.published_at)
                # RAW quotes/VI do not consume the generic AGG derivative.
                aggregated = derive_aggregated_chain_snapshot(raw) if mode == "AGGREGATED" else None
                _cache_chain_snapshots(symbol, venue_key, raw, aggregated)
                return aggregated if mode == "AGGREGATED" else raw
    cache = _market_snapshot_cache if symbol is None else _chain_cache
    guard = _market_snapshot_guard if symbol is None else _chain_lock_guard
    parent_key = (collector_key, "RAW") if symbol is None else (symbol, collector_key, "RAW")
    view_key = (venue_key, mode) if symbol is None else (symbol, venue_key, mode)
    with guard:
        parent = cache.get(parent_key) if symbol is None else _cached_chain_snapshot(parent_key)
        existing = cache.get(view_key)
        if parent is None:
            return None
        if existing is not None and existing[1].generation_id == parent[1].generation_id:
            return existing[1]
        if venue_key == collector_key:
            return existing[1] if existing is not None else None
    source = parent[1]
    chain = source.chain.loc[source.chain["exchange"].astype(str).str.lower().isin(venue_key)]
    fresh = tuple(venue for venue in source.fresh_venues if venue in venue_key)
    retained = tuple(venue for venue in source.retained_venues if venue in venue_key)
    failed = tuple(venue for venue in venue_key if venue not in source.exchanges)
    scope, state, updated_at = _snapshot_delivery(
        "RAW", chain, failures=failed, multi_ticker=symbol is None, used_stale_fallback=bool(retained),
    )
    if (retained or failed) and state is DataState.LIVE:
        state = DataState.PARTIAL_HISTORY
    raw = MarketSnapshot(
        add_dte(chain, now=pd.Timestamp(updated_at)).reset_index(drop=True),
        scope, _frame_venues([chain]), failed, state, updated_at,
        venue_key, fresh, retained, failed, source.generation_id, source.published_at,
    )
    aggregated = derive_aggregated_chain_snapshot(raw) if mode == "AGGREGATED" or symbol is not None else None
    with guard:
        if cache.get(parent_key) is parent:
            if symbol is not None:
                _cache_chain_snapshots(symbol, venue_key, raw, aggregated)
            else:
                cache[(venue_key, "RAW")] = (parent[0], raw)
                if aggregated is not None:
                    cache[(venue_key, "AGGREGATED")] = (parent[0], aggregated)
    return aggregated if mode == "AGGREGATED" and aggregated is not None else raw


def load_market_chain_snapshot(exchanges: list[str], mode: str, session_id: str) -> MarketSnapshot:
    """Return one cache-first option snapshot containing every listed ticker."""
    normalized_mode = mode.upper()
    venue_key = tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges)))
    published = _collector_market_snapshot(venue_key, normalized_mode)
    if published is not None:
        return published
    from app.services.collector import MARKET_COLLECTOR
    owner = MARKET_COLLECTOR.status()
    if owner.get("running") and owner.get("writer") and set(venue_key).issubset(owner.get("venues", ())):
        # The collector is creating the first generation. A screen must not
        # race it with another full SQLite decode/aggregation/publication.
        return MarketSnapshot(pd.DataFrame(), normalized_mode, (), ("market_chain_snapshot_pending",),
                              DataState.SYNCHRONIZING, requested_venues=venue_key)
    with _market_snapshot_guard:
        cached = _market_snapshot_cache.get((venue_key, normalized_mode))
        cached_raw = _market_snapshot_cache.get((venue_key, "RAW"))
    if cached:
        if monotonic() - cached[0] < _MARKET_SNAPSHOT_CACHE_SECONDS:
            return cached[1]
    repository = MarketRepository()
    # RAW is the only restart baseline.  Never revive an AGG alias on its own:
    # it lacks the venue identity needed to state coverage truthfully.
    persisted_raw = _persisted_market_raw_frame(repository, venue_key)
    baseline = _unexpired_retained_market_chain(_concat_observations([
        *([cached_raw[1].chain] if cached_raw is not None else []),
        persisted_raw,
    ]))
    venues_by_asset = _catalog_venues_by_asset(exchanges, session_id)
    assets_by_venue: dict[str, set[str]] = {exchange: set() for exchange in exchanges}
    for asset, venues in venues_by_asset.items():
        for venue in venues:
            assets_by_venue.setdefault(venue, set()).add(asset)
    # Cold restore and the collector race at startup. Reuse its completed
    # generation instead of decoding the same universe in every view.
    published = _collector_market_snapshot(venue_key, normalized_mode)
    if published is not None:
        return published
    refreshed = _recent_multi_asset_frames(repository, exchanges, "option_chain", assets_by_venue, snapshots_per_asset=1)
    published = _collector_market_snapshot(venue_key, normalized_mode)
    if published is not None:
        return published  # Never replace a newer writer generation with this restore.
    if refreshed.empty and baseline.empty:
        seed = load_chain("BTC", exchanges, "RAW", session_id)
        refreshed = seed.chain
    raw = _merge_market_raw_frames(baseline, refreshed)
    fresh = _frame_venues([refreshed])
    retained = tuple(sorted(set(_frame_venues([baseline])).difference(fresh)))
    del persisted_raw, baseline
    raw_snapshot, aggregated_snapshot = _publish_market_chain_snapshots(
        repository, venue_key, raw, fresh_venues=fresh, retained_venues=retained,
        cache_label="LIVE" if fresh else "RETAINED",
    )
    return aggregated_snapshot if normalized_mode == "AGGREGATED" else raw_snapshot


def load_market_flow_snapshot(
    exchanges: list[str], session_id: str, since: int
) -> tuple[MarketSnapshot, pd.DataFrame]:
    """Return most-recent observed prints mixed across all listed tickers."""
    venue_key = tuple(sorted(exchanges))
    with _market_snapshot_guard:
        cached_chain = _market_snapshot_cache.get((venue_key, "RAW"))
    published = _collector_market_snapshot(venue_key, "RAW")
    if published is not None:
        chain_snapshot = published
    elif cached_chain is not None and monotonic() - cached_chain[0] < _MARKET_SNAPSHOT_CACHE_SECONDS:
        chain_snapshot = cached_chain[1]
    else:
        # Flow is a read model. A cold request must not rebuild the entire
        # multi-venue chain before it can show retained factual prints.
        retained = _unexpired_retained_market_chain(
            _persisted_market_raw_frame(MarketRepository(), venue_key)
        )
        if retained.empty:
            chain_snapshot = load_market_chain_snapshot(exchanges, "RAW", session_id)
        else:
            observed = _frame_venues([retained])
            failed = tuple(sorted(set(venue_key).difference(observed)))
            scope, _, updated_at = _snapshot_delivery(
                "RAW", retained, failures=failed, used_stale_fallback=True, multi_ticker=True,
            )
            chain_snapshot = MarketSnapshot(
                retained.reset_index(drop=True), scope, observed, failed,
                DataState.PARTIAL_HISTORY, updated_at, venue_key, (), observed, failed,
            )
    requested_floor = pd.to_datetime(since, unit="ms", utc=True)

    # One shared mixed feed serves Live Flow, Alerts, Interval Flow and Market
    # Tide.  Keep serving the last real observation while the daemon refreshes
    # venue data; module polling must never rescan the lake synchronously.
    with _market_flow_guard:
        cached = _market_flow_cache.get(venue_key)
    if cached is not None and monotonic() - cached[0] < _MARKET_FLOW_CACHE_SECONDS:
        # The cached frame is immutable after publication.  Avoid a deep copy
        # of as many as 50k trades on every 10/15-second browser poll; filters
        # below create their own view and endpoint transforms are non-mutating.
        trades = _usable_market_trades(cached[1])
        if trades.empty:
            cached = None
        else:
            if "timestamp" in trades:
                timestamps = pd.to_datetime(trades["timestamp"], errors="coerce", utc=True)
                trades = trades.loc[timestamps.ge(requested_floor)]
            return chain_snapshot, trades.reset_index(drop=True)

    repository = MarketRepository()
    persisted = _usable_market_trades(
        repository.latest_frame("derived", "all", "market_trades")
    )
    if not persisted.empty:
        if "exchange" in persisted:
            persisted = persisted.loc[persisted["exchange"].astype(str).str.lower().isin(exchanges)]
        persisted = balanced_recent_trades(
            _deduplicate_trades(persisted),
            _MARKET_FLOW_HOT_ROWS,
            minimum_per_underlying=250,
        )
        _publish_market_flow_cache(venue_key, persisted)
        if "timestamp" in persisted:
            timestamps = pd.to_datetime(persisted["timestamp"], errors="coerce", utc=True)
            persisted = persisted.loc[timestamps.ge(requested_floor)]
        return chain_snapshot, persisted.reset_index(drop=True)

    # Recover a corrupt/missing shared alias from compact per-underlying
    # indexes. This is a bounded local operation (no Internet fan-out) and
    # restores every retained underlying, not just the BTC cold-start seed.
    indexed = _usable_market_trades(
        _indexed_multi_asset_trades(
            repository, exchanges, chain_snapshot.chain, since
        )
    )
    if not indexed.empty:
        indexed = balanced_recent_trades(
            _deduplicate_trades(indexed),
            _MARKET_FLOW_HOT_ROWS,
            minimum_per_underlying=250,
        )
        repository.write_frame("derived", "all", "market_trades", indexed)
        _publish_market_flow_cache(venue_key, indexed)
        timestamps = pd.to_datetime(indexed["timestamp"], errors="coerce", utc=True)
        visible = indexed.loc[timestamps.ge(requested_floor)]
        return chain_snapshot, visible.reset_index(drop=True)

    assets_by_venue: dict[str, set[str]] = {exchange: set() for exchange in exchanges}
    if not chain_snapshot.chain.empty and {"exchange", "underlying"}.issubset(chain_snapshot.chain.columns):
        for exchange, group in chain_snapshot.chain.groupby("exchange"):
            assets_by_venue[str(exchange)] = set(group["underlying"].dropna().astype(str).str.upper())
    # Cold-start fallback is intentionally bounded. One recent provider page
    # per underlying already contains many prints and is enough to paint the
    # first screen; deeper history is materialized asynchronously above.
    trades = _recent_multi_asset_frames(repository, exchanges, "trades", assets_by_venue, snapshots_per_asset=1, file_limit=48)
    if trades.empty:
        try:
            _, trades = load_flow_snapshot("BTC", exchanges, session_id, since=since)
        except RuntimeError:
            trades = pd.DataFrame()
    trades = _usable_market_trades(trades)
    if not trades.empty:
        timestamps = pd.to_datetime(trades.get("timestamp"), errors="coerce", utc=True)
        trades = trades.loc[timestamps.ge(pd.to_datetime(since, unit="ms", utc=True))]
        trades = _deduplicate_trades(trades)
        if "timestamp" in trades:
            trades = trades.sort_values("timestamp", ascending=False).reset_index(drop=True)
        repository.write_frame(
            "derived", "all", "market_trades", trades.head(_MARKET_FLOW_HOT_ROWS)
        )
        _publish_market_flow_cache(
            venue_key, trades.head(_MARKET_FLOW_HOT_ROWS).copy()
        )
    return chain_snapshot, trades


def cached_market_trades(symbol: str, exchanges: list[str]) -> pd.DataFrame:
    """Return recent in-memory prints for chain enrichment without I/O.

    Option Chain must paint immediately. Average/high/low/last statistics are
    therefore attached only from the shared process cache; this helper never
    scans disk and never performs a venue request.
    """
    normalized = tuple(sorted(dict.fromkeys(exchange.lower() for exchange in exchanges)))
    with _market_flow_guard:
        direct = _market_flow_cache.get(normalized)
        candidates = [
            value for key, value in _market_flow_cache.items()
            if set(normalized).issubset(set(key))
        ]
    source = direct[1] if direct is not None else max(candidates, key=lambda item: item[0])[1] if candidates else pd.DataFrame()
    source = _usable_market_trades(source)
    if source.empty:
        return source
    requested_symbol = symbol.upper()
    mask = pd.Series(True, index=source.index) if requested_symbol in {"ALL", "*"} else source["underlying"].astype(str).str.upper().eq(requested_symbol)
    if "exchange" in source:
        mask &= source["exchange"].astype(str).str.lower().isin(normalized)
    return source.loc[mask].copy()
