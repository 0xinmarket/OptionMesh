"""Read-only local API for the independent terminal frontend.

The API intentionally exposes public market view models only. It does not
accept customer exchange credentials or trading instructions.
"""
from __future__ import annotations

import asyncio
import base64
import math
from operator import itemgetter
import re
import numpy as np
import pandas as pd
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from collections import deque
from contextlib import asynccontextmanager, ExitStack
from dataclasses import replace
import hashlib
import logging
from ipaddress import ip_address
import os
from itertools import count
import json
from pathlib import Path
from threading import Event, RLock, Semaphore, Thread
from time import monotonic, perf_counter, sleep
from secrets import compare_digest, token_urlsafe
from time import time
from datetime import date as Date, datetime, timezone
from urllib.parse import urlsplit
from typing import Callable, Literal
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect, WebSocketException, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.concurrency import run_in_threadpool

from app.core import agent_access
from app.core.capabilities import DataState
from app.core.config import CACHE_ROOT, EXPERIMENTAL_EXCHANGES, MARKET_EXCHANGES, PROJECT_ROOT, RUNTIME_PATHS
from app.data.aggregator import aggregation_source_rows
from app.api_models import VolatilityIndexResponse
from app.data.connectors import CONNECTOR_TYPES
from app.data.connectors.manager import CONNECTORS
from app.data.metadata import METADATA
from app.data.repository import MarketRepository
from app.data.schemas import canonical_trade_event_ids, timestamp_ns_series, with_trade_event_ids, expiry_timestamp
from app.services.flow import (
    aggregate_delta_flow,
    attach_observed_side_volumes,
    classify_side,
    delta_flow,
    flow_alert_diagnostics,
    interval_flow,
    overview_flow_buckets,
    repeated_hits,
)
from app.services.collector import MARKET_COLLECTOR
from app.services.gex import calculate_exposures, exposure_matrix, gamma_flip_input, gamma_flip_spot
from app.services.exposure_history import exposure_scope_id, load_exposure_profiles, persist_exposure_profile, previous_profile
from app.services.live_candles import PUBLIC_SPOT_CANDLE_HUB, HubQuotaError
from app.services.live_options import PUBLIC_OPTION_TRADE_HUB
from app.services.option_history import (
    METRIC_SCHEMA_VERSION,
    OI_VOLUME_METHODOLOGY_VERSION,
    history_scope_id,
    load_option_metric_history,
    oi_volume_contributors,
    oi_volume_comparison_cohort,
    option_metric_row,
    persist_option_metric_snapshot,
)
from app.services.service_health import (
    reconcile_source_health_with_transports,
    summarize_service_health,
    summarize_transport_health,
)
from app.services.volatility_index import METHODOLOGY_VERSION, RV_METHODOLOGY_VERSION, build_volatility_index_response
from app.services.volatility_index_history import independent_histories, recorded_raw_vi, replay_vi
from app.services.volatility import volatility_index_calculation, volatility_maturity_frame
from app.services.volatility_history import FIELDS as VOLATILITY_HISTORY_FIELDS, history_payload as volatility_history_payload, schedule_history as schedule_volatility_history, record_collected_history
from app.services.market import (
    _observed_at,
    _snapshot_delivery,
    balanced_recent_trades,
    cached_market_raw_chain,
    cached_market_trades,
    load_chain,
    load_complete_flow_snapshot,
    load_flow_snapshot,
    derive_aggregated_chain_snapshot,
    enrich_flow_trades,
    flow_enrichment_chain,
    load_instrument_catalog,
    load_market_chain_snapshot,
    load_market_flow_snapshot,
    load_public_candles_cache_first,
    load_public_candles,
    load_public_quotes_cached_first,
    local_spot_history,
    refresh_chain_snapshot,
    wait_for_market_refreshes,
)
from app.services.market_models import CandleHistory, MarketSnapshot
from app.services.market_frames import timestamp_coverage
from app.services.view_models import STALE_RETAINED_REASON, attach_trade_price_statistics, canonical_meta, chain_response, market_chain_response, merge_contract_fields, records, screener_delta_coverage, screener_delta_enrichment, snapshot_metadata


_LIVE_VIEW_SECONDS = 120.0
_DELAYED_VIEW_SECONDS = 600.0
_VOLATILITY_INDEX_READ_MODEL_CONTRACT = "independent-history-v6-current-closed-rv"
_OI_REST_BACKFILL_SLOTS = Semaphore(2)  # ponytail: global cap; use per-venue limits if backfill throughput becomes a bottleneck.
_EXPOSURE_TABLE_READ_MODEL_CONTRACT = "exposure-table-v3"
# Leave time for an active journal write followed by the final atomic flush.
_MARKET_SHUTDOWN_TIMEOUT_SECONDS = 90.0
LOG = logging.getLogger(__name__)
# A fresh desktop install must render from the seeded/hot factual tape quickly.
# The complete retained window continues in the background and replaces the
# explicitly-partial first response as soon as it is ready.
_FLOW_WINDOW_SYNC_BUDGET_SECONDS = 1.5
_LIVE_FLOW_PAGE_MAX = 8_000
_flow_window_inflight: dict[str, Future[tuple[object, pd.DataFrame]]] = {}
_FLOW_WINDOW_SCAN_SLOTS = Semaphore(1)  # ponytail: serialize full journals; hot tape remains immediately readable.
_vi_history_guard = RLock()
_vi_archive_slots = Semaphore(1)  # ponytail: one disk replay at a time; parallelize only after IO profiling.
_vi_visible_model: tuple[str, str, Callable[[MarketSnapshot | None], dict], float] | None = None
_vi_pending_snapshot: tuple[str, MarketSnapshot] | None = None
_vi_history_last_started = 0.0
_vi_history_running = False
_CANDLE_INTERVAL_SECONDS = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1_800,
    "1h": 3_600, "2h": 7_200, "4h": 14_400, "6h": 21_600,
    "12h": 43_200, "1d": 86_400, "1w": 604_800,
}


def _submit_flow_window_task(
    symbol: str,
    venues: list[str],
    session_id: str,
    since: int,
) -> Future[tuple[object, pd.DataFrame]]:
    """Run a retained-window scan without keeping the desktop process alive.

    Python's standard ThreadPoolExecutor creates non-daemon workers. A long
    journal scan could therefore keep the sidecar alive after Uvicorn had
    closed its port. The desktop supervisor still owns a hard-stop fallback,
    but this worker must also respect normal interpreter shutdown.
    """
    future: Future[tuple[object, pd.DataFrame]] = Future()

    def run() -> None:
        with _FLOW_WINDOW_SCAN_SLOTS:
            if not future.set_running_or_notify_cancel():
                return
            try:
                future.set_result(
                    load_complete_flow_snapshot(symbol, venues, session_id, since)
                )
            except BaseException as error:
                future.set_exception(error)

    Thread(target=run, name=f"flow-window-{symbol.lower()}", daemon=True).start()
    return future


def _cancel_flow_window_tasks() -> None:
    with _flow_window_cache_guard:
        futures = tuple(_flow_window_inflight.values())
        _flow_window_inflight.clear()
    for future in futures:
        future.cancel()


def _flow_metadata(
    snapshot,
    updated_at: str | None,
    *,
    mode: Literal["RAW", "AGGREGATED"] | None = None,
    record_count: int | None = None,
    complete: bool | None = True,
    missing_reasons: list[str] | tuple[str, ...] = (),
    completeness_scope: str | None = None,
    requested_sources: list[str] | tuple[str, ...] | None = None,
    trade_sources: dict[str, list[str]] | None = None,
) -> dict[str, object]:
    """Expose transport freshness separately from the latest option print.

    A trade-driven chart does not receive a new row when nobody trades.  That
    quiet period must not be presented as an offline/cache state while the
    chain collector is still receiving current venue observations.
    """
    mode = mode or ("AGGREGATED" if str(snapshot.scope).upper().startswith("AGGREGATED") else "RAW")
    multi = " · MULTI-TICKER" if "MULTI-TICKER" in str(snapshot.scope).upper() else ""
    try:
        observed = pd.to_datetime(updated_at, errors="raise", utc=True)
        if observed is None or pd.isna(observed):
            raise ValueError("missing trade timestamp")
        age = max(0.0, (datetime.now(timezone.utc) - observed.to_pydatetime()).total_seconds())
    except (TypeError, ValueError):
        age = float("inf")
    try:
        chain_observed = pd.to_datetime(snapshot.updated_at, errors="raise", utc=True)
        if chain_observed is None or pd.isna(chain_observed):
            raise ValueError("missing chain timestamp")
        feed_age = max(
            0.0,
            (datetime.now(timezone.utc) - chain_observed.to_pydatetime()).total_seconds(),
        )
    except (TypeError, ValueError):
        feed_age = float("inf")
    quiet_live_feed = age > _LIVE_VIEW_SECONDS and feed_age <= _LIVE_VIEW_SECONDS
    if age <= _LIVE_VIEW_SECONDS or quiet_live_feed:
        freshness = "LIVE"
    elif age <= _DELAYED_VIEW_SECONDS:
        freshness = "DELAYED"
    else:
        freshness = "CACHE_FALLBACK"
    if quiet_live_feed:
        quiet_seconds = int(age) if age != float("inf") else 0
        label = f"LIVE FEED · LAST PRINT {quiet_seconds}s AGO"
    else:
        label = freshness.replace("_", " ")
    scope = f"{mode}{multi} · {label}"
    source_contract = trade_sources or {
        "requested": sorted(dict.fromkeys(str(source).lower() for source in requested_sources or snapshot.exchanges)),
        "publishing": [], "retained": [], "failed": [],
    }
    state = getattr(snapshot, "state", DataState.LIVE)
    if trade_sources is not None and record_count:
        # A quote-chain warmup is not the state of an already publishing tape.
        state = (DataState.STALE if freshness == "CACHE_FALLBACK" else
                 DataState.PARTIAL_HISTORY if freshness == "DELAYED" or source_contract["failed"] else
                 DataState.LIVE)
    payload = {
        "scope": scope,
        "venues": source_contract["publishing"] if trade_sources is not None else list(snapshot.exchanges),
        "updated_at": updated_at,
        "freshness": freshness,
        "data_age_seconds": None if age == float("inf") else round(age, 3),
        "feed_age_seconds": None if feed_age == float("inf") else round(feed_age, 3),
        "last_event_at": updated_at,
        "chain_scope": snapshot.scope,
        "chain_updated_at": snapshot.updated_at,
        "meta": canonical_meta(
            state=state,
            scope=scope,
            observed_at=updated_at or getattr(snapshot, "updated_at", None),
            sources=source_contract["publishing"] if trade_sources is not None else getattr(snapshot, "exchanges", ()),
            record_count=record_count,
            complete=complete,
            generation={
                "kind": "flow_window",
                "legacy_state": getattr(getattr(snapshot, "state", None), "value", str(getattr(snapshot, "state", ""))),
                "chain_scope": getattr(snapshot, "scope", ""),
            },
            missing_reasons=missing_reasons,
            completeness_scope=completeness_scope,
            requested_sources=requested_sources,
            source_failures=source_contract["failed"] if trade_sources is not None else getattr(snapshot, "failures", ()),
        ),
    }
    if trade_sources is not None:
        payload["trade_sources"] = source_contract
    return payload


def _flow_view_freshness(payload: dict[str, object]) -> dict[str, object]:
    """Age borrowed flow views without changing facts or publication clocks."""
    views = payload.get("views")
    if isinstance(views, dict):
        return {**payload, "views": {mode: _flow_view_freshness(value) if isinstance(value, dict) else value
                                     for mode, value in views.items()}}
    if "chain_updated_at" not in payload:
        # Market read models reuse the chain's delivery contract. Their saved
        # freshness is not a clock: age it on every read without rewriting facts.
        return _full_chain_view_freshness(payload)
    clocks = _flow_metadata(
        MarketSnapshot(pd.DataFrame(), str(payload.get("chain_scope", "RAW")), (),
                       updated_at=str(payload.get("chain_updated_at") or "")),
        payload.get("updated_at"),
    )
    meta = {**payload.get("meta", {}), "freshness_ms": clocks["meta"]["freshness_ms"],
            "scope": clocks["scope"]}
    if (clocks["freshness"] == "CACHE_FALLBACK" and clocks["data_age_seconds"] is not None
            and meta.get("data_state") in {"READY", "PARTIAL"}):
        meta["data_state"] = "STALE"
    return {**payload, **{field: clocks[field] for field in (
        "scope", "freshness", "data_age_seconds", "feed_age_seconds",
    )}, "meta": meta}


def _flow_trade_sources(
    trades: pd.DataFrame, requested: list[str] | tuple[str, ...], snapshot: MarketSnapshot,
) -> dict[str, list[str]]:
    """Keep requested venues distinct from venues that actually printed."""
    expected = sorted(dict.fromkeys(str(source).lower() for source in requested))
    publishing = sorted(trades.get("exchange", pd.Series(dtype="object")).dropna().astype(str).str.lower().unique())
    if "retained_exchanges" in trades.attrs:
        retained = sorted({str(source).lower() for source in trades.attrs["retained_exchanges"]} & set(publishing))
    elif "fresh_exchanges" in trades.attrs:
        retained = sorted(set(publishing) - {str(source).lower() for source in trades.attrs["fresh_exchanges"]})
    else:
        retained = publishing
    failed = {
        str(failure).split(":", 1)[0].strip().lower()
        for failure in getattr(snapshot, "failures", ())
        if str(failure).split(":", 1)[0].strip().lower() in expected
    }
    return {
        "requested": expected,
        "publishing": publishing,
        "retained": retained,
        "failed": sorted(failed),
    }


def _warm_persisted_market_views() -> None:
    """Hydrate process caches without turning startup into a network request.

    The browser previously paid the first Parquet deserialization while the
    public collector was waking up.  On slower disks that race could delay the
    first Live Flow response by tens of seconds.  Prewarming is deliberately
    conditional: if either compact alias is absent, normal cache-first loading
    remains responsible for recovery and startup never fans out to venues.
    """
    try:
        repository = MarketRepository()
        chain = repository.latest_frame(
            "derived", "all", "market_option_chain_raw"
        )
        trades = repository.latest_frame("derived", "all", "market_trades")
        if chain.empty or trades.empty:
            return
        since = int((time() - 86_400) * 1000)
        load_market_flow_snapshot(list(MARKET_EXCHANGES), "system", since)
    except Exception:
        # Persisted cache corruption must not prevent the local API from
        # starting. The regular request path will expose a bounded error and
        # the collector can replace the affected aliases.
        return


def _shutdown_remaining_seconds(deadline: float) -> float:
    return max(0.0, deadline - perf_counter())


def _run_shutdown_step(name: str, stop: Callable[[], None], deadline: float) -> bool:
    errors: list[Exception] = []

    def run() -> None:
        try:
            stop()
        except Exception as exc:  # pragma: no cover - shutdown resilience
            errors.append(exc)
            LOG.warning("Unable to stop %s during API shutdown: %s", name, exc, exc_info=True)

    thread = Thread(target=run, daemon=True, name=f"shutdown-{name.replace(' ', '-')}")
    thread.start()
    timeout = _shutdown_remaining_seconds(deadline)
    thread.join(timeout=timeout)
    if thread.is_alive():
        LOG.warning(
            "%s did not stop before the API shutdown deadline; continuing shutdown.",
            name,
        )
        return False
    return not errors


def _signal_market_services_stop() -> None:
    """Stop producers immediately, without waiting for HTTP requests or disk."""
    _cancel_flow_window_tasks()
    for name, signal_stop in (("cache retention", MarketRepository.request_retention_stop),
                              ("public option trade hub", PUBLIC_OPTION_TRADE_HUB.request_stop),
                              ("market collector", MARKET_COLLECTOR.request_stop),
                              ("connectors", CONNECTORS.request_stop)):
        try:
            signal_stop()
        except Exception as exc:  # pragma: no cover - shutdown resilience
            LOG.warning("Unable to signal %s shutdown: %s", name, exc, exc_info=True)


def _shutdown_market_services(timeout: float = _MARKET_SHUTDOWN_TIMEOUT_SECONDS) -> None:
    """Stop producers before the final real-time tape persistence."""
    shutdown_timeout = max(0.0, float(timeout))
    deadline = perf_counter() + shutdown_timeout
    _signal_market_services_stop()
    shutdown_steps: tuple[tuple[str, Callable[[], None]], ...] = (
        ("public spot candle hub", PUBLIC_SPOT_CANDLE_HUB.close),
        # Stop socket callbacks before waiting for derived publications. A slow
        # rebuild must not spend the factual tape writer's entire deadline.
        ("connectors", CONNECTORS.close_all),
        # Producers are already signaled and sockets closed. Bound the wait for
        # a derived collector cycle so accepted trades retain their drain budget.
        ("market collector", lambda: MARKET_COLLECTOR.stop(timeout=min(3.0, _shutdown_remaining_seconds(deadline)))),
        (
            "public option trade hub",
            lambda: PUBLIC_OPTION_TRADE_HUB.close(
                timeout=_shutdown_remaining_seconds(deadline)
            ),
        ),
        # The analytical slot is released after accepted RAW/AGG histories are durable.
        ("chain histories", lambda: _run_chain_view_job(lambda: None)),
        ("market background publications", lambda: wait_for_market_refreshes(timeout=_shutdown_remaining_seconds(deadline))),
    )
    failed = []
    for name, stop in shutdown_steps:
        started = perf_counter()
        completed = _run_shutdown_step(name, stop, deadline)
        if completed is False:
            failed.append(name)
        elapsed = perf_counter() - started
        if elapsed >= 1.0:
            LOG.warning("Shutdown phase %s took %.3fs (confirmed=%s)", name, elapsed, completed)
    if failed:
        raise RuntimeError("Shutdown not confirmed: " + ", ".join(failed))


@asynccontextmanager
async def lifespan(_: FastAPI):
    _desktop_shutdown_requested.clear()
    _desktop_shutdown_complete.clear()
    METADATA.initialize()
    MarketRepository.resume_retention()
    CONNECTORS.start()
    # Cache files are registered incrementally when they are written. A full
    # manifest rebuild walks the complete legacy lake (hundreds of thousands
    # of files) and previously competed with the first API requests for CPU,
    # memory and disk. Keep the useful compact-view warmup off the API-ready
    # path so a large factual cache cannot trip Electron's startup timeout.
    MARKET_COLLECTOR.start()
    PUBLIC_OPTION_TRADE_HUB.start()
    _queue_view_maintenance()
    yield
    if not _desktop_shutdown_complete.is_set():
        _shutdown_market_services()


API_REVISION = 18
API_CAPABILITIES = [
    "overview-flow-v1", "cache-first-trades", "canonical-option-units",
    "continuous-public-collector", "persistent-volatility-history",
    "venue-exposure-profile-v1", "exposure-matrix-v1", "delta-flow-panels-v1",
    "instant-cache-render-v1",
    "single-service-frontend-v2",
    "market-field-provenance-v1",
    "realtime-candle-stream-v1",
    "shared-realtime-candle-hub-v1",
    "shared-market-update-stream-v1",
    "market-update-delta-v1",
    "degraded-venue-health-v1",
    "shared-realtime-option-trade-hub-v1",
    "canonical-raw-option-identity-v1",
    "live-flow-cursor-v1",
    "native-trade-sequence-completeness-v1",
    "scoped-analytical-history-v1",
    "repriced-gamma-flip-v1",
    "volatility-index-vi30-v1",
    "desktop-session-secret-v1",
    "desktop-authenticated-shutdown-v1",
]

_SESSION_TTL_SECONDS = 6 * 60 * 60
_MAX_ISSUED_SESSIONS = 128
_sessions_guard = RLock()
_issued_sessions: dict[str, float] = {}

_DEFAULT_DEV_ORIGINS = ("http://127.0.0.1:5174", "http://localhost:5174")
_WS_APPLICATION_PROTOCOL = "optionmesh.v1"
_WS_SESSION_PROTOCOL_PREFIX = "optionmesh.session."
_WS_DESKTOP_PROTOCOL_PREFIX = "optionmesh.desktop."
_DESKTOP_SECRET_HEADER = "X-OptionMesh-Desktop-Secret"
_DESKTOP_SECRET = os.environ.get("OPTIONMESH_DESKTOP_SECRET", "").strip()
_desktop_shutdown_requested = Event()
_desktop_shutdown_complete = Event()
_desktop_shutdown_guard = RLock()
_MARKET_UPDATE_WS_LIMIT = 12
_market_update_ws_guard = RLock()
_market_update_ws_active = 0


def _normalize_origin(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def _host_from_netloc(value: str | None) -> str | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if "@" in raw:
        raw = raw.rsplit("@", 1)[-1]
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end] if end > 1 else None
    if raw.count(":") == 1:
        host, port = raw.rsplit(":", 1)
        if port.isdigit():
            return host or None
    return raw or None


def _is_loopback_host(value: str | None) -> bool:
    host = _host_from_netloc(value)
    if host == "localhost":
        return True
    if host is None:
        return False
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _request_local_host_allowed(request) -> bool:
    host = request.headers.get("host") or getattr(request.url, "netloc", None)
    return _is_loopback_host(host)


def _websocket_local_host_allowed(socket: WebSocket) -> bool:
    host = socket.headers.get("host") or getattr(socket.url, "netloc", None)
    return _is_loopback_host(host)


def _configured_dev_origins() -> list[str]:
    configured = os.environ.get("OPTIONS_CRYPTO_DEV_ORIGINS") or os.environ.get("OPTIONS_CRYPTO_DEV_ORIGIN")
    values = configured.split(",") if configured else list(_DEFAULT_DEV_ORIGINS)
    origins = [_normalize_origin(value) for value in values]
    return [origin for origin in dict.fromkeys(origins) if origin]


def _same_origin_for_websocket(socket: WebSocket) -> str:
    scheme = "https" if socket.url.scheme == "wss" else "http"
    return f"{scheme}://{socket.url.netloc}".lower()


def _same_origin_for_request(request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}".lower()


def _http_browser_context_allowed(request) -> bool:
    if not str(request.url.path).startswith("/api/"):
        return True
    if not _request_local_host_allowed(request):
        return False
    fetch_site = str(request.headers.get("sec-fetch-site") or "").strip().lower()
    if fetch_site == "cross-site":
        return False
    raw_origin = request.headers.get("origin")
    if raw_origin is None:
        return True
    origin = _normalize_origin(raw_origin)
    if origin is None:
        return False
    return origin in {*_configured_dev_origins(), _same_origin_for_request(request)}


def _websocket_origin_allowed(socket: WebSocket) -> bool:
    if not _websocket_local_host_allowed(socket):
        return False
    raw_origin = socket.headers.get("origin")
    if raw_origin is None:
        # Non-browser local clients do not send Origin. They still need an
        # issued session id before subscribing to the local event bus.
        return True
    origin = _normalize_origin(raw_origin)
    if origin is None:
        return False
    return origin in {*_configured_dev_origins(), _same_origin_for_websocket(socket)}


def _websocket_protocol_session(socket: WebSocket) -> str | None:
    requested = [
        value.strip()
        for value in str(socket.headers.get("sec-websocket-protocol") or "").split(",")
        if value.strip()
    ]
    if _WS_APPLICATION_PROTOCOL not in requested:
        return None
    for value in requested:
        if value.startswith(_WS_SESSION_PROTOCOL_PREFIX):
            return value.removeprefix(_WS_SESSION_PROTOCOL_PREFIX)
    return None


def _websocket_protocol_desktop_secret(socket: WebSocket) -> str | None:
    for value in str(socket.headers.get("sec-websocket-protocol") or "").split(","):
        protocol = value.strip()
        if protocol.startswith(_WS_DESKTOP_PROTOCOL_PREFIX):
            return protocol.removeprefix(_WS_DESKTOP_PROTOCOL_PREFIX)
    return None


def _desktop_auth_enabled() -> bool:
    return bool(_DESKTOP_SECRET)



def _valid_desktop_secret(value: str | None) -> bool:
    return bool(_DESKTOP_SECRET) and bool(value) and compare_digest(_DESKTOP_SECRET, str(value))


def _header_value(headers, name: str) -> str | None:
    return headers.get(name) or headers.get(name.lower())


def _request_desktop_secret(request) -> str | None:
    return _header_value(request.headers, _DESKTOP_SECRET_HEADER)


def _websocket_desktop_secret(socket: WebSocket) -> str | None:
    return _header_value(socket.headers, _DESKTOP_SECRET_HEADER) or _websocket_protocol_desktop_secret(socket)


def _require_desktop_capability(value: str | None) -> None:
    if not _desktop_auth_enabled():
        raise HTTPException(status_code=404, detail="Desktop control API is not enabled.")
    if not _valid_desktop_secret(value):
        raise HTTPException(status_code=401, detail="Desktop capability is required.")


def _valid_session_shape(value: object) -> bool:
    if not isinstance(value, str) or not 24 <= len(value) <= 256:
        return False
    return all(character.isascii() and (character.isalnum() or character in {"-", "_"}) for character in value)


def _prune_expired_sessions(now: float) -> None:
    expired = [token for token, expires_at in _issued_sessions.items() if expires_at <= now]
    for token in expired:
        _issued_sessions.pop(token, None)


def _evict_sessions_for_capacity() -> None:
    while len(_issued_sessions) >= _MAX_ISSUED_SESSIONS:
        oldest = min(_issued_sessions, key=_issued_sessions.get)
        _issued_sessions.pop(oldest, None)


def _find_issued_session(value: str | None, *, refresh: bool) -> str | None:
    if not _valid_session_shape(value):
        return None
    now = time()
    with _sessions_guard:
        _prune_expired_sessions(now)
        for token in _issued_sessions:
            if compare_digest(token, value):
                if refresh:
                    _issued_sessions[token] = now + _SESSION_TTL_SECONDS
                return token
    return None


def _issue_session() -> str:
    now = time()
    token = token_urlsafe(32)
    with _sessions_guard:
        _prune_expired_sessions(now)
        _evict_sessions_for_capacity()
        _issued_sessions[token] = now + _SESSION_TTL_SECONDS
    return token


def _market_update_stats() -> dict[str, object]:
    with _market_update_ws_guard:
        return {"active_connections": _market_update_ws_active, "max_connections": _MARKET_UPDATE_WS_LIMIT}


def _acquire_market_update_stream() -> None:
    global _market_update_ws_active
    with _market_update_ws_guard:
        if _market_update_ws_active >= _MARKET_UPDATE_WS_LIMIT:
            raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="market update stream quota exceeded")
        _market_update_ws_active += 1


def _release_market_update_stream() -> None:
    global _market_update_ws_active
    with _market_update_ws_guard:
        _market_update_ws_active = max(0, _market_update_ws_active - 1)


app = FastAPI(title="Options Crypto Terminal API", version="1.1.0", docs_url="/docs", redoc_url=None, lifespan=lifespan)
# The terminal mostly serves large numeric JSON snapshots over localhost.
# Level 1 cuts response CPU substantially while retaining most of the transfer
# reduction; higher levels delayed first paint without a meaningful LAN gain.
app.add_middleware(GZipMiddleware, minimum_size=1_000, compresslevel=1)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_configured_dev_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Terminal-Session", _DESKTOP_SECRET_HEADER],
)

_request_sequence = count(1)
_request_activity_guard = RLock()
_active_requests: dict[int, tuple[str, float]] = {}
_recent_requests: deque[tuple[str, float]] = deque(maxlen=40)


def _request_diagnostics() -> dict[str, object]:
    now = perf_counter()
    with _request_activity_guard:
        active = [
            {"path": path, "elapsed_ms": round((now - started) * 1_000.0, 2)}
            for path, started in _active_requests.values()
        ]
        recent = [{"path": path, "elapsed_ms": round(elapsed_ms, 2)} for path, elapsed_ms in _recent_requests]
    return {"active": active, "recent": recent}


@app.middleware("http")
async def request_timing(request, call_next):
    """Expose local processing latency without leaking request parameters."""
    started = perf_counter()
    request_id = next(_request_sequence)
    with _request_activity_guard:
        _active_requests[request_id] = (request.url.path, started)
    try:
        if not _http_browser_context_allowed(request):
            return JSONResponse(
                {"detail": "Browser origin is not allowed for the local terminal API."},
                status_code=403,
            )
        agent_receipt = None
        if request.url.path.startswith("/api/") and _desktop_auth_enabled() and not _valid_desktop_secret(_request_desktop_secret(request)):
            target = request.scope["raw_path"]
            query = request.scope["query_string"]
            agent_receipt = agent_access.authorize(
                getattr(app.state, "agent_read_key", None), request.method, request.url.path,
                target + b"?" + query if query else target, request.headers.get(agent_access.HEADER, ""),
            )
            if agent_receipt is None:
                return JSONResponse(
                    {"detail": "Desktop capability is required for the packaged local API."},
                    status_code=401,
                )
        if request.url.path.startswith("/api/") and request.url.path not in {
            "/api/health", "/api/v1/health",
        }:
            MARKET_COLLECTOR.note_foreground_activity()
        try:
            response = await call_next(request)
        except Exception:
            if agent_receipt is None:
                raise
            LOG.exception("Local agent market read failed")
            response = JSONResponse({"detail": "Market read failed."}, status_code=500)
        if agent_receipt is not None:
            response.headers[agent_access.RECEIPT] = agent_receipt
    finally:
        elapsed_ms = (perf_counter() - started) * 1_000.0
        with _request_activity_guard:
            _active_requests.pop(request_id, None)
            _recent_requests.append((request.url.path, elapsed_ms))
    if response.headers.get("content-type", "").startswith("application/json"):
        response.headers["Content-Type"] = "application/json; charset=utf-8"
    response.headers["Server-Timing"] = f'app;dur={elapsed_ms:.2f}'
    response.headers["X-Options-Crypto-API-Revision"] = str(API_REVISION)
    return response


_chain_view_guard = RLock()
_chain_view_locks: dict[str, RLock] = {}
_chain_view_refreshing: set[str] = set()
_chain_source_checked_at: dict[str, float] = {}
_chain_source_pending: dict[str, tuple] = {}
_chain_source_inflight: dict[str, Future[dict[str, object]]] = {}
_chain_build_slots = Semaphore(1)
_CHAIN_SOURCE_SYNC_BUDGET_SECONDS = 0.5
_CHAIN_VIEW_ROOT = CACHE_ROOT / "runtime" / "views"
_CHAIN_VIEW_SCHEMA_VERSION = f"22-forward-settlement-separation-{METRIC_SCHEMA_VERSION}"
_CHAIN_VIEW_FRESHNESS_FIELDS = {"updated_at", "data_age_seconds", "freshness", "sync_state", "scope",
                                "missing_reasons", "completeness", "meta", "_chain_view_schema_version"}
_CHAIN_VOLATILITY_CONTEXT_FIELDS = {"symbol", "history_scope_id", "generation_id", "metric_history",
                                    "requested_venues", "venues", "updating"}
_READ_MODEL_ROOT = _CHAIN_VIEW_ROOT
_READ_MODEL_SCHEMA_VERSION = 4
_READ_MODEL_MAX_ENTRIES = 32
_read_model_guard = RLock()
_read_model_memory: dict[str, tuple[float, dict[str, object]]] = {}
_read_model_inflight: dict[str, Event] = {}
_read_model_locks: dict[str, RLock] = {}
_read_model_publication_sequence = 0
_read_model_publication_name = ""
_read_model_publication_metadata: dict[str, object] = {}
_VIEW_DISK_MAX_FILES = 256
_VIEW_DISK_MAX_BYTES = 512 * 1024**2
_view_maintenance_guard = RLock()
_view_maintenance_running = False
_view_maintenance_started = float("-inf")


def _prune_persisted_views() -> int:
    """Evict oldest recalculable views, never market facts or active writers."""
    root = _CHAIN_VIEW_ROOT
    if not root.exists() or root.is_symlink():
        return 0
    families: dict[str, list[tuple[Path, int, int]]] = {}
    for path in root.glob("*.json"):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
        except OSError:
            continue
        name = path.stem
        family = name.removesuffix(".wire").removesuffix("-volatility").removesuffix("-compact") if name.startswith("chain-") else name
        families.setdefault(family, []).append((path, stat.st_mtime_ns, stat.st_size))
    count = sum(len(files) for files in families.values())
    size = sum(item[2] for files in families.values() for item in files)
    removed = 0
    for family, files in sorted(families.items(), key=lambda item: (max(file[1] for file in item[1]), item[0])):
        if count <= _VIEW_DISK_MAX_FILES and size <= _VIEW_DISK_MAX_BYTES:
            break
        if family.startswith("chain-"):
            key = family.removeprefix("chain-")
            keys = [key, f"{key}-volatility", f"{key}-compact"]
            locks = [_chain_view_lock(value) for value in [*keys, *(f"{value}-writer" for value in keys)]]
        else:
            key = family
            locks = [_read_model_lock(key)]
        with ExitStack() as held:
            for lock in locks:
                if not lock.acquire(blocking=False):
                    break
                held.callback(lock.release)
            else:
                with _chain_view_guard, _read_model_guard:
                    busy = key in _chain_view_refreshing or key in _read_model_inflight
                if busy:
                    continue
                try:
                    # Publication after enumeration invalidates this entire family.
                    if any((path.stat().st_mtime_ns, path.stat().st_size) != (stamp, bytes_) for path, stamp, bytes_ in files):
                        continue
                    for path, _, bytes_ in files:
                        path.unlink()
                        count -= 1
                        size -= bytes_
                        removed += 1
                except OSError:
                    # Windows sharing violations leave the remaining views for
                    # the next bounded pass; their readers already tolerate misses.
                    continue
    if count > _VIEW_DISK_MAX_FILES or size > _VIEW_DISK_MAX_BYTES:
        LOG.warning("View cache pruning deferred: %s files, %s bytes; active or locked views retained", count, size)
    return removed


def _queue_view_maintenance() -> None:
    global _view_maintenance_running, _view_maintenance_started
    with _view_maintenance_guard:
        if _view_maintenance_running or monotonic() - _view_maintenance_started < 60:
            return
        _view_maintenance_running = True
        _view_maintenance_started = monotonic()

    def run() -> None:
        global _view_maintenance_running
        try:
            _prune_persisted_views()
        except Exception:
            LOG.exception("View cache maintenance failed; snapshots retained")
        finally:
            with _view_maintenance_guard:
                _view_maintenance_running = False

    # ponytail: one short daemon pass per minute, no extra executor or API wait.
    Thread(target=run, name="view-cache-maintenance", daemon=True).start()


def _mark_read_model_publication(name: str, payload: dict[str, object] | None = None) -> None:
    global _read_model_publication_sequence, _read_model_publication_name, _read_model_publication_metadata
    with _read_model_guard:
        _read_model_publication_sequence += 1
        _read_model_publication_name = name
        _read_model_publication_metadata = {**_read_model_publication_context(payload or {}),
                                            "view": name, "sequence": _read_model_publication_sequence,
                                            "published_at": datetime.now(timezone.utc).isoformat()}


def _read_model_publication() -> tuple[int, str]:
    with _read_model_guard:
        return _read_model_publication_sequence, _read_model_publication_name


def _read_model_publication_context(payload: dict[str, object]) -> dict[str, object]:
    # Keep identifiers only, not another reference to a large response.
    return {key: list(value) if isinstance(value, list) else value
            for key in ("generation_id", "symbol", "scope", "requested_venues", "updated_at")
            if (value := payload.get(key)) is not None}

# View-model cache shared by modules backed by the same factual market
# snapshots. It avoids repeating multi-megabyte pandas joins and JSON shaping
# when the user moves between Screener/OI or Flow/Alerts/Interval. Entries are
# immutable JSON-compatible objects and deliberately short-lived.
_view_cache_guard = RLock()
_view_cache: dict[str, tuple[float, dict[str, object]]] = {}
_VIEW_CACHE_MAX_ENTRIES = 24
_VIEW_CACHE_MAX_AGE_SECONDS = 5 * 60.0
_flow_window_cache_guard = RLock()
_flow_window_cache: dict[str, tuple[float, object, pd.DataFrame]] = {}
_FLOW_WINDOW_CACHE_SECONDS = 120.0


def _prune_view_cache(now: float) -> None:
    """Bound large tabular view models in memory.

    A flow response can contain thousands of dictionaries.  Keeping every
    symbol/filter permutation forever made a long browsing session consume
    several gigabytes and eventually starved otherwise trivial health calls.
    """
    expired = [key for key, (observed_at, _) in _view_cache.items() if now - observed_at > _VIEW_CACHE_MAX_AGE_SECONDS]
    for key in expired:
        _view_cache.pop(key, None)
    while len(_view_cache) >= _VIEW_CACHE_MAX_ENTRIES:
        oldest = min(_view_cache, key=lambda key: _view_cache[key][0])
        _view_cache.pop(oldest, None)


def _view_cache_get(key: str, lifetime_seconds: float) -> dict[str, object] | None:
    with _view_cache_guard:
        cached = _view_cache.get(key)
        if cached is None or time() - cached[0] > lifetime_seconds:
            return None
        # Cached view models are immutable after publication.  Returning the
        # stored object avoids copying multi-megabyte lists on every poll.
        return cached[1]


def _view_cache_put(key: str, payload: dict[str, object]) -> dict[str, object]:
    with _view_cache_guard:
        now = time()
        _prune_view_cache(now)
        _view_cache[key] = (now, payload)
    return payload


def _flow_window_cache_get(key: str) -> tuple[object, pd.DataFrame, bool] | None:
    """Borrow an immutable publication; the loader owns each returned response."""
    with _flow_window_cache_guard:
        cached = _flow_window_cache.get(key)
        if cached is None:
            return None
        observed_at, snapshot, trades = cached
        stale = time() - observed_at > _FLOW_WINDOW_CACHE_SECONDS
        return snapshot, trades, stale


def _flow_window_cache_put(key: str, snapshot: object, trades: pd.DataFrame) -> tuple[object, pd.DataFrame]:
    with _flow_window_cache_guard:
        _flow_window_cache[key] = (time(), snapshot, trades.copy())
        while len(_flow_window_cache) > 8:
            oldest = min(_flow_window_cache, key=lambda item: _flow_window_cache[item][0])
            _flow_window_cache.pop(oldest, None)
    return snapshot, trades


def _flow_window_complete_loaded(key: str, future: Future[tuple[object, pd.DataFrame]]) -> None:
    try:
        snapshot, trades = future.result()
    except Exception:
        with _flow_window_cache_guard:
            if _flow_window_inflight.get(key) is future:
                _flow_window_inflight.pop(key, None)
        return
    with _flow_window_cache_guard:
        if _flow_window_inflight.get(key) is not future:
            return
        try:
            _flow_window_cache_put(key, snapshot, trades)
        finally:
            _flow_window_inflight.pop(key, None)
    _mark_read_model_publication("flow-history")


def _flow_window_future(
    cache_key: str,
    symbol: str,
    venues: list[str],
    session_id: str,
    since: int,
) -> Future[tuple[object, pd.DataFrame]]:
    with _flow_window_cache_guard:
        future = _flow_window_inflight.get(cache_key)
        if future is None:
            # A publication can complete between the reader's miss and submission.
            cached = _flow_window_cache.get(cache_key)
            if cached is not None and time() - cached[0] <= _FLOW_WINDOW_CACHE_SECONDS:
                future = Future()
                future.set_result((cached[1], cached[2]))
                return future
            future = _submit_flow_window_task(symbol, venues, session_id, since)
            _flow_window_inflight[cache_key] = future
            future.add_done_callback(
                lambda completed, key=cache_key: _flow_window_complete_loaded(key, completed)
            )
    return future


def _merge_cached_flow_hot(
    cached: pd.DataFrame, symbol: str, venues: list[str]
) -> pd.DataFrame:
    """Return an owned journal over the immutable cache and newest hot prints."""

    attributes = dict(cached.attrs)
    hot = cached_market_trades(symbol, venues)
    if hot.empty:
        return cached.copy()
    combined = pd.concat(
        [cached.dropna(axis=1, how="all"), hot.dropna(axis=1, how="all")],
        ignore_index=True,
    )
    # concat owns this journal; identity and index updates need no second copy.
    combined["event_id"] = canonical_trade_event_ids(combined)
    combined.drop_duplicates("event_id", keep="last", inplace=True)
    combined.reset_index(drop=True, inplace=True)
    combined.attrs.update(attributes)
    return combined


def _mark_flow_window_refreshing(trades: pd.DataFrame) -> pd.DataFrame:
    """Mark the loader's owned response, never the cached publication."""
    result = trades
    read_errors = tuple(
        dict.fromkeys((*result.attrs.get("read_errors", ()), "complete_flow_snapshot_refreshing"))
    )
    result.attrs.update({
        "window_complete": False,
        "read_errors": read_errors,
        "completeness_scope": "stale_retained_event_journal_plus_hot_tape",
    })
    return result


def _hot_live_flow_window(symbol: str, venues: list[str], since: int) -> tuple[MarketSnapshot, pd.DataFrame]:
    repository = MarketRepository()
    chain = pd.DataFrame()
    try:
        chain = repository.latest_frame("derived", "all", "market_option_chain_raw")
        if not chain.empty and "exchange" in chain:
            venue_values = chain["exchange"].astype(str).str.lower()
            chain = chain.loc[venue_values.isin(venues)].copy()
    except OSError:
        chain = pd.DataFrame()
    try:
        retained = repository.latest_frame("derived", "all", "market_trades")
    except OSError:
        retained = pd.DataFrame()
    if not retained.empty:
        if symbol.upper() != "ALL" and "underlying" in retained:
            retained = retained.loc[retained["underlying"].astype(str).str.upper().eq(symbol.upper())]
        if "exchange" in retained:
            retained = retained.loc[retained["exchange"].astype(str).str.lower().isin(venues)]
        retained = balanced_recent_trades(retained, 10_000, minimum_per_underlying=250)
    trades = _merge_cached_flow_hot(retained, symbol, venues)
    if not trades.empty and "timestamp" in trades:
        timestamps = pd.to_datetime(trades["timestamp"], errors="coerce", utc=True)
        trades = trades.loc[timestamps.ge(pd.to_datetime(since, unit="ms", utc=True))].copy()
    trades.attrs.update({
        "window_complete": False,
        "read_errors": ("complete_flow_snapshot_pending",),
        "partitions_read": 0,
        "completeness_scope": "hot_tape_partial_fallback",
    })
    observed = pd.to_datetime(chain.get("timestamp"), errors="coerce", utc=True).dropna() if not chain.empty else pd.Series(dtype="datetime64[ns, UTC]")
    updated_at = observed.max().isoformat() if not observed.empty else datetime.now(timezone.utc).isoformat()
    return MarketSnapshot(
        chain.reset_index(drop=True),
        "RAW · MULTI-TICKER · HOT TAPE PARTIAL",
        tuple(venues),
        ("complete_flow_snapshot_pending",),
        DataState.PARTIAL_HISTORY,
        updated_at,
    ), trades.reset_index(drop=True)


def _enriched_flow_window(
    snapshot: MarketSnapshot, trades: pd.DataFrame, venues: list[str], *, copy: bool = True,
) -> tuple[MarketSnapshot, pd.DataFrame]:
    """Use the newest RAW chain; copy=False requires an owned response journal."""
    current_chain = cached_market_raw_chain(venues)
    if current_chain and current_chain.published_at > snapshot.published_at:
        snapshot = current_chain
    chain = flow_enrichment_chain(snapshot.chain, venues, trades)
    if chain is not snapshot.chain:
        snapshot = replace(snapshot, chain=chain)
    attributes = dict(trades.attrs)
    enriched = enrich_flow_trades(trades, snapshot.chain, copy=copy)
    enriched.attrs.update(attributes)
    return snapshot, enriched


def _load_live_flow_window(
    symbol: str,
    venues: list[str],
    session_id: str,
    days: int,
    since: int,
    refresh_enrichment: bool = True,
    columns: tuple[str, ...] | None = None,
):
    """Return an owned journal, optionally projected for non-enriching readers."""
    cache_key = _view_identity("live-flow-window", symbol, venues, days)
    cached = _flow_window_cache_get(cache_key)
    if cached is not None:
        snapshot, trades, stale = cached
        if stale:
            _flow_window_future(cache_key, symbol, venues, session_id, since)
        if refresh_enrichment:
            snapshot, trades = _enriched_flow_window(
                snapshot, _merge_cached_flow_hot(trades, symbol, venues), venues, copy=False,
            )
        else:
            trades = trades.copy() if columns is None else trades.loc[:, trades.columns.isin(columns)].copy()
        if stale:
            trades = _mark_flow_window_refreshing(trades)
        return snapshot, trades
    future = _flow_window_future(cache_key, symbol, venues, session_id, since)
    try:
        snapshot, trades = future.result(timeout=_FLOW_WINDOW_SYNC_BUDGET_SECONDS)
    except FutureTimeout:
        snapshot, trades = _hot_live_flow_window(symbol, venues, since)
        snapshot, trades = _enriched_flow_window(snapshot, trades, venues, copy=False)
        if not refresh_enrichment and columns is not None:
            trades = trades.loc[:, trades.columns.isin(columns)].copy()
        return snapshot, trades
    # The callback publishes once; each reader still owns its response.
    if refresh_enrichment:
        return _enriched_flow_window(snapshot, trades, venues)
    return snapshot, trades.copy() if columns is None else trades.loc[:, trades.columns.isin(columns)].copy()


def _read_model_key(name: str, *parts: object) -> str:
    identity = "|".join((name, *(str(part) for part in parts)))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    safe_name = "".join(character if character.isalnum() or character in {"-", "_"} else "-" for character in name.lower())
    return f"{safe_name}-{digest}"


def _read_model_path(key: str) -> Path:
    return _READ_MODEL_ROOT / f"{key}.json"


def _read_model_lock(key: str) -> RLock:
    with _read_model_guard:
        return _read_model_locks.setdefault(key, RLock())


def _replace_snapshot(temporary: Path, target: Path) -> bool:
    from app.data.file_lock import replace_snapshot
    return replace_snapshot(temporary, target)


def _read_model_memory_put(key: str, stored_at: float, payload: dict[str, object]) -> None:
    with _read_model_guard:
        _read_model_memory[key] = (stored_at, payload)
        while len(_read_model_memory) > _READ_MODEL_MAX_ENTRIES:
            oldest = min(_read_model_memory, key=lambda candidate: _read_model_memory[candidate][0])
            _read_model_memory.pop(oldest, None)


def _read_model_from_memory(key: str) -> tuple[float, dict[str, object]] | None:
    with _read_model_guard:
        return _read_model_memory.get(key)


def _read_model_from_disk(key: str) -> tuple[float, dict[str, object]] | None:
    with _read_model_lock(key):
        try:
            envelope = json.loads(_read_model_path(key).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
    if not isinstance(envelope, dict):
        return None
    metadata = envelope.get("read_model")
    payload = envelope.get("payload")
    if not isinstance(metadata, dict) or not isinstance(payload, dict):
        return None
    if metadata.get("schema_version") != _READ_MODEL_SCHEMA_VERSION:
        return None
    try:
        stored_at = float(metadata.get("stored_at"))
    except (TypeError, ValueError):
        return None
    _read_model_memory_put(key, stored_at, payload)
    return stored_at, payload


def _write_read_model(key: str, name: str, payload: dict[str, object], stored_at: float | None = None) -> None:
    observed_at = time() if stored_at is None else stored_at
    envelope = {
        "read_model": {
            "schema_version": _READ_MODEL_SCHEMA_VERSION,
            "name": name,
            "key": key,
            "stored_at": observed_at,
        },
        "payload": payload,
    }
    with _read_model_lock(key):
        _READ_MODEL_ROOT.mkdir(parents=True, exist_ok=True)
        target = _read_model_path(key)
        temporary = target.with_suffix(f".{uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(envelope, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
            if not _replace_snapshot(temporary, target):
                raise OSError("Could not publish the read model; previous view retained")
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    _read_model_memory_put(key, observed_at, payload)
    _queue_view_maintenance()


def _read_model_snapshot(key: str) -> tuple[float, dict[str, object]] | None:
    return _read_model_from_memory(key) or _read_model_from_disk(key)


def _begin_read_model_flight(key: str) -> tuple[bool, Event]:
    with _read_model_guard:
        event = _read_model_inflight.get(key)
        if event is not None:
            return False, event
        event = Event()
        _read_model_inflight[key] = event
        return True, event


def _finish_read_model_flight(key: str, event: Event) -> None:
    with _read_model_guard:
        if _read_model_inflight.get(key) is event:
            _read_model_inflight.pop(key, None)
        event.set()


def _merge_partial_flow_payload(
    name: str, baseline: dict[str, object] | None, candidate: dict[str, object],
) -> dict[str, object]:
    """Retain factual windows on failure; allow newer, explicitly partial live pages."""
    if name == "market-chain" and baseline and (baseline.get("records") or baseline.get("ticker_summaries")) and not (candidate.get("records") or candidate.get("ticker_summaries")) and (
        candidate.get("_market_chain_error") or candidate.get("state") in {"SYNCHRONIZING", "PARTIAL_HISTORY"}
    ):
        return baseline
    if name == "exposure-table":
        return _merge_exposure_table_payload(baseline, candidate)
    if name == "volatility-index" and baseline is not None:
        baseline_current = baseline.get("current")
        candidate_current = candidate.get("current")
        old_clock = pd.to_datetime(baseline.get("timestamp"), utc=True, errors="coerce")
        new_clock = pd.to_datetime(candidate.get("timestamp"), utc=True, errors="coerce")
        if (
            isinstance(baseline_current, dict)
            and baseline_current.get("vi") is not None
            and (not isinstance(candidate_current, dict) or candidate_current.get("vi") is None
                 or (pd.notna(old_clock) and pd.notna(new_clock) and new_clock < old_clock))
        ):
            # The market clock stays on its last valid generation, but a
            # separately imported historical batch may still advance.
            candidate = {**baseline, "current_error": bool(candidate.get("current_error")),
                         "updating": bool(candidate.get("updating")),
                         **({"historical": candidate["historical"]} if isinstance(candidate.get("historical"), dict) else {})}
        old_history, new_history = baseline.get("historical"), candidate.get("historical")
        if (isinstance(old_history, dict) and isinstance(new_history, dict)
                and old_history.get("scope") == new_history.get("scope")
                and old_history.get("method") == new_history.get("method")
                and baseline.get("history_scope_id") == candidate.get("history_scope_id")
                and new_history.get("replay_state") != "UNAVAILABLE"):
            observed_now = pd.Timestamp.now(tz="UTC")
            cutoff = observed_now - pd.Timedelta(days=365)
            if new_history.get("scope", "recorded") == "recorded":
                # A sliding RV input drops its oldest bar, not the new VI facts.
                # Retain compatible facts per series instead of freezing every
                # series whenever one old timestamp is outside the new window.
                series = {}
                for field in dict.fromkeys((*old_history.get("series", {}), *new_history.get("series", {}))):
                    points = {point["timestamp"]: point for point in old_history.get("series", {}).get(field, [])}
                    points.update({point["timestamp"]: point for point in new_history.get("series", {}).get(field, [])})
                    times = pd.to_datetime(list(points), utc=True, errors="coerce", format="mixed")
                    series[field] = sorted((points[stamp] for stamp, valid in zip(points, (times >= cutoff) & (times <= observed_now)) if valid), key=lambda point: point["timestamp"])
                coverage = {field: {"rows": len(points), "from": points[0]["timestamp"] if points else None,
                                    "to": points[-1]["timestamp"] if points else None} for field, points in series.items()}
                return {**candidate, "historical": {**new_history, "series": series, "coverage": coverage}}
            for field in ("vi", "rv", "drift"):
                old_times = {p["timestamp"] for p in old_history.get("series", {}).get(field, []) if pd.Timestamp(p["timestamp"]) >= cutoff}
                new_times = {p["timestamp"] for p in new_history.get("series", {}).get(field, [])}
                if not old_times.issubset(new_times):
                    candidate = {**candidate, "historical": {**old_history, "progress": new_history.get("progress", {})}}
                    break
    if baseline is None or name not in {"flow-alerts", "live-flow", "interval-flow", "overview-flow"}:
        return candidate
    meta = candidate.get("meta")
    completeness = meta.get("completeness") if isinstance(meta, dict) else None
    if not isinstance(completeness, dict) or completeness.get("complete") is not False:
        return candidate
    if completeness.get("scope") == "stale_retained_event_journal_plus_hot_tape":
        return candidate
    if (name == "live-flow" and completeness.get("scope") == "hot_tape_partial_fallback"
            and candidate.get("trades")):
        observed = pd.to_datetime(candidate.get("updated_at"), errors="coerce", utc=True)
        previous = pd.to_datetime(baseline.get("updated_at"), errors="coerce", utc=True)
        if pd.notna(observed) and (pd.isna(previous) or observed > previous):
            # A cursor page may advance while the full totals remain explicitly partial.
            return candidate
    field = next((key for key in ("alerts", "trades", "rows", "records") if isinstance(candidate.get(key), list)), None)
    baseline_meta = baseline.get("meta")
    baseline_completeness = baseline_meta.get("completeness") if isinstance(baseline_meta, dict) else None
    if (
        field is None
        or not isinstance(baseline.get(field), list)
        or not baseline[field]
        or not isinstance(baseline_completeness, dict)
        or baseline_completeness.get("complete") is not True
    ):
        return candidate
    return baseline


def _refresh_read_model(
    key: str,
    name: str,
    builder: Callable[[], dict[str, object]],
    is_usable_payload: Callable[[dict[str, object]], bool],
    event: Event,
    slots: Semaphore | None = None,
) -> None:
    published = False
    try:
        if CONNECTORS.stopping:
            return
        existing = _read_model_snapshot(key)
        payload = _merge_partial_flow_payload(name, existing[1] if existing else None, builder())
        if CONNECTORS.stopping:
            return
        if existing is not None and payload is existing[1]:
            return  # Retaining an unchanged snapshot is not a new publication.
        if is_usable_payload(payload):
            _write_read_model(key, name, payload)
            published = True
    except Exception:
        LOG.warning("Read model refresh failed: %s", name, exc_info=True)
    finally:
        _finish_read_model_flight(key, event)
        if slots is not None:
            slots.release()
    if published and not CONNECTORS.stopping:
        # Readers awakened by this event must see the completed flight.
        _mark_read_model_publication(name, payload)
    if name == "volatility-index":
        _drain_visible_vi()


def _schedule_read_model_refresh(
    key: str,
    name: str,
    builder: Callable[[], dict[str, object]],
    is_usable_payload: Callable[[dict[str, object]], bool],
    slots: Semaphore | None = None,
) -> bool:
    if CONNECTORS.stopping:
        return False
    leader, event = _begin_read_model_flight(key)
    if not leader:
        return False
    if slots is not None and not slots.acquire(blocking=False):
        _finish_read_model_flight(key, event)
        return False
    try:
        Thread(
            target=_refresh_read_model,
            args=(key, name, builder, is_usable_payload, event, slots),
            name=f"read-model-{key[:20]}",
            daemon=True,
        ).start()
    except BaseException:
        _finish_read_model_flight(key, event)
        if slots is not None:
            slots.release()
        raise
    return True


def _read_model_payload(
    name: str,
    identity_parts: tuple[object, ...],
    refresh_after_seconds: float,
    builder: Callable[[], dict[str, object]],
    is_usable_payload: Callable[[dict[str, object]], bool] = lambda _payload: True,
    cold_payload: Callable[[], dict[str, object]] | None = None,
) -> dict[str, object]:
    key = _read_model_key(name, *identity_parts)
    snapshot = _read_model_snapshot(key)
    now = time()
    if snapshot is not None:
        stored_at, payload = snapshot
        if now - stored_at > refresh_after_seconds:
            _schedule_read_model_refresh(key, name, builder, is_usable_payload)
        if name in {"volatility-index", "live-flow"}:
            with _read_model_guard:
                updating = key in _read_model_inflight
            return _flow_view_freshness({**payload, "updating": updating})
        return _flow_view_freshness(payload)

    if cold_payload is not None:
        _schedule_read_model_refresh(key, name, builder, is_usable_payload)
        return _flow_view_freshness(cold_payload())

    leader, event = _begin_read_model_flight(key)
    if not leader:
        event.wait(timeout=1.0)
        snapshot = _read_model_snapshot(key)
        if snapshot is not None:
            return _flow_view_freshness(snapshot[1])
        # A timed-out follower remains a follower; endpoint-specific schemas
        # cannot be replaced with a generic empty response claiming NO DATA.
        raise HTTPException(status_code=503, detail="View is being prepared. Please retry shortly.",
                            headers={"Retry-After": "1"})

    try:
        existing = _read_model_snapshot(key)
        payload = _merge_partial_flow_payload(name, existing[1] if existing else None, builder())
        if is_usable_payload(payload):
            _write_read_model(key, name, payload)
        return _flow_view_freshness(payload)
    finally:
        if leader:
            _finish_read_model_flight(key, event)


def _view_identity(name: str, symbol: str, venues: list[str], *parts: object) -> str:
    # Keep view identities stable across collector cycles. Freshness is bounded
    # by each endpoint's explicit TTL; putting the cycle timestamp in the key
    # invalidated every heavy view at once and made a 10-second collector tick
    # serialize the full multi-venue chain repeatedly.
    return "|".join((name, symbol.upper(), *sorted(venues), *(str(part) for part in parts)))


def _project_frame(frame: pd.DataFrame, columns: tuple[str, ...]) -> pd.DataFrame:
    """Return only fields consumed by a browser view, preserving their order.

    The canonical in-process frames intentionally contain provenance and
    analytics fields for every module.  Shipping all of them for every live
    table multiplied JSON encoding cost and transfer size without improving
    the visible result.  Projection happens only at the API boundary; the
    factual shared frame remains complete for downstream calculations.
    """
    if frame.empty:
        return frame
    selected = [column for column in columns if column in frame.columns]
    return frame.loc[:, selected]


def _numeric_frame_series(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(float("nan"), index=frame.index, dtype="float64")
    return pd.to_numeric(frame[column], errors="coerce")


def _timestamp_ns_series(frame: pd.DataFrame) -> pd.Series:
    return timestamp_ns_series(
        frame.get("timestamp", pd.Series(pd.NaT, index=frame.index)),
        index=frame.index,
    )


def _flow_cursor_value(row: pd.Series) -> str:
    timestamp_ns = int(row.get("_timestamp_ns", -1))
    event_id = str(row.get("event_id") or "")
    payload = json.dumps({"timestamp_ns": timestamp_ns, "event_id": event_id}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_flow_cursor(cursor: str | None) -> tuple[int, str] | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        return int(payload["timestamp_ns"]), str(payload.get("event_id") or "")
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid live-flow cursor")


def _apply_flow_cursor(frame: pd.DataFrame, cursor: str | None) -> pd.DataFrame:
    decoded = _decode_flow_cursor(cursor)
    if decoded is None or frame.empty:
        return frame
    timestamp_ns, event_id = decoded
    if "_timestamp_ns" not in frame:
        frame = frame.copy()
        frame["_timestamp_ns"] = _timestamp_ns_series(frame)
    ids = frame.get("event_id", pd.Series("", index=frame.index)).astype(str)
    return frame.loc[
        frame["_timestamp_ns"].lt(timestamp_ns)
        | (frame["_timestamp_ns"].eq(timestamp_ns) & ids.gt(event_id))
    ]


def _flow_underlying_metadata(frame: pd.DataFrame) -> tuple[list[str], dict[str, int]]:
    values = frame.get("underlying", pd.Series("", index=frame.index)).fillna("").astype(str).str.upper().str.strip()
    counts = values.loc[values.ne("")].value_counts().sort_index()
    return counts.index.tolist(), {str(symbol): int(count) for symbol, count in counts.items()}


def _finite_sum_summary(values: object, *, total_count: int | None = None) -> dict[str, object]:
    if values is None:
        count = int(total_count or 0)
        return {
            "sum": 0.0 if count == 0 else None,
            "measured": 0,
            "missing": count,
            "total": count,
            "state": "KNOWN_EMPTY" if count == 0 else "UNAVAILABLE",
        }
    numeric = pd.to_numeric(values, errors="coerce")
    if not isinstance(numeric, pd.Series):
        measured = int(pd.notna(numeric) and math.isfinite(numeric))
        return {
            "sum": float(numeric) if measured else None,
            "measured": measured,
            "missing": 0 if measured else 1,
            "total": 1,
            "state": "KNOWN" if measured else "UNAVAILABLE",
        }
    numeric = numeric.replace([float("inf"), -float("inf")], float("nan"))
    total_count = int(len(numeric))
    measured_count = int(numeric.notna().sum())
    missing_count = total_count - measured_count
    summed = numeric.sum(min_count=1)
    finite_sum = pd.notna(summed) and math.isfinite(summed)
    return {
        "sum": float(summed) if finite_sum else (0.0 if total_count == 0 else None),
        "measured": measured_count,
        "missing": missing_count,
        "total": total_count,
        "state": "KNOWN_EMPTY" if total_count == 0 else "UNAVAILABLE" if not finite_sum else "KNOWN" if missing_count == 0 else "PARTIAL",
    }


def _stable_missing_reasons(reasons: list[str] | tuple[str, ...]) -> list[str]:
    return list(dict.fromkeys(str(reason) for reason in reasons if str(reason)))


def _option_bucket_metric(
    rows: pd.DataFrame,
    *,
    value_column: str,
    match_mask: pd.Series,
    uncertain_mask: pd.Series | None = None,
    label: str,
) -> dict[str, object]:
    if rows.empty:
        return {
            "value": 0.0,
            "state": "KNOWN_EMPTY",
            "measured": 0,
            "missing": 0,
            "total": 0,
            "reason": f"No retained prints in bucket for {label}.",
        }
    source = rows[value_column] if value_column in rows.columns else pd.Series(float("nan"), index=rows.index)
    values = pd.to_numeric(source, errors="coerce")
    values = values.where(values.ge(0))
    uncertain = uncertain_mask if uncertain_mask is not None else pd.Series(False, index=rows.index)
    metric_scope = match_mask | uncertain
    total = int(metric_scope.sum())
    measured_mask = match_mask & values.notna()
    measured = int(measured_mask.sum())
    missing = int(total - measured)
    if measured:
        value = float(values.loc[measured_mask].sum())
        return {
            "value": value,
            "state": "PARTIAL" if missing else "KNOWN",
            "measured": measured,
            "missing": missing,
            "total": total,
            "reason": (
                f"{missing} retained prints could not be assigned to {label}."
                if missing
                else f"{label} measured on retained prints."
            ),
        }
    if missing:
        return {
            "value": None,
            "state": "UNAVAILABLE",
            "measured": 0,
            "missing": missing,
            "total": total,
            "reason": f"No retained print has assignable {label}.",
        }
    return {
        "value": 0.0,
        "state": "KNOWN_EMPTY",
        "measured": 0,
        "missing": 0,
        "total": total,
        "reason": f"No retained {label} prints in this bucket.",
    }


def _option_premium_metric(
    rows: pd.DataFrame,
    *,
    match_mask: pd.Series | None = None,
    uncertain_mask: pd.Series | None = None,
    label: str = "net premium USD",
) -> dict[str, object]:
    if rows.empty:
        return {
            "value": 0.0,
            "state": "KNOWN_EMPTY",
            "measured": 0,
            "missing": 0,
            "total": 0,
            "reason": f"No retained prints in bucket for {label}.",
        }
    premium = pd.to_numeric(rows["premium_usd"], errors="coerce") if "premium_usd" in rows.columns else pd.Series(float("nan"), index=rows.index)
    premium = premium.where(premium.ge(0))
    side = (
        rows["side"] if "side" in rows.columns else pd.Series("", index=rows.index, dtype="object")
    ).fillna("").astype(str).str.upper()
    sign = side.map({"ASK": 1.0, "BUY": 1.0, "BID": -1.0, "SELL": -1.0, "MID": 0.0, "NEUTRAL": 0.0})
    matched = match_mask if match_mask is not None else pd.Series(True, index=rows.index)
    uncertain = uncertain_mask if uncertain_mask is not None else pd.Series(False, index=rows.index)
    measured_mask = matched & premium.notna() & sign.notna()
    measured = int(measured_mask.sum())
    total = int((matched | uncertain).sum())
    missing = total - measured
    if measured:
        value = float((premium.loc[measured_mask] * sign.loc[measured_mask]).sum())
        return {
            "value": value,
            "state": "PARTIAL" if missing else "KNOWN",
            "measured": measured,
            "missing": missing,
            "total": total,
            "reason": (
                f"{missing} retained prints missing premium_usd or aggressor side."
                if missing
                else f"{label.capitalize()} measured from premium_usd and observed aggressor side."
            ),
        }
    if total == 0:
        return {
            "value": 0.0,
            "state": "KNOWN_EMPTY",
            "measured": 0,
            "missing": 0,
            "total": 0,
            "reason": f"No retained {label} prints in this bucket.",
        }
    return {
        "value": None,
        "state": "UNAVAILABLE",
        "measured": 0,
        "missing": missing,
        "total": total,
        "reason": f"No retained print has assignable {label}.",
    }


def _option_volume_history_records(frame: pd.DataFrame, timestamps: pd.Series, interval_minutes: int) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=(
            "timestamp", "call_volume", "call_volume_state", "call_volume_measured",
            "call_volume_missing", "call_volume_total", "call_volume_reason", "put_volume",
            "put_volume_state", "put_volume_measured", "put_volume_missing",
            "put_volume_total", "put_volume_reason", "net_premium_usd",
            "net_premium", "net_premium_usd_state", "net_premium_usd_measured",
            "net_premium_usd_missing", "net_premium_usd_total", "net_premium_usd_reason",
            "call_net_premium_usd", "call_net_premium_usd_state",
            "call_net_premium_usd_measured", "call_net_premium_usd_missing",
            "call_net_premium_usd_total", "call_net_premium_usd_reason",
            "put_net_premium_usd", "put_net_premium_usd_state",
            "put_net_premium_usd_measured", "put_net_premium_usd_missing",
            "put_net_premium_usd_total", "put_net_premium_usd_reason",
            "underlying_price", "prints",
        ))
    # Group only chart inputs, not the full contract/quote journal for every bucket.
    working = frame.loc[:, frame.columns.isin(("option_type", "size", "premium_usd", "side", "underlying_price"))].copy()
    working["_bucket"] = timestamps.dt.floor(f"{interval_minutes}min")
    option_type = (
        working["option_type"] if "option_type" in working.columns else pd.Series("", index=working.index, dtype="object")
    ).fillna("").astype(str).str.upper()
    call_mask = option_type.isin(("C", "CALL"))
    put_mask = option_type.isin(("P", "PUT"))
    unknown_mask = ~(call_mask | put_mask)
    rows: list[dict[str, object]] = []
    for bucket, group in working.groupby("_bucket", sort=True):
        group_index = group.index
        call = _option_bucket_metric(
            group,
            value_column="size",
            match_mask=call_mask.loc[group_index],
            uncertain_mask=unknown_mask.loc[group_index],
            label="call volume",
        )
        put = _option_bucket_metric(
            group,
            value_column="size",
            match_mask=put_mask.loc[group_index],
            uncertain_mask=unknown_mask.loc[group_index],
            label="put volume",
        )
        premium = _option_premium_metric(group)
        call_premium = _option_premium_metric(
            group,
            match_mask=call_mask.loc[group_index],
            uncertain_mask=unknown_mask.loc[group_index],
            label="call net premium USD",
        )
        put_premium = _option_premium_metric(
            group,
            match_mask=put_mask.loc[group_index],
            uncertain_mask=unknown_mask.loc[group_index],
            label="put net premium USD",
        )
        spot = pd.to_numeric(
            group.get("underlying_price", pd.Series(float("nan"), index=group.index)),
            errors="coerce",
        )
        spot = spot.loc[spot.gt(0)]
        rows.append({
            "timestamp": bucket,
            "call_volume": call["value"],
            "call_volume_state": call["state"],
            "call_volume_measured": call["measured"],
            "call_volume_missing": call["missing"],
            "call_volume_total": call["total"],
            "call_volume_reason": call["reason"],
            "put_volume": put["value"],
            "put_volume_state": put["state"],
            "put_volume_measured": put["measured"],
            "put_volume_missing": put["missing"],
            "put_volume_total": put["total"],
            "put_volume_reason": put["reason"],
            "net_premium_usd": premium["value"],
            "net_premium": premium["value"],
            "net_premium_usd_state": premium["state"],
            "net_premium_usd_measured": premium["measured"],
            "net_premium_usd_missing": premium["missing"],
            "net_premium_usd_total": premium["total"],
            "net_premium_usd_reason": premium["reason"],
            "call_net_premium_usd": call_premium["value"],
            "call_net_premium_usd_state": call_premium["state"],
            "call_net_premium_usd_measured": call_premium["measured"],
            "call_net_premium_usd_missing": call_premium["missing"],
            "call_net_premium_usd_total": call_premium["total"],
            "call_net_premium_usd_reason": call_premium["reason"],
            "put_net_premium_usd": put_premium["value"],
            "put_net_premium_usd_state": put_premium["state"],
            "put_net_premium_usd_measured": put_premium["measured"],
            "put_net_premium_usd_missing": put_premium["missing"],
            "put_net_premium_usd_total": put_premium["total"],
            "put_net_premium_usd_reason": put_premium["reason"],
            "underlying_price": float(spot.median()) if not spot.empty else None,
            "prints": int(len(group)),
        })
    return pd.DataFrame(rows)


def _bounded_market_chain_view(
    frame: pd.DataFrame,
    limit: int | None,
    *,
    view: str,
    mode: str,
) -> pd.DataFrame:
    """Bound browser table payloads while preserving asset/source coverage.

    The shared chain remains complete in memory for calculations. Dense browser
    tables, however, render at most a few hundred rows and previously asked
    FastAPI to encode 20k+ contracts on every cache refresh. That large JSON
    encoding briefly held the Python process and delayed otherwise healthy
    WebSocket publications. Keep the most analytically relevant factual rows,
    reserving a fair quota for every underlying (and every venue in RAW mode).
    """
    if limit is None or limit <= 0 or len(frame) <= limit:
        return frame
    rows = frame.copy()
    priority_columns = (
        (
            "volume_underlying", "volume_24h", "open_interest_underlying",
            "open_interest", "premium_notional_usd", "mark_iv",
        )
        if view == "SCREENER"
        else (
            "oi_notional_change_usd", "oi_change_underlying", "oi_change",
            "open_interest_underlying", "open_interest", "volume_underlying",
            "volume_24h",
        )
    )
    ranks: list[pd.Series] = []
    for column in priority_columns:
        if column not in rows:
            continue
        values = pd.to_numeric(rows[column], errors="coerce").abs()
        if values.notna().any():
            ranks.append(values.rank(pct=True, method="average").fillna(0.0))
    rows["_view_priority"] = (
        pd.concat(ranks, axis=1).max(axis=1) if ranks else 0.0
    )
    sort_columns = ["_view_priority"]
    ascending = [False]
    if "timestamp" in rows:
        rows["_view_timestamp"] = pd.to_datetime(rows["timestamp"], errors="coerce", utc=True)
        sort_columns.append("_view_timestamp")
        ascending.append(False)
    rows = rows.sort_values(sort_columns, ascending=ascending, kind="stable")

    balance_columns = [
        column
        for column in ("underlying", "exchange" if mode == "RAW" else "")
        if column and column in rows
    ]
    if not balance_columns:
        selected = rows.head(limit)
    else:
        groups = rows[balance_columns].fillna("").astype(str).agg("|".join, axis=1)
        group_count = max(1, groups.nunique())
        quota = max(1, min(250, limit // group_count))
        reserved = rows.groupby(groups, sort=False).head(quota)
        remainder = rows.drop(index=reserved.index).head(max(0, limit - len(reserved)))
        selected = pd.concat([reserved, remainder], axis=0).head(limit)
    return selected.drop(
        columns=["_view_priority", "_view_timestamp"], errors="ignore"
    ).reset_index(drop=True)


def _cached_oi_volume_history(symbol: str, scope_id: str) -> pd.DataFrame:
    """Warm optional local comparisons without delaying current contract OI."""
    key = _read_model_key("oi-volume-history-v1", symbol, scope_id)
    snapshot = _read_model_snapshot(key)
    if snapshot is None or time()-snapshot[0] > 60:
        def build() -> dict[str, object]:
            history = load_option_metric_history(symbol, limit=96, resolution="snapshot", scope_id=scope_id)
            fields = ("timestamp", "volume_contributors", "history_origin", "call_volume", "put_volume")
            return {"records": records(history.loc[:, [field for field in fields if field in history]])}
        _schedule_read_model_refresh(key, "oi-volume-history", build,
                                    lambda payload: isinstance(payload.get("records"), list), slots=_OI_REST_BACKFILL_SLOTS)
    return pd.DataFrame(snapshot[1].get("records", [])) if snapshot else pd.DataFrame()


def _attach_oi_volume_averages(
    frame: pd.DataFrame,
    *,
    mode: str,
    active_venues: list[str],
    comparison_raw: pd.DataFrame | None = None,
    background_history: bool = False,
) -> pd.DataFrame:
    """Compare fresh per-venue volumes only against the same measured coverage."""
    if frame.empty or "underlying" not in frame:
        return frame
    result = frame.copy()
    raw = comparison_raw if comparison_raw is not None else frame
    required_cohort_columns = {"underlying", "exchange", "option_type", "timestamp"}
    if raw.empty or not required_cohort_columns.issubset(raw.columns):
        raw = pd.DataFrame(columns=["underlying", "exchange", "option_type", "timestamp"])
    average_fields = [
        "average_volume_ticker", "call_average_volume_ticker", "put_average_volume_ticker",
        "comparison_volume_ticker", "call_comparison_volume_ticker", "put_comparison_volume_ticker",
    ]
    reference_fields = [
        "reference_volume_ticker", "call_reference_volume_ticker", "put_reference_volume_ticker",
        "reference_current_volume_ticker", "call_reference_current_volume_ticker", "put_reference_current_volume_ticker",
    ]
    result_venues = result["exchange"].astype(str).str.lower() if mode == "RAW" and "exchange" in result else None
    for symbol in sorted(result["underlying"].dropna().astype(str).str.upper().unique()):
        mask = result["underlying"].astype(str).str.upper().eq(symbol)
        if mode == "RAW":
            result.loc[mask, average_fields] = None
            result.loc[mask, reference_fields] = None
            result.loc[mask, "reference_state"] = "STALE"
            result.loc[mask, "reference_reason"] = "No compatible current RAW generation is available for this comparison."
            result.loc[mask, "reference_as_of"] = None
            result.loc[mask, "reference_venues"] = ""
            result.loc[mask, "average_volume_samples"] = 0
            result.loc[mask, "average_volume_window_hours"] = 24
            result.loc[mask, "average_volume_state"] = "STALE"
            result.loc[mask, "comparison_venues"] = ""
        ticker = raw.loc[raw["underlying"].astype(str).str.upper().eq(symbol)]
        ready: list[str] = []
        reference_ready: list[str] = []
        reference_current_calls = reference_current_puts = reference_calls = reference_puts = 0.0
        reference_times: list[pd.Timestamp] = []
        periods = 0
        current_calls = current_puts = average_calls = average_puts = 0.0
        complete_fresh = False
        comparison_reasons: list[str] = []
        for venue, venue_rows in ticker.groupby(ticker["exchange"].astype(str).str.lower()):
            if venue not in active_venues or venue == "aggregated":
                continue
            venue_mask = mask & result_venues.eq(venue) if result_venues is not None else None
            venue_rows = oi_volume_comparison_cohort(venue_rows)
            sides = venue_rows["option_type"].astype(str).str.upper()
            volumes = venue_rows["volume_underlying"]
            measured = volumes.notna()
            coverage = f"Measured comparable volume: {int(measured.sum())}/{len(venue_rows)} contracts on {venue}; missing or outdated volumes are excluded, not zero."
            if venue_mask is not None:
                result.loc[venue_mask, "reference_reason"] = coverage
            comparison_reasons.append(coverage)
            if not (measured & sides.isin(("C", "CALL"))).any() or not (measured & sides.isin(("P", "PUT"))).any():
                if venue_mask is not None:
                    result.loc[venue_mask, "reference_reason"] = "Comparison requires a measured, current volume on both Call and Put sides. " + coverage
                continue
            complete_fresh = True
            if venue_mask is not None:
                result.loc[venue_mask, "average_volume_state"] = "WARMING"
                result.loc[venue_mask, "reference_state"] = "WARMING"
                result.loc[venue_mask, "reference_reason"] = "Waiting for a prior factual volume snapshot with the same measured-contract coverage. " + coverage
            times = pd.to_datetime(venue_rows["timestamp"], errors="coerce", utc=True).dropna()
            if times.empty:
                continue
            current_time = times.max()
            scope_id = history_scope_id(
                symbol, "RAW", [venue],
                methodology=OI_VOLUME_METHODOLOGY_VERSION + ("_DELTA_UNITS_V2" if venue == "delta" else ""),
            )
            history = (_cached_oi_volume_history(symbol, scope_id) if background_history else
                       load_option_metric_history(symbol, limit=96, resolution="snapshot", scope_id=scope_id))
            if history.empty or "volume_contributors" not in history:
                continue
            contributors = oi_volume_contributors(venue_rows)
            history = history.loc[history["volume_contributors"].astype(str).eq(contributors)]
            if "history_origin" in history:
                history = history.loc[history["history_origin"].ne("DERIBIT_PUBLIC_REST_TRADES")]
            historical_times = pd.to_datetime(history.get("timestamp"), errors="coerce", utc=True)
            history = history.loc[historical_times.lt(current_time) & historical_times.ge(current_time - pd.Timedelta(hours=24))]
            retained = pd.DataFrame({
                "timestamp": pd.to_datetime(history.get("timestamp"), errors="coerce", utc=True),
                "call": pd.to_numeric(history.get("call_volume"), errors="coerce"),
                "put": pd.to_numeric(history.get("put_volume"), errors="coerce"),
            }).dropna(subset=["timestamp", "call", "put"]).tail(96)
            retained = retained.loc[retained["call"].ge(0) & retained["put"].ge(0)]
            if retained.empty:
                continue
            previous = retained.sort_values("timestamp").iloc[-1]
            if current_time - previous["timestamp"] <= pd.Timedelta(minutes=90):
                call_volume = float(volumes.loc[sides.isin(("C", "CALL"))].sum())
                put_volume = float(volumes.loc[sides.isin(("P", "PUT"))].sum())
                prior_call = float(previous["call"])
                prior_put = float(previous["put"])
                if prior_call >= 0 and prior_put >= 0:
                    reference_ready.append(venue)
                    reference_times.append(previous["timestamp"])
                    reference_current_calls += call_volume
                    reference_current_puts += put_volume
                    reference_calls += prior_call
                    reference_puts += prior_put
                    if venue_mask is not None:
                        result.loc[venue_mask, reference_fields] = (
                            prior_call + prior_put, prior_call, prior_put,
                            call_volume + put_volume, call_volume, put_volume,
                        )
                        result.loc[venue_mask, "reference_state"] = "READY"
                        result.loc[venue_mask, "reference_reason"] = coverage
                        result.loc[venue_mask, "reference_as_of"] = previous["timestamp"].isoformat()
                        result.loc[venue_mask, "reference_venues"] = venue
            retained["period"] = ((current_time - retained["timestamp"]).dt.total_seconds() // (6 * 3600)).clip(0, 3).astype(int)
            period_means = retained.groupby("period")[["call", "put"]].mean()
            periods = max(periods, len(period_means))
            if venue_mask is not None:
                result.loc[venue_mask, "average_volume_samples"] = len(period_means)
            if len(period_means) != 4:
                continue
            ready.append(venue)
            current_calls += float(volumes.loc[sides.isin(("C", "CALL"))].sum())
            current_puts += float(volumes.loc[sides.isin(("P", "PUT"))].sum())
            average_calls += float(period_means["call"].mean())
            average_puts += float(period_means["put"].mean())
            if venue_mask is not None:
                call_volume = float(volumes.loc[sides.isin(("C", "CALL"))].sum())
                put_volume = float(volumes.loc[sides.isin(("P", "PUT"))].sum())
                call_average = float(period_means["call"].mean())
                put_average = float(period_means["put"].mean())
                result.loc[venue_mask, average_fields] = (
                    call_average + put_average, call_average, put_average,
                    call_volume + put_volume, call_volume, put_volume,
                )
                result.loc[venue_mask, "average_volume_samples"] = 4
                result.loc[venue_mask, "average_volume_state"] = "READY"
                result.loc[venue_mask, "comparison_venues"] = venue
        if mode == "RAW":
            continue
        result.loc[mask, reference_fields] = (
            reference_calls + reference_puts, reference_calls, reference_puts,
            reference_current_calls + reference_current_puts, reference_current_calls, reference_current_puts,
        ) if reference_ready else (None,) * 6
        result.loc[mask, "reference_state"] = "READY" if reference_ready else "WARMING" if complete_fresh else "STALE"
        result.loc[mask, "reference_reason"] = " ".join(comparison_reasons) or "No compatible current RAW generation is available for this comparison."
        result.loc[mask, "reference_as_of"] = min(reference_times).isoformat() if reference_times else None
        result.loc[mask, "reference_venues"] = ",".join(sorted(reference_ready))
        result.loc[mask, "average_volume_samples"] = 4 if ready else periods
        result.loc[mask, "average_volume_window_hours"] = 24
        result.loc[mask, "average_volume_state"] = "READY" if ready else "WARMING" if complete_fresh else "STALE"
        result.loc[mask, "comparison_venues"] = ",".join(sorted(ready))
        result.loc[mask, average_fields] = (average_calls + average_puts, average_calls, average_puts,
              current_calls + current_puts, current_calls, current_puts) if ready else (None,) * 6
    return result


def _paradex_trade_volume_summary(symbol: str) -> dict[str, object]:
    """Reconstruct comparable rolling volumes from complete public trades."""
    end = pd.Timestamp.now(tz="UTC")
    start = end - pd.Timedelta(hours=48)
    with _OI_REST_BACKFILL_SLOTS:
        trades = CONNECTORS.public("paradex").get_historical_trades(
            symbol, int(start.timestamp() * 1000), int(end.timestamp() * 1000),
        )
    if not trades.empty:
        trades = trades.loc[trades["trade_type"].isin(("FILL", "BLOCK_TRADE", "RPI"))].copy()
    return _executed_trade_volume_summary(trades, end, "PARADEX_PUBLIC_EXECUTED_TRADES_V1")


def _derive_trade_volume_summary(symbol: str) -> dict[str, object]:
    end = pd.Timestamp.now(tz="UTC")
    with _OI_REST_BACKFILL_SLOTS:
        trades = CONNECTORS.public("derive").get_trades(
            symbol, int((end - pd.Timedelta(hours=48)).timestamp() * 1000),
        )
    return _executed_trade_volume_summary(trades, end, "DERIVE_PUBLIC_SETTLED_TRADES_V1")


def _gate_trade_volume_summary(symbol: str) -> dict[str, object]:
    end = pd.Timestamp.now(tz="UTC")
    with _OI_REST_BACKFILL_SLOTS:
        trades = CONNECTORS.public("gate").get_historical_trades(
            symbol,
            int((end - pd.Timedelta(hours=48)).timestamp() * 1000),
            int(end.timestamp() * 1000),
        )
    return _executed_trade_volume_summary(trades, end, "GATE_PUBLIC_EXECUTED_TRADES_V1")


def _executed_trade_volume_summary(trades: pd.DataFrame, end: pd.Timestamp, methodology: str) -> dict[str, object]:
    if not trades.empty and ("trade_id" not in trades or trades["trade_id"].astype(str).eq("").any()):
        raise ValueError("Historical option trades lack stable identities")
    timestamps = pd.to_datetime(trades.get("timestamp", pd.Series(dtype="datetime64[ns, UTC]")), errors="coerce", utc=True)
    sizes = pd.to_numeric(trades.get("size", pd.Series(dtype="float64")), errors="coerce")
    kinds = trades.get("option_type", pd.Series(dtype="string")).astype(str).str.upper()
    if timestamps.isna().any() or sizes.isna().any() or sizes.lt(0).any() or sizes.ge(float("inf")).any() or not kinds.isin(("C", "P")).all():
        raise ValueError("Historical option trades contain invalid timestamps, sizes or sides")

    def window(side: str, hours_ago: float) -> float:
        until = end - pd.Timedelta(hours=hours_ago)
        since = until - pd.Timedelta(hours=24)
        return float(sizes.loc[kinds.eq(side) & timestamps.gt(since) & timestamps.le(until)].sum())

    prior_calls = [window("C", offset) for offset in (6, 12, 18, 24)]
    prior_puts = [window("P", offset) for offset in (6, 12, 18, 24)]
    return {
        "as_of": end.isoformat(),
        "call_volume": window("C", 0), "put_volume": window("P", 0),
        "call_previous_volume": window("C", 0.25), "put_previous_volume": window("P", 0.25),
        "previous_as_of": (end - pd.Timedelta(minutes=15)).isoformat(),
        "call_average_volume": sum(prior_calls) / 4,
        "put_average_volume": sum(prior_puts) / 4,
        "methodology": methodology,
    }


def _paradex_trade_volume_cached(symbol: str) -> dict[str, object] | None:
    key = _read_model_key("oi-paradex-trades-v2", symbol)
    snapshot = _read_model_snapshot(key)
    age = time() - snapshot[0] if snapshot else float("inf")
    if age > 300:
        _schedule_read_model_refresh(
            key, "oi-paradex-trades-v2", lambda: _paradex_trade_volume_summary(symbol),
            lambda payload: payload.get("methodology") == "PARADEX_PUBLIC_EXECUTED_TRADES_V1",
        )
    return snapshot[1] if snapshot and age <= 600 else None


def _derive_trade_volume_cached(symbol: str) -> dict[str, object] | None:
    key = _read_model_key("oi-derive-trades-v2", symbol)
    snapshot = _read_model_snapshot(key)
    age = time() - snapshot[0] if snapshot else float("inf")
    if age > 300:
        _schedule_read_model_refresh(
            key, "oi-derive-trades-v2", lambda: _derive_trade_volume_summary(symbol),
            lambda payload: payload.get("methodology") == "DERIVE_PUBLIC_SETTLED_TRADES_V1",
        )
    return snapshot[1] if snapshot and age <= 600 else None


def _gate_trade_volume_cached(symbol: str) -> dict[str, object] | None:
    key = _read_model_key("oi-gate-trades-v1", symbol)
    snapshot = _read_model_snapshot(key)
    age = time() - snapshot[0] if snapshot else float("inf")
    if age > 300:
        _schedule_read_model_refresh(
            key, "oi-gate-trades-v1", lambda: _gate_trade_volume_summary(symbol),
            lambda payload: payload.get("methodology") == "GATE_PUBLIC_EXECUTED_TRADES_V1",
        )
    return snapshot[1] if snapshot and age <= 600 else None


def _oi_ticker_summaries(frame: pd.DataFrame, *, split_by_venue: bool = False) -> list[dict[str, object]]:
    """Keep ticker totals on the complete chain, not the bounded table view."""
    if frame.empty or "underlying" not in frame:
        return []

    def metric(rows: pd.DataFrame, *columns: str, require_all: bool = False) -> float | None:
        values = pd.Series(float("nan"), index=rows.index)
        for column in columns:
            if column in rows:
                candidate = pd.to_numeric(rows[column], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
                values = values.combine_first(candidate)
        if require_all and values.isna().any():
            return None
        total = values.sum(min_count=1)
        return float(total) if pd.notna(total) else None

    def optional_number(value: object) -> float | None:
        numeric = pd.to_numeric(value, errors="coerce")
        return float(numeric) if pd.notna(numeric) else None

    summaries: list[dict[str, object]] = []
    symbols = frame["underlying"].astype(str).str.upper()
    venues = frame.get("exchange", pd.Series("", index=frame.index)).astype(str).str.lower()
    groups = frame.groupby([symbols, venues] if split_by_venue else symbols, sort=True)
    for key, rows in groups:
        symbol, venue = key if split_by_venue else (key, None)
        if not symbol or symbol == "NAN":
            continue
        option_type = rows.get("option_type", pd.Series("", index=rows.index)).astype(str).str.upper()
        strike = pd.to_numeric(rows["strike"], errors="coerce") if "strike" in rows else pd.Series(float("nan"), index=rows.index)
        oi = pd.to_numeric(rows.get("open_interest_underlying"), errors="coerce") if "open_interest_underlying" in rows else pd.Series(float("nan"), index=rows.index)
        oi = oi.replace([float("inf"), -float("inf")], float("nan"))
        rows = rows.loc[strike.gt(0) & option_type.isin(("C", "CALL", "P", "PUT"))]
        if rows.empty:
            continue
        option_type = option_type.loc[rows.index]

        def section(selected: pd.DataFrame) -> dict[str, object]:
            current_oi = pd.to_numeric(selected.get("open_interest_underlying", pd.Series(float("nan"), index=selected.index)), errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
            current_volume = pd.to_numeric(selected.get("volume_underlying", pd.Series(float("nan"), index=selected.index)), errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
            oi_rows = selected.loc[current_oi.ge(0)]
            complete_volume = current_volume.ge(0) & current_volume.lt(float("inf"))
            if "active_venues" in selected and "volume_venues" in selected:
                complete_volume &= selected["active_venues"].fillna("").eq(selected["volume_venues"].fillna(""))
            return {
                "oi": metric(oi_rows, "open_interest_underlying"),
                "oi_available_contracts": len(oi_rows),
                "oi_contracts": len(selected),
                "oi_unit": "UNDERLYING",
                "previous_oi": metric(oi_rows, "previous_open_interest_underlying", require_all=True),
                "listed_change": metric(oi_rows, "oi_change_underlying", require_all=True),
                "volume": metric(selected.loc[current_volume.ge(0)], "volume_underlying"),
                "volume_available_contracts": int(complete_volume.sum()),
                "volume_contracts": len(selected),
                "previous_volume": metric(selected, "previous_volume_underlying"),
                "bid_volume": metric(selected, "bid_volume"),
                "ask_volume": metric(selected, "ask_volume"),
            }

        oi_rows = rows.loc[oi.loc[rows.index].ge(0)]
        volume_values = pd.to_numeric(rows.get("volume_underlying", pd.Series(float("nan"), index=rows.index)), errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
        if oi_rows.empty and not volume_values.ge(0).any():
            continue
        times = pd.to_datetime(oi_rows["timestamp"], errors="coerce", utc=True) if "timestamp" in oi_rows else pd.Series(pd.NaT, index=oi_rows.index, dtype="datetime64[ns, UTC]")
        if "open_interest_observed_at" in oi_rows:
            oi_times = pd.to_datetime(oi_rows["open_interest_observed_at"], errors="coerce", utc=True)
            times = oi_times.where(oi_times.notna(), times)
        times = times.dropna()
        volume_times = pd.to_datetime(rows.get("timestamp", pd.Series(pd.NaT, index=rows.index)), errors="coerce", utc=True)
        if "volume_observed_at" in rows:
            volume_times = pd.to_datetime(rows["volume_observed_at"], errors="coerce", utc=True).combine_first(volume_times)
        volume_times = volume_times.loc[volume_values.ge(0)].dropna()
        first = rows.iloc[0]
        summaries.append({
            "underlying": symbol,
            "venue": venue,
            "timestamp": times.max().isoformat() if not times.empty else None,
            "volume_as_of": volume_times.max().isoformat() if not volume_times.empty else None,
            "average_volume_ticker": optional_number(first.get("average_volume_ticker")),
            "call_average_volume_ticker": optional_number(first.get("call_average_volume_ticker")),
            "put_average_volume_ticker": optional_number(first.get("put_average_volume_ticker")),
            "comparison_volume_ticker": optional_number(first.get("comparison_volume_ticker")),
            "call_comparison_volume_ticker": optional_number(first.get("call_comparison_volume_ticker")),
            "put_comparison_volume_ticker": optional_number(first.get("put_comparison_volume_ticker")),
            "comparison_venues": str(first.get("comparison_venues") or ""),
            "average_volume_samples": optional_number(first.get("average_volume_samples")),
            "average_volume_state": str(first.get("average_volume_state") or "WARMING"),
            "reference_volume_ticker": optional_number(first.get("reference_volume_ticker")),
            "call_reference_volume_ticker": optional_number(first.get("call_reference_volume_ticker")),
            "put_reference_volume_ticker": optional_number(first.get("put_reference_volume_ticker")),
            "reference_current_volume_ticker": optional_number(first.get("reference_current_volume_ticker")),
            "call_reference_current_volume_ticker": optional_number(first.get("call_reference_current_volume_ticker")),
            "put_reference_current_volume_ticker": optional_number(first.get("put_reference_current_volume_ticker")),
            "reference_state": str(first.get("reference_state") or "WARMING"),
            "reference_reason": str(first.get("reference_reason") or ""),
            "reference_as_of": str(first.get("reference_as_of") or "") or None,
            "reference_venues": str(first.get("reference_venues") or ""),
            "all": section(rows),
            "calls": section(rows.loc[option_type.isin(("C", "CALL"))]),
            "puts": section(rows.loc[option_type.isin(("P", "PUT"))]),
        })
    return summaries


def _oi_source_coverage(frame: pd.DataFrame, venues: list[str]) -> list[dict[str, object]]:
    """Report OI availability on the complete RAW chain, never the browser slice."""
    exchanges = frame.get("exchange", pd.Series("", index=frame.index)).astype(str).str.lower()
    observed_at = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True)
    if not isinstance(observed_at, pd.Series):
        observed_at = pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, UTC]")
    if "open_interest_observed_at" in frame:
        oi_observed_at = pd.to_datetime(frame["open_interest_observed_at"], errors="coerce", utc=True)
        observed_at = oi_observed_at.combine_first(observed_at)
    now = pd.Timestamp.now(tz="UTC")
    fresh = observed_at.between(now - pd.Timedelta(minutes=30), now)
    oi = pd.to_numeric(frame.get("open_interest_underlying", pd.Series(float("nan"), index=frame.index)), errors="coerce")
    volume = pd.to_numeric(frame.get("volume_underlying", pd.Series(float("nan"), index=frame.index)), errors="coerce")
    valid_oi = oi.notna() & oi.ge(0) & oi.lt(float("inf"))
    valid_volume = volume.notna() & volume.ge(0) & volume.lt(float("inf"))
    return [
        {
            "venue": venue,
            "oi_supported": CONNECTOR_TYPES[venue].capabilities().open_interest if venue in CONNECTOR_TYPES else None,
            "contracts": int(mask.sum()),
            "oi_available": int((mask & valid_oi).sum()),
            "oi_fresh": int((mask & valid_oi & fresh).sum()),
            "oi_fresh_underlying": float(oi.where(mask & valid_oi & fresh).sum()) if (mask & valid_oi).any() else None,
            "oi_retained_underlying": float(oi.where(mask & valid_oi & ~fresh).sum()) if (mask & valid_oi).any() else None,
            "volume_available": int((mask & valid_volume).sum()),
        }
        for venue in venues
        for mask in [exchanges.eq(venue)]
    ]


def _chain_view_key(symbol: str, mode: str, venues: list[str]) -> str:
    identity = "|".join((symbol.upper(), mode.upper(), *sorted(venues)))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]


def _chain_view_path(key: str) -> Path:
    return _CHAIN_VIEW_ROOT / f"chain-{key}.json"


def _chain_view_lock(key: str) -> RLock:
    with _chain_view_guard:
        return _chain_view_locks.setdefault(key, RLock())


def _read_chain_view(key: str, *, view: str = "FULL") -> dict[str, object] | None:
    with _chain_view_lock(key):
        try:
            payload = json.loads(_chain_view_path(key if view == "FULL" else f"{key}-{view}").read_text(encoding="utf-8"))
            if (
                isinstance(payload, dict)
                and payload.get("_chain_view_schema_version") == _CHAIN_VIEW_SCHEMA_VERSION
                and isinstance(payload.get("records"), list)
                and payload["records"]
            ):
                return payload
        except (OSError, json.JSONDecodeError):
            pass
    return None


def _chain_view_metadata(key: str, *, published: dict[str, object] | None = None) -> dict[str, object] | None:
    """Check generations without retaining/redecoding the complete chain JSON."""
    with _chain_view_lock(key):
        path = _chain_view_path(key)
        try:
            stat = path.stat()
        except OSError:
            return None
        identity = f"chain-metadata|{_CHAIN_VIEW_SCHEMA_VERSION}|{path}|{stat.st_mtime_ns}|{stat.st_size}"
        cached = _view_cache_get(identity, _VIEW_CACHE_MAX_AGE_SECONDS)
        if cached is not None:
            return cached
        wire = _read_chain_wire(key) if published is None else None
        payload = (wire[1] if wire is not None else _read_chain_view(key)) if published is None else published
        if payload is None or (published is not None and not (isinstance(payload, dict)
                and payload.get("_chain_view_schema_version") == _CHAIN_VIEW_SCHEMA_VERSION
                and isinstance(payload.get("records"), list) and payload["records"])):
            return None
        fields = ("generation_id", "updated_at", "published_at") if payload.get("published_at") else ("generation_id", "updated_at")
        return _view_cache_put(identity, {name: payload.get(name) for name in fields})


def _read_chain_wire(key: str) -> tuple[bytes, dict[str, object]] | None:
    """Read the verified current prefix; never retain the decoded FULL view."""
    with _chain_view_lock(key):
        try:
            target = _chain_view_path(key)
            with target.with_suffix(".wire.json").open("rb") as index_file:
                index = json.loads(index_file.read(4097))
            if (not isinstance(index, dict) or index.get("schema") != _CHAIN_VIEW_SCHEMA_VERSION
                    or index.get("freshness_version") != 1
                    or not isinstance(index.get("rows"), int) or index["rows"] < 1):
                return None
            length = index.get("current_bytes")
            with target.open("rb") as snapshot:
                stat = os.fstat(snapshot.fileno())
                if (index.get("mtime_ns") != stat.st_mtime_ns or index.get("size") != stat.st_size
                        or not isinstance(length, int) or not 2 <= length <= stat.st_size):
                    return None
                body = snapshot.read(length - 1) + b"}"
            if len(body) != length or not compare_digest(hashlib.sha256(body).hexdigest(), index["sha256"]):
                return None
            offset = index.get("metadata_offset")
            # ponytail: 64 KiB metadata ceiling; larger metadata uses the
            # normal reader, never a record-sized decode on the wire path.
            if (type(offset) is not int or not 0 < offset < len(body) - 2
                    or len(body) - offset > 64 * 1024 or body[offset:offset + 1] != b","):
                return None
            metadata = json.loads(b"{" + body[offset + 1:])
            volatility = key.endswith("-volatility")
            allowed = _CHAIN_VIEW_FRESHNESS_FIELDS | (_CHAIN_VOLATILITY_CONTEXT_FIELDS if volatility else set())
            if (not isinstance(metadata, dict) or not metadata.keys() <= allowed
                    or metadata.get("_chain_view_schema_version") != _CHAIN_VIEW_SCHEMA_VERSION):
                return None
            if volatility:
                with _chain_view_guard:
                    updating = key.removesuffix("-volatility") in _chain_view_refreshing
                fresh = _volatility_view_freshness(metadata, updating)
            else:
                fresh = _full_chain_view_freshness(metadata)
            metadata = json.dumps(fresh, separators=(",", ":"),
                                  ensure_ascii=False, allow_nan=False).encode("utf-8")
            body = b"".join((memoryview(body)[:offset], b",", metadata[1:]))
            return body, fresh if volatility else {name: index.get(name) for name in ("generation_id", "updated_at")}
        except (OSError, ValueError, TypeError, KeyError):
            return None


def _write_chain_view(key: str, payload: dict[str, object]) -> bool:
    # Serialize writers, not readers: prepare off the publication lock so
    # a heavy surface cannot prevent serving the previous complete snapshot.
    with _chain_view_lock(f"{key}-writer"):
        # Child projections are written under their parent's writer; guard the generation once.
        previous = None if key.endswith(("-volatility", "-compact")) else _chain_view_metadata(key)
        if previous is not None:
            clock = "published_at" if previous.get("published_at") and payload.get("published_at") else "updated_at"
            before = pd.to_datetime(previous.get(clock), utc=True, errors="coerce")
            incoming = pd.to_datetime(payload.get(clock), utc=True, errors="coerce")
            if pd.notna(before) and (pd.isna(incoming) or incoming < before):
                return False
        _CHAIN_VIEW_ROOT.mkdir(parents=True, exist_ok=True)
        target = _chain_view_path(key)
        temporary = target.with_suffix(f".{uuid4().hex}.tmp")
        versioned = {**payload, "_chain_view_schema_version": _CHAIN_VIEW_SCHEMA_VERSION}
        metadata_fields = _CHAIN_VIEW_FRESHNESS_FIELDS | (_CHAIN_VOLATILITY_CONTEXT_FIELDS if key.endswith("-volatility") else set())
        # The current view is a complete JSON prefix. Surface history follows
        # it in the same file: no duplicate multi-MB wire cache or JSON parser.
        current = {name: value for name, value in versioned.items()
                   if name != "surface_history" and name not in metadata_fields}
        # Keep only the small, age-sensitive metadata at the end. The reader
        # can refresh it without decoding/copying the contract array.
        metadata = {name: value for name, value in versioned.items() if name in metadata_fields}
        current.update(metadata)
        current_bytes, metadata_offset = 0, 0
        current_hash = hashlib.sha256()

        def encoded_fragments(value):
            # ponytail: buffer one record/snapshot, not a full history;
            # split its points only if one item exceeds the measured budget.
            if isinstance(value, list):
                yield b"["
                for index, item in enumerate(value):
                    if index:
                        yield b","
                    yield json.dumps(item, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
                yield b"]"
            else:
                yield json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")

        try:
            with temporary.open("wb") as output:
                def write_current(fragment):
                    nonlocal current_bytes
                    output.write(fragment)
                    current_hash.update(fragment)
                    current_bytes += len(fragment)

                write_current(b"{")
                for index, (name, value) in enumerate(current.items()):
                    if name == next(iter(metadata)):
                        metadata_offset = current_bytes if index else 0
                    if index:
                        write_current(b",")
                    # Let JSON enforce its object-key rules, including legacy numeric keys.
                    key_prefix = json.dumps({name: 0}, separators=(",", ":"), ensure_ascii=False, allow_nan=False)[1:-2]
                    write_current(key_prefix.encode("utf-8"))
                    for fragment in encoded_fragments(value):
                        write_current(fragment)
                # The wire prefix ends here with a virtual closing brace; the
                # full snapshot appends history before its actual closing brace.
                current_hash.update(b"}")
                current_bytes += 1
                if "surface_history" in versioned:
                    output.write(b',"surface_history":')
                    for fragment in encoded_fragments(versioned["surface_history"]):
                        output.write(fragment)
                output.write(b"}")
            with _chain_view_lock(key):
                if not _replace_snapshot(temporary, target):
                    raise OSError("Could not publish the chain snapshot; previous view retained")
                stat = target.stat()
                rows = payload.get("records")
                index = {"schema": _CHAIN_VIEW_SCHEMA_VERSION, "freshness_version": 1, "rows": len(rows) if isinstance(rows, list) else 0,
                         "current_bytes": current_bytes, "sha256": current_hash.hexdigest(),
                         "metadata_offset": metadata_offset,
                         "mtime_ns": stat.st_mtime_ns, "size": stat.st_size,
                         **{name: payload.get(name) for name in ("generation_id", "updated_at")}}
                index_target = target.with_suffix(".wire.json")
                temporary = index_target.with_suffix(f".{uuid4().hex}.tmp")
                try:
                    temporary.write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
                    if not _replace_snapshot(temporary, index_target):
                        raise OSError("Could not publish the chain wire index")
                except OSError:
                    # A missing/stale index fails verification and falls
                    # back to the complete snapshot, never mixed records.
                    LOG.warning("Chain wire index unavailable; using the normal snapshot reader")
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        if not key.endswith(("-volatility", "-compact")):
            # Reuse the just-published fields, not another decode of its FULL JSON.
            _chain_view_metadata(key, published=versioned)
            _write_chain_view(f"{key}-volatility", _volatility_projection(payload))
            _write_chain_view(f"{key}-compact", _compact_chain_projection(payload))
            _queue_view_maintenance()
        return True


def _compact_chain_projection(payload: dict[str, object], columns: list[str] | None = None) -> dict[str, object]:
    """Transport the same rows/values with column names sent once, not per cell."""
    if payload.get("view") == "compact":
        return payload
    rows = payload.get("records", [])
    if columns is None:
        columns = list(dict.fromkeys(key for row in rows for key in row))
    return {**payload, "view": "compact", "record_columns": columns,
            "records": [[row.get(column) for column in columns] for row in rows]}


def _volatility_projection(payload: dict[str, object], include_surface_history: bool = False) -> dict[str, object]:
    """Small display projection of the same calculated generation, not a new model."""
    fields = {"underlying", "exchange", "venues", "instrument", "contract_id", "canonical_instrument_id",
              "expiry", "source_expiry", "strike", "dte", "mark_iv", "bid_iv", "ask_iv", "iv_source",
              "timestamp", "timestamp_source", "exchange_timestamp", "received_timestamp", "underlying_price", "option_type", "open_interest_underlying", "volume_underlying"}
    result = {key: value for key, value in payload.items() if key not in {"records", "surface_history", "ticker_summaries", "delta_coverage", "exposure_model"}}
    result["records"] = [{key: value for key, value in row.items() if key in fields} for row in payload.get("records", [])]
    quant = payload.get("volatility_quant") or {}
    crash = quant.get("crash_probability") or {}
    if crash and payload.get("view") != "volatility":
        expirations = {expiry_timestamp(row.get("expiry")) for row in crash.get("expirations", [])}
        expirations.discard(pd.NaT)
        quote_fields = {"expiry", "source_expiry", "option_type", "strike", "bid_usd", "ask_usd", "underlying_price"}
        quotes = volatility_maturity_frame(pd.DataFrame([
            {key: value for key, value in row.items() if key in quote_fields}
            for row in payload.get("records", [])
        ]), payload.get("updated_at"))
        if {"expiry", "option_type"}.issubset(quotes):
            quotes = quotes.loc[quotes.option_type.astype(str).str.upper().isin({"P", "PUT"})]
            if expirations:
                quotes = quotes.loc[quotes.expiry.map(expiry_timestamp).isin(expirations)]
        if {"expiry", "strike", "bid_usd", "ask_usd", "underlying_price"}.issubset(quotes):
            for field in ("strike", "bid_usd", "ask_usd", "underlying_price"):
                quotes[field] = pd.to_numeric(quotes[field], errors="coerce")
            quotes = quotes.replace([float("inf"), -float("inf")], float("nan")).dropna(subset=["strike", "bid_usd", "ask_usd", "underlying_price"])
            quotes = quotes.loc[quotes.bid_usd.ge(0) & quotes.ask_usd.ge(quotes.bid_usd)
                                & quotes.strike.gt(0) & quotes.strike.lt(quotes.underlying_price)]
            curves = quotes.groupby(["expiry", "strike"], as_index=False)[["bid_usd", "ask_usd"]].median()
            result["volatility_quant"] = {**quant, "crash_probability": {**crash, "quote_curves": records(curves)}}
    if "metric_history" in payload:
        history_fields = {*VOLATILITY_HISTORY_FIELDS, "timestamp", "symbol", "scope_id", "skew_method", "realized_vol_method", "history_method", "history_source", "generation_id", "input_fingerprint", "iv_method", "metric_schema_version", "methodology_version", "quality_state"}
        result["metric_history"] = [{key: value for key, value in row.items() if key in history_fields} for row in payload.get("metric_history") or []]
    if result["records"] and payload.get("updated_at") and payload.get("view") != "volatility":
        result["records"] = records(volatility_maturity_frame(pd.DataFrame(result["records"]), payload["updated_at"]))
        from app.services.volatility_archive import reference_for_payload
        result["volatility_okx_reference"] = reference_for_payload(payload)
    if include_surface_history:
        result["surface_history"] = payload.get("surface_history", [])
    previous_terms = [item for item in payload.get("surface_history", []) if item.get("scope_id") == payload.get("history_scope_id")
                      and item.get("term_method") == "ATM_NEAREST_LOG_MONEYNESS_MARK_IV_V1" and item.get("term_structure")
                      and pd.to_datetime(item.get("timestamp"), utc=True, errors="coerce") < pd.to_datetime(payload.get("updated_at"), utc=True, errors="coerce")]
    if previous_terms:
        previous = max(previous_terms, key=lambda item: pd.to_datetime(item["timestamp"], utc=True))
        result["previous_term_snapshot"] = {name: previous.get(name) for name in ("timestamp", "scope_id", "term_method", "term_structure", "generation_id")}
        result["previous_term_snapshot"]["observations"] = []
    result["view"] = "volatility"
    return result


def _volatility_view_freshness(payload: dict[str, object], updating: bool) -> dict[str, object]:
    result = {**payload, "updating": updating}
    # Empty construction times are not market observations.
    if "records" in payload and not payload["records"] and not payload.get("ticker_summaries"):
        state = str((payload.get("meta") or {}).get("data_state") or payload.get("sync_state") or "NO_DATA")
        result["freshness"] = "UPDATING" if state == "SYNCHRONIZING" or updating else "NO DATA"
        result["data_age_seconds"] = None
        if isinstance(payload.get("scope"), str):
            result["scope"] = " · ".join(result["freshness"] if part in {"LIVE", "DELAYED"} else part
                                           for part in payload["scope"].split(" · "))
        if isinstance(payload.get("meta"), dict):
            result["meta"] = {**payload["meta"], "freshness_ms": None}
            if result["meta"].get("scope") == payload.get("scope"):
                result["meta"]["scope"] = result.get("scope")
        return result
    try:
        observed = pd.to_datetime(payload.get("updated_at", payload.get("timestamp")), utc=True, errors="raise")
        age = max(0.0, (pd.Timestamp.now(tz="UTC") - observed).total_seconds()) if pd.notna(observed) else None
    except (TypeError, ValueError):
        age = None
    result["data_age_seconds"] = age
    result["freshness"] = "LAST AVAILABLE" if age is None or age > 600 else "DELAYED" if age > 120 else "LIVE"
    if result["freshness"] != "LIVE" and isinstance(payload.get("scope"), str):
        result["scope"] = " · ".join(result["freshness"] if part in {"LIVE", "DELAYED"} else part
                                       for part in payload["scope"].split(" · "))
    if isinstance(payload.get("meta"), dict):
        meta = {**payload["meta"], "freshness_ms": None if age is None else age * 1000}
        if "scope" in meta and isinstance(result.get("scope"), str) and meta["scope"] == payload.get("scope"):
            meta["scope"] = result["scope"]
        threshold = {"READY": _LIVE_VIEW_SECONDS, "PARTIAL": _DELAYED_VIEW_SECONDS}.get(meta.get("data_state"))
        if threshold is not None and (age is None or age > threshold):
            # Consumers prioritize canonical state over the legacy freshness
            # label. Age the retained evidence, never its market timestamp.
            meta["data_state"] = result["sync_state"] = "STALE"
            for target in (result, meta):
                target["completeness"] = {**(target.get("completeness") or {}), "complete": False}
                reasons = list(target.get("missing_reasons") or [])
                if STALE_RETAINED_REASON not in reasons:
                    reasons.append(STALE_RETAINED_REASON)
                target["missing_reasons"] = reasons
        result["meta"] = meta
    return result


def _full_chain_view_freshness(payload: dict[str, object]) -> dict[str, object]:
    if not any(name in payload for name in _CHAIN_VIEW_FRESHNESS_FIELDS - {"updated_at", "_chain_view_schema_version"}):
        return payload
    refreshed = _volatility_view_freshness(payload, bool(payload.get("updating")))
    updates = {name: refreshed[name] for name in _CHAIN_VIEW_FRESHNESS_FIELDS if name in payload}
    if all(value == payload[name] for name, value in updates.items()):
        return payload
    return {**payload, **updates}


def _run_chain_view_job(build: Callable, *args):
    # ponytail: one full analytical payload at a time; warm wire reads never wait.
    with _chain_build_slots:
        return build(*args)


def _finish_chain_view_refresh(key: str) -> None:
    with _chain_view_guard:
        _chain_view_refreshing.discard(key)
        pending = _chain_source_pending.pop(key, None)
        if pending is not None:
            _chain_source_checked_at.pop(key, None)
    if pending is not None and not CONNECTORS.stopping:
        _schedule_chain_source_refresh(*pending)


def _build_chain_view(
    key: str,
    symbol: str,
    snapshot,
    risk_history: pd.DataFrame,
    requested_sources: list[str] | None = None,
) -> None:
    try:
        payload = chain_response(
            symbol, snapshot, risk_history,
            cached_market_trades(symbol, list(snapshot.exchanges)),
            requested_sources=requested_sources,
            render_if=lambda: not CONNECTORS.stopping,
        )
        if payload is None:
            return
        if _write_chain_view(key, payload) is False:
            return
    finally:
        _finish_chain_view_refresh(key)
    _mark_read_model_publication("chain", payload)


def _schedule_chain_view_refresh(
    key: str,
    symbol: str,
    snapshot,
    risk_history: pd.DataFrame,
    requested_sources: list[str] | None = None,
) -> None:
    with _chain_view_guard:
        if key in _chain_view_refreshing:
            return
        _chain_view_refreshing.add(key)
    Thread(
        target=_run_chain_view_job,
        args=(_build_chain_view, key, symbol, snapshot, risk_history.copy(), requested_sources),
        name=f"chain-view-{symbol.lower()}",
        daemon=True,
    ).start()


def _chain_risk_history(symbol: str) -> pd.DataFrame:
    """Read the compact candle projection used by chain analytics."""
    cached_candles = MarketRepository().latest_frame(
        "normalized", "all", f"spot_candles_{symbol.lower()}_1d"
    )
    if not cached_candles.empty and {"timestamp", "close"}.issubset(cached_candles.columns):
        return cached_candles[["timestamp", "close"]].rename(columns={"close": "spot"})
    return pd.DataFrame(columns=["timestamp", "spot"])


def _refresh_chain_view_from_source(
    key: str,
    symbol: str,
    active_venues: list[str],
    mode: str,
    displayed_updated_at: str,
    displayed_generation: str = "",
    raw_snapshot: MarketSnapshot | None = None,
) -> None:
    """Refresh a ready view without holding the caller's HTTP response."""
    published = False
    try:
        if CONNECTORS.stopping:
            return
        # A job may have waited for the shared build slot while newer quotes
        # arrived. Consume that coalesced request before doing obsolete work.
        with _chain_view_guard:
            pending = _chain_source_pending.pop(key, None)
        if pending is not None:
            incoming = pending[-1]
            if incoming is not None:
                incoming_clock = pd.to_datetime(incoming.published_at or incoming.updated_at, utc=True, errors="coerce")
                current_clock = pd.to_datetime(raw_snapshot.published_at or raw_snapshot.updated_at, utc=True, errors="coerce") if raw_snapshot is not None else pd.NaT
                if raw_snapshot is None or (pd.notna(incoming_clock) and (pd.isna(current_clock) or incoming_clock >= current_clock)):
                    _, symbol, active_venues, mode, displayed_updated_at, displayed_generation, raw_snapshot = pending
        # The collector may already have published a newer in-memory snapshot.
        # Rebuild from it immediately instead of performing another Internet
        # fan-out and leaving the visible ready-view one refresh behind.
        snapshot = raw_snapshot if raw_snapshot is not None else load_chain(symbol, active_venues, "RAW", "system", revalidate_async=True)
        def unchanged(value: MarketSnapshot) -> bool:
            if displayed_generation:
                return str(value.generation_id or "") == displayed_generation
            return str(value.updated_at or "") == displayed_updated_at
        # load_chain already schedules a single-flight upstream refresh when
        # expired. Forcing another here duplicated the expensive collection.
        if raw_snapshot is not None or unchanged(snapshot):
            siblings = [_chain_view_metadata(_chain_view_key(symbol, sibling, active_venues))
                        for sibling in ("RAW", "AGGREGATED")]
            if all(value and (str(value.get("generation_id") or "") == str(snapshot.generation_id)
                              if snapshot.generation_id else str(value.get("updated_at") or "") == str(snapshot.updated_at))
                   for value in siblings):
                return
        raw_snapshot = snapshot
        aggregated_snapshot = derive_aggregated_chain_snapshot(raw_snapshot)
        risk_history = _chain_risk_history(symbol)
        trades = cached_market_trades(symbol, active_venues)
        if CONNECTORS.stopping:
            return
        views_written = False
        for view_mode, view_snapshot in (("RAW", raw_snapshot), ("AGGREGATED", aggregated_snapshot)):
            payload = chain_response(
                symbol, view_snapshot, risk_history, trades,
                requested_sources=active_venues,
                render_if=lambda: views_written or not CONNECTORS.stopping,
            )
            if payload is None:
                continue  # Finish both histories without replacing the coherent visible pair.
            if _write_chain_view(_chain_view_key(symbol, view_mode, active_venues), payload) is False:
                return
            views_written = True
            publication = _read_model_publication_context(payload)
            publication.pop("scope", None)  # Both RAW and AGGREGATED were written.
            # The published RAW response is not an input to the AGG build.
            del payload
        published = views_written
    except Exception:
        LOG.warning("Chain refresh failed for %s; retaining the last snapshot", symbol, exc_info=True)
    finally:
        _finish_chain_view_refresh(key)
    if published:
        _mark_read_model_publication("chain", publication)


def _schedule_chain_source_refresh(
    key: str,
    symbol: str,
    active_venues: list[str],
    mode: str,
    displayed_updated_at: str,
    displayed_generation: str = "",
    raw_snapshot: MarketSnapshot | None = None,
) -> None:
    # Both modes share collection; a publication event must not cause another
    # upstream fan-out immediately after the just-published result is read.
    key = _chain_view_key(symbol, "RAW", active_venues)
    with _chain_view_guard:
        if key in _chain_view_refreshing:
            # Keep one lightweight request; the worker reads the latest inputs after acquiring its slot.
            previous = _chain_source_pending.get(key)
            retained = previous[-1] if previous else None
            if retained is not None and (raw_snapshot is None or pd.to_datetime(raw_snapshot.published_at or raw_snapshot.updated_at, utc=True, errors="coerce") < pd.to_datetime(retained.published_at or retained.updated_at, utc=True, errors="coerce")):
                return
            _chain_source_pending[key] = (key, symbol, list(active_venues), mode, displayed_updated_at, displayed_generation, raw_snapshot)
            return
        if raw_snapshot is None and monotonic() - _chain_source_checked_at.get(key, float("-inf")) < 15.0:
            return
        _chain_source_checked_at[key] = monotonic()
        _chain_view_refreshing.add(key)
    Thread(
        target=_run_chain_view_job,
        args=(_refresh_chain_view_from_source, key, symbol, list(active_venues), mode, displayed_updated_at, displayed_generation, raw_snapshot),
        name=f"chain-source-{symbol.lower()}",
        daemon=True,
    ).start()


def _chain_source_loaded(key: str, future: Future[dict[str, object]]) -> None:
    with _chain_view_guard:
        if _chain_source_inflight.get(key) is future:
            _chain_source_inflight.pop(key, None)
    try:
        future.result()
    except Exception:
        LOG.warning("Chain source task failed for %s; keeping the explicit pending state", key, exc_info=True)
        return


def _chain_payload_from_source(key: str, symbol: str, active_venues: list[str], mode: str) -> dict[str, object]:
    snapshot = load_chain(symbol, active_venues, mode, "system")
    payload = chain_response(
        symbol, snapshot, _chain_risk_history(symbol),
        cached_market_trades(symbol, active_venues),
        requested_sources=active_venues,
    )
    try:
        if _write_chain_view(key, payload) is not False:
            _mark_read_model_publication("chain", payload)
    except OSError:
        pass
    return payload


def _submit_chain_source_task(
    key: str, symbol: str, active_venues: list[str], mode: str
) -> Future[dict[str, object]]:
    future: Future[dict[str, object]] = Future()

    def run() -> None:
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(
                _run_chain_view_job(_chain_payload_from_source, key, symbol, active_venues, mode)
            )
        except BaseException as error:
            future.set_exception(error)

    Thread(target=run, name=f"chain-source-{symbol.lower()}", daemon=True).start()
    return future


def _chain_fallback_payload(symbol: str, active_venues: list[str], mode: str) -> dict[str, object]:
    chain = pd.DataFrame()
    updated_at = datetime.now(timezone.utc).isoformat()
    snapshot = MarketSnapshot(
        chain,
        f"{mode.upper()} · SOURCE REFRESH PENDING",
        tuple(active_venues),
        ("source_refresh_pending",),
        DataState.SYNCHRONIZING,
        updated_at,
    )
    return chain_response(
        symbol, snapshot, pd.DataFrame(), pd.DataFrame(),
        requested_sources=active_venues,
        persist_history=False,
    )


def _load_chain_payload_with_budget(key: str, symbol: str, active_venues: list[str], mode: str) -> dict[str, object]:
    with _chain_view_guard:
        future = _chain_source_inflight.get(key)
        if future is None:
            future = _submit_chain_source_task(key, symbol, list(active_venues), mode)
            _chain_source_inflight[key] = future
            future.add_done_callback(lambda completed, view_key=key: _chain_source_loaded(view_key, completed))
    # Let an already-hot worker publish its factual view, but never hold first
    # paint for a market/historical rebuild.
    try:
        return future.result(timeout=_CHAIN_SOURCE_SYNC_BUDGET_SECONDS)
    except FutureTimeout:
        return _chain_fallback_payload(symbol, active_venues, mode)
    except Exception:
        return _chain_fallback_payload(symbol, active_venues, mode)


def _session_id(value: str | None) -> str:
    return _find_issued_session(value, refresh=True) or _issue_session()


def _coverage_freshness_summary(
    rows: list[dict[str, object]],
) -> tuple[dict[str, int], dict[str, bool]]:
    summary = {"fresh": 0, "delayed": 0, "stale": 0, "empty": 0, "current": 0, "total": 0}
    current_by_exchange: dict[str, bool] = {}
    for row in rows:
        summary["total"] += 1
        exchange = str(row.get("exchange") or "").lower()
        freshness = str(row.get("freshness") or "EMPTY").upper()
        if freshness == "FRESH":
            summary["fresh"] += 1
        elif freshness == "DELAYED":
            summary["delayed"] += 1
        elif freshness == "STALE":
            summary["stale"] += 1
        else:
            summary["empty"] += 1
        is_current = freshness in {"FRESH", "DELAYED"}
        if is_current:
            summary["current"] += 1
        if exchange:
            current_by_exchange[exchange] = is_current if exchange not in current_by_exchange else current_by_exchange[exchange] and is_current
    return summary, current_by_exchange


def _status(session_id: str) -> dict[str, object]:
    try:
        statuses = METADATA.venue_statuses()
    except Exception:
        # Operational metadata is diagnostic.  A transient cache writer must
        # never make the local API look unavailable to the frontend.
        statuses = []
    try:
        coverage_rows = METADATA.coverage_diagnostics()
    except Exception:
        coverage_rows = []
    coverage_summary, _ = _coverage_freshness_summary(coverage_rows)
    collector = MARKET_COLLECTOR.status()
    observed_at_values: list[datetime] = []
    source_success_values: list[datetime] = []
    for value in dict(collector.get("last_observed_at") or {}).values():
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            observed_at_values.append(parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc))
        except (TypeError, ValueError):
            continue
    for value in dict(collector.get("last_success") or {}).values():
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            source_success_values.append(parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc))
        except (TypeError, ValueError):
            continue
    latest_tape_observation = max(observed_at_values, default=None)
    latest_observation = max((*observed_at_values, *source_success_values), default=None)
    observation_age = (
        max(0.0, (datetime.now(timezone.utc) - latest_observation.astimezone(timezone.utc)).total_seconds())
        if latest_observation is not None else None
    )
    cycle_seconds = float(collector.get("last_cycle_seconds") or 0.0)
    observation_deadline = max(180.0, cycle_seconds * 2.5)
    observations_current = observation_age is not None and observation_age <= observation_deadline
    status_by_venue = {str(item.get("exchange") or "").lower(): item for item in statuses}
    effective_statuses = []
    cycle_completed = bool(collector.get("last_cycle_at"))
    for exchange in MARKET_EXCHANGES:
        item = status_by_venue.get(exchange, {"exchange": exchange})
        effective_state, age_seconds = _venue_state(item)
        effective_statuses.append({**item, "effective_state": effective_state, "age_seconds": age_seconds})
    option_streams = PUBLIC_OPTION_TRADE_HUB.status()
    transport_state, transport_degraded_venues, venue_transport_states = summarize_transport_health(
        {
            str(venue): value for venue, value in dict(option_streams.get("transports") or {}).items()
            if isinstance(value, dict)
        },
        hub_running=bool(option_streams.get("running")) or (
            bool(collector.get("running")) and bool(collector.get("writer")) and cycle_completed
        ),
    )
    effective_statuses = reconcile_source_health_with_transports(
        effective_statuses,
        venue_transport_states,
    )
    # A quiet option tape is not an outage. Venue health comes from successful
    # source requests or a fresh central WebSocket. Dataset coverage remains
    # visible in coverage_summary, but does not describe transport liveness.
    has_current_source = observations_current or any(
        item.get("effective_state") == "LIVE" for item in effective_statuses
    )
    service_state, degraded_venues, venue_states = summarize_service_health(
        effective_statuses,
        collector_running=bool(collector.get("running")),
        collector_writer=bool(collector.get("writer")),
        observations_current=has_current_source,
    )
    return {
        "api_revision": API_REVISION,
        "capabilities": API_CAPABILITIES,
        "session_id": session_id,
        "market_venues": list(MARKET_EXCHANGES),
        "market_data_mode": "PUBLIC",
        "service_state": service_state,
        "transport_state": transport_state,
        "observation_age_seconds": observation_age,
        "last_tape_observation_at": latest_tape_observation.isoformat() if latest_tape_observation else None,
        "degraded_venues": degraded_venues,
        "source_degraded_venues": degraded_venues,
        "transport_degraded_venues": transport_degraded_venues,
        "venue_states": venue_states,
        "venue_transport_states": venue_transport_states,
        "coverage_summary": coverage_summary,
        "available_venues": list(MARKET_EXCHANGES + EXPERIMENTAL_EXCHANGES),
        "collector": collector,
        "realtime_options": option_streams,
        "realtime_candles": PUBLIC_SPOT_CANDLE_HUB.stats(),
        "realtime_market_updates": _market_update_stats(),
        "request_diagnostics": _request_diagnostics(),
    }


def _venue_state(row: dict[str, object]) -> tuple[str, float | None]:
    """Return an honest current state without mutating the stored event."""
    timestamp = row.get("last_success_at")
    try:
        observed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        age_seconds = max(0.0, (datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        age_seconds = None
    state = str(row.get("state") or "SYNCHRONIZING")
    if state == "LIVE" and (age_seconds is None or age_seconds > 600):
        state = "STALE"
    return state, round(age_seconds, 3) if age_seconds is not None else None


def _require_session(session_id: str | None) -> tuple[str, list[str]]:
    value = _find_issued_session(session_id, refresh=True) or "public"
    return value, list(MARKET_EXCHANGES)


def _require_websocket_session(socket: WebSocket) -> None:
    if not _websocket_origin_allowed(socket):
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="origin not allowed")
    if _desktop_auth_enabled() and not _valid_desktop_secret(_websocket_desktop_secret(socket)):
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="desktop capability required")
    session_id = _websocket_protocol_session(socket)
    if _find_issued_session(session_id, refresh=True) is None:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="session required")


def _request_desktop_shutdown() -> None:
    with _desktop_shutdown_guard:
        if _desktop_shutdown_complete.is_set():
            return
        _desktop_shutdown_requested.set()
        _shutdown_market_services()
        _desktop_shutdown_complete.set()
        callback = getattr(app.state, "request_shutdown", None)
        if callable(callback):
            callback()


def _select_market_venues(available: list[str], requested: list[str] | None) -> list[str]:
    """Return a stable, authorized subset for RAW market-data requests."""
    # FastAPI resolves Query() to a list for HTTP requests. Direct Python
    # callers (including local unit tests and integrations) receive the Query
    # descriptor itself when the optional argument is omitted.
    if requested is None or not isinstance(requested, (list, tuple)):
        return available
    normalized = list(dict.fromkeys(item.strip().lower() for item in requested if item.strip()))
    unknown = sorted(set(normalized).difference(available))
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unsupported market venue selection: {', '.join(unknown)}.")
    selected = [venue for venue in available if venue in normalized]
    if not selected:
        raise HTTPException(status_code=400, detail="Select at least one market venue.")
    return selected


def _market_symbol(value: str) -> str:
    symbol = value.strip().upper()
    if not symbol or len(symbol) > 24 or not all(character.isalnum() or character in {"-", "_"} for character in symbol):
        raise HTTPException(status_code=400, detail="A valid public option underlying is required.")
    return symbol


def health(x_terminal_session: str | None = Header(default=None)) -> dict[str, object]:
    status = _status(_session_id(x_terminal_session))
    return {key: status[key] for key in ("session_id", "market_venues", "available_venues")}


def health_v1(x_terminal_session: str | None = Header(default=None)) -> dict[str, object]:
    return _status(_session_id(x_terminal_session))


def bootstrap(x_terminal_session: str | None = Header(default=None)) -> dict[str, object]:
    """Return the tiny contract required to paint the terminal shell.

    Full venue, collector and transport diagnostics intentionally remain on
    ``/api/v1/health``.  Computing them before React can mount made cold starts
    contend with the collector and delayed the first useful paint by seconds.
    The frontend reconciles this provisional state with full health
    immediately after the shell is visible.
    """
    return {
        "api_revision": API_REVISION,
        "capabilities": API_CAPABILITIES,
        "session_id": _session_id(x_terminal_session),
        "market_venues": list(MARKET_EXCHANGES),
        "market_data_mode": "PUBLIC",
        "service_state": "SYNCHRONIZING",
        "transport_state": "SYNCHRONIZING",
        "degraded_venues": [],
        "source_degraded_venues": [],
        "transport_degraded_venues": [],
        "venue_states": {},
        "venue_transport_states": {},
        "available_venues": list(MARKET_EXCHANGES + EXPERIMENTAL_EXCHANGES),
        "collector": {
            "running": True,
            "symbols": [],
            "venues": list(MARKET_EXCHANGES),
            "last_cycle_at": None,
            "last_cycle_seconds": None,
            "last_success": {},
            "last_error": {},
        },
    }


@app.get("/api/health")
async def health_route(x_terminal_session: str | None = Header(default=None)) -> dict[str, object]:
    """Keep liveness independent from the worker queue used by data views."""
    return health(x_terminal_session)


@app.get("/api/v1/bootstrap")
async def bootstrap_route(x_terminal_session: str | None = Header(default=None)) -> dict[str, object]:
    """Paint-ready status; full live diagnostics follow asynchronously."""
    return bootstrap(x_terminal_session)


@app.get("/api/v1/health")
async def health_v1_route(x_terminal_session: str | None = Header(default=None)) -> dict[str, object]:
    """Return status even while large tables are being serialized."""
    return health_v1(x_terminal_session)


@app.get("/api/desktop/health")
async def desktop_health_route(
    x_optionmesh_desktop_secret: str | None = Header(default=None, alias=_DESKTOP_SECRET_HEADER),
) -> dict[str, object]:
    _require_desktop_capability(x_optionmesh_desktop_secret)
    return {
        "ok": True,
        "api_revision": API_REVISION,
        "desktop": True,
        "runtime_paths": RUNTIME_PATHS.as_dict(),
    }


@app.post("/api/desktop/shutdown")
async def desktop_shutdown_route(
    x_optionmesh_desktop_secret: str | None = Header(default=None, alias=_DESKTOP_SECRET_HEADER),
) -> dict[str, object]:
    _require_desktop_capability(x_optionmesh_desktop_secret)
    try:
        await asyncio.to_thread(_request_desktop_shutdown)
    except Exception:
        LOG.exception("Desktop shutdown refused: durable completion was not confirmed")
        raise HTTPException(status_code=503, detail="Durable shutdown not confirmed; pending facts are retained") from None
    return {"shutdown": "requested"}


@app.get("/api/v1/agent/status")
def agent_status() -> dict[str, object]:
    # External readers do not need a terminal session, request activity or worker logs.
    current = _status("public")
    return {field: current[field] for field in (
        "api_revision", "capabilities", "market_venues", "available_venues", "market_data_mode",
        "service_state", "transport_state", "observation_age_seconds", "last_tape_observation_at",
        "degraded_venues", "venue_states", "venue_transport_states", "coverage_summary",
    )}


@app.get("/api/v1/venues/status")
def venue_status() -> dict[str, object]:
    observed = {str(row["exchange"]): row for row in METADATA.venue_statuses()}
    def venue_row(exchange: str) -> dict[str, object]:
        stored = observed.get(exchange, {})
        state, age_seconds = _venue_state(stored)
        enabled = exchange in MARKET_EXCHANGES
        return {
            "exchange": exchange,
            "state": state if enabled else "FAILED",
            "enabled": enabled,
            "message": None if enabled else "Experimental connector disabled: the provider's documented public host is not reachable.",
            "last_success_at": stored.get("last_success_at"),
            "last_error_at": stored.get("last_error_at"),
            "last_error": stored.get("last_error"),
            "age_seconds": age_seconds,
            "latency_ms": stored.get("latency_ms"),
            "capabilities": CONNECTOR_TYPES[exchange].capabilities().as_dict(),
        }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "venues": [venue_row(exchange) for exchange in MARKET_EXCHANGES + EXPERIMENTAL_EXCHANGES],
    }


@app.get("/api/v1/coverage")
def coverage() -> dict[str, object]:
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "coverage": METADATA.coverage_diagnostics()}


@app.get("/api/v1/gaps")
def gaps() -> dict[str, object]:
    return {"gaps": METADATA.gaps()}


@app.get("/api/v1/diagnostics")
def diagnostics() -> dict[str, object]:
    venue_payload = venue_status()
    coverage_rows = METADATA.coverage_diagnostics()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "collector": MARKET_COLLECTOR.status(),
        "status": _status("public"),
        "venues": venue_payload["venues"],
        "coverage": coverage_rows,
        "gaps": METADATA.gaps(),
        "summary": {
            "fresh": sum(row["freshness"] == "FRESH" for row in coverage_rows),
            "delayed": sum(row["freshness"] == "DELAYED" for row in coverage_rows),
            "stale": sum(row["freshness"] in {"STALE", "EMPTY"} for row in coverage_rows),
        },
    }


def _recorded_volatility_history(context: dict, lower: object, upper: object) -> bytes:
    # Reuse the bounded view cache, not another contract/DataFrame cache. A
    # publication or UTC checkpoint invalidates immediately; the one-second
    # ceiling also covers a writer whose publication has not arrived yet.
    identity = {name: context.get(name) for name in _CHAIN_VOLATILITY_CONTEXT_FIELDS | {"updated_at"}}
    identity.update(lower=str(lower), upper=str(upper), publication=_read_model_publication()[0],
                    checkpoint=pd.Timestamp.now(tz="UTC").floor("15min").isoformat())
    key = "volatility-history-wire:" + hashlib.sha256(json.dumps(identity, sort_keys=True, default=str).encode()).hexdigest()
    cached = _view_cache_get(key, 1.0)
    if cached is not None:
        return cached["body"]
    history = volatility_history_payload(context, lower, upper)
    body = JSONResponse({"volatility_history": {**history, "source": "recorded"},
                         "volatility_history_source": "recorded"}).body
    # A long annual history still works, without retaining a large response.
    if len(body) <= 1024 * 1024:
        _view_cache_put(key, {"body": body})
    return body


@app.get("/api/chain", response_model=dict[str, object])
@app.get("/api/v1/chain", response_model=dict[str, object])
def option_chain(
    symbol: str,
    mode: Literal["RAW", "AGGREGATED"] = "AGGREGATED",
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    view: Literal["FULL", "volatility", "compact", "quotes"] = "FULL",
    include_surface_history: bool | None = None,
    history_from: datetime | None = None,
    history_to: datetime | None = None,
    volatility_history_source: Literal["recorded", "okx_reconstructed", "delta_mark"] = "recorded",
) -> dict[str, object] | Response:
    session_id, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues) if mode == "RAW" else available_venues
    symbol = _market_symbol(symbol)
    if view == "quotes":
        def quote_payload():
            snapshot = load_chain(symbol, active_venues, mode, "system")
            enriched = attach_trade_price_statistics(snapshot.chain, cached_market_trades(symbol, active_venues))
            calculated = calculate_exposures(enriched)
            columns = (
                "exchange", "venues", "underlying", "instrument", "contract_id", "canonical_instrument_id",
                "timestamp", "expiry", "source_expiry", "dte", "strike", "option_type", "quote_currency",
                "settlement_currency", "contract_multiplier", "contract_size", "multiplier", "settlement_type",
                "settlement_style", "exercise_type", "exercise_style", "price_currency", "underlying_price",
                "pricing_basis", "aggregation_contract_terms",
                "bid_usd", "ask_usd", "bid", "ask", "mark_usd", "mark", "last_usd", "last_price", "last",
                "mark_iv", "iv", "delta", "delta_source", "gamma", "vega", "theta", "vanna", "charm", "theo",
                "volume_underlying", "volume_24h", "volume", "open_interest_underlying", "open_interest",
            )
            payload = {"symbol": symbol, **snapshot_metadata(snapshot, frame=calculated, requested_sources=active_venues),
                       "records": records(_project_frame(calculated, columns))}
            return _compact_chain_projection(payload)

        def quote_pending():
            empty = MarketSnapshot(pd.DataFrame(), mode, (), state=DataState.SYNCHRONIZING, requested_venues=tuple(active_venues))
            return {"symbol": symbol, **snapshot_metadata(empty, requested_sources=active_venues), "records": [], "updating": True}

        payload = _read_model_payload("chain-quotes", (symbol, mode, "quotes-v2", *sorted(active_venues)), 7.,
                                      quote_payload, lambda value: isinstance(value.get("records"), list), quote_pending)
        if not payload.get("records") and (payload.get("meta") or {}).get("data_state") == "SYNCHRONIZING":
            # Already-calculated same-scope quotes are usable during the first projection upgrade.
            wire = _read_chain_wire(f"{_chain_view_key(symbol, mode, active_venues)}-compact")
            if wire is not None:
                return Response(wire[0], media_type="application/json")
        return JSONResponse(_volatility_view_freshness(payload, bool(payload.get("updating"))))
    if view == "volatility" and history_from and history_to and pd.to_datetime(history_from, utc=True) >= pd.to_datetime(history_to, utc=True):
        raise HTTPException(status_code=422, detail="History start must precede history end")
    if view == "volatility" and history_from:
        boundary = pd.to_datetime(history_from, utc=True)
        if boundary >= pd.Timestamp.now(tz="UTC"):
            raise HTTPException(status_code=422, detail="History start must be in the past")
        if boundary < pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=366):
            raise HTTPException(status_code=422, detail="Volatility history is limited to 365 days")
    def display_history(value: dict[str, object]) -> dict[str, object] | Response:
        if view in ("FULL", "compact"):
            value = _full_chain_view_freshness(value)
            if view == "compact":
                value = _compact_chain_projection(value)
            return {key: item for key, item in value.items() if key != "surface_history"} if include_surface_history is False else value
        if volatility_history_source == "delta_mark":
            from app.services.volatility_delta import history_payload as delta_history, schedule_recent_catch_up
            if symbol == "BTC" and (mode == "AGGREGATED" or "delta" in active_venues):
                schedule_recent_catch_up(lambda: _mark_read_model_publication("chain"))
            return JSONResponse({**value, "volatility_history": delta_history(symbol, mode, active_venues, history_from, history_to),
                                 "volatility_history_source": "delta_mark"})
        if volatility_history_source == "okx_reconstructed":
            from app.services.volatility_archive import history_payload as archive_history
            history = archive_history(symbol, mode, active_venues, history_from, history_to)
            reference = value.get("volatility_okx_reference", {})
            if mode == "AGGREGATED":
                raw_view = _read_chain_view(_chain_view_key(symbol, "RAW", available_venues), view="volatility")
                reference = (raw_view or {}).get("volatility_okx_reference", {})
            history["current_reference"] = {} if history["reconstruction"].get("state") == "UNAVAILABLE" else reference
            return JSONResponse({**value, "volatility_history": history, "volatility_history_source": volatility_history_source})
        schedule_volatility_history(value, lambda: _mark_read_model_publication("chain"))
        # Persisted projections and history rows are already JSON-compatible.
        # Avoid FastAPI recursively copying every contract before encoding again.
        return JSONResponse({**value, "volatility_history": {**volatility_history_payload(value, history_from, history_to), "source": "recorded"}, "volatility_history_source": "recorded"})
    view_key = _chain_view_key(symbol, mode, active_venues)
    if view == "volatility" and not include_surface_history and volatility_history_source == "recorded":
        wire = _read_chain_wire(f"{view_key}-volatility")
        if wire is not None:
            body, context = wire
            _schedule_chain_source_refresh(view_key, symbol, active_venues, mode,
                                           str(context.get("updated_at") or ""), str(context.get("generation_id") or ""))
            schedule_volatility_history(context, lambda: _mark_read_model_publication("chain"))
            additions = _recorded_volatility_history(context, history_from, history_to)
            return Response(b"".join((memoryview(body)[:-1], b",", additions[1:])), media_type="application/json")
    if view in ("FULL", "compact") and include_surface_history is False:
        wire = _read_chain_wire(view_key if view == "FULL" else f"{view_key}-compact")
        if wire is not None:
            body, metadata = wire
            _schedule_chain_source_refresh(
                view_key, symbol, active_venues, mode,
                str(metadata.get("updated_at") or ""), str(metadata.get("generation_id") or ""),
            )
            return Response(body, media_type="application/json")
    ready_view = _read_chain_view(view_key, view=view) if view in ("volatility", "compact") and not include_surface_history else _read_chain_view(view_key)
    if ready_view is None and view in ("volatility", "compact"):
        ready_view = _read_chain_view(view_key)
    if ready_view is not None:
        # This is the startup fast path: deserialize one already calculated,
        # factual view and let SQLite/Internet freshness checks happen after
        # the browser has painted it.
        _schedule_chain_source_refresh(
            view_key, symbol, active_venues, mode,
            str(ready_view.get("updated_at") or ""),
            str(ready_view.get("generation_id") or ""),
        )
        if view == "volatility":
            with _chain_view_guard:
                updating = _chain_view_key(symbol, "RAW", active_venues) in _chain_view_refreshing
            # The version-checked persisted projection already has the exact
            # columns and maturity clock. Do not copy/filter every row again.
            projected = ready_view if ready_view.get("view") == "volatility" else _volatility_projection(ready_view, include_surface_history)
            return display_history(_volatility_view_freshness(projected, updating))
        return display_history(ready_view)
    try:
        payload = _load_chain_payload_with_budget(view_key, symbol, active_venues, mode)
        return display_history(_volatility_view_freshness(_volatility_projection(payload, include_surface_history), False)) if view == "volatility" else display_history(payload)
    except RuntimeError as error:
        fallback = _chain_fallback_payload(symbol, active_venues, mode)
        if fallback.get("records"):
            return display_history(_volatility_view_freshness(_volatility_projection(fallback, include_surface_history), True)) if view == "volatility" else display_history(fallback)
        raise HTTPException(status_code=502, detail=str(error)) from error


def _screener_page(payload: dict[str, object], page: int, page_size: int, query: str,
                   option_type: str, minimum_volume: float, sort_by: str, direction: str) -> dict[str, object]:
    """Filter the complete generation, then serialize only the requested page."""
    source_rows = payload.get("records", [])
    columns = payload.get("record_columns")
    key = {"ticker": "underlying", "expiry": "expiry", "strike": "strike", "volume": "volume_underlying",
           "oi": "open_interest_underlying", "iv": "mark_iv", "premium": "premium_notional_usd"}[sort_by]
    search_fields = ("underlying", "instrument", "expiry", "exchange", "venues", "strike")
    needed = list(dict.fromkeys(("option_type", "volume_underlying", key, *(search_fields if query.strip() else ()))))
    if columns:
        positions = {name: index for index, name in enumerate(columns)}
        selected_columns = [name for name in needed if name in positions]
        projected_rows = map(itemgetter(*(positions[name] for name in selected_columns)), source_rows) if selected_columns else []
        frame = pd.DataFrame(projected_rows, columns=selected_columns, index=range(len(source_rows)))
    else:
        frame = pd.DataFrame(source_rows, columns=needed)
    catalog_count = len(frame)
    sides = frame.get("option_type", pd.Series("", index=frame.index)).fillna("").astype(str).str.upper()
    mask = sides.isin(("C", "CALL", "P", "PUT"))
    if option_type != "ALL":
        mask &= sides.isin((option_type, "CALL" if option_type == "C" else "PUT"))
    volume = _numeric_frame_series(frame, "volume_underlying")
    if minimum_volume > 0:
        mask &= volume.ge(minimum_volume) & np.isfinite(volume)
    needle = query.strip().lower()
    if needle:
        search = pd.Series(False, index=frame.index)
        for field in search_fields:
            if field in frame:
                search |= frame[field].fillna("").astype(str).str.lower().str.contains(needle, regex=False)
        mask &= search
    frame = frame.loc[mask]
    values = frame.get(key, pd.Series(index=frame.index, dtype=object))
    if sort_by in {"ticker", "expiry"}:
        # Match the UI's numeric text sorting (e.g. XRP2 before XRP10).
        scores = values.fillna("").astype(str).map(lambda value: tuple((0, int(part)) if part.isdigit() else (1, part.casefold())
                                                                           for part in re.split(r"(\d+)", value)))
    else:
        scores = pd.to_numeric(values, errors="coerce")
        scores = scores.where(np.isfinite(scores))
        if sort_by in {"volume", "oi"}:
            scores = scores.where(scores.ge(0))
    order = scores.sort_values(ascending=direction == "asc", kind="stable", na_position="last").index
    filtered_count = len(frame)
    last_page = max(0, (filtered_count - 1) // page_size)
    active_page = min(page, last_page)
    indices = order[active_page * page_size:(active_page + 1) * page_size]
    page_rows = [source_rows[index] for index in indices]
    # Keep all output fields, but normalize only the selected page.
    output_columns = columns or list(dict.fromkeys(name for row in source_rows for name in row))
    selected = pd.DataFrame(page_rows, columns=output_columns)
    projected = {**payload, "records": records(selected), "view": "SCREENER_PAGE",
                 "pagination": {"page": active_page, "page_size": page_size, "total": filtered_count,
                                "catalog_count": catalog_count, "generation_id": payload.get("generation_id")}}
    projected.pop("record_columns", None)
    return _compact_chain_projection(projected)


def market_chain(
    mode: Literal["RAW", "AGGREGATED"] = "RAW",
    view: Literal["FULL", "SCREENER", "OI"] = "FULL",
    limit: int | None = None,
    scope: Literal["RAW", "AGGREGATED"] | None = Query(default=None, deprecated=True),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    compact: bool = False,
    oi_tickers_only: bool = False,
    page: int | None = None,
    page_size: int = 100,
    search: str = "",
    option_type: Literal["ALL", "C", "P"] = "ALL",
    minimum_volume: float = 0.,
    sort_by: Literal["ticker", "expiry", "strike", "volume", "oi", "iv", "premium"] = "volume",
    direction: Literal["asc", "desc"] = "desc",
):
    """Return every locally observed option ticker in one cache-first view."""
    # ``scope`` was used by several early clients. Accept it as a deprecated
    # alias so an AGGREGATED request can never silently fall back to RAW.
    if scope in ("RAW", "AGGREGATED"):
        mode = scope
    bounded_limit = max(100, min(int(limit), 10_000)) if limit is not None else None
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues) if mode == "RAW" else available_venues
    oi_tickers_only = oi_tickers_only and view == "OI"
    def pending(error: bool = False) -> dict[str, object]:
        snapshot = MarketSnapshot(
            pd.DataFrame(), mode, (), ("market_chain_snapshot_unavailable" if error else "market_chain_snapshot_pending",),
            DataState.FAILED if error else DataState.SYNCHRONIZING,
            requested_venues=tuple(active_venues),
        )
        return {**market_chain_response(snapshot, requested_sources=active_venues), "updating": not error}

    def build() -> dict[str, object]:
        try:
            payload = (_market_chain_payload(active_venues, mode, view, bounded_limit, oi_tickers_only=True)
                       if oi_tickers_only else _market_chain_payload(active_venues, mode, view, bounded_limit))
            if compact and view == "OI" and payload.get("ticker_summaries"):
                # These ticker-level references are already in the complete
                # summaries. Contract filters intentionally disable comparison;
                # repeating them in every contract adds megabytes, not evidence.
                repeated = {"average_volume_ticker", "call_average_volume_ticker", "put_average_volume_ticker",
                            "reference_volume_ticker", "call_reference_volume_ticker", "put_reference_volume_ticker",
                            "reference_current_volume_ticker", "call_reference_current_volume_ticker", "put_reference_current_volume_ticker",
                            "reference_state", "reference_reason", "reference_as_of", "reference_venues"}
                columns = list(dict.fromkeys(key for row in payload["records"] for key in row if key not in repeated))
                return _compact_chain_projection(payload, columns)
            return _compact_chain_projection(payload) if compact else payload
        except Exception:
            LOG.warning("Market chain snapshot unavailable; retaining last data", exc_info=True)
            return {**pending(error=True), "_market_chain_error": True}

    try:
        view_contract_version = (
            "screener-delta-v4-volume-units" if view == "SCREENER"
            else "oi-history-scope-v18-side-totals" if view == "OI"
            else "completion-v3-delta-volume-units"
        )
        legacy_version = view_contract_version
        if compact:
            view_contract_version += "-compact"
        if oi_tickers_only:
            view_contract_version += "-tickers"
        payload = _read_model_payload(
            "market-chain",
            ("ALL", mode, view, view_contract_version, bounded_limit or "ALL", *sorted(active_venues)),
            7.0,
            build,
            lambda candidate: isinstance(candidate.get("records"), list),
            cold_payload=pending,
        )
        if payload.get("_market_chain_error"):
            raise HTTPException(status_code=502, detail="Market snapshot unavailable; retry shortly.")
        if oi_tickers_only and not payload.get("ticker_summaries") and payload.get("meta", {}).get("data_state") == "SYNCHRONIZING":
            prior = _read_model_snapshot(_read_model_key(
                "market-chain", "ALL", mode, view, legacy_version + ("-compact" if compact else ""),
                bounded_limit or "ALL", *sorted(active_venues)))
            if prior and prior[1].get("ticker_summaries"):
                return _flow_view_freshness({**prior[1], "records": [], "oi_tickers_only": True, "updating": True})
        if (compact and bounded_limit is None and view in {"SCREENER", "OI"} and not payload.get("records")
                and payload.get("meta", {}).get("data_state") == "SYNCHRONIZING"):
            # First upgrade: borrow the factual, same-scope table while the
            # complete compact view builds. Never borrow for confirmed NO DATA.
            prior = _read_model_snapshot(_read_model_key(
                "market-chain", "ALL", mode, view, legacy_version, 5000, *sorted(active_venues)))
            if prior and prior[1].get("records"):
                payload = _flow_view_freshness(_compact_chain_projection({**prior[1], "updating": True}))
        if page is not None:
            if view != "SCREENER" or page < 0 or not 1 <= page_size <= 100 or not math.isfinite(minimum_volume) or minimum_volume < 0:
                raise HTTPException(status_code=422, detail="Invalid Screener page parameters")
            return _screener_page(payload, page, page_size, search, option_type, minimum_volume, sort_by, direction)
        return payload
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/market-chain", name="market_chain")
@app.get("/api/v1/market-chain", name="market_chain")
def market_chain_http(
    mode: Literal["RAW", "AGGREGATED"] = "RAW",
    view: Literal["FULL", "SCREENER", "OI"] = "FULL",
    limit: int | None = None,
    scope: Literal["RAW", "AGGREGATED"] | None = Query(default=None, deprecated=True),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    compact: bool = False,
    oi_tickers_only: bool = False,
    page: int | None = Query(default=None, ge=0, le=100_000),
    page_size: int = Query(default=100, ge=1, le=100),
    search: str = Query(default="", max_length=128),
    option_type: Literal["ALL", "C", "P"] = "ALL",
    minimum_volume: float = Query(default=0., ge=0),
    sort_by: Literal["ticker", "expiry", "strike", "volume", "oi", "iv", "premium"] = "volume",
    direction: Literal["asc", "desc"] = "desc",
):
    # Persisted read models are already strict JSON; avoid a second recursive conversion.
    return JSONResponse(market_chain(mode, view, limit, scope, x_terminal_session, venues, compact, oi_tickers_only,
                                     page, page_size, search, option_type, minimum_volume, sort_by, direction))


def _market_chain_payload(
    active_venues: list[str],
    mode: Literal["RAW", "AGGREGATED"],
    view: Literal["FULL", "SCREENER", "OI"],
    bounded_limit: int | None,
    *, oi_tickers_only: bool = False,
) -> dict[str, object]:
    snapshot = load_market_chain_snapshot(active_venues, mode, "system")
    frame = snapshot.chain
    oi_source_coverage = None
    if view == "OI":
        raw_snapshot = snapshot if mode == "RAW" else load_market_chain_snapshot(active_venues, "RAW", "system")
        if not snapshot.generation_id or raw_snapshot.generation_id == snapshot.generation_id:
            oi_source_coverage = _oi_source_coverage(raw_snapshot.chain, active_venues)
        recent = cached_market_trades("ALL", active_venues)
        if not recent.empty:
            observed = attach_observed_side_volumes(recent)
            split_columns = [
                column for column in (
                    "bid_volume", "ask_volume", "neutral_volume",
                    "bid_premium_usd", "ask_premium_usd", "neutral_premium_usd",
                    "quote_volume_basis", "side_premium_basis",
                ) if column in observed
            ]
            if {"exchange", "instrument"}.issubset(observed.columns):
                # Side totals repeat on every print; aggregate each native contract once.
                observed = observed.drop_duplicates(["exchange", "instrument"], keep="last")
            if mode == "RAW" and {"exchange", "instrument"}.issubset(observed.columns):
                splits = observed[["exchange", "instrument", *split_columns]]
                frame = frame.drop(columns=split_columns, errors="ignore").merge(
                    splits, on=["exchange", "instrument"], how="left"
                )
            else:
                group_keys = [
                    column for column in ("underlying", "expiry", "strike", "option_type")
                    if column in observed and column in frame
                ]
                numeric_splits = [
                    column for column in split_columns
                    if column not in {"quote_volume_basis", "side_premium_basis"}
                ]
                if len(group_keys) == 4 and numeric_splits:
                    splits = observed.groupby(group_keys, as_index=False)[numeric_splits].sum(min_count=1)
                    splits["quote_volume_basis"] = "OBSERVED_PRINTS"
                    splits["side_premium_basis"] = "OBSERVED_PRINTS"
                    frame = frame.drop(columns=split_columns, errors="ignore").merge(
                        splits, on=group_keys, how="left"
                    )
        same_generation = not snapshot.generation_id or raw_snapshot.generation_id == snapshot.generation_id
        frame = _attach_oi_volume_averages(
            frame, mode=mode, active_venues=active_venues,
            comparison_raw=raw_snapshot.chain if same_generation else raw_snapshot.chain.iloc[0:0],
            background_history=True,
        )
    ticker_summaries = _oi_ticker_summaries(frame, split_by_venue=mode == "RAW") if view == "OI" else None
    trade_volume_ready: set[str] = set()
    if mode == "RAW" and view == "OI" and ticker_summaries is not None:
        for summary in ticker_summaries:
            venue = str(summary.get("venue") or "")
            cached = {
                "paradex": _paradex_trade_volume_cached,
                "derive": _derive_trade_volume_cached,
                "gate": _gate_trade_volume_cached,
            }.get(venue)
            if venue not in active_venues or cached is None:
                continue
            trades = cached(str(summary["underlying"]))
            if trades is None:
                continue
            calls = float(trades["call_volume"])
            puts = float(trades["put_volume"])
            chain_volume = summary["all"].get("volume")
            if chain_volume is not None and float(chain_volume) > 0 and calls + puts == 0:
                continue
            trade_volume_ready.add(venue)
            summary["calls"]["volume"] = calls
            summary["puts"]["volume"] = puts
            summary["all"]["volume"] = calls + puts
            summary["comparison_volume_ticker"] = calls + puts
            summary["call_comparison_volume_ticker"] = calls
            summary["put_comparison_volume_ticker"] = puts
            summary["comparison_venues"] = venue
            summary["volume_basis"] = str(trades.get("methodology") or "PUBLIC_EXECUTED_OPTION_TRADES")
            summary["volume_as_of"] = str(trades["as_of"])
            summary["call_average_volume_ticker"] = float(trades["call_average_volume"])
            summary["put_average_volume_ticker"] = float(trades["put_average_volume"])
            summary["average_volume_ticker"] = float(trades["call_average_volume"]) + float(trades["put_average_volume"])
            summary["average_volume_samples"] = 4
            summary["average_volume_state"] = "READY"
            if "call_previous_volume" in trades and "put_previous_volume" in trades:
                previous_calls = float(trades["call_previous_volume"])
                previous_puts = float(trades["put_previous_volume"])
                summary["reference_volume_ticker"] = previous_calls + previous_puts
                summary["call_reference_volume_ticker"] = previous_calls
                summary["put_reference_volume_ticker"] = previous_puts
                summary["reference_current_volume_ticker"] = calls + puts
                summary["call_reference_current_volume_ticker"] = calls
                summary["put_reference_current_volume_ticker"] = puts
                summary["reference_state"] = "READY"
                summary["reference_reason"] = "Compared on the same complete public executed-trade volume basis."
                summary["reference_as_of"] = str(trades["previous_as_of"])
                summary["reference_venues"] = venue
    delta_coverage: dict[str, object] | None = None
    if view == "SCREENER":
        frame, delta_coverage = screener_delta_enrichment(frame, mode=mode)
    columns_by_view = {
        "SCREENER": (
            "exchange", "underlying", "instrument", "contract_id",
            "canonical_instrument_id", "timestamp", "expiry", "source_expiry", "dte",
            "option_type", "strike", "volume_underlying", "volume_24h",
            "open_interest_underlying", "open_interest", "premium_notional_usd",
            "underlying_price", "mark_iv", "delta", "delta_source", "bid_usd", "ask_usd", "bid", "ask", "price_currency",
        ),
        "OI": (
            "exchange", "underlying", "instrument", "contract_id",
            "canonical_instrument_id", "timestamp", "expiry", "source_expiry", "dte",
            "option_type", "strike", "underlying_price", "volume_underlying", "volume_24h",
            "previous_volume_underlying", "previous_volume_24h", "open_interest_underlying",
            "open_interest", "previous_open_interest_underlying", "previous_open_interest",
            "oi_change_underlying", "oi_change", "mark_usd", "mark", "bid_usd", "ask_usd",
            "bid", "ask", "price_currency", "mark_iv", "volume_notional_usd",
            "premium_notional_usd",
            "oi_notional_usd", "previous_oi_notional_usd", "oi_notional_change_usd",
            "bid_volume", "ask_volume", "neutral_volume", "quote_volume_basis",
            "bid_premium_usd", "ask_premium_usd", "neutral_premium_usd",
            "side_premium_basis", "average_volume_ticker",
            "call_average_volume_ticker", "put_average_volume_ticker",
            "average_volume_samples", "average_volume_window_hours", "average_volume_state",
            "reference_volume_ticker", "call_reference_volume_ticker", "put_reference_volume_ticker",
            "reference_current_volume_ticker", "call_reference_current_volume_ticker", "put_reference_current_volume_ticker",
            "reference_state", "reference_reason", "reference_as_of", "reference_venues",
        ),
    }
    if view in columns_by_view:
        frame = _project_frame(frame, columns_by_view[view])
        frame = _bounded_market_chain_view(
            frame, bounded_limit, view=view, mode=mode
        )
        if view == "SCREENER":
            delta_coverage = screener_delta_coverage(frame)
    payload = market_chain_response(snapshot, frame, delta_coverage=delta_coverage, requested_sources=active_venues,
                                    include_records=not oi_tickers_only)
    if view == "OI":
        if oi_tickers_only:
            payload["oi_tickers_only"] = True
        # Delta is deliberately absent from the OI projection. Reporting every
        # returned contract as a missing Delta is a false coverage failure.
        payload["field_quality"].pop("delta", None)
        payload["ticker_summaries"] = ticker_summaries
        payload["oi_source_coverage"] = oi_source_coverage
        if "paradex" in trade_volume_ready:
            payload["oi_volume_basis"] = "PARADEX_PUBLIC_EXECUTED_TRADES"
        if trade_volume_ready:
            payload["oi_trade_volume_sources"] = sorted(trade_volume_ready)
    return payload


@app.get("/api/catalog")
@app.get("/api/v1/catalog", response_model=dict[str, object])
def instrument_catalog(x_terminal_session: str | None = Header(default=None)) -> JSONResponse:
    """Return all current listed contracts and top-bar underlying prices."""
    _, venues = _require_session(x_terminal_session)
    try:
        catalog = load_instrument_catalog(venues, "system")
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    key = _read_model_key("catalog-instruments-v1", tuple(sorted(venues)), "normalization-v2")
    with _read_model_lock(key):
        cached = _read_model_from_memory(key)
        projection = cached[1] if cached else {}
        if projection.get("catalog_generation_id") != catalog.generation_id:
            coverage: dict[str, list[str]] = {}
            if not catalog.instruments.empty and {"underlying", "exchange"}.issubset(catalog.instruments.columns):
                rows = catalog.instruments[["underlying", "exchange"]].dropna().copy()
                rows["underlying"] = rows["underlying"].astype(str).str.upper()
                rows["exchange"] = rows["exchange"].astype(str).str.lower()
                coverage = {
                    str(underlying): sorted(group["exchange"].unique().tolist())
                    for underlying, group in rows.groupby("underlying", sort=True)
                    if str(underlying) not in {"", "USD", "USDC", "USDT"}
                }
            projection = {"catalog_generation_id": catalog.generation_id,
                          "instruments": records(catalog.instruments), "coverage": coverage}
            _read_model_memory_put(key, time(), projection)
    return JSONResponse({
        "instruments": projection["instruments"],
        "quotes": catalog.quotes,
        "coverage": projection["coverage"],
        "venues": list(catalog.exchanges),
        "failures": list(catalog.failures),
        "state": catalog.state.value,
        "updated_at": catalog.updated_at,
    })


def _vi_metric_history(symbol: str, scope_id: str) -> pd.DataFrame:
    def build():
        frame = load_option_metric_history(symbol, limit=365 * 288, resolution="snapshot", scope_id=scope_id)
        return {"records": records(frame)}
    payload = _read_model_payload("vi-metrics", (symbol, scope_id, RV_METHODOLOGY_VERSION), 300., build,
                                  lambda candidate: bool(candidate.get("records")), lambda: {"records": []})
    return pd.DataFrame.from_records(payload["records"])


def _refresh_visible_vi(symbol: str, snapshot: MarketSnapshot) -> None:
    global _vi_pending_snapshot, _vi_visible_model
    with _read_model_guard:
        view = _vi_visible_model
        if view is not None and monotonic() - view[3] > 120:
            _vi_visible_model = _vi_pending_snapshot = None
            return
        if view is None or view[1] != symbol:
            return
        if _vi_pending_snapshot is not None and _vi_pending_snapshot[0] == view[0]:
            previous = pd.to_datetime(_vi_pending_snapshot[1].updated_at, utc=True, errors="coerce")
            incoming = pd.to_datetime(snapshot.updated_at, utc=True, errors="coerce")
            if pd.notna(previous) and (pd.isna(incoming) or incoming < previous):
                return
        _vi_pending_snapshot = (view[0], snapshot)
    _drain_visible_vi()


def _drain_visible_vi() -> None:
    global _vi_pending_snapshot
    with _read_model_guard:
        view, pending = _vi_visible_model, _vi_pending_snapshot
        if view is None or pending is None:
            return
        if view[0] != pending[0] or monotonic() - view[3] > 120 or CONNECTORS.stopping:
            _vi_pending_snapshot = None
            return
        if view[0] in _read_model_inflight:
            return
        _vi_pending_snapshot = None
        _schedule_read_model_refresh(view[0], "volatility-index", lambda: view[2](pending[1]),
                                     lambda candidate: isinstance(candidate.get("current"), dict))


def _volatility_index_payload(
    symbol: str,
    target_days: float,
    active_venues: list[str],
    mode: str = "AGGREGATED",
    *,
    raw_snapshot: MarketSnapshot | None = None,
    history_scope: str = "recorded",
) -> dict[str, object]:
    """Build the autonomous VI30 view from shared cache-first services."""
    global _vi_pending_snapshot
    methodology_scope = f"{METHODOLOGY_VERSION}:target_days={float(target_days):.8g}"
    scope_id = history_scope_id(
        symbol,
        "AGGREGATED",
        active_venues,
        methodology=methodology_scope,
    )

    def load_candles(interval: str, limit: int) -> CandleHistory:
        try:
            return load_public_candles_cache_first(symbol, interval, limit, refresh_retained=True)
        except RuntimeError:
            timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            return CandleHistory(pd.DataFrame(), symbol.upper(), interval, "UNAVAILABLE", DataState.FAILED, timestamp)

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="vi-cold-input") as executor:
        intraday_future = executor.submit(load_candles, "5m", int((90 + target_days) * 288) + 1)
        daily_future = executor.submit(load_candles, "1d", int(365 + target_days) + 1)
        history_future = executor.submit(_vi_metric_history, symbol, scope_id)
        intraday_history = intraday_future.result()
        daily_history = daily_future.result()
        history = history_future.result()

    # Revalidate stale quotes off-path without putting a disk scan ahead of their notifications.
    raw = load_chain(symbol, active_venues, "RAW", "system", refresh_retained=False, revalidate_async=True) if raw_snapshot is None else raw_snapshot
    # Candle preparation can outlive a quote generation. Consume the latest
    # same-scope inputs before the expensive strip, not after publishing the old one.
    key = _read_model_key("volatility-index", symbol, mode, round(float(target_days), 4),
                          _VOLATILITY_INDEX_READ_MODEL_CONTRACT, history_scope, *sorted(active_venues))
    with _read_model_guard:
        view, pending = _vi_visible_model, _vi_pending_snapshot
        if (view is not None and view[0] == key and monotonic() - view[3] <= 120
                and pending is not None and pending[0] == key
                and set(pending[1].requested_venues) == set(active_venues)):
            incoming = pd.to_datetime(pending[1].published_at or pending[1].updated_at, utc=True, errors="coerce")
            current = pd.to_datetime(raw.published_at or raw.updated_at, utc=True, errors="coerce")
            if pd.notna(incoming) and (pd.isna(current) or incoming >= current):
                raw = pending[1]
                _vi_pending_snapshot = None

    if raw.chain.empty:
        raise RuntimeError(f"No retained option chain rows are available for {symbol}.")
    if "underlying" in raw.chain:
        underlyings = {
            value for value in raw.chain["underlying"].dropna().astype(str).str.upper()
            if value not in {"", "USD", "USDC", "USDT"}
        }
        if underlyings and symbol.upper() not in underlyings:
            raise LookupError(f"{symbol} is not present in the retained public option chain.")

    # The VI builder consolidates retained quotes itself after filtering bad
    # spreads. A generic option-chain aggregation is unused by that calculation.
    payload = build_volatility_index_response(
        symbol=symbol,
        target_days=target_days,
        consolidated_snapshot=raw,
        raw_snapshot=raw,
        intraday_candles=intraday_history.candles,
        daily_candles=daily_history.candles,
        history=history,
        expected_venues=active_venues,
    )
    # RV chooses one valid horizon; an unused fallback or buffer beyond that
    # horizon cannot degrade it. Its own last price must still be fresh.
    rv_sampling = str(payload["methodology"].get("rv_sampling") or "")
    price_snapshot = intraday_history if rv_sampling.startswith("5m") else daily_history
    rv_end = pd.to_datetime(payload["quality"].get("coverage_to"), errors="coerce", utc=True)
    rv_cadence = pd.Timedelta(minutes=5) if rv_sampling.startswith("5m") else pd.Timedelta(days=1)
    rv_fresh = payload["current"]["rv"] is not None and pd.notna(rv_end) and pd.Timestamp.now(tz="UTC") - rv_end <= rv_cadence * 3
    price_state = DataState.LIVE if rv_fresh else DataState.PARTIAL_HISTORY
    candle_warnings = [
        f"SPOT_CANDLES_{snapshot.interval.upper()}_{snapshot.state.value}"
        for snapshot in (intraday_history, daily_history)
        if payload["current"]["rv"] is None and snapshot.state != DataState.LIVE
    ]
    if payload["current"]["rv"] is not None and not rv_fresh:
        candle_warnings.append(f"SPOT_CANDLES_{price_snapshot.interval.upper()}_STALE")
    if candle_warnings:
        quality = payload["quality"]
        quality["warnings"] = list(dict.fromkeys([*quality.get("warnings", []), *candle_warnings]))
    candidate_venues = sorted(set(raw.chain.get("exchange", pd.Series(dtype="object")).dropna().astype(str).str.lower()))
    contributors = list(payload["consolidated"]["venues"])
    unavailable_by_venue = {
        row["venue"]: row.get("reason") or row.get("state")
        for row in payload["by_venue"]
        if row.get("value") is None and row["venue"] not in contributors
    }
    near_term = payload["consolidated"].get("near_term") or {}
    next_term = payload["consolidated"].get("next_term") or {}
    coverage_from, coverage_to = timestamp_coverage(price_snapshot.candles)
    generation_id = raw.generation_id
    published_at = raw.published_at or str(payload["timestamp"])
    payload.update({
        "mode": mode,
        "generation_id": generation_id,
        "published_at": published_at,
        "selected_venues": list(active_venues),
        "meta": {
            "index_coverage": {
                "requested_venues": list(active_venues),
                "candidate_venues": candidate_venues,
                "contributing_venues": contributors,
                "unavailable_by_venue": unavailable_by_venue,
                "near_term_contributors": list(near_term.get("venues") or []),
                "next_term_contributors": list(next_term.get("venues") or []),
                "eligible_strikes": int(near_term.get("strike_count") or 0) + int(next_term.get("strike_count") or 0),
            },
            "price_history": {
                "sampling": payload["methodology"].get("rv_sampling"),
                "rows": len(price_snapshot.candles),
                "coverage_from": coverage_from,
                "coverage_to": coverage_to,
                "expected_coverage_days": float(target_days),
                "completeness_state": price_state.value,
                "source": price_snapshot.source,
            },
        },
    })
    quality = payload["quality"]
    if payload["current"]["vi"] is None:
        quality["state"] = "NO_DATA"
    elif unavailable_by_venue or not rv_fresh:
        quality["state"] = "LIMITED_COVERAGE"
    current = payload["current"]
    quality = payload["quality"]
    legacy_30d = abs(float(target_days) - 30.0) <= 1e-9
    metric_row = option_metric_row(
        symbol,
        raw.chain,
        {
            "vi_target_days": target_days,
            "vi_value": current["vi"],
            "rv_target_days": target_days,
            "rv_value": current["rv"],
            "rv_methodology_version": RV_METHODOLOGY_VERSION,
            "vi30": current["vi"] if legacy_30d else None,
            "vix_style_30d": current["vi"] if legacy_30d else None,
            "rv30": current["rv"] if legacy_30d else None,
            "realized_vol_30d": current["rv"] if legacy_30d else None,
            "drift_vol_points": current["drift_vol_points"],
            "variance_risk_premium": current["variance_risk_premium"],
            "quality_state": quality["state"],
            "contributing_venue_count": len(payload["consolidated"]["venues"]),
            "methodology_version": METHODOLOGY_VERSION,
            "vi_methodology_version": METHODOLOGY_VERSION,
        },
        str(payload["timestamp"]),
        scope_id=scope_id,
    )
    if current["vi"] is not None and payload["consolidated"].get("near_term") and payload["consolidated"].get("next_term"):
        persist_option_metric_snapshot(symbol, metric_row, scope_id=scope_id, interval_seconds=300.0)
    if history_scope == "okx_reconstructed":
        # Import results have their own clock and publication identity. They
        # must never update the market timestamp or merge into recorded VI.
        from app.services.vi_archive import archive_access, published_history, unavailable_history
        blocked = archive_access(symbol, target_days, mode, active_venues)
        historical = published_history() if blocked is None else unavailable_history(blocked)
        return {**payload, "history_scope": history_scope, "history_scope_id": scope_id,
                "historical": historical}
    # Archive replay is a separate single-flight job, never on the live path.
    archive = _volatility_archive_payload(symbol, target_days, active_venues, scope_id)
    payload["historical"] = independent_histories(payload["history"], intraday_history.candles, daily_history.candles, target_days, archive.get("points", []))
    payload["historical"]["replay_state"] = archive.get("state", "BUILDING")
    payload["historical"]["price_rows"] = len(intraday_history.candles)
    payload["historical"]["price_rows_required"] = int((90 + target_days) * 288) + 1
    payload["historical"]["limitation"] = intraday_history.candles.attrs.get("history_limit_reason")
    return {**payload, "history_scope_id": scope_id}


def _volatility_archive_payload(symbol: str, target_days: float, venues: list[str], scope_id: str) -> dict:
    key = _read_model_key("vi-archive", symbol, scope_id, METHODOLOGY_VERSION)
    snapshot = _read_model_snapshot(key)
    retained = snapshot[1] if snapshot else {"points": [], "state": "BUILDING"}
    def build():
        if not _vi_archive_slots.acquire(blocking=False):
            raise RuntimeError("Another option archive replay is active; retry next refresh.")
        try:
            repository = MarketRepository()
            since = int((time() - 365 * 86400) * 1000)
            # Retain validated points; the repository overlaps a day for late files.
            scan_since = max(since, int(snapshot[0] * 1000)) if snapshot and retained.get("replay_version") == 3 and retained.get("state") == "SCANNED" else since
            datasets = [("normalized", venue, "option_chain") for venue in venues]
            datasets.append(("derived", "all", "market_option_chain_raw"))
            frames = (frame for layer, venue, dataset in datasets
                      for frame in repository.iter_sampled_frames(layer, venue, dataset, scan_since, limit=365 * 288, every_snapshot=True))
            points = {point["timestamp"]: point for point in retained.get("points", []) if pd.Timestamp(point["timestamp"]).timestamp() * 1000 >= since}
            try:
                points.update({point["timestamp"]: point for point in replay_vi(frames, symbol, venues, target_days)})
            finally:
                frames.close()
            if target_days == 30:
                raw_scope = history_scope_id(symbol, "RAW", venues)
                for metrics in repository.iter_sampled_frames("derived", "all", f"option_metrics_{symbol.lower()}_{raw_scope}", scan_since, limit=365 * 288, every_snapshot=True):
                    points.update({point["timestamp"]: point for point in recorded_raw_vi(metrics, symbol, venues, target_days)})
            return {"points": sorted(points.values(), key=lambda point: point["timestamp"]), "state": "SCANNED", "replay_version": 3, "methodology_version": METHODOLOGY_VERSION}
        finally:
            _vi_archive_slots.release()
    if snapshot is None or retained.get("replay_version") != 3 or time() - snapshot[0] >= 3600:
        _schedule_read_model_refresh(key, "vi-archive", build, lambda candidate: isinstance(candidate.get("points"), list))
    return retained


def _record_volatility_index_chain(symbol: str, target_days: float, venues: list[str], snapshot: MarketSnapshot) -> None:
    # Only the option strip is needed to record VI. RV and Drift are rebuilt
    # independently at its timestamp, without blocking on candle REST/history.
    if pd.isna(pd.to_datetime(snapshot.updated_at, errors="coerce", utc=True)):
        return
    chain = volatility_maturity_frame(snapshot.chain, snapshot.updated_at)
    result = volatility_index_calculation(chain, target_days, 0.0, symbol)
    if result.value is None:
        return
    scope = history_scope_id(symbol, "AGGREGATED", venues, methodology=f"{METHODOLOGY_VERSION}:target_days={target_days:.8g}")
    metrics = {
        "vi_target_days": target_days, "vi_value": result.value,
        "vi30": result.value if target_days == 30 else None,
        "methodology_version": METHODOLOGY_VERSION,
        "vi_methodology_version": METHODOLOGY_VERSION,
        "contributing_venue_count": len({venue for term in result.terms for venue in term.venues}),
    }
    row = option_metric_row(symbol, snapshot.chain, metrics, snapshot.updated_at, scope_id=scope)
    persist_option_metric_snapshot(symbol, row, scope_id=scope, interval_seconds=300)


def _refresh_volatility_index_history() -> None:
    global _vi_history_running
    try:
        snapshot = cached_market_raw_chain(list(MARKET_COLLECTOR.venues))
        chain = snapshot.chain if snapshot is not None else pd.DataFrame()
        eligible: list[tuple[str, float]] = []
        if not chain.empty and {"underlying", "dte"}.issubset(chain.columns):
            work = chain[["underlying", "dte"]].copy()
            work["underlying"] = work["underlying"].fillna("").astype(str).str.upper()
            work["dte"] = pd.to_numeric(work["dte"], errors="coerce")
            for symbol, group in work.dropna(subset=["dte"]).groupby("underlying"):
                if symbol in {"", "USD", "USDC", "USDT"}:
                    continue
                maturities = sorted(set(float(value) for value in group["dte"] if float(value) > 0))
                for target_days in (14.0, 30.0, 60.0):
                    exact = any(abs(value - target_days) < 1e-9 for value in maturities)
                    if exact or (any(value < target_days for value in maturities) and any(value > target_days for value in maturities)):
                        eligible.append((symbol, target_days))
        for symbol, target_days in eligible:
            try:
                rows = chain.loc[chain["underlying"].astype(str).str.upper().eq(symbol)]
                observed = pd.to_datetime(rows.get("timestamp"), errors="coerce", utc=True)
                updated_at = observed.max().isoformat() if isinstance(observed, pd.Series) and observed.notna().any() else snapshot.updated_at
                _record_volatility_index_chain(
                    symbol, target_days, list(MARKET_COLLECTOR.venues),
                    replace(snapshot, chain=rows, updated_at=updated_at),
                )
            except (LookupError, RuntimeError):
                continue
    finally:
        with _vi_history_guard:
            _vi_history_running = False


def _schedule_volatility_index_history() -> None:
    global _vi_history_last_started, _vi_history_running
    with _vi_history_guard:
        now = time()
        if _vi_history_running or now - _vi_history_last_started < 60:
            return
        _vi_history_running = True
        _vi_history_last_started = now
    Thread(target=_refresh_volatility_index_history, name="volatility-index-history", daemon=True).start()


_volatility_module_last_cycle = 0.0


def _schedule_volatility_module_history() -> None:
    """Existing collector publication also feeds Volatility with the tab closed."""
    global _volatility_module_last_cycle
    _schedule_volatility_index_history()
    if monotonic() - _volatility_module_last_cycle < 900:
        return
    snapshot = cached_market_raw_chain(list(MARKET_COLLECTOR.venues))
    if snapshot is None or snapshot.chain.empty or "underlying" not in snapshot.chain:
        return
    _volatility_module_last_cycle = monotonic()
    record_collected_history(snapshot.chain, snapshot.generation_id, list(MARKET_COLLECTOR.venues), lambda: _mark_read_model_publication("chain"))


MARKET_COLLECTOR.after_cycle = _schedule_volatility_module_history
def _refresh_visible_views(symbol: str, snapshot: MarketSnapshot) -> None:
    _refresh_visible_vi(symbol, snapshot)
    venues = list(snapshot.requested_venues or snapshot.exchanges)
    key = _chain_view_key(symbol, "RAW", venues)
    with _chain_view_guard:
        visible = monotonic() - _chain_source_checked_at.get(key, float("-inf")) <= 120
    if visible:
        # This callback precedes the shared cache publication; use its factual inputs directly.
        _schedule_chain_source_refresh(key, symbol, venues, "RAW", "", raw_snapshot=snapshot)


MARKET_COLLECTOR.after_chain = _refresh_visible_views


def _overview_flow_payload(
    requested_symbol: str,
    active_venues: list[str],
    days: int,
    interval_minutes: int,
) -> dict[str, object]:
    since = int((time() - days * 86_400) * 1000)
    snapshot, trades = _load_live_flow_window(requested_symbol, active_venues, "system", days, since)
    if not trades.empty and "underlying" in trades:
        trades = trades.loc[
            trades["underlying"].fillna("").astype(str).str.upper().eq(requested_symbol)
        ]
    buckets = overview_flow_buckets(trades, interval_minutes=interval_minutes)
    timestamps = pd.to_datetime(buckets.get("timestamp"), errors="coerce", utc=True).dropna()
    coverage_from = timestamps.min().isoformat().replace("+00:00", "Z") if not timestamps.empty else None
    coverage_to = timestamps.max().isoformat().replace("+00:00", "Z") if not timestamps.empty else None
    coverage_days = float((timestamps.max() - timestamps.min()).total_seconds() / 86_400) if len(timestamps) > 1 else 0.0
    return {
        "symbol": requested_symbol,
        **_flow_metadata(
            snapshot, coverage_to,
            complete=bool(trades.attrs.get("window_complete", False)),
            missing_reasons=list(trades.attrs.get("read_errors", ())),
            completeness_scope=str(trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape")),
            requested_sources=active_venues,
            trade_sources=_flow_trade_sources(trades, active_venues, snapshot),
        ),
        "interval_minutes": interval_minutes,
        "requested_days": days,
        "coverage_days": round(coverage_days, 4),
        "coverage_from": coverage_from,
        "coverage_to": coverage_to,
        "records": records(buckets),
    }


@app.get("/api/v1/volatility-index", response_model=VolatilityIndexResponse)
async def volatility_index(
    symbol: str,
    target_days: float = Query(default=30.0, ge=7.0, le=90.0),
    mode: Literal["RAW", "AGGREGATED"] = "AGGREGATED",
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    history_scope: Literal["recorded", "okx_reconstructed"] = "recorded",
    history_days: int | None = None,
) -> dict[str, object]:
    """Return a generic consolidated VI30 plus auditable venue diagnostics."""
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues) if mode == "RAW" else available_venues
    normalized_symbol = _market_symbol(symbol)
    def pending():
        # A cold UI request never waits for network collection or disk replay.
        empty = MarketSnapshot(pd.DataFrame(), "NO DATA", tuple(active_venues), state=DataState.SYNCHRONIZING)
        seed = build_volatility_index_response(normalized_symbol, target_days, empty, empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), active_venues)
        seed.update({"mode": mode, "generation_id": "", "published_at": "", "timestamp": "", "history": [],
                     "selected_venues": active_venues, "history_scope": history_scope, "history_scope_id": "pending", "updating": True,
                     "meta": {"index_coverage": {"requested_venues": active_venues, "candidate_venues": [], "contributing_venues": [],
                                                 "unavailable_by_venue": {}, "near_term_contributors": [], "next_term_contributors": [], "eligible_strikes": 0},
                              "price_history": {"sampling": None, "rows": 0, "coverage_from": None, "coverage_to": None,
                                                "expected_coverage_days": target_days, "completeness_state": "UNAVAILABLE", "source": ""}}})
        if history_scope == "okx_reconstructed":
            from app.services.vi_archive import archive_access, published_history, unavailable_history
            blocked = archive_access(normalized_symbol, target_days, mode, active_venues)
            # Imported days are already validated. Never hold their first
            # display behind live chain/RV construction on a cold read model.
            seed["historical"] = unavailable_history(blocked) if blocked else published_history()
        return seed
    def build(raw_snapshot: MarketSnapshot | None = None):
        try:
            if raw_snapshot is not None and set(active_venues) != set(raw_snapshot.requested_venues):
                rows = raw_snapshot.chain.loc[raw_snapshot.chain["exchange"].isin(active_venues)]
                observed = pd.to_datetime(rows.get("timestamp"), utc=True, errors="coerce")
                updated_at = observed.max().isoformat() if isinstance(observed, pd.Series) and observed.notna().any() else ""
                failed = tuple(venue for venue in raw_snapshot.failed_venues if venue in active_venues)
                retained = tuple(venue for venue in raw_snapshot.retained_venues if venue in active_venues)
                scope, state, _ = _snapshot_delivery("RAW", rows, failures=failed, used_stale_fallback=bool(retained))
                if (failed or retained) and state is DataState.LIVE:
                    state = DataState.PARTIAL_HISTORY
                raw_snapshot = replace(raw_snapshot, chain=rows, updated_at=updated_at, scope=scope, state=state, failures=failed,
                    exchanges=tuple(venue for venue in raw_snapshot.exchanges if venue in active_venues),
                    requested_venues=tuple(active_venues),
                    fresh_venues=tuple(venue for venue in raw_snapshot.fresh_venues if venue in active_venues),
                    retained_venues=retained, failed_venues=failed)
            return _volatility_index_payload(normalized_symbol, target_days, active_venues, mode,
                                             raw_snapshot=raw_snapshot, history_scope=history_scope)
        except (LookupError, RuntimeError, OSError, ValueError):
            failed = {**pending(), "updating": False, "current_error": True}
            if history_scope == "okx_reconstructed":
                from app.services.vi_archive import archive_access, published_history, unavailable_history
                blocked = archive_access(normalized_symbol, target_days, mode, active_venues)
                failed["historical"] = unavailable_history(blocked) if blocked else published_history()
            return failed
    identity = (normalized_symbol, mode, round(float(target_days), 4), _VOLATILITY_INDEX_READ_MODEL_CONTRACT,
                history_scope, *sorted(active_venues))
    global _vi_visible_model, _vi_pending_snapshot
    with _read_model_guard:
        if _vi_visible_model is not None and _vi_visible_model[0] != _read_model_key("volatility-index", *identity):
            _vi_pending_snapshot = None
        _vi_visible_model = (_read_model_key("volatility-index", *identity), normalized_symbol, build, monotonic())
    try:
        payload = await run_in_threadpool(
            _read_model_payload,
            "volatility-index",
            identity,
            15.0,
            build,
            lambda candidate: isinstance(candidate.get("current"), dict),
            pending,
        )
        # Recheck access even for persisted research read models after restart.
        if history_scope == "okx_reconstructed":
            from app.services.vi_archive import archive_access, unavailable_history
            blocked = archive_access(normalized_symbol, target_days, mode, active_venues)
            if blocked:
                payload = {**payload, "history_scope": history_scope, "historical": unavailable_history(blocked)}
        if history_days is not None:
            if not 1 <= history_days <= 365:
                raise HTTPException(status_code=422, detail="History display is limited to 1–365 days")
            return _volatility_index_display_history(payload, history_days)
        return payload
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error




def _volatility_index_display_history(payload: dict[str, object], days: int) -> dict[str, object]:
    """Bound display only; the retained model and RV input horizon remain complete."""
    anchor = pd.to_datetime(payload.get("timestamp"), utc=True, errors="coerce")
    if pd.isna(anchor):
        anchor = pd.Timestamp.now(tz="UTC")
    # Retain the existing 24h comparison's 30-minute look-behind; chart clips to its display range.
    lower = anchor - pd.Timedelta(days=days, minutes=30)
    def window(points):
        times = pd.to_datetime([point.get("timestamp") for point in points], utc=True, errors="coerce", format="mixed")
        return [point for point, keep in zip(points, (times >= lower) & (times <= anchor)) if keep]
    result = {**payload, "history": window(payload.get("history", []))}
    historical = payload.get("historical")
    if isinstance(historical, dict):
        result["historical"] = {**historical, "series": {field: window(points) for field, points in historical.get("series", {}).items()}}
        # Coverage remains the full factual history, not the display window.
    return result


@app.get("/api/quotes")
@app.get("/api/v1/quotes")
def public_quotes() -> dict[str, object]:
    """Return lightweight Internet-first BTC/ETH/SOL header prices."""
    snapshot = load_public_quotes_cached_first()
    return {
        "quotes": snapshot.quotes,
        "sources": list(snapshot.sources),
        "failures": list(snapshot.failures),
        "state": snapshot.state.value,
        "scope": snapshot.scope,
        "updated_at": snapshot.updated_at,
    }


@app.get("/api/spot-history")
@app.get("/api/v1/spot-history")
def spot_history(
    symbol: str,
    x_terminal_session: str | None = Header(default=None),
) -> dict[str, object]:
    """Serve only locally observed underlying prices; no synthetic candles."""
    _, venues = _require_session(x_terminal_session)
    symbol = _market_symbol(symbol)
    history = local_spot_history(venues, symbol)
    return {"symbol": symbol, "records": records(history)}


@app.get("/api/candles")
@app.get("/api/v1/candles")
async def candle_history(
    symbol: str,
    interval: Literal["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w"] = "5m",
    limit: int = Query(default=720, ge=50, le=20_000),
) -> dict[str, object]:
    """Serve retained OHLCV immediately and refresh public history in the background."""
    symbol = _market_symbol(symbol)
    try:
        snapshot = await run_in_threadpool(
            load_public_candles_cache_first, symbol, interval, limit, refresh_retained=True,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    earliest_observation, latest_observation = timestamp_coverage(snapshot.candles)
    timestamps = pd.to_datetime(
        snapshot.candles.get("timestamp", pd.Series(dtype="object")), errors="coerce", utc=True,
    ).dropna()
    bucket_ns = _CANDLE_INTERVAL_SECONDS[snapshot.interval] * 1_000_000_000
    buckets = timestamps.astype("int64").floordiv(bucket_ns) if not timestamps.empty else pd.Series(dtype="int64")
    bucket_count = int(buckets.nunique())
    expected_buckets = int(buckets.max() - buckets.min() + 1) if bucket_count else 0
    return {
        "symbol": snapshot.symbol,
        "interval": snapshot.interval,
        "source": snapshot.source,
        "state": snapshot.state.value,
        "updated_at": latest_observation or snapshot.updated_at,
        "records": records(snapshot.candles),
        "meta": {
            "requested_limit": limit,
            "returned_records": int(len(snapshot.candles)),
            "earliest_observation": earliest_observation,
            "latest_observation": latest_observation,
            "expected_buckets": expected_buckets,
            "missing_buckets": max(0, expected_buckets - bucket_count),
            "duplicate_buckets": max(0, int(len(timestamps)) - bucket_count),
            "volume_unit": snapshot.symbol,
            "attempted_sources": list(getattr(snapshot, "attempted_sources", ())),
            "failed_sources": list(getattr(snapshot, "failed_sources", ())),
        },
    }


@app.get("/api/flow-alerts")
@app.get("/api/v1/flow-alerts")
def flow_alerts(
    symbol: str | None = Query(default=None),
    limit: int = Query(default=500, ge=50, le=5_000),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
):
    """Independent real-trade flow-alert module; no generated alerts."""
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    market_wide = symbol is None or symbol.upper() == "ALL"
    requested_symbol = "ALL" if market_wide else _market_symbol(symbol)
    result_limit = limit if isinstance(limit, int) else 500
    try:
        return _read_model_payload(
            "flow-alerts",
            (requested_symbol, result_limit, *sorted(active_venues)),
            4.0,
            lambda: _flow_alerts_payload(requested_symbol, market_wide, active_venues, result_limit),
            lambda candidate: bool(candidate.get("alerts")) or bool(candidate.get("diagnostics")),
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


def _flow_alerts_payload(
    requested_symbol: str,
    market_wide: bool,
    active_venues: list[str],
    result_limit: int,
) -> dict[str, object]:
    since = int((time() - 86_400) * 1000)
    snapshot, trades = _load_live_flow_window(requested_symbol, active_venues, "system", 1, since)
    if not market_wide and not trades.empty and "underlying" in trades:
        trades = trades.loc[
            trades["underlying"].fillna("").astype(str).str.upper().eq(requested_symbol)
        ]
    # Alerts only require the most recent observed clusters. Bounding this
    # before the rolling-window scan keeps a large retained lake from
    # turning a page refresh into a multi-second CPU task.
    # Bound the rolling pattern scan while retaining enough factual prints
    # for every row on the default 500-alert page.
    recent_trades = trades.sort_values("timestamp").tail(max(result_limit * 10, 5_000)) if not trades.empty else trades
    metadata = {
        "complete": bool(trades.attrs.get("window_complete", False)),
        "missing_reasons": list(trades.attrs.get("read_errors", ())),
        "completeness_scope": str(trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape")),
        "requested_sources": active_venues,
        "trade_sources": _flow_trade_sources(trades, active_venues, snapshot),
    }
    diagnostics = flow_alert_diagnostics(recent_trades)
    alerts = repeated_hits(recent_trades)
    if alerts.empty:
        updated_at = diagnostics.get("observed_to") or snapshot.updated_at
        return {
            "symbol": requested_symbol,
            **_flow_metadata(snapshot, updated_at, **metadata),
            "diagnostics": diagnostics,
            "alerts": [],
        }
    chain_columns = [column for column in (
        "exchange", "instrument", "underlying", "expiry", "strike", "option_type", "dte",
        "bid", "ask", "bid_usd", "ask_usd", "mark", "mark_usd", "mark_iv", "open_interest", "underlying_price", "volume_24h",
        "bid_size", "ask_size", "bid_volume", "ask_volume", "neutral_volume", "premium_notional_usd",
        "price_currency",
    ) if column in snapshot.chain.columns]
    contracts = snapshot.chain[chain_columns].drop_duplicates(["exchange", "instrument"], keep="last")
    observed_trades = attach_observed_side_volumes(trades)
    alert_prints = observed_trades.sort_values("timestamp").drop_duplicates(
        ["exchange", "instrument", "timestamp"], keep="last"
    )
    result = alerts.merge(alert_prints, on=["exchange", "instrument", "timestamp"], how="left", suffixes=("", "_trade"))
    for column in ("underlying", "side", "premium_usd"):
        trade_column = f"{column}_trade"
        if trade_column not in result:
            continue
        result[column] = result[column].combine_first(result[trade_column]) if column in result else result[trade_column]
        result = result.drop(columns=[trade_column])
    if "exchange" in result and "exchange" in contracts:
        result = result.merge(contracts, on=["exchange", "instrument"], how="left", suffixes=("", "_chain"))
        # ``alerts`` already carries its canonical underlying while the
        # latest print and chain add contract metadata.  Preserve that
        # canonical name and fill fields from the chain when the exact
        # alert timestamp is no longer the latest print for the contract.
        # Without explicit suffix/coalescing Pandas emitted
        # ``underlying_x``/``underlying_y`` and the frontend incorrectly
        # fell back to the globally selected ticker for every alert.
        for column in chain_columns:
            if column in {"exchange", "instrument"}:
                continue
            chain_column = f"{column}_chain"
            if chain_column not in result:
                continue
            if column in result:
                result[column] = result[column].combine_first(result[chain_column])
                result = result.drop(columns=[chain_column])
            else:
                result = result.rename(columns={chain_column: column})
    result = result.sort_values("timestamp", ascending=False).head(result_limit)
    timestamps = pd.to_datetime(
        trades.get("timestamp", pd.Series(dtype="object")), errors="coerce", utc=True
    ).dropna()
    updated_at = timestamps.max().isoformat() if not timestamps.empty else snapshot.updated_at
    return {
        "symbol": requested_symbol,
        **_flow_metadata(snapshot, updated_at, **metadata),
        "diagnostics": {**diagnostics, "qualifying_patterns": int(len(result))},
        "alerts": records(result),
    }


def _retained_trade_dates(venues: list[str]) -> list[str]:
    """Return UTC dates backed by a non-empty active-venue journal file."""
    dates: set[str] = set()
    for venue in venues:
        root = CACHE_ROOT / "normalized" / venue.lower() / "trades"
        for event_file in root.glob("date=????-??-??/hour=??/events.parquet"):
            try:
                if event_file.stat().st_size:
                    dates.add(event_file.parent.parent.name.removeprefix("date="))
            except OSError:
                continue
    return sorted(dates)


def _retained_trade_window(venues: list[str], since: int, until: int) -> pd.DataFrame:
    repository = MarketRepository()
    frames: list[pd.DataFrame] = []
    errors: list[str] = []
    partitions_read = 0
    for venue in venues:
        retained = repository.read_trade_events(venue, since, until, cancelled=lambda: CONNECTORS.stopping)
        errors.extend(str(error) for error in retained.attrs.get("read_errors", ()))
        partitions_read += int(retained.attrs.get("partitions_read", 0) or 0)
        if not retained.empty:
            frames.append(retained)
    result = pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
    if not result.empty and "timestamp" in result:
        result = result.sort_values("timestamp", kind="stable").reset_index(drop=True)
    result.attrs.update({
        "window_complete": not errors,
        "read_errors": tuple(errors),
        "partitions_read": partitions_read,
        "completeness_scope": "retained_event_journal",
    })
    return result


def _interval_date_navigation(available_dates: list[str], selected_date: str | None) -> dict[str, str | None]:
    index = available_dates.index(selected_date) if selected_date in available_dates else -1
    return {
        "previous_date": (
            available_dates[-1]
            if selected_date is None and available_dates
            else available_dates[index - 1] if index > 0 else None
        ),
        "next_date": available_dates[index + 1] if 0 <= index < len(available_dates) - 1 else None,
        "available_date_start": available_dates[0] if available_dates else None,
        "available_date_end": available_dates[-1] if available_dates else None,
    }


def _aggregate_interval_flow(
    intervals: pd.DataFrame, trades: pd.DataFrame, chain: pd.DataFrame,
) -> pd.DataFrame:
    """Consolidate matching contracts without claiming native sizes are fungible."""
    if intervals.empty:
        return intervals
    keys = ["underlying", "expiry", "strike", "option_type", "bucket"]
    frame = intervals.copy()
    source = merge_contract_fields(trades, chain)
    timestamps = pd.to_datetime(source.get("timestamp"), errors="coerce", utc=True)
    source = source.loc[timestamps.notna()].copy()
    source["bucket"] = timestamps.loc[source.index].dt.floor("5min")
    contract_keys = [column for column in ("exchange", "underlying", "instrument", "option_type", "bucket") if column in source and column in frame]
    if contract_keys:
        context = source.groupby(contract_keys, as_index=False, dropna=False).agg(
            _expiry=("expiry", "first") if "expiry" in source else ("timestamp", lambda _values: pd.NA),
            _strike=("strike", "median") if "strike" in source else ("timestamp", lambda _values: float("nan")),
        )
        frame = frame.merge(context, on=contract_keys, how="left")
        frame["expiry"] = frame.get("expiry", pd.Series(pd.NA, index=frame.index)).where(
            frame.get("expiry", pd.Series(pd.NA, index=frame.index)).notna(), frame.pop("_expiry")
        )
        strike = pd.to_numeric(frame.get("strike", pd.Series(float("nan"), index=frame.index)), errors="coerce")
        frame["strike"] = strike.where(strike.notna(), frame.pop("_strike"))
    for column in keys:
        if column not in frame:
            frame[column] = pd.NA
        if column not in source:
            source[column] = pd.NA
    for column in (
        "exchange", "premium_usd", "net_premium_usd", "open_interest",
        "open_interest_underlying", "volume_24h", "volume_underlying", "mark_iv",
        "volume", "ask_volume", "bid_volume", "neutral_volume",
    ):
        if column not in frame:
            frame[column] = float("nan") if column != "exchange" else ""
    if "exchange" not in source:
        source["exchange"] = ""
    def aggregation_identity(rows: pd.DataFrame) -> pd.Series:
        complete = (
            rows.get("underlying", pd.Series("", index=rows.index)).fillna("").astype(str).str.strip().ne("")
            & rows.get("expiry", pd.Series("", index=rows.index)).fillna("").astype(str).str.strip().ne("")
            & pd.to_numeric(rows.get("strike"), errors="coerce").notna()
            & rows.get("option_type", pd.Series("", index=rows.index)).fillna("").astype(str).str.strip().ne("")
        )
        venue = rows.get("exchange", pd.Series("", index=rows.index)).fillna("").astype(str).str.lower()
        instrument = rows.get("instrument", pd.Series("", index=rows.index)).fillna("").astype(str).str.upper()
        return (venue + "|" + instrument).where(~complete, "")

    frame["_aggregation_identity"] = aggregation_identity(frame)
    source["_aggregation_identity"] = aggregation_identity(source)
    group_keys = [*keys, "_aggregation_identity"]
    grouped = frame.groupby(group_keys, as_index=False, dropna=False)
    result = grouped.agg(
        venues=("exchange", lambda values: sorted({str(value).lower() for value in values if pd.notna(value) and str(value)})),
        premium_usd=("premium_usd", lambda values: values.sum(min_count=1)),
        net_premium_usd=("net_premium_usd", lambda values: values.sum(min_count=1)),
        open_interest=("open_interest", "median"),
        open_interest_underlying=("open_interest_underlying", "median"),
        volume_24h=("volume_24h", "median"),
        volume_underlying=("volume_underlying", "median"),
        mark_iv=("mark_iv", "median"),
    )
    result["venue_count"] = result["venues"].map(len)
    factual = classify_side(source)
    if "contract_multiplier" in factual:
        multiplier = pd.to_numeric(factual["contract_multiplier"], errors="coerce").replace([float("inf"), -float("inf")], float("nan"))
        factual["contract_multiplier"] = multiplier.where(multiplier.gt(0))
    for column in ("price", "price_usd", "underlying_price", "dte", "strike"):
        if column not in factual:
            factual[column] = float("nan")
    factual = factual.groupby(group_keys, as_index=False, dropna=False).agg(
        price=("price", "median"),
        price_usd=("price_usd", "median"),
        underlying_price=("underlying_price", "median"),
        dte=("dte", "median"),
        ask_pct=("side", lambda values: values.eq("ASK").mean()),
        bid_pct=("side", lambda values: values.eq("BID").mean()),
        _venues=("exchange", lambda values: values.dropna().astype(str).str.lower().nunique()),
        _multipliers=("contract_multiplier", lambda values: pd.to_numeric(values, errors="coerce").dropna().unique().size) if "contract_multiplier" in source else ("side", lambda _values: 0),
        _multiplier_observations=("contract_multiplier", lambda values: pd.to_numeric(values, errors="coerce").notna().all()) if "contract_multiplier" in source else ("side", lambda _values: False),
    )
    result = result.merge(factual, on=group_keys, how="left")
    comparable = result["venue_count"].le(1) | (result["_multiplier_observations"] & result["_multipliers"].eq(1))
    volume_frame = grouped.agg(
        volume=("volume", lambda values: values.sum(min_count=1)),
        ask_volume=("ask_volume", lambda values: values.sum(min_count=1)),
        bid_volume=("bid_volume", lambda values: values.sum(min_count=1)),
        neutral_volume=("neutral_volume", lambda values: values.sum(min_count=1)),
    )
    result = result.merge(volume_frame, on=group_keys, how="left")
    volume_columns = ["volume", "ask_volume", "bid_volume", "neutral_volume"]
    result.loc[~comparable, volume_columns] = float("nan")
    total_volume = result["ask_volume"] + result["bid_volume"] + result["neutral_volume"]
    result["ask_volume_pct"] = result["ask_volume"].div(total_volume.where(total_volume.gt(0)))
    result["bid_volume_pct"] = result["bid_volume"].div(total_volume.where(total_volume.gt(0)))
    result["neutral_volume_pct"] = result["neutral_volume"].div(total_volume.where(total_volume.gt(0)))
    result["avg_fill"] = result["price_usd"]
    return result.drop(columns=["_aggregation_identity", "_venues", "_multipliers", "_multiplier_observations"])


@app.get("/api/interval-flow")
@app.get("/api/v1/interval-flow")
def interval_flow_view(
    symbol: str | None = Query(default=None),
    hours: int = Query(default=24, ge=1, le=24 * 30),
    limit: int = Query(default=1_000, ge=50, le=10_000),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    mode: Literal["RAW", "AGGREGATED"] = Query(default="RAW"),
    date: Date | None = Query(default=None),
):
    """Independent five-minute flow aggregation from received venue trades."""
    # Direct unit calls omit FastAPI's dependency injection and therefore see
    # the parameter marker itself; normal requests always supply concrete values.
    if not isinstance(mode, str):
        mode = "RAW"
    if not isinstance(date, Date):
        date = None
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    market_wide = symbol is None or symbol.upper() == "ALL"
    requested_symbol = "ALL" if market_wide else _market_symbol(symbol)
    try:
        return _read_model_payload(
            "interval-flow",
            ("interval-ratios-v3", requested_symbol, hours, limit, mode, date.isoformat() if date else "", *sorted(active_venues)),
            1.5,
            lambda: _interval_flow_payload(requested_symbol, market_wide, active_venues, hours, limit, mode, date),
            lambda candidate: date is not None or bool(candidate.get("rows")),
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


def _interval_flow_payload(
    requested_symbol: str,
    market_wide: bool,
    active_venues: list[str],
    hours: int,
    limit: int,
    mode: Literal["RAW", "AGGREGATED"] = "RAW",
    date: Date | None = None,
) -> dict[str, object]:
    available_dates = _retained_trade_dates(active_venues)
    selected_date = date.isoformat() if date else None
    if date is None:
        since = int((time() - hours * 3_600) * 1000)
        snapshot, trades = _load_live_flow_window(requested_symbol, active_venues, "system", max(1, (hours + 23) // 24), since)
    else:
        start = pd.Timestamp(date, tz="UTC")
        end = start + pd.Timedelta(1, unit="D")
        snapshot, _ = _hot_live_flow_window(requested_symbol, active_venues, int(start.timestamp() * 1000))
        trades = _retained_trade_window(active_venues, int(start.timestamp() * 1000), int(end.timestamp() * 1000) - 1)
    if not market_wide and not trades.empty and "underlying" in trades:
        trades = trades.loc[
            trades["underlying"].fillna("").astype(str).str.upper().eq(requested_symbol)
        ]
    result = interval_flow(trades, interval_minutes=5)
    result = merge_contract_fields(result, snapshot.chain)
    if mode == "AGGREGATED":
        result = _aggregate_interval_flow(result, trades, snapshot.chain)
    if not result.empty:
        interval_native_volume = _numeric_frame_series(result, "volume")
        native_volume = _numeric_frame_series(result, "volume_24h")
        native_open_interest = _numeric_frame_series(result, "open_interest")
        underlying_volume = _numeric_frame_series(result, "volume_underlying")
        underlying_open_interest = _numeric_frame_series(result, "open_interest_underlying")
        native_total_valid = native_volume.notna() & native_open_interest.gt(0)
        underlying_total_valid = underlying_volume.notna() & underlying_open_interest.gt(0)
        interval_valid = interval_native_volume.notna() & native_open_interest.gt(0)
        result["total_vol_oi"] = pd.Series(float("nan"), index=result.index, dtype="float64")
        result["total_vol_oi_basis"] = pd.Series(None, index=result.index, dtype="object")
        result.loc[native_total_valid, "total_vol_oi"] = native_volume.loc[native_total_valid].div(
            native_open_interest.loc[native_total_valid]
        )
        result.loc[native_total_valid, "total_vol_oi_basis"] = "native_volume_24h_per_native_open_interest"
        result.loc[underlying_total_valid, "total_vol_oi"] = underlying_volume.loc[underlying_total_valid].div(
            underlying_open_interest.loc[underlying_total_valid]
        )
        result.loc[underlying_total_valid, "total_vol_oi_basis"] = "underlying_volume_per_underlying_open_interest"
        result["interval_vol_oi"] = pd.Series(float("nan"), index=result.index, dtype="float64")
        result["interval_vol_oi_basis"] = pd.Series(None, index=result.index, dtype="object")
        result.loc[interval_valid, "interval_vol_oi"] = interval_native_volume.loc[interval_valid].div(
            native_open_interest.loc[interval_valid]
        )
        result.loc[interval_valid, "interval_vol_oi_basis"] = "native_interval_volume_per_native_open_interest"
    if not result.empty and "bucket" in result:
        result = result.sort_values("bucket", ascending=False).head(limit)
    result_columns = (
        ("bucket", "venues", "venue_count", "underlying", "expiry", "dte")
        if mode == "AGGREGATED" else ("bucket", "exchange", "underlying", "instrument", "expiry", "dte")
    ) + (
        "strike", "option_type", "volume", "premium_usd", "net_premium_usd",
        "ask_pct", "bid_pct", "ask_volume", "bid_volume", "neutral_volume",
        "ask_volume_pct", "bid_volume_pct", "neutral_volume_pct",
        "open_interest_underlying", "open_interest", "total_vol_oi", "total_vol_oi_basis",
        "interval_vol_oi", "interval_vol_oi_basis", "mark_iv",
        "volume_underlying", "volume_24h", "underlying_price", "avg_fill", "price_usd", "price",
    )
    result = _project_frame(result, result_columns)
    timestamps = pd.to_datetime(
        trades.get("timestamp", pd.Series(dtype="object")), errors="coerce", utc=True
    ).dropna()
    updated_at = timestamps.max().isoformat() if not timestamps.empty else snapshot.updated_at
    window_complete = bool(trades.attrs.get("window_complete", False))
    completeness_scope = str(
        trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape")
    )
    missing_reasons = list(trades.attrs.get("read_errors", ()))
    return {
        "symbol": requested_symbol,
        "mode": mode,
        **_flow_metadata(
            snapshot,
            updated_at,
            mode=mode,
            record_count=int(len(result)),
            complete=window_complete,
            missing_reasons=missing_reasons,
            completeness_scope=completeness_scope,
            requested_sources=active_venues,
            trade_sources=_flow_trade_sources(trades, active_venues, snapshot),
        ),
        **_interval_date_navigation(available_dates, selected_date),
        "rows": records(result),
    }


@app.get("/api/live-flow")
@app.get("/api/v1/live-flow")
def live_flow_view(
    symbol: str | None = Query(default=None),
    days: int = Query(default=1, ge=1, le=90),
    limit: int = Query(default=300, ge=50, le=20_000),
    cursor: str | None = Query(default=None),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
):
    """Independent observed-trade feed. No generated prints are returned."""
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    market_wide = symbol is None or symbol.upper() == "ALL"
    requested_symbol = "ALL" if market_wide else _market_symbol(symbol)

    _decode_flow_cursor(cursor)  # Reject bad input on HTTP, not inside an async refresh.

    def build() -> dict[str, object]:
        try:
            return _live_flow_payload(requested_symbol, active_venues, days, limit, cursor)
        except Exception:
            LOG.warning("Live Flow snapshot unavailable; retaining last data", exc_info=True)
            return _pending_live_flow_payload(requested_symbol, active_venues, days, limit, error=True)

    payload = _read_model_payload(
        "live-flow", (requested_symbol, days, limit, cursor or "", *sorted(active_venues)), 1.0,
        build,
        lambda candidate: isinstance(candidate.get("trades"), list),
        cold_payload=lambda: _pending_live_flow_payload(requested_symbol, active_venues, days, limit),
    )
    return payload


def _pending_live_flow_payload(
    symbol: str, venues: list[str], days: int, limit: int, *, error: bool = False,
) -> dict[str, object]:
    reason = "live_flow_snapshot_unavailable" if error else "live_flow_snapshot_pending"
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW · MULTI-TICKER", (),
                              (reason,), DataState.FAILED if error else DataState.SYNCHRONIZING)
    until = pd.Timestamp.now(tz="UTC").floor("min")
    return {
        "symbol": symbol, "updating": not error,
        **_flow_metadata(snapshot, None, complete=False, missing_reasons=(reason,),
                         completeness_scope="live_flow_snapshot_pending", requested_sources=venues),
        "trades": [], "available_underlyings": [], "underlying_counts": {},
        "next_cursor": None, "has_more": False, "returned_count": 0,
        "window": {"days": days, "requested_limit": limit, "page_limit": min(limit, _LIVE_FLOW_PAGE_MAX),
                   "since": (until - pd.Timedelta(days, unit="D")).isoformat(), "until": until.isoformat(),
                   "complete": False, "page_complete": False, "partitions_read": 0,
                   "completeness_scope": "live_flow_snapshot_pending", "read_errors": [reason]},
        "summary": {"size": None, "size_state": "UNAVAILABLE",
                    "premium_usd": None, "premium_usd_state": "UNAVAILABLE"},
    }


def _live_flow_payload(
    requested_symbol: str, active_venues: list[str], days: int, limit: int, cursor: str | None,
) -> dict[str, object]:
    """Build one compact cursor page and factual totals off the HTTP read path."""
    page_limit = min(limit, _LIVE_FLOW_PAGE_MAX)
    try:
        window_until = pd.Timestamp.now(tz="UTC").floor("min")
        window_start = window_until - pd.Timedelta(int(days), unit="D")
        since = int(window_start.timestamp() * 1000)
        snapshot, trades = _load_live_flow_window(
            requested_symbol, active_venues, "system", days, since
        )
        window_complete = bool(trades.attrs.get("window_complete", False))
        completeness_scope = str(
            trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape")
        )
        collection_completeness = PUBLIC_OPTION_TRADE_HUB.completeness_status()
        window_complete = window_complete and collection_completeness.get("state") == "COMPLETE"
        read_errors = list(trades.attrs.get("read_errors", ()))
        missing_reasons = list(read_errors)
        if collection_completeness.get("state") != "COMPLETE":
            missing_reasons.append("incomplete_collection")
        if trades.empty:
            return {
                "symbol": requested_symbol,
                **_flow_metadata(
                    snapshot,
                    None,
                    record_count=0,
                    complete=window_complete,
                    missing_reasons=missing_reasons,
                    completeness_scope=completeness_scope,
                    requested_sources=active_venues,
                    trade_sources=_flow_trade_sources(trades, active_venues, snapshot),
                ),
                "trades": [],
                "available_underlyings": [],
                "underlying_counts": {},
                "next_cursor": None,
                "has_more": False,
                "returned_count": 0,
                "window": {
                    "days": days,
                    "requested_limit": limit,
                    "page_limit": page_limit,
                    "since": window_start.isoformat(),
                    "until": window_until.isoformat(),
                    "complete": window_complete,
                    "page_complete": True,
                    "completeness_scope": completeness_scope,
                    "partitions_read": int(trades.attrs.get("partitions_read", 0) or 0),
                    "read_errors": read_errors,
                    "collection": collection_completeness,
                },
                "summary": {
                    "prints": 0,
                    "size": 0.0,
                    "size_measured": 0,
                    "size_missing": 0,
                    "size_total": 0,
                    "size_state": "KNOWN_EMPTY",
                    "premium_usd": 0.0,
                    "premium_usd_measured": 0,
                    "premium_usd_missing": 0,
                    "premium_usd_total": 0,
                    "premium_usd_state": "KNOWN_EMPTY",
                },
            }
        # Sort cursor keys, not every column of the complete journal. Row
        # positions stay independent of duplicate/non-contiguous source indexes.
        ordering = pd.DataFrame({
            "_timestamp_ns": _timestamp_ns_series(trades).to_numpy(),
            "event_id": canonical_trade_event_ids(trades).to_numpy(),
        })
        in_window = ordering["_timestamp_ns"].ge(window_start.value).to_numpy()
        window_frame = _project_frame(trades, ("underlying", "size", "premium_usd")).loc[in_window]
        trade_sources = _flow_trade_sources(trades, active_venues, snapshot)
        partitions_read = int(trades.attrs.get("partitions_read", 0) or 0)
        available_underlyings, underlying_counts = _flow_underlying_metadata(window_frame)
        ordered_trades = ordering.loc[in_window].sort_values(
            ["_timestamp_ns", "event_id"],
            ascending=[False, True],
            kind="mergesort",
        )
        page_source = _apply_flow_cursor(ordered_trades, cursor)
        page_plus_one = page_source.head(page_limit + 1)
        has_more = len(page_plus_one) > page_limit
        page_keys = page_plus_one.head(page_limit)
        frame = trades.iloc[page_keys.index].copy()
        frame["event_id"] = page_keys["event_id"].to_numpy()
        frame["_timestamp_ns"] = page_keys["_timestamp_ns"].to_numpy()
        next_cursor = _flow_cursor_value(frame.iloc[-1]) if has_more and not frame.empty else None
        size_summary = _finite_sum_summary(window_frame.get("size"), total_count=len(window_frame))
        premium_summary = _finite_sum_summary(window_frame.get("premium_usd"), total_count=len(window_frame))
        summary = {
            "prints": int(len(window_frame)),
            "size": size_summary["sum"],
            "size_measured": size_summary["measured"],
            "size_missing": size_summary["missing"],
            "size_total": size_summary["total"],
            "size_state": size_summary["state"],
            "premium_usd": premium_summary["sum"],
            "premium_usd_measured": premium_summary["measured"],
            "premium_usd_missing": premium_summary["missing"],
            "premium_usd_total": premium_summary["total"],
            "premium_usd_state": premium_summary["state"],
        }
        # Full-window totals are consumed; only the independent page is enriched.
        del trades, ordering, in_window, window_frame, ordered_trades, page_source, page_plus_one, page_keys
        frame = attach_observed_side_volumes(frame)
        frame = merge_contract_fields(frame, snapshot.chain)
        frame = frame.sort_values(["_timestamp_ns", "event_id"], ascending=[False, True], kind="mergesort")
        observed = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
        updated_at = observed.max().isoformat() if not observed.empty else None
        frame = _project_frame(frame, (
            "exchange", "underlying", "instrument", "contract_id",
            "canonical_instrument_id", "event_id", "trade_id", "trade_sequence",
            "venue_sequence", "instrument_name", "symbol",
            "timestamp", "expiry", "dte", "strike", "option_type", "side",
            "price", "price_usd", "price_currency", "size", "premium_usd",
            "premium_notional_usd", "contract_multiplier", "underlying_price",
            "pricing_basis", "forward_value_usd",
            "spot_source", "spot_observed_at",
            "bid", "ask", "bid_usd", "ask_usd", "bid_size", "ask_size",
            "mark", "mark_usd", "mark_iv", "open_interest", "volume_24h", "volume",
            "bid_volume", "ask_volume", "neutral_volume", "quote_volume_basis",
            "leg_count", "quality_flags",
        ))
        field_coverage = {
            field: {"total": int(len(frame)), "missing": int(pd.to_numeric(
                frame.get(field, pd.Series(float("nan"), index=frame.index)), errors="coerce"
            ).isna().sum())}
            for field in ("dte", "price_usd", "premium_usd", "bid_usd", "ask_usd", "open_interest", "volume_24h")
        }
        if premium_summary["missing"] or any(value["missing"] for value in field_coverage.values()):
            missing_reasons.append("trade_fields_incomplete")
        return {
            "symbol": requested_symbol,
            **_flow_metadata(
                snapshot,
                updated_at,
                record_count=summary["prints"],
                complete=window_complete,
                missing_reasons=missing_reasons,
                completeness_scope=completeness_scope,
                requested_sources=active_venues,
                trade_sources=trade_sources,
            ),
            "trades": records(frame),
            "field_coverage": field_coverage,
            "available_underlyings": available_underlyings,
            "underlying_counts": underlying_counts,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "returned_count": int(len(frame)),
            "window": {
                "days": days,
                "requested_limit": limit,
                "page_limit": page_limit,
                "since": window_start.isoformat(),
                "until": window_until.isoformat(),
                "complete": window_complete,
                "page_complete": not has_more,
                "completeness_scope": completeness_scope,
                "partitions_read": partitions_read,
                "read_errors": read_errors,
                "collection": collection_completeness,
            },
            "summary": summary,
        }
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/option-volume-history")
@app.get("/api/v1/option-volume-history")
def option_volume_history_view(
    symbol: str = Query(default="BTC"),
    days: int = Query(default=1, ge=1, le=30),
    interval_minutes: int = Query(default=5, ge=1, le=1_440),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
):
    """Observed option volume aggregated into factual time buckets.

    This endpoint keeps the browser chart independent from the raw-print page
    size.  A busy underlying can exceed several thousand prints in minutes;
    truncating that tape before charting collapses the volume distribution into
    the last few buckets even though the retained observations are available.
    """
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    requested_symbol = _market_symbol(symbol)
    cache_key = _view_identity(
        "option-volume-history",
        requested_symbol,
        active_venues,
        days,
        interval_minutes,
    )
    cached_payload = _view_cache_get(cache_key, 1.0)
    if cached_payload is not None:
        return cached_payload
    try:
        window_until = pd.Timestamp.now(tz="UTC").floor("min")
        window_start = window_until - pd.Timedelta(int(days), unit="D")
        since = int(window_start.timestamp() * 1000)
        snapshot, trades = _load_live_flow_window(
            requested_symbol, active_venues, "system", days, since, False,
            ("underlying", "timestamp", "option_type", "size", "premium_usd", "side", "underlying_price"),
        )
        window_complete = bool(trades.attrs.get("window_complete", False))
        completeness_scope = str(
            trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape")
        )
        collection_completeness = PUBLIC_OPTION_TRADE_HUB.completeness_status()
        window_complete = window_complete and collection_completeness.get("state") == "COMPLETE"
        read_errors = list(trades.attrs.get("read_errors", ()))
        missing_reasons = list(read_errors)
        if collection_completeness.get("state") != "COMPLETE":
            missing_reasons.append("incomplete_collection")
        if not trades.empty and "underlying" in trades:
            trades = trades.loc[
                trades["underlying"].fillna("").astype(str).str.upper().eq(requested_symbol)
            ]
        if trades.empty:
            missing_reasons = _stable_missing_reasons(missing_reasons)
            return _view_cache_put(cache_key, {
                "symbol": requested_symbol,
                **_flow_metadata(
                    snapshot,
                    None,
                    record_count=0,
                    complete=window_complete,
                    missing_reasons=missing_reasons,
                    completeness_scope=completeness_scope,
                    requested_sources=active_venues,
                ),
                "interval_minutes": interval_minutes,
                "records": [],
                "window": {
                    "days": days,
                    "since": window_start.isoformat(),
                    "until": window_until.isoformat(),
                    "complete": window_complete,
                    "completeness_scope": completeness_scope,
                    "partitions_read": int(trades.attrs.get("partitions_read", 0) or 0),
                    "read_errors": read_errors,
                    "missing_reasons": missing_reasons,
                    "print_count": 0,
                    "bucket_count": 0,
                    "collection": collection_completeness,
                },
            })

        frame = trades.copy()
        timestamps = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True)
        invalid_timestamps = int(timestamps.isna().sum())
        if invalid_timestamps:
            missing_reasons.append("invalid_timestamp")
            window_complete = False
        frame = frame.loc[timestamps.notna()].copy()
        timestamps = timestamps.loc[frame.index]
        frame = frame.loc[timestamps.ge(pd.to_datetime(since, unit="ms", utc=True))].copy()
        timestamps = timestamps.loc[frame.index]
        if frame.empty:
            missing_reasons = _stable_missing_reasons(missing_reasons)
            return _view_cache_put(cache_key, {
                "symbol": requested_symbol,
                **_flow_metadata(
                    snapshot,
                    None,
                    record_count=0,
                    complete=window_complete,
                    missing_reasons=missing_reasons,
                    requested_sources=active_venues,
                    completeness_scope=completeness_scope,
                ),
                "interval_minutes": interval_minutes,
                "records": [],
                "window": {
                    "days": days,
                    "since": window_start.isoformat(),
                    "until": window_until.isoformat(),
                    "complete": window_complete,
                    "completeness_scope": completeness_scope,
                    "partitions_read": int(trades.attrs.get("partitions_read", 0) or 0),
                    "read_errors": read_errors,
                    "missing_reasons": missing_reasons,
                    "print_count": 0,
                    "bucket_count": 0,
                    "collection": collection_completeness,
                },
            })

        grouped = _option_volume_history_records(frame, timestamps, interval_minutes)
        updated_at = timestamps.max().isoformat() if not timestamps.empty else None
        missing_reasons = _stable_missing_reasons(missing_reasons)
        return _view_cache_put(cache_key, {
            "symbol": requested_symbol,
            **_flow_metadata(
                snapshot,
                updated_at,
                record_count=int(len(grouped)),
                complete=window_complete,
                missing_reasons=missing_reasons,
                requested_sources=active_venues,
                completeness_scope=completeness_scope,
            ),
            "interval_minutes": interval_minutes,
            "records": records(grouped),
            "window": {
                "days": days,
                "since": window_start.isoformat(),
                "until": window_until.isoformat(),
                "complete": window_complete,
                "completeness_scope": completeness_scope,
                "partitions_read": int(trades.attrs.get("partitions_read", 0) or 0),
                "read_errors": read_errors,
                "missing_reasons": missing_reasons,
                "print_count": int(len(frame)),
                "bucket_count": int(len(grouped)),
                "collection": collection_completeness,
            },
        })
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/contract-print-history")
@app.get("/api/v1/contract-print-history")
def contract_print_history_view(
    symbol: str = Query(default="BTC"),
    expiry: str = Query(...),
    strike: float = Query(...),
    option_type: str = Query(..., min_length=1, max_length=8),
    days: int = Query(default=30, ge=1, le=90),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
):
    """Observed prints for one economic contract across venue symbol formats.

    Crypto venues encode the same expiry, strike and option side differently.
    Filtering by a display instrument string therefore hides valid retained
    observations.  This view matches the factual economic identity instead and
    returns every retained venue print without synthesising intermediate data.
    """
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    requested_symbol = _market_symbol(symbol)
    requested_side = option_type.strip().upper()[:1]
    requested_expiry = pd.to_datetime(expiry, errors="coerce", utc=True)
    if requested_side not in {"C", "P"}:
        raise HTTPException(status_code=422, detail="option_type must identify a call or put.")
    if pd.isna(requested_expiry):
        raise HTTPException(status_code=422, detail="expiry must be a valid date.")
    cache_key = _view_identity(
        "contract-print-history",
        requested_symbol,
        active_venues,
        requested_expiry.date().isoformat(),
        strike,
        requested_side,
        days,
    )
    cached_payload = _view_cache_get(cache_key, 1.0)
    if cached_payload is not None:
        return cached_payload
    try:
        since = int((time() - days * 86_400) * 1000)
        snapshot, trades = _load_live_flow_window(
            requested_symbol,
            active_venues,
            "system",
            days,
            since,
            False,
        )
        window_complete = bool(trades.attrs.get("window_complete", False))
        completeness_scope = str(trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape"))
        read_errors = list(trades.attrs.get("read_errors", ()))
        window = {
            "days": days,
            "complete": window_complete,
            "completeness_scope": completeness_scope,
            "partitions_read": int(trades.attrs.get("partitions_read", 0) or 0),
            "read_errors": read_errors,
        }
        if trades.empty:
            return _view_cache_put(cache_key, {
                "symbol": requested_symbol,
                **_flow_metadata(snapshot, None, complete=window_complete, missing_reasons=read_errors, completeness_scope=completeness_scope),
                "economic_contract": {
                    "expiry": requested_expiry.date().isoformat(),
                    "strike": strike,
                    "option_type": requested_side,
                },
                "trades": [],
                "window": window,
            })

        contract_fields = ("expiry", "strike", "option_type")
        needs_contract_terms = any(
            field not in trades or trades[field].isna().any() for field in contract_fields
        )
        frame = merge_contract_fields(trades.copy(), snapshot.chain) if needs_contract_terms else trades.copy()
        timestamps = pd.to_datetime(
            frame["timestamp"] if "timestamp" in frame.columns else pd.Series(pd.NaT, index=frame.index),
            errors="coerce",
            utc=True,
        )
        expiries = pd.to_datetime(
            frame["expiry"] if "expiry" in frame.columns else pd.Series(pd.NaT, index=frame.index),
            errors="coerce",
            utc=True,
        )
        strikes = pd.to_numeric(
            frame["strike"] if "strike" in frame.columns else pd.Series(float("nan"), index=frame.index),
            errors="coerce",
        )
        sides = (
            frame["option_type"]
            if "option_type" in frame.columns
            else pd.Series("", index=frame.index, dtype="object")
        ).fillna("").astype(str).str.upper().str[:1]
        tolerance = max(abs(strike) * 1e-8, 1e-8)
        mask = (
            timestamps.notna()
            & timestamps.ge(pd.to_datetime(since, unit="ms", utc=True))
            & expiries.notna()
            & expiries.dt.date.eq(requested_expiry.date())
            & strikes.sub(strike).abs().le(tolerance)
            & sides.eq(requested_side)
        )
        frame = frame.loc[mask].copy()
        if not frame.empty:
            frame = attach_observed_side_volumes(frame)
            frame = frame.sort_values("timestamp", ascending=True)
        frame = _project_frame(frame, (
            "exchange", "underlying", "instrument", "instrument_name", "symbol",
            "timestamp", "expiry", "dte", "strike", "option_type", "side",
            "price", "price_usd", "price_currency", "size", "premium_usd",
            "premium_notional_usd", "contract_multiplier", "underlying_price",
            "bid", "ask", "bid_usd", "ask_usd", "bid_size", "ask_size",
            "mark", "mark_usd", "mark_iv", "open_interest", "volume_24h", "volume",
            "bid_volume", "ask_volume", "neutral_volume", "quote_volume_basis",
            "leg_count", "quality_flags",
        ))
        observed = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
        updated_at = observed.max().isoformat() if not observed.empty else None
        return _view_cache_put(cache_key, {
            "symbol": requested_symbol,
            **_flow_metadata(snapshot, updated_at, complete=window_complete, missing_reasons=read_errors, completeness_scope=completeness_scope),
            "economic_contract": {
                "expiry": requested_expiry.date().isoformat(),
                "strike": strike,
                "option_type": requested_side,
            },
            "trades": records(frame),
            "window": window,
        })
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/odte-flow")
@app.get("/api/v1/odte-flow")
def odte_flow_view(
    symbol: str = Query(default="BTC"),
    days: int = Query(default=1, ge=1, le=14),
    limit: int = Query(default=20_000, ge=50, le=20_000),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
):
    """Cache-first retained option prints for the four 0DTE/weekly tide charts."""
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    requested_symbol = _market_symbol(symbol)
    cache_key = _view_identity("odte-flow", requested_symbol, active_venues, days, limit)
    cached_payload = _view_cache_get(cache_key, 1.0)
    if cached_payload is not None:
        return cached_payload
    try:
        since = int((time() - days * 86_400) * 1000)
        snapshot, trades = _load_live_flow_window(
            requested_symbol, active_venues, "system", days, since
        )
        window_complete = bool(trades.attrs.get("window_complete", False))
        missing_reasons = list(trades.attrs.get("read_errors", ()))
        completeness_scope = str(
            trades.attrs.get("completeness_scope", "retained_event_journal_plus_hot_tape")
        )
        if not trades.empty and "underlying" in trades:
            trades = trades.loc[trades["underlying"].fillna("").astype(str).str.upper().eq(requested_symbol)]
        if trades.empty:
            return _view_cache_put(cache_key, {
                "symbol": requested_symbol,
                **_flow_metadata(
                    snapshot, None,
                    record_count=0,
                    complete=window_complete,
                    missing_reasons=missing_reasons,
                    completeness_scope=completeness_scope,
                    requested_sources=active_venues,
                    trade_sources=_flow_trade_sources(trades, active_venues, snapshot),
                ),
                "trades": [],
            })
        frame = trades.sort_values("timestamp", ascending=False)
        frame = attach_observed_side_volumes(frame)
        frame = merge_contract_fields(frame, snapshot.chain)
        if "dte" in frame.columns:
            dte = pd.to_numeric(frame["dte"], errors="coerce")
            frame = frame.loc[dte.ge(0) & dte.le(7)]
        else:
            frame = frame.iloc[0:0]
        frame = frame.sort_values("timestamp", ascending=False).head(limit)
        response_columns = [column for column in (
            "exchange", "underlying", "instrument", "timestamp", "expiry", "dte", "strike",
            "option_type", "side", "size", "premium_usd", "contract_multiplier", "mark_iv",
            "underlying_price",
        ) if column in frame.columns]
        frame = frame.loc[:, response_columns]
        observed = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
        updated_at = observed.max().isoformat() if not observed.empty else None
        return _view_cache_put(cache_key, {
            "symbol": requested_symbol,
            **_flow_metadata(
                snapshot, updated_at,
                record_count=len(frame),
                complete=window_complete,
                missing_reasons=missing_reasons,
                completeness_scope=completeness_scope,
                requested_sources=active_venues,
                trade_sources=_flow_trade_sources(frame, active_venues, snapshot),
            ),
            "trades": records(frame.sort_values("timestamp", ascending=False)),
        })
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/overview-flow")
@app.get("/api/v1/overview-flow")
def overview_flow_view(
    symbol: str = Query(default="BTC"),
    days: int = Query(default=1, ge=1, le=90),
    interval_minutes: int = Query(default=5, ge=1, le=10),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
) -> dict[str, object]:
    """Compact observed option-flow candles for Overview charts."""
    if interval_minutes not in {1, 5, 10}:
        raise HTTPException(status_code=422, detail="interval_minutes must be 1, 5, or 10")
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    requested_symbol = _market_symbol(symbol)
    try:
        return _read_model_payload(
            "overview-flow",
            (requested_symbol, days, interval_minutes, *sorted(active_venues)),
            5.0,
            lambda: _overview_flow_payload(requested_symbol, active_venues, days, interval_minutes),
            lambda candidate: bool(candidate.get("records")),
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/v1/venue-summary")
def venue_exposure_view(
    symbol: str = Query(default="BTC"),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    mode: Literal["RAW", "AGGREGATED"] = "RAW",
) -> dict[str, object]:
    """Current public exposure proxies grouped by source venue."""
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues) if mode == "RAW" else available_venues
    requested_symbol = _market_symbol(symbol)
    try:
        raw_snapshot, snapshot = _venue_exposure_snapshots(requested_symbol, active_venues, mode)
        grouped = _venue_exposure_source_summary(raw_snapshot, mode)
        return {
            "symbol": requested_symbol, "mode": mode, **snapshot_metadata(snapshot, requested_sources=active_venues),
            "assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
            "rows": records(grouped),
        }
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/v1/venue-exposure/profile")
def venue_exposure_profile_view(
    symbol: str = Query(default="BTC"),
    greek: Literal["gamma", "delta", "vanna", "charm"] = Query(default="gamma"),
    expiry: str | None = Query(default=None),
    dte_max: int = Query(default=3650, ge=0, le=3650),
    display: Literal["absolute", "change"] = Query(default="absolute"),
    lookback_minutes: int = Query(default=0, ge=0, le=30),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    mode: Literal["RAW", "AGGREGATED"] = "RAW",
) -> dict[str, object]:
    """Strike exposure profile with factual snapshot comparisons."""
    if lookback_minutes not in (0, 10, 20, 30):
        raise HTTPException(status_code=422, detail="lookback_minutes must be 0, 10, 20 or 30")
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues) if mode == "RAW" else available_venues
    requested_symbol = _market_symbol(symbol)
    try:
        return _read_model_payload(
            "venue-exposure-profile",
            (
                requested_symbol,
                mode,
                greek,
                expiry or "ALL",
                dte_max,
                display,
                lookback_minutes,
                *sorted(active_venues),
            ),
            20.0,
            lambda: _venue_exposure_profile_payload(
                requested_symbol,
                greek,
                expiry,
                dte_max,
                display,
                lookback_minutes,
                active_venues,
                mode,
            ),
            lambda candidate: bool(candidate.get("rows")),
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


def _venue_exposure_snapshots(
    symbol: str,
    active_venues: list[str],
    mode: Literal["RAW", "AGGREGATED"],
) -> tuple[MarketSnapshot, MarketSnapshot]:
    """Return an exposure view and its canonical RAW generation."""
    raw_snapshot = load_chain(symbol, active_venues, "RAW", "system")
    return raw_snapshot, (derive_aggregated_chain_snapshot(raw_snapshot) if mode == "AGGREGATED" else raw_snapshot)


def _venue_exposure_source_summary(
    raw_snapshot: MarketSnapshot,
    mode: Literal["RAW", "AGGREGATED"],
) -> pd.DataFrame:
    """Group the exact RAW contributors behind one exposure generation."""
    source_chain = aggregation_source_rows(
        raw_snapshot.chain,
        now=pd.Timestamp(raw_snapshot.updated_at or _observed_at(raw_snapshot.chain)),
    ) if mode == "AGGREGATED" else raw_snapshot.chain
    calculated = calculate_exposures(source_chain)
    if calculated.empty:
        return pd.DataFrame()
    for column in ("gex", "dex", "vex", "cex", "oi_notional_usd", "volume_notional_usd"):
        calculated[column] = pd.to_numeric(calculated.get(column), errors="coerce")
    grouped = calculated.groupby("exchange")
    summary = grouped[["gex", "dex", "vex", "cex", "oi_notional_usd", "volume_notional_usd"]].sum(min_count=1)
    summary.insert(0, "contracts", grouped["instrument"].nunique())
    return summary.reset_index().rename(columns={"vex": "vanna", "cex": "charm"}).sort_values("oi_notional_usd", ascending=False)


def _venue_exposure_profile_payload(
    requested_symbol: str,
    greek: Literal["gamma", "delta", "vanna", "charm"],
    expiry: str | None,
    dte_max: int,
    display: Literal["absolute", "change"],
    lookback_minutes: int,
    active_venues: list[str],
    mode: Literal["RAW", "AGGREGATED"],
) -> dict[str, object]:
    cache_key = _view_identity(
        "venue-exposure-profile",
        requested_symbol,
        active_venues,
        mode,
        greek,
        expiry or "ALL",
        dte_max,
        display,
        lookback_minutes,
    )
    cached_payload = _view_cache_get(cache_key, 10.0)
    if cached_payload is not None:
        return cached_payload
    try:
        raw_snapshot, snapshot = _venue_exposure_snapshots(requested_symbol, active_venues, mode)
        calculated = calculate_exposures(snapshot.chain)
        scope_id = exposure_scope_id(
            requested_symbol,
            greek,
            mode,
            active_venues,
            expiry=expiry,
            dte_max=dte_max,
        )
        available_expiries = sorted(
            calculated.get("expiry", pd.Series(dtype=str)).dropna().astype(str).unique().tolist()
        )
        current = exposure_matrix(calculated, greek=greek, expiry=expiry, dte_min=0, dte_max=dte_max)
        if current.empty:
            profile = current
        else:
            profile = current.groupby("strike", as_index=False).agg(
                value=("value", lambda values: values.sum(min_count=1)),
                call=("call", lambda values: values.sum(min_count=1)),
                put=("put", lambda values: values.sum(min_count=1)),
                contracts=("contracts", "sum"),
                venues=("venues", lambda values: ",".join(sorted(set(",".join(values).split(","))))),
            ).sort_values("strike")
        spots = pd.to_numeric(calculated.get("underlying_price"), errors="coerce").dropna()
        spot = float(spots.median()) if not spots.empty else None
        stored_profile = profile.assign(spot=spot, generation_id=snapshot.generation_id or snapshot.updated_at)
        persist_exposure_profile(requested_symbol, greek, stored_profile, snapshot.updated_at, scope_id=scope_id)
        historical = load_exposure_profiles(requested_symbol, greek, scope_id=scope_id)
        previous, compared_at = previous_profile(
            historical,
            snapshot.updated_at,
            lookback_minutes,
            scope_id=scope_id,
        )
        if lookback_minutes > 0:
            previous_values = previous[["strike", "value"]].rename(columns={"value": "previous"}) if not previous.empty else pd.DataFrame(columns=["strike", "previous"])
            profile = profile.merge(previous_values, on="strike", how="left")
            profile["change"] = pd.to_numeric(profile["value"], errors="coerce") - pd.to_numeric(profile["previous"], errors="coerce")
        else:
            profile["previous"] = float("nan")
            profile["change"] = float("nan")
        gamma_input = gamma_flip_input(snapshot)
        verified_gamma_inputs = mode != "AGGREGATED" or not gamma_input.empty
        if not gamma_input.empty:
            gamma_input = gamma_input.loc[pd.to_numeric(gamma_input.get("dte"), errors="coerce").between(0, dte_max, inclusive="both")]
            if expiry and "expiry" in gamma_input:
                gamma_input = gamma_input.loc[gamma_input["expiry"].astype(str).eq(expiry)]
        gamma_flip = gamma_flip_spot(gamma_input) if greek == "gamma" else None
        gamma_flip_status = "AVAILABLE" if gamma_flip is not None else (
            "NOT_APPLICABLE_TO_SELECTED_GREEK" if greek != "gamma" else
            "UNVERIFIED_RAW_COMPONENTS" if not verified_gamma_inputs else "NO_REPRICED_ZERO_CROSSING"
        )
        history_totals: dict[tuple[int, str], dict[str, object]] = {}
        for frame in historical:
            timestamp = frame["timestamp"].dropna().max()
            total = pd.to_numeric(frame.get("value"), errors="coerce").sum(min_count=1)
            historical_spot = pd.to_numeric(frame.get("spot"), errors="coerce").dropna()
            if pd.notna(timestamp):
                generation = frame.get("generation_id", pd.Series("", index=frame.index)).dropna().astype(str)
                history_totals.setdefault((int(timestamp.value), generation.iloc[-1] if not generation.empty else ""), {
                    "timestamp": timestamp,
                    "value": total,
                    "spot": float(historical_spot.median()) if not historical_spot.empty else None,
                })
        history = [history_totals[key] for key in sorted(history_totals)]
        return _view_cache_put(cache_key, {
            "symbol": requested_symbol, "mode": mode, **snapshot_metadata(snapshot, requested_sources=active_venues), "greek": greek,
            "display": display, "lookback_minutes": lookback_minutes, "compared_at": compared_at,
            "expiry": expiry, "available_expiries": available_expiries, "dte_max": dte_max, "spot": spot,
            "history_scope_id": scope_id,
            "gamma_flip": gamma_flip,
            "gamma_flip_method": "REPRICED_BLACK_SCHOLES_PORTFOLIO_ZERO",
            "gamma_flip_status": gamma_flip_status,
            "rows": records(profile), "source_rows": records(_venue_exposure_source_summary(raw_snapshot, mode)),
            "history": records(pd.DataFrame(history)),
            "assumption": "ESTIMATED_MM_EXPOSURE_CALL_POSITIVE_PUT_NEGATIVE_PROXY",
        })
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


def _exposure_table_payload(
    requested_symbol: str,
    active_venues: list[str],
    mode: Literal["RAW", "AGGREGATED"],
    greek: Literal["gamma", "delta", "vanna", "charm"],
    expiry: str | None,
    dte_min: int,
    dte_max: int,
) -> dict[str, object]:
    snapshot = load_chain(requested_symbol, active_venues, mode, "system")
    calculated = calculate_exposures(snapshot.chain)
    matrix = exposure_matrix(calculated, greek=greek, expiry=expiry, dte_min=dte_min, dte_max=dte_max)
    coverage_frame = calculated.copy()
    if not coverage_frame.empty:
        coverage_frame["strike"] = pd.to_numeric(coverage_frame.get("strike"), errors="coerce")
        coverage_frame["dte"] = pd.to_numeric(coverage_frame.get("dte"), errors="coerce")
        expiry_series = coverage_frame.get("expiry", pd.Series(dtype="string", index=coverage_frame.index)).astype("string").str.strip()
        valid_expiry = (
            expiry_series.notna()
            & expiry_series.ne("")
            & ~expiry_series.str.lower().isin({"nan", "none", "nat"}).fillna(True)
        )
        coverage_frame = coverage_frame.loc[
            coverage_frame["strike"].notna()
            & valid_expiry
            & coverage_frame["dte"].between(dte_min, dte_max, inclusive="both")
        ].copy()
        coverage_frame["expiry"] = expiry_series.loc[coverage_frame.index].astype(str)
    expiries = sorted(coverage_frame["expiry"].unique().tolist()) if not coverage_frame.empty else []
    if expiry and not coverage_frame.empty:
        coverage_frame = coverage_frame.loc[coverage_frame["expiry"].eq(expiry)]
    metric = {"gamma": "gex", "delta": "dex", "vanna": "vex", "charm": "cex"}[greek]
    metric_values = pd.to_numeric(
        coverage_frame.get(metric, pd.Series(float("nan"), index=coverage_frame.index)), errors="coerce",
    )
    factual_contracts = coverage_frame.loc[
        metric_values.map(lambda value: pd.notna(value) and math.isfinite(float(value)))
    ]
    coverage_strikes = int(coverage_frame["strike"].nunique()) if not coverage_frame.empty else 0
    coverage_expiries = int(coverage_frame["expiry"].nunique()) if not coverage_frame.empty else 0
    discovered_cells = int(len(coverage_frame.drop_duplicates(["expiry", "strike"])))
    usable_cells = int(pd.to_numeric(matrix.get("value", pd.Series(dtype="float64")), errors="coerce").notna().sum())
    missing_value_cells = max(0, discovered_cells - usable_cells)
    coverage_diagnostics = {
        "source_contracts": int(snapshot.chain["instrument"].nunique()) if "instrument" in snapshot.chain else int(len(snapshot.chain)),
        "usable_contracts": int(factual_contracts["instrument"].nunique()) if "instrument" in factual_contracts else int(len(factual_contracts)),
        "strikes": coverage_strikes,
        "expiries": coverage_expiries,
        "discovered_cells": discovered_cells,
        "usable_cells": usable_cells,
        "missing_value_cells": missing_value_cells,
        "expected_cells": discovered_cells,
        "observed_cells": usable_cells,
        "missing_cells": missing_value_cells,
        "coverage_ratio": round(usable_cells / discovered_cells, 6) if discovered_cells else None,
    }
    spots = pd.to_numeric(calculated.get("underlying_price"), errors="coerce").dropna()
    values = pd.to_numeric(matrix.get("value"), errors="coerce").dropna()
    spot = float(spots.median()) if not spots.empty else None
    return {
        "symbol": requested_symbol, **snapshot_metadata(snapshot),
        "assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
        "greek": greek,
        "spot": spot,
        "available_expiries": expiries,
        "dte_min": dte_min,
        "dte_max": dte_max,
        "minimum": float(values.min()) if not values.empty else None,
        "maximum": float(values.max()) if not values.empty else None,
        "coverage": coverage_diagnostics,
        "cells": records(matrix),
    }


def _exposure_table_payload_usable(payload: dict[str, object]) -> bool:
    state = _exposure_table_payload_state(payload)
    if state in {"NO_DATA", "NOT_SUPPORTED"}:
        return True
    return _exposure_table_has_factual_cells(payload)


def _exposure_table_payload_state(payload: dict[str, object]) -> str:
    meta = payload.get("meta")
    states = [
        payload.get("sync_state"),
        meta.get("data_state") if isinstance(meta, dict) else None,
        payload.get("state"),
    ]
    normalized = [str(state).upper() for state in states if state]
    return next((state for state in normalized if state in {"NO_DATA", "NOT_SUPPORTED"}), normalized[0] if normalized else "")


def _exposure_table_has_factual_cells(payload: dict[str, object]) -> bool:
    cells = payload.get("cells")
    if not isinstance(cells, list):
        return False
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        try:
            if math.isfinite(float(cell.get("value"))):
                return True
        except (TypeError, ValueError):
            continue
    return False


def _merge_exposure_table_payload(
    baseline: dict[str, object] | None, candidate: dict[str, object],
) -> dict[str, object]:
    """Keep factual cells current; retain the snapshot only on a non-factual refresh."""
    if baseline is None or _exposure_table_payload_state(candidate) in {"NO_DATA", "NOT_SUPPORTED"}:
        return candidate
    baseline_meta = baseline.get("meta")
    baseline_completeness = baseline_meta.get("completeness") if isinstance(baseline_meta, dict) else None
    baseline_complete = (
        isinstance(baseline_completeness, dict) and baseline_completeness.get("complete") is True
    ) or (
        _exposure_table_has_factual_cells(baseline)
    )
    if baseline_complete and not _exposure_table_has_factual_cells(candidate):
        return baseline
    return candidate


@app.get("/api/v1/exposure-table")
def exposure_table_view(
    symbol: str = Query(default="BTC"),
    mode: Literal["RAW", "AGGREGATED"] = Query(default="RAW"),
    greek: Literal["gamma", "delta", "vanna", "charm"] = Query(default="gamma"),
    expiry: str | None = Query(default=None),
    dte_min: int = Query(default=0, ge=0, le=3650),
    dte_max: int = Query(default=3650, ge=0, le=3650),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
) -> dict[str, object]:
    """Full strike x expiry exposure matrix with source provenance."""
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues) if mode == "RAW" else available_venues
    requested_symbol = _market_symbol(symbol)
    if dte_min > dte_max:
        raise HTTPException(status_code=422, detail="dte_min must be less than or equal to dte_max")
    expiry_scope = expiry or "ALL"
    try:
        return _read_model_payload(
            "exposure-table",
            (
                _EXPOSURE_TABLE_READ_MODEL_CONTRACT,
                requested_symbol,
                mode,
                greek,
                expiry_scope,
                dte_min,
                dte_max,
                *sorted(active_venues),
            ),
            5.0,
            lambda: _exposure_table_payload(
                requested_symbol,
                active_venues,
                mode,
                greek,
                expiry,
                dte_min,
                dte_max,
            ),
            _exposure_table_payload_usable,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/v1/delta-flow")
def delta_flow_view(
    symbol: str = Query(default="BTC"),
    days: int = Query(default=7, ge=1, le=30),
    interval_minutes: int = Query(default=5, ge=1, le=60),
    x_terminal_session: str | None = Header(default=None),
    venues: list[str] | None = Query(default=None),
    mode: Literal["RAW", "AGGREGATED"] = Query(default="RAW"),
) -> dict[str, object]:
    """Observed prints transformed into signed delta-notional time buckets."""
    requested_mode = mode if mode in {"RAW", "AGGREGATED"} else "RAW"
    _, available_venues = _require_session(x_terminal_session)
    active_venues = _select_market_venues(available_venues, venues)
    requested_symbol = _market_symbol(symbol)
    try:
        payload = _read_model_payload(
            "delta-flow",
            (requested_symbol, days, interval_minutes, "causal-v3", *sorted(active_venues)),
            3.0,
            lambda: _delta_flow_payload(
                requested_symbol, active_venues, days, interval_minutes
            ),
            lambda candidate: bool(candidate.get("views") or candidate.get("rows")),
        )
        views = payload.get("views")
        if isinstance(views, dict) and isinstance(views.get(requested_mode), dict):
            return views[requested_mode]
        return payload
    except RuntimeError:
        raise


def _delta_flow_payload(
    requested_symbol: str,
    active_venues: list[str],
    days: int,
    interval_minutes: int,
) -> dict[str, object]:
    """Build Delta Flow from the retained journal without blocking repeat opens."""

    since = int((time() - days * 86_400) * 1000)
    snapshot, trades = _load_live_flow_window(
        requested_symbol, active_venues, "system", days, since
    )
    if not trades.empty and "underlying" in trades:
        trades = trades.loc[
            trades["underlying"].fillna("").astype(str).str.upper().eq(requested_symbol)
        ]
    raw = delta_flow(trades, interval_minutes=interval_minutes, group_by_venue=True)
    aggregated = aggregate_delta_flow(raw)
    coverage = dict(raw.attrs.get("delta_flow_coverage") or {})
    trade_sources = _flow_trade_sources(trades, active_venues, snapshot)
    coverage_by_venue = coverage.setdefault("by_venue", {})
    if isinstance(coverage_by_venue, dict):
        for venue in trade_sources["requested"]:
            coverage_by_venue.setdefault(venue, {
                "received_trades": 0,
                "eligible_trades": 0,
                "excluded_trades": 0,
                "coverage_ratio": None,
                "missing_reasons": {"no_observed_prints": 1},
            })
    coverage.update({
        "requested_venues": trade_sources["requested"],
        "printing_venues": trade_sources["publishing"],
        "retained_venues": trade_sources["retained"],
        "failed_venues": trade_sources["failed"],
    })
    for result in (raw, aggregated):
        if not result.empty:
            result.sort_values("bucket", inplace=True)
    timestamps = pd.to_datetime(
        trades.get("timestamp", pd.Series(dtype="object")), errors="coerce", utc=True
    ).dropna()
    updated_at = timestamps.max().isoformat() if not timestamps.empty else snapshot.updated_at
    latest_ns = int(timestamps.max().value) if not timestamps.empty else 0
    generation_id = f"delta-flow-{latest_ns}-{len(trades)}"
    published_at = datetime.now(timezone.utc).isoformat()
    complete = bool(trades.attrs.get("window_complete", False))
    read_errors = tuple(str(reason) for reason in trades.attrs.get("read_errors", ()))
    views: dict[str, dict[str, object]] = {}
    for view_mode, result in (("RAW", raw), ("AGGREGATED", aggregated)):
        views[view_mode] = {
            "symbol": requested_symbol,
            **_flow_metadata(
                snapshot,
                updated_at,
                mode=view_mode,
                record_count=len(result),
                complete=complete,
                missing_reasons=read_errors,
                requested_sources=active_venues,
                trade_sources=trade_sources,
            ),
            "state": snapshot.state.value,
            "generation_id": generation_id,
            "published_at": published_at,
            "interval_minutes": interval_minutes,
            "coverage": coverage,
            "rows": records(result),
        }
    return {"generation_id": generation_id, "published_at": published_at, "views": views}


@app.websocket("/api/v1/ws/candles")
async def realtime_candle_stream(
    socket: WebSocket,
    symbol: str = Query(default="BTC"),
    interval: Literal["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w"] = Query(default="5m"),
) -> None:
    """Push the moving public spot candle while REST supplies its history.

    The upstream WebSocket belongs to the process-wide candle hub because the
    venue adapters use ``websocket-client``. A bounded asyncio queue is only
    this client's subscription to the internal event bus, so additional tabs
    do not create additional venue connections or duplicate candle work.
    """
    _require_websocket_session(socket)
    requested_symbol = _market_symbol(symbol)
    loop = asyncio.get_running_loop()
    events: asyncio.Queue[dict[str, object]] = asyncio.Queue(maxsize=512)

    def enqueue(event: dict[str, object]) -> None:
        def put() -> None:
            if events.full():
                try:
                    events.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                events.put_nowait(event)
            except asyncio.QueueFull:
                pass
        loop.call_soon_threadsafe(put)

    try:
        subscription = PUBLIC_SPOT_CANDLE_HUB.subscribe(requested_symbol, interval, enqueue)
    except HubQuotaError as error:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason=error.reason) from error
    upstream_state = "CONNECTING"
    upstream_provider: str | None = None
    last_trade_at: str | None = None
    next_heartbeat = asyncio.get_running_loop().time() + 15.0
    try:
        await socket.accept(subprotocol=_WS_APPLICATION_PROTOCOL)
        await socket.send_json({
            "type": "status", "state": "CONNECTING", "provider": None,
            "symbol": requested_symbol, "interval": interval,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "last_trade_at": None,
        })
        while not _desktop_shutdown_requested.is_set():
            try:
                event = await asyncio.wait_for(events.get(), timeout=0.25)
            except asyncio.TimeoutError:
                now = asyncio.get_running_loop().time()
                if now < next_heartbeat:
                    continue
                next_heartbeat = now + 15.0
                await socket.send_json({
                    # WAITING means that the upstream connection is healthy but
                    # no new trade arrived during this heartbeat window. It is
                    # deliberately distinct from DELAYED or RECONNECTING.
                    "type": "heartbeat",
                    "state": "WAITING" if upstream_state == "CONNECTED" else upstream_state,
                    "provider": upstream_provider,
                    "last_trade_at": last_trade_at,
                    "symbol": requested_symbol,
                    "interval": interval, "observed_at": datetime.now(timezone.utc).isoformat(),
                })
                continue
            next_heartbeat = asyncio.get_running_loop().time() + 15.0
            if event.get("type") == "candle":
                upstream_state = "CONNECTED"
                event_provider = event.get("provider")
                if event_provider:
                    upstream_provider = str(event_provider)
                event_trade_at = event.get("last_trade_at")
                if event_trade_at:
                    last_trade_at = str(event_trade_at)
                await socket.send_json(event)
            else:
                event_state = str(event.get("state", "RECONNECTING"))
                upstream_state = event_state
                event_provider = event.get("provider")
                if event_provider:
                    upstream_provider = str(event_provider)
                await socket.send_json({
                    **event, "symbol": requested_symbol, "interval": interval,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "last_trade_at": last_trade_at,
                })
        if _desktop_shutdown_requested.is_set():
            await socket.close(code=1001)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        subscription.close()


@app.websocket("/api/v1/ws/market-updates")
async def realtime_market_update_stream(
    socket: WebSocket,
) -> None:
    """Publish lightweight cache invalidations without duplicating ingestion.

    Process-wide option sockets publish batches about once a second; the slower
    REST collector still reconciles chains and venues. Browser clients receive
    only cursors, then revalidate the factual REST view for the mounted module.
    A new tab therefore never opens another upstream venue connection and no
    historical payload is copied through this socket.
    """
    _require_websocket_session(socket)
    _acquire_market_update_stream()
    previous_cycle: str | None = None
    previous_publication = -1
    previous_read_model_publication = -1
    next_heartbeat = 0.0
    try:
        await socket.accept(subprotocol=_WS_APPLICATION_PROTOCOL)
        while not _desktop_shutdown_requested.is_set():
            now = asyncio.get_running_loop().time()
            publication = PUBLIC_OPTION_TRADE_HUB.publication_delta(previous_publication)
            sequence = int(publication.get("sequence") or 0)
            if sequence and sequence != previous_publication:
                previous_publication = sequence
                quotes = load_public_quotes_cached_first()
                await socket.send_json({
                    "type": "market_delta" if publication.get("delta") else "market_snapshot",
                    "source": "option_websocket",
                    "state": "CONNECTED",
                    **publication,
                    "quotes": quotes.quotes,
                    "quotes_updated_at": quotes.updated_at,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                })
                next_heartbeat = now + 5.0
            status = MARKET_COLLECTOR.status()
            with _read_model_guard:
                read_model_sequence, read_model_name = _read_model_publication()
                publication_metadata = dict(_read_model_publication_metadata)
            if read_model_sequence != previous_read_model_publication:
                previous_read_model_publication = read_model_sequence
                if read_model_sequence > 0:
                    await socket.send_json({
                        "type": "market_snapshot",
                        "source": "read_model",
                        "view": read_model_name,
                        **publication_metadata,
                        "state": "CONNECTED",
                        "observed_at": datetime.now(timezone.utc).isoformat(),
                    })
                    next_heartbeat = now + 5.0
            cycle = status.get("last_cycle_at")
            if cycle and str(cycle) != previous_cycle:
                previous_cycle = str(cycle)
                quotes = load_public_quotes_cached_first()
                await socket.send_json({
                    "type": "market_snapshot",
                    "source": "collector",
                    "state": "CONNECTED" if status.get("running") and status.get("writer") else "RECONNECTING",
                    "last_cycle_at": cycle,
                    "last_observed_at": status.get("last_observed_at", {}),
                    "quotes": quotes.quotes,
                    "quotes_updated_at": quotes.updated_at,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                })
                next_heartbeat = now + 5.0
            elif now >= next_heartbeat:
                quotes = load_public_quotes_cached_first()
                await socket.send_json({
                    "type": "heartbeat",
                    "source": "local_service",
                    "state": "CONNECTED" if status.get("running") and status.get("writer") else "RECONNECTING",
                    "last_cycle_at": cycle,
                    "quotes": quotes.quotes,
                    "quotes_updated_at": quotes.updated_at,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                })
                next_heartbeat = now + 5.0
            try:
                message = await asyncio.wait_for(socket.receive(), timeout=0.25)
                if message["type"] == "websocket.disconnect":
                    break
            except TimeoutError:
                pass
        if _desktop_shutdown_requested.is_set():
            await socket.close(code=1001)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        _release_market_update_stream()


# The packaged desktop terminal is a single local service. Serving Vite's
# production bundle here removes a second Node process, the development
# transform step, and the localhost proxy from every launch. API routes are
# registered first, so this catch-all can safely support client-side routing.
FRONTEND_DIST = PROJECT_ROOT / "frontend-v2" / "dist"
if FRONTEND_DIST.is_dir():
    assets = FRONTEND_DIST / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="frontend-assets")

    @app.get("/{frontend_path:path}", include_in_schema=False)
    def frontend_app(frontend_path: str) -> FileResponse:
        if frontend_path == "api" or frontend_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        candidate = (FRONTEND_DIST / frontend_path).resolve()
        if frontend_path and candidate.is_relative_to(FRONTEND_DIST.resolve()) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
