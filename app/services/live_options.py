"""Shared public option-trade WebSocket hub.

One process-level subscription per venue/root set feeds every browser module.
The hub only carries recent mutations; REST snapshots remain the authoritative
reconciliation path and the compact cache remains the restart/history path.
"""
from __future__ import annotations

import logging
import re
import json
from collections import deque
from datetime import datetime, timezone
from threading import Event, RLock, Thread
from time import monotonic
from typing import Iterable

import pandas as pd

from app.data.connectors.manager import CONNECTORS
from app.data.connectors import CONNECTOR_TYPES
from app.data.connectors.gate import GateConnector
from app.core.config import MARKET_EXCHANGES
from app.data.repository import MarketRepository
from app.data.schemas import (
    deduplicate_trade_events,
    empty_trades,
    expiry_to_dte,
    iv_percent,
    numeric,
    option_parts,
    utc_timestamp,
)
from app.services.flow import classify_side
from app.services.market import (
    attach_retained_realtime_side_volumes,
    cached_market_raw_chain,
    enrich_flow_trades,
    enrich_realtime_option_trades,
    flow_enrichment_chain,
    market_flow_revision,
    persist_realtime_market_flow_snapshot,
    publish_realtime_market_flow_observations,
)
from app.services.view_models import merge_contract_fields


LOG = logging.getLogger(__name__)
_STREAMING_VENUES = ("bybit", "deribit", "gate", "okx", "binance", "delta", "derive", "paradex", "delta_global", "bullish")
_PRIORITY_ROOTS = ("BTC", "ETH", "SOL")
_INSTRUMENT_STREAM_VENUES = frozenset({"okx", "aevo", "paradex"})
_DELTA_OPTION = re.compile(
    r"^(?P<option_type>[CP])-(?P<underlying>[A-Z0-9]+)-"
    r"(?P<strike>\d+(?:\.\d+)?)-(?P<expiry>\d{6,8})$"
)
_PUBLICATION_DELTA_LIMIT = 500
_PUBLICATION_DELTA_COLUMNS = (
    "exchange", "trade_id", "underlying", "instrument", "timestamp", "expiry", "dte",
    "strike", "option_type", "side", "price", "price_usd", "size", "premium_usd",
    "premium_notional_usd", "underlying_price", "spot_source", "spot_observed_at", "bid", "ask", "bid_usd", "ask_usd",
    "bid_size", "ask_size", "mark", "mark_usd", "mark_iv", "open_interest",
    "volume_24h", "bid_volume", "ask_volume", "neutral_volume", "leg_count",
    "quote_volume_basis", "side_premium_basis", "quality_flags",
    "contract_multiplier", "price_currency", "pricing_basis", "forward_value_usd",
)
_PUBLICATION_COMPLETENESS_COLUMNS = (
    "dte", "underlying_price", "bid", "ask", "bid_usd", "ask_usd",
    "volume_24h", "open_interest", "bid_volume", "ask_volume",
    "price_usd", "premium_usd", "option_type", "side",
)
_CHAIN_LOOKUP_TTL_SECONDS = 2.0
_DEFAULT_CLOSE_TIMEOUT_SECONDS = 2.5
_CHAIN_LOOKUP_COLUMNS = (
    "exchange", "instrument", "timestamp", "expiry", "strike", "option_type", "dte",
    "bid", "ask", "bid_usd", "ask_usd", "mark", "mark_usd", "mark_iv",
    "open_interest", "volume_24h", "open_interest_underlying",
    "volume_underlying", "oi_notional_usd", "volume_notional_usd",
    "underlying_price", "contract_multiplier", "bid_size", "ask_size",
    "bid_volume", "ask_volume", "neutral_volume", "premium_notional_usd",
    "price_currency",
    "pricing_basis", "settlement_style", "premium_style", "quote_currency", "settlement_currency",
)
_DERIBIT_RECONCILE_LOOKBACK_SECONDS = 3_900.0
_chain_lookup_guard = RLock()
_chain_lookup_cached_at = 0.0
_chain_lookup_frame = pd.DataFrame()


def _items(value: object) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def _latest_canonical_chain() -> pd.DataFrame:
    """Read the latest local raw chain alias without touching upstream venues."""

    global _chain_lookup_cached_at, _chain_lookup_frame
    now = monotonic()
    with _chain_lookup_guard:
        if now - _chain_lookup_cached_at <= _CHAIN_LOOKUP_TTL_SECONDS:
            return _chain_lookup_frame
    try:
        frame = MarketRepository().latest_frame("derived", "all", "market_option_chain_raw")
    except Exception:
        frame = pd.DataFrame()
    if not frame.empty:
        frame = frame.reindex(columns=[column for column in _CHAIN_LOOKUP_COLUMNS if column in frame.columns]).copy()
    with _chain_lookup_guard:
        _chain_lookup_cached_at = now
        _chain_lookup_frame = frame
        return _chain_lookup_frame


def _publication_field_completeness(frame: pd.DataFrame) -> dict[str, dict[str, int]]:
    """Count populated visible fields in the exact WebSocket publication frame."""

    total = int(len(frame))
    metrics: dict[str, dict[str, int]] = {}
    for column in _PUBLICATION_COMPLETENESS_COLUMNS:
        if total <= 0 or column not in frame:
            present = 0
        else:
            values = frame[column]
            if values.dtype == object:
                mask = values.notna() & values.astype(str).str.strip().ne("")
                present = int(mask.sum())
            else:
                present = int(values.notna().sum())
        metrics[column] = {"present": present, "total": total}
    return metrics


def enrich_realtime_publication_batch(batch: pd.DataFrame) -> pd.DataFrame:
    """Build the browser delta from factual prints plus the latest raw chain.

    The first enrichment step keeps canonical trade units in sync with the
    market service.  The second local-only join fills visible chain-derived
    fields such as DTE, bid/ask, OI and 24h volume.  Missing venue data remains
    null; this function never requests live venues and never fabricates quotes.
    """

    enriched = enrich_realtime_option_trades(batch)
    chain = _latest_canonical_chain()
    chain = flow_enrichment_chain(chain, list(batch.get("exchange", pd.Series(dtype=str)).dropna().astype(str).str.lower().unique()), batch)
    if not chain.empty:
        enriched = merge_contract_fields(enriched, chain)
        enriched = enrich_flow_trades(enriched, chain)
    return classify_side(enriched)


def parse_bybit_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    if not str(payload.get("topic", "")).startswith("publicTrade."):
        return empty_trades()
    rows: list[dict[str, object]] = []
    for item in _items(payload.get("data")):
        instrument = str(item.get("s") or item.get("symbol") or "")
        parts = option_parts(instrument, str(payload.get("topic", "")).split(".")[-1])
        rows.append({
            "exchange": "bybit", "instrument": instrument, **parts,
            "trade_id": str(item.get("i") or item.get("tradeId") or ""),
            "cross_sequence": item.get("seq"),
            "price": numeric(item.get("p") or item.get("price")),
            "size": abs(numeric(item.get("v") or item.get("size"))),
            "contract_multiplier": 1.0, "quantity_unit": "UNDERLYING",
            "side": str(item.get("S") or item.get("side") or "").upper(),
            "mark_iv": iv_percent(item.get("mIv"), "fraction"),
            "trade_iv": iv_percent(item.get("iv"), "fraction"),
            "underlying_price": numeric(item.get("iP")),
            "timestamp": utc_timestamp(item.get("T") or item.get("time") or payload.get("ts")),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


def parse_deribit_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    params = payload.get("params")
    if not isinstance(params, dict) or not str(params.get("channel", "")).startswith("trades.option."):
        return empty_trades()
    rows: list[dict[str, object]] = []
    fallback = str(params.get("channel", "")).split(".")[2]
    for item in _items(params.get("data")):
        instrument = str(item.get("instrument_name") or "")
        rows.append({
            "exchange": "deribit", "instrument": instrument,
            **option_parts(instrument, fallback),
            "trade_id": str(item.get("trade_id") or ""),
            "trade_sequence": numeric(item.get("trade_seq")),
            "price": numeric(item.get("price")),
            "size": abs(numeric(item.get("amount"))),
            # Same base-currency amount convention as the Deribit REST trade endpoint.
            "contract_multiplier": 1.0, "quantity_unit": "UNDERLYING",
            "side": str(item.get("direction") or "").upper(),
            "mark_iv": iv_percent(item.get("iv"), "percent"),
            "underlying_price": numeric(item.get("index_price")),
            "timestamp": utc_timestamp(item.get("timestamp")),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


def parse_gate_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    if payload.get("channel") not in {"options.ul_trades", "options.trades"} or payload.get("event") != "update":
        return empty_trades()
    rows: list[dict[str, object]] = []
    for item in _items(payload.get("result")):
        instrument = str(item.get("contract") or item.get("name") or "")
        native_size = numeric(item.get("size"))
        rows.append({
            "exchange": "gate", "instrument": instrument,
            **option_parts(instrument, instrument.split("_")[0]),
            "trade_id": str(item['id']) if item.get('id') is not None else "",
            "price": numeric(item.get("price")),
            "size": abs(native_size),
            "side": GateConnector.trade_side(item),
            "mark_iv": float("nan"),
            "timestamp": utc_timestamp(item.get("create_time_ms") or item.get("create_time")),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


def parse_okx_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    arg = payload.get("arg")
    if not isinstance(arg, dict) or arg.get("channel") not in {"option-trades", "trades"}:
        return empty_trades()
    rows: list[dict[str, object]] = []
    for item in _items(payload.get("data")):
        instrument = str(item.get("instId") or arg.get("instId") or "")
        family = str(item.get("instFamily") or instrument).split("-")[0]
        rows.append({
            "exchange": "okx", "instrument": instrument,
            **option_parts(instrument, family),
            "trade_id": str(item.get("tradeId") or ""),
            "native_match_count": numeric(item.get('count')),
            "native_aggregate_sequence": item.get('seqId'),
            "trade_event_kind": 'AGGREGATED_MATCHES' if arg['channel'] == 'trades' and numeric(item.get('count')) > 1 else 'PUBLIC_TRADE',
            "price": numeric(item.get("px")),
            "size": abs(numeric(item.get("sz"))),
            "side": str(item.get("side") or "").upper(),
            "mark_iv": iv_percent(item.get("fillVol"), "fraction"),
            "underlying_price": numeric(item.get("idxPx")),
            "timestamp": utc_timestamp(item.get("ts")),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


def parse_binance_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    item = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(item, dict) or str(item.get("e") or item.get("eventType") or "").lower() != "trade":
        return empty_trades()
    instrument = str(item.get("s") or item.get("symbol") or "")
    quantity = numeric(item.get("q") or item.get("qty"))
    native_side = str(item.get("S") or item.get("side") or "").upper()
    if native_side in {"1", "+1"}:
        side = "BUY"
    elif native_side in {"-1"}:
        side = "SELL"
    elif native_side in {"BUY", "SELL"}:
        side = native_side
    else:
        side = "BUY" if quantity > 0 else "SELL" if quantity < 0 else ""
    row = {
        "exchange": "binance", "instrument": instrument,
        **option_parts(instrument, instrument.split("-")[0]),
        "trade_id": str(item.get("t") or item.get("tradeId") or ""),
        "price": numeric(item.get("p") or item.get("price")),
        "size": abs(quantity),
        "side": side,
        "mark_iv": float("nan"),
        "timestamp": utc_timestamp(item.get("T") or item.get("E") or item.get("time")),
    }
    return pd.DataFrame([row])


def _delta_parts(instrument: str) -> dict[str, object]:
    match = _DELTA_OPTION.match(instrument.upper())
    if not match:
        return option_parts(instrument, "")
    values = match.groupdict()
    expiry = values["expiry"]
    if len(expiry) == 6:
        try:
            expiry = datetime.strptime(expiry, "%d%m%y").strftime("%Y%m%d")
        except ValueError:
            pass
    return {
        "underlying": values["underlying"],
        "expiry": expiry,
        "strike": numeric(values["strike"]),
        "option_type": values["option_type"],
    }


def parse_delta_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    if payload.get("type") != "trades":
        return empty_trades()
    instrument = str(payload.get("sy") or payload.get("symbol") or "")
    parts = _delta_parts(instrument)
    if not parts.get("option_type"):
        return empty_trades()
    buyer_role = str(payload.get("r") or payload.get("buyer_role") or "").lower()
    native_side = str(payload.get("side") or "").upper()
    side = native_side if native_side in {"BUY", "SELL"} else "BUY" if buyer_role in {"t", "taker"} else "SELL" if buyer_role in {"m", "maker"} else ""
    row = {
        "exchange": "delta", "instrument": instrument, **parts,
        "trade_id": str(payload.get("id") or payload.get("trade_id") or payload.get("t") or ""),
        "price": numeric(payload.get("p") or payload.get("price")),
        "size": abs(numeric(payload.get("s") or payload.get("size"))),
        "side": side,
        "mark_iv": float("nan"),
        "timestamp": utc_timestamp(payload.get("t") or payload.get("timestamp")),
    }
    return pd.DataFrame([row])


def parse_derive_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    channel = str(payload.get("channel") or params.get("channel") or "")
    if not channel.startswith("trades.option."):
        return empty_trades()
    fallback = channel.split(".")[-1]
    rows: list[dict[str, object]] = []
    for item in _items(payload.get("data") or params.get("data")):
        instrument = str(item.get("instrument_name") or "")
        rows.append({
            "exchange": "derive", "instrument": instrument,
            **option_parts(instrument, fallback),
            "trade_id": str(item.get("trade_id") or ""),
            "price": numeric(item.get("trade_price")),
            "size": abs(numeric(item.get("trade_amount"))),
            "side": str(item.get("direction") or "").upper(),
            "mark_iv": float("nan"),
            "underlying_price": numeric(item.get("index_price")),
            "timestamp": utc_timestamp(item.get("timestamp")),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


def parse_aevo_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    """Normalize Aevo's instrument-scoped public ``trades:INSTRUMENT`` events."""
    channel = str(payload.get("channel") or payload.get("topic") or "")
    values = payload.get("data")
    if channel and not channel.startswith("trades:"):
        return empty_trades()
    rows: list[dict[str, object]] = []
    for item in _items(values):
        instrument = str(item.get("instrument_name") or "")
        if not instrument or str(item.get("instrument_type") or "OPTION").upper() != "OPTION":
            continue
        rows.append({
            "exchange": "aevo", "instrument": instrument,
            **option_parts(instrument, instrument.split("-")[0]),
            "trade_id": str(item.get("trade_id") or item.get("created_timestamp") or ""),
            "price": numeric(item.get("price") or item.get("avg_price")),
            "size": abs(numeric(item.get("amount") or item.get("size"))),
            "side": str(item.get("side") or "").upper(),
            "mark_iv": iv_percent(item.get("iv"), "fraction"),
            "underlying_price": numeric(item.get("index_price")),
            "timestamp": utc_timestamp(item.get("created_timestamp") or item.get("timestamp")),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


def parse_paradex_option_trades(payload: dict[str, object]) -> pd.DataFrame:
    """Normalize Paradex JSON-RPC ``trades.{market}`` notifications."""
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    channel = str(params.get("channel") or payload.get("channel") or "")
    if not channel.startswith("trades."):
        return empty_trades()
    values = params.get("data") or payload.get("data") or payload.get("result")
    rows: list[dict[str, object]] = []
    for item in _items(values):
        instrument = str(item.get("market") or item.get("symbol") or channel.removeprefix("trades."))
        parts = option_parts(instrument, instrument.split("-")[0])
        if str(parts.get("option_type")) not in {"C", "P"}:
            continue
        rows.append({
            "exchange": "paradex", "instrument": instrument, **parts,
            "trade_id": str(item.get("id") or item.get("trade_id") or ""),
            "price": numeric(item.get("price")),
            "size": abs(numeric(item.get("size"))),
            "side": str(item.get("side") or "").upper(),
            "mark_iv": iv_percent(item.get("iv"), "fraction"),
            "underlying_price": numeric(item.get("underlying_price")),
            "timestamp": utc_timestamp(item.get("created_at") or item.get("timestamp")),
            "trade_type": str(item.get("trade_type") or "").upper(),
        })
    return pd.DataFrame(rows) if rows else empty_trades()


class PublicOptionTradeHub:
    """Maintain venue subscriptions and publish one buffered factual stream."""

    def __init__(
        self,
        *,
        flush_seconds: float = 1.0,
        persist_seconds: float = 30.0,
        reconcile_seconds: float = 60.0,
        reconcile_lookback_seconds: float = _DERIBIT_RECONCILE_LOOKBACK_SECONDS,
    ) -> None:
        self.flush_seconds = max(0.25, float(flush_seconds))
        self.persist_seconds = max(self.flush_seconds, float(persist_seconds))
        self.reconcile_seconds = max(self.flush_seconds, float(reconcile_seconds))
        self.reconcile_lookback_seconds = max(
            self.reconcile_seconds * 3.0, float(reconcile_lookback_seconds)
        )
        self._stop = Event()
        self._guard = RLock()
        self._buffer: deque[pd.DataFrame] = deque(maxlen=5_000)
        self._active_frames: tuple[pd.DataFrame, ...] = ()
        self._subscribed: dict[str, set[str]] = {venue: set() for venue in _STREAMING_VENUES}
        self._instrument_streams: dict[str, list[list[dict]]] = {}
        self._subscription_id = 0
        self._derive_messages: list[dict] = []
        self._last_event_at: dict[str, str] = {}
        self._rows: dict[str, int] = {}
        # Transport connectivity alone is weak evidence: a socket can receive
        # acknowledgements and heartbeats while its market-data subscription is
        # rejected or its parser no longer matches the venue schema.  These
        # aggregate counters make that distinction observable without retaining
        # payloads (which would waste disk and could leak venue metadata).
        self._raw_messages: dict[str, int] = {}
        self._empty_messages: dict[str, int] = {}
        self._parse_errors: dict[str, int] = {}
        self._last_raw_message_at: dict[str, str] = {}
        self._last_message_kind: dict[str, str] = {}
        self._dropped_batches = 0
        self._dropped_rows = 0
        self._buffer_max_occupancy = 0
        self._backpressure_reconciliation_venues: set[str] = set()
        self._last_native_sequence: dict[tuple[str, str], int] = {}
        self._sequence_gap_count: dict[str, int] = {}
        self._sequence_missing_count: dict[str, int] = {}
        self._last_sequence_gap_at: dict[str, str] = {}
        self._sequence_incomplete_venues: set[str] = set()
        self._heuristic_identity_rows = 0
        self._heuristic_identity_collisions = 0
        # Lightweight publication cursor consumed by the local browser event
        # stream.  Reading this cursor never walks connector state, so the
        # FastAPI event loop can observe every one-second batch cheaply.
        self._publish_sequence = 0
        self._last_publish_at: str | None = None
        self._last_publish_rows = 0
        self._last_publish_seconds = 0.0
        self._last_publish_venues: tuple[str, ...] = ()
        self._last_publish_metrics: dict[str, float] = {}
        self._last_publish_completeness: dict[str, dict[str, int]] = {}
        self._last_publish_delta: list[dict[str, object]] = []
        self._last_publish_delta_truncated = False
        self._persist_thread: Thread | None = None
        self._final_flush_thread: Thread | None = None
        self._persist_running = False
        self._persist_pending = False
        self._market_persist_checkpoint: dict[str, int] = {}
        self._reconcile_thread: Thread | None = None
        self._last_periodic_reconcile_at: str | None = None
        self._last_periodic_reconcile_rows = 0
        self._last_periodic_reconcile_seconds = 0.0
        self._last_periodic_reconcile_error: str | None = None
        self._last_persist_at: str | None = None
        self._last_persist_rows = 0
        self._last_persist_seconds = 0.0
        self._last_persist_error: str | None = None
        self._stop_checkpoint: tuple[int, int] | None = None
        self._stop_market_revision: int | None = None
        # A connection generation is acknowledged only after REST has filled
        # the possible gap between the previous socket and the new one. This
        # makes the socket the normal source without silently losing prints
        # during reconnects.
        self._reconciled_connections: dict[str, int] = {}
        self._last_reconciled_at: dict[str, str] = {}
        self._gap_revision: dict[str, int] = {}
        self._reconciliation_coverage: dict[str, dict[str, object]] = {}
        self._thread: Thread | None = None
        self._started_once = False

    @staticmethod
    def _activity_age_seconds(status: dict[str, object]) -> float | None:
        observed = (
            status.get("last_activity_at")
            or status.get("last_pong_at")
            or status.get("connected_at")
        )
        if not observed:
            return None
        try:
            parsed = datetime.fromisoformat(str(observed).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())
        except (TypeError, ValueError):
            return None

    def delivery_plan(
        self,
        exchanges: Iterable[str] = MARKET_EXCHANGES,
        *,
        stale_after_seconds: float = 75.0,
    ) -> dict[str, object]:
        """Route option prints to WebSocket first and REST only when needed.

        A quiet options tape is not considered disconnected: connector ping /
        pong activity keeps the transport healthy even without a trade. REST
        remains mandatory for venues without a supported socket and performs
        one bounded reconciliation after every new socket generation.
        """
        requested = tuple(dict.fromkeys(str(value).lower() for value in exchanges))
        with self._guard:
            reconciled = dict(self._reconciled_connections)
            backpressure_reconciliation = set(self._backpressure_reconciliation_venues)
            sequence_incomplete = set(self._sequence_incomplete_venues)
            parsed_rows = dict(self._rows)
            parse_errors = dict(self._parse_errors)
        primary: list[str] = []
        fallback: list[str] = []
        reconciliation: list[str] = []
        reasons: dict[str, str] = {}
        states: dict[str, str] = {}
        generations: dict[str, int] = {}
        for venue in requested:
            connector_type = CONNECTOR_TYPES.get(venue)
            if connector_type is not None and not connector_type.capabilities().trades:
                reasons[venue] = "PUBLIC_OPTION_TRADES_NOT_VERIFIED"
                states[venue] = "NOT_SUPPORTED"
                continue
            if venue not in _STREAMING_VENUES:
                fallback.append(venue)
                reasons[venue] = "REST_ONLY_NO_SUPPORTED_OPTION_SOCKET"
                states[venue] = "REST_ONLY"
                continue
            connector = CONNECTORS.public(venue)
            status_fn = getattr(connector, "websocket_status", None)
            status = status_fn() if callable(status_fn) else {}
            age = self._activity_age_seconds(status)
            connected = (
                str(status.get("state") or "").upper() == "CONNECTED"
                and int(status.get("connections") or 0) > 0
                and int(status.get("workers") or 0) > 0
            )
            protocol_error = str(status.get("last_error") or "").lower().startswith("protocol:")
            parser_error = bool(parse_errors.get(venue, 0) and not parsed_rows.get(venue, 0))
            healthy = (
                connected
                and bool(status.get("subscriptions_confirmed", False))
                and not protocol_error
                and not parser_error
                and (age is None or age <= stale_after_seconds)
            )
            generation = int(status.get("total_connections") or 0)
            generations[venue] = generation
            needs_backpressure_fill = venue in backpressure_reconciliation
            needs_sequence_fill = venue in sequence_incomplete
            if healthy:
                primary.append(venue)
                states[venue] = "WEBSOCKET_PRIMARY"
                reasons[venue] = "CONNECTED_HEARTBEAT_FRESH"
                if needs_sequence_fill:
                    reconciliation.append(venue)
                    states[venue] = "INCOMPLETE"
                    reasons[venue] = "NATIVE_SEQUENCE_GAP_REQUIRES_RECONCILIATION"
                elif needs_backpressure_fill:
                    reconciliation.append(venue)
                    states[venue] = "WEBSOCKET_PRIMARY_RECONCILING"
                    reasons[venue] = "BUFFER_OVERFLOW_REQUIRES_RECONCILIATION"
                elif generation > reconciled.get(venue, 0):
                    reconciliation.append(venue)
                    states[venue] = "WEBSOCKET_PRIMARY_RECONCILING"
                    reasons[venue] = "NEW_SOCKET_GENERATION_REQUIRES_GAP_FILL"
            else:
                fallback.append(venue)
                states[venue] = "REST_FALLBACK"
                if protocol_error:
                    reasons[venue] = "SOCKET_PROTOCOL_ERROR"
                elif connected and not status.get('subscriptions_confirmed'):
                    reasons[venue] = "SOCKET_SUBSCRIPTION_UNCONFIRMED"
                elif parser_error:
                    reasons[venue] = "SOCKET_PARSER_ERROR"
                else:
                    reasons[venue] = (
                        "SOCKET_HEARTBEAT_STALE" if connected else "SOCKET_NOT_CONNECTED"
                    )
        rest = list(dict.fromkeys([*fallback, *reconciliation]))
        return {
            "websocket_primary_venues": primary,
            "rest_fallback_venues": fallback,
            "reconciliation_venues": reconciliation,
            "rest_trade_venues": rest,
            "delivery_mode_by_venue": states,
            "reason_by_venue": reasons,
            "generation_by_venue": generations,
            "gap_revision_by_venue": dict(self._gap_revision),
        }

    def acknowledge_reconciliation(self, proofs: Iterable[dict[str, object]]) -> None:
        """A recent page or a prior connection cannot certify a recovered gap."""
        if self._stop.is_set():
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._guard:
            proofs = [proof for proof in proofs if isinstance(proof, dict)]
            for venue in {str(proof.get('venue', '')).lower() for proof in proofs}:
                if venue not in _STREAMING_VENUES:
                    continue
                status_fn = getattr(CONNECTORS.public(venue), "websocket_status", None)
                status = status_fn() if callable(status_fn) else {}
                generation = int(status.get("total_connections") or 0)
                roots = self._subscribed[venue] - {'USD', 'USDT', 'USDC'}
                valid = [proof for proof in proofs if proof.get('venue') == venue
                         and proof.get('complete') is True and proof.get('generation') == generation
                         and proof.get('gap_revision') == self._gap_revision.get(venue, 0)]
                start = pd.to_datetime(status.get('last_disconnect_at') or status.get('connected_at'), utc=True, errors='coerce')
                end = pd.to_datetime(status.get('connected_at'), utc=True, errors='coerce')
                covered = {str(proof.get('underlying', '')).upper() for proof in valid
                           if pd.to_datetime(proof.get('since'), unit='ms', utc=True, errors='coerce') <= start
                           and pd.to_datetime(proof.get('until'), unit='ms', utc=True, errors='coerce') >= end}
                if generation <= 0 or not roots or not roots.issubset(covered):
                    self._reconciliation_coverage[venue] = {
                        'state': 'INCOMPLETE', 'generation': generation, 'required_roots': sorted(roots),
                        'covered_roots': sorted(covered), 'windows': [dict(proof) for proof in proofs if proof.get('venue') == venue],
                    }
                    continue
                self._reconciliation_coverage[venue] = {'state': 'COMPLETE', 'generation': generation,
                                                       'covered_roots': sorted(covered)}
                self._reconciled_connections[venue] = generation
                self._last_reconciled_at[venue] = now
                self._backpressure_reconciliation_venues.discard(venue)
                self._sequence_incomplete_venues.discard(venue)

    def start(self) -> None:
        with self._guard:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._started_once = True
            self._thread = Thread(target=self._run, daemon=True, name="public-option-ws-hub")
            self._thread.start()

    def request_stop(self) -> None:
        """Stop producers and checkpoint accepted facts without waiting for I/O."""
        with self._guard:
            checkpoint = (not self._stop.is_set() and self._started_once
                          and bool(self._publish_sequence or self._buffer or self._active_frames))
            self._stop.set()
        if checkpoint:
            # Other service closers can consume the global shutdown budget.
            # Save published, buffered and in-flight facts now; final drain follows.
            self._schedule_persist(catch_up=True)

    def close(self, timeout: float | None = None) -> None:
        close_timeout = _DEFAULT_CLOSE_TIMEOUT_SECONDS if timeout is None else max(0.0, float(timeout))
        deadline = monotonic() + close_timeout
        def phase(name: str, started: float) -> None:
            elapsed = monotonic() - started
            if elapsed >= 1.0:
                LOG.warning("Option tape shutdown phase %s took %.3fs", name, elapsed)
        self.request_stop()
        started = monotonic()
        with self._guard:
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=self._remaining_close_seconds(deadline))
        main_stopped = thread is None or not thread.is_alive()
        phase("producer", started)
        if not main_stopped:
            LOG.warning(
                "Real-time option hub main thread did not stop within %.3fs; "
                "skipping final tape flush to avoid racing live workers.",
                close_timeout,
            )
        started = monotonic()
        reconcile_stopped = self._join_reconcile_thread(timeout=self._remaining_close_seconds(deadline))
        phase("reconciliation", started)
        # The final REST callback can enqueue a writer; join it after its producer.
        started = monotonic()
        persist_stopped = self._join_persist_thread(timeout=self._remaining_close_seconds(deadline))
        phase("writer", started)
        # Shutdown must remain deterministic and offline.  Periodic REST
        # reconciliation still runs while the hub is active and will resume on
        # the next launch; close only performs the local drain once every worker
        # that can write the same tape has stopped.
        complete = False
        if main_stopped and persist_stopped and reconcile_stopped:
            started = monotonic()
            complete = self._flush_and_persist_final_bounded(timeout=self._remaining_close_seconds(deadline))
            phase("final flush", started)
        else:
            LOG.warning(
                "Skipping final real-time option tape flush because shutdown workers "
                "are still active (main=%s, writer=%s, reconciler=%s).",
                main_stopped,
                persist_stopped,
                reconcile_stopped,
            )
        with self._guard:
            error = self._last_persist_error
        if error:
            raise RuntimeError(f"Unable to persist the real-time option tape during shutdown: {error}")
        if not complete:
            raise TimeoutError("Durable option tape shutdown not confirmed; pending facts are retained")

    @staticmethod
    def _remaining_close_seconds(deadline: float) -> float:
        return max(0.0, deadline - monotonic())

    def _flush_and_persist_final_bounded(self, timeout: float) -> bool:
        if timeout <= 0:
            LOG.warning("Skipping final real-time option tape flush because shutdown deadline expired.")
            return False
        errors: list[Exception] = []

        def run() -> None:
            try:
                self._flush_and_persist_final()
            except Exception as exc:  # pragma: no cover - defensive shutdown capture
                errors.append(exc)
                with self._guard:
                    self._last_persist_error = str(exc)
                LOG.warning("Unable to complete final real-time option tape flush: %s", exc, exc_info=True)

        with self._guard:
            thread = self._final_flush_thread
            if thread is None or not thread.is_alive():
                thread = Thread(target=run, daemon=True, name="public-option-final-flush")
                self._final_flush_thread = thread
                thread.start()
        thread.join(timeout=timeout)
        if thread.is_alive():
            LOG.warning(
                "Final real-time option tape flush did not finish within %.3fs; "
                "returning from shutdown without waiting for disk I/O.",
                timeout,
            )
            return False
        return not errors

    def _join_persist_thread(self, timeout: float | None = None) -> bool:
        with self._guard:
            thread = self._persist_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        stopped = thread is None or not thread.is_alive()
        if not stopped:
            LOG.warning("Real-time option tape writer did not stop before shutdown deadline.")
        return stopped

    def _join_reconcile_thread(self, timeout: float | None = None) -> bool:
        with self._guard:
            thread = self._reconcile_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        stopped = thread is None or not thread.is_alive()
        if not stopped:
            LOG.warning("Real-time option tape reconciler did not stop before shutdown deadline.")
        return stopped

    def _reconcile_recent_deribit(self, lookback_seconds: float | None = None) -> int:
        """Overlay a bounded native REST window on the Deribit public socket.

        Sequence tracking catches gaps between two prints for one instrument,
        but it cannot detect a missing final print. Deribit's history can also
        expose a print several minutes after the socket event. The overlapping
        65-minute window absorbs that lag and is deduplicated by native trade
        id downstream.
        """

        started = monotonic()
        rows = 0
        error: str | None = None
        lookback = max(
            self.flush_seconds,
            float(lookback_seconds or self.reconcile_lookback_seconds),
        )
        since = int((pd.Timestamp.now(tz="UTC").timestamp() - lookback) * 1000)
        frames: list[pd.DataFrame] = []
        try:
            connector = CONNECTORS.public("deribit")
            status = connector.websocket_status()
            generation = status.get('total_connections')
            revision = self._gap_revision.get('deribit', 0)
            proofs = []
            for symbol in _PRIORITY_ROOTS:
                if self._stop.is_set():
                    break  # Persist already received facts, but start no new root after stop.
                frame = connector.get_trades(symbol, since=since)
                proofs.append({'venue': 'deribit', 'underlying': symbol, 'generation': generation,
                               'gap_revision': revision, 'complete': frame.attrs.get('coverage_complete') is True,
                               'since': frame.attrs.get('coverage_start_ms'), 'until': frame.attrs.get('coverage_end_ms')})
                if not frame.empty:
                    frames.append(frame)
            if frames:
                combined = deduplicate_trade_events(
                    pd.concat(frames, ignore_index=True, sort=False)
                )
                rows = len(combined)
                MarketRepository().write_frame(
                    "normalized",
                    "deribit",
                    "trades",
                    combined,
                    full_trade_event_window=True,
                )
                self._accept("deribit", combined)
            self.acknowledge_reconciliation(proofs)
        except Exception as exc:  # pragma: no cover - operational network failure
            error = str(exc)[:500]
            with self._guard:
                self._sequence_incomplete_venues.add("deribit")
                self._backpressure_reconciliation_venues.add("deribit")
            LOG.warning("Unable to reconcile the recent Deribit option tape: %s", exc)
        with self._guard:
            self._last_periodic_reconcile_at = datetime.now(timezone.utc).isoformat()
            self._last_periodic_reconcile_rows = rows
            self._last_periodic_reconcile_seconds = monotonic() - started
            self._last_periodic_reconcile_error = error
        return rows

    def _schedule_reconcile(self) -> bool:
        """Start at most one bounded REST overlay outside the publish loop."""

        with self._guard:
            if self._stop.is_set() or (self._reconcile_thread is not None and self._reconcile_thread.is_alive()):
                return False
            self._reconcile_thread = Thread(
                target=self._reconcile_recent_deribit,
                daemon=True,
                name="public-option-deribit-reconciler",
            )
            self._reconcile_thread.start()
            return True

    def _stop_persistence_covered(self) -> bool:
        return (self._stop_checkpoint == (self._publish_sequence, sum(self._rows.values()))
                and self._stop_market_revision == market_flow_revision()
                and self._last_persist_error is None)

    def _flush_and_persist_final(self) -> None:
        # Producers have stopped. Journal pending and published native facts
        # together; rebuilding a browser delta only delays durable I/O.
        with self._guard:
            covered = self._stop_persistence_covered()
        if covered:
            self._drain()  # Release inputs already durably included by the stop writer.
            return
        self._persist_snapshot(self._drain())

    def _persist_snapshot(self, pending: pd.DataFrame | None = None) -> None:
        started = monotonic()
        rows = 0
        error: str | None = None
        checkpoint: tuple[int, int] | None = None
        revision: int | None = None
        restore_pending = pending is not None and not pending.empty
        try:
            if pending is None:
                with self._guard:
                    frames = [*self._active_frames, *self._buffer] if self._stop.is_set() else []
                    # An already active periodic write can cover shutdown, but
                    # never acknowledge unpublished batches or another publisher.
                    if self._stop.is_set() or (self._started_once and not self._active_frames and not self._buffer):
                        checkpoint = (self._publish_sequence, sum(self._rows.values()))
                        revision = market_flow_revision()
                # References only under the guard; checkpoint I/O never consumes
                # the live worker's raw input or waits for its enrichment.
                if frames:
                    pending = pd.concat(frames, ignore_index=True, sort=False) if len(frames) > 1 else frames[0]
            if pending is not None and not pending.empty:
                if ("exchange" not in pending or pending["exchange"].isna().any()
                        or pending["exchange"].astype(str).str.strip().eq("").any()):
                    raise ValueError("Pending option trades require their source venue")
            durable = dict(self._market_persist_checkpoint)
            rows = (persist_realtime_market_flow_snapshot(pending, market_checkpoint=durable)
                    if pending is not None and not pending.empty else persist_realtime_market_flow_snapshot(market_checkpoint=durable))
            self._market_persist_checkpoint = durable
            revision = durable.get("revision", revision)
        except Exception as exc:  # pragma: no cover - operational disk failure
            error = str(exc)
            if restore_pending:
                with self._guard:
                    self._buffer.appendleft(pending)
            LOG.warning("Unable to persist the real-time option tape: %s", exc)
        with self._guard:
            self._last_persist_at = datetime.now(timezone.utc).isoformat()
            self._last_persist_rows = rows
            self._last_persist_seconds = monotonic() - started
            self._last_persist_error = error
            self._stop_checkpoint = checkpoint if error is None else None
            self._stop_market_revision = revision if error is None else None

    def _schedule_persist(self, *, catch_up: bool = False) -> bool:
        """Start at most one disk writer and never block live publication."""
        with self._guard:
            if catch_up and self._stop.is_set() and self._stop_persistence_covered():
                return False
            if self._persist_running:
                self._persist_pending |= catch_up
                return False
            self._persist_running = True

            def write() -> None:
                while True:
                    self._persist_snapshot()
                    with self._guard:
                        if self._stop.is_set() and self._stop_persistence_covered():
                            self._persist_pending = False
                        if not self._persist_pending:
                            self._persist_running = False
                            return
                        self._persist_pending = False

            self._persist_thread = Thread(
                target=write,
                daemon=True,
                name="public-option-cache-writer",
            )
            self._persist_thread.start()
            return True

    def _discovered_roots(self) -> dict[str, set[str]]:
        roots = {venue: set(_PRIORITY_ROOTS) for venue in _STREAMING_VENUES}
        try:
            snapshot = cached_market_raw_chain(list(MARKET_EXCHANGES))
            frame = snapshot.chain if snapshot is not None else MarketRepository().latest_frame("derived", "all", "market_option_chain_raw")
        except Exception:
            frame = pd.DataFrame()
        if {"exchange", "underlying"}.issubset(frame.columns):
            clean = frame[["exchange", "underlying"]].dropna(subset=["exchange", "underlying"])
            for venue, group in clean.groupby(clean["exchange"].astype(str).str.lower()):
                if venue in roots:
                    roots[venue].update(
                        value for value in group["underlying"].astype(str).str.upper().unique()
                        if value and value not in {"USD", "USDC", "USDT"}
                    )
        return roots

    @staticmethod
    def _cached_instruments(venue: str, roots: Iterable[str]) -> list[str]:
        requested = {str(root).upper() for root in roots}
        try:
            snapshot = cached_market_raw_chain(list(MARKET_EXCHANGES))
            frame = snapshot.chain if snapshot is not None else MarketRepository().latest_frame("derived", "all", "market_option_chain_raw")
        except Exception:
            frame = pd.DataFrame()
        required = {"exchange", "underlying", "instrument"}
        if not required.issubset(frame.columns):
            return []
        exchange = frame["exchange"].astype(str).str.lower()
        underlying = frame["underlying"].astype(str).str.upper()
        selected = frame.loc[exchange.eq(venue) & underlying.isin(requested), [column for column in ("instrument", "expiry") if column in frame]].copy()
        if "expiry" in selected.columns:
            # A stale snapshot can still contain contracts which expired after
            # it was written. Subscribing to them wastes stream capacity and,
            # on Binance, can invalidate the complete subscription request.
            selected = selected.loc[selected["expiry"].map(expiry_to_dte).fillna(0).gt(0)]
        return sorted(value for value in selected["instrument"].dropna().astype(str).unique() if value)

    @staticmethod
    def _chunks(values: list[str], size: int) -> Iterable[list[str]]:
        for offset in range(0, len(values), size):
            yield values[offset:offset + size]

    def _accept(self, venue: str, frame: pd.DataFrame) -> None:
        if frame.empty:
            return
        frame = deduplicate_trade_events(frame)
        with self._guard:
            self._heuristic_identity_rows += int(frame.attrs.get("heuristic_identity_rows", 0))
            self._heuristic_identity_collisions += int(frame.attrs.get("heuristic_identity_collisions", 0))
            sequence_column = next(
                (column for column in ("trade_sequence", "venue_sequence", "sequence") if column in frame),
                None,
            )
            if sequence_column is not None:
                observed = frame.assign(
                    _native_sequence=pd.to_numeric(frame[sequence_column], errors="coerce"),
                    _native_instrument=frame.get("instrument", pd.Series("", index=frame.index)).fillna("").astype(str),
                ).dropna(subset=["_native_sequence"])
                for instrument, group in observed.groupby("_native_instrument", sort=True):
                    key = (venue, instrument)
                    previous = self._last_native_sequence.get(key)
                    for value in sorted(set(group["_native_sequence"].astype("int64").tolist())):
                        if previous is not None and value > previous + 1:
                            self._sequence_gap_count[venue] = self._sequence_gap_count.get(venue, 0) + 1
                            self._sequence_missing_count[venue] = self._sequence_missing_count.get(venue, 0) + value - previous - 1
                            self._last_sequence_gap_at[venue] = datetime.now(timezone.utc).isoformat()
                            self._sequence_incomplete_venues.add(venue)
                            self._gap_revision[venue] = self._gap_revision.get(venue, 0) + 1
                            self._backpressure_reconciliation_venues.add(venue)
                        if previous is None or value > previous:
                            previous = value
                    if previous is not None:
                        self._last_native_sequence[key] = previous
            if len(self._buffer) == self._buffer.maxlen:
                dropped = self._buffer[0]
                self._dropped_batches += 1
                self._dropped_rows += len(dropped)
                self._backpressure_reconciliation_venues.add(venue)
                self._gap_revision[venue] = self._gap_revision.get(venue, 0) + 1
                if "exchange" in dropped:
                    self._backpressure_reconciliation_venues.update(
                        value for value in dropped["exchange"].dropna().astype(str).str.lower().unique() if value
                    )
                    for dropped_venue in dropped["exchange"].dropna().astype(str).str.lower().unique():
                        if dropped_venue != venue:
                            self._gap_revision[dropped_venue] = self._gap_revision.get(dropped_venue, 0) + 1
            self._buffer.append(frame)
            self._buffer_max_occupancy = max(self._buffer_max_occupancy, len(self._buffer))
            self._last_event_at[venue] = datetime.now(timezone.utc).isoformat()
            self._rows[venue] = self._rows.get(venue, 0) + len(frame)
            checkpoint = self._started_once and self._stop.is_set()
        if checkpoint:
            self._schedule_persist(catch_up=True)

    @staticmethod
    def _message_kind(payload: object) -> str:
        if not isinstance(payload, dict):
            return type(payload).__name__.upper()
        for key in ("channel", "topic", "event", "type", "method", "op"):
            value = payload.get(key)
            if value not in (None, ""):
                return f"{key}:{value}"
        if "result" in payload:
            return "RESULT"
        if "error" in payload:
            return "ERROR"
        return "OBJECT"

    def _handle_payload(self, venue: str, parser: object, payload: object) -> None:
        """Record protocol activity, parse it, then publish factual trades."""

        now = datetime.now(timezone.utc).isoformat()
        with self._guard:
            self._raw_messages[venue] = self._raw_messages.get(venue, 0) + 1
            self._last_raw_message_at[venue] = now
            self._last_message_kind[venue] = self._message_kind(payload)
        try:
            frame = parser(payload)  # type: ignore[operator]
        except Exception:  # pragma: no cover - defensive protocol boundary
            with self._guard:
                self._parse_errors[venue] = self._parse_errors.get(venue, 0) + 1
            LOG.warning("Unable to decode a %s option WebSocket message", venue, exc_info=True)
            return
        if frame.empty:
            with self._guard:
                self._empty_messages[venue] = self._empty_messages.get(venue, 0) + 1
            return
        self._accept(venue, frame)

    def _sync_instrument_streams(self, venue: str, roots: set[str], connector: object) -> None:
        instruments = self._cached_instruments(venue, roots)
        if not instruments:
            catalog = connector.list_instruments()
            if {'underlying', 'instrument'}.issubset(catalog.columns):
                selected = catalog.loc[catalog.underlying.astype(str).str.upper().isin(roots)]
                if 'expiry' in selected:
                    selected = selected.loc[selected.expiry.map(expiry_to_dte).fillna(0).gt(0)]
                instruments = sorted(selected.instrument.dropna().astype(str).unique())
        if not instruments:
            return  # Unknown catalogue must not erase a valid subscription.
        # A native option family covers new strikes without thousands of subscriptions.
        desired = ({instrument.rsplit('-', 3)[0] for instrument in instruments
                    if len(instrument.split('-')) >= 5} if venue == 'okx' else set(instruments))
        if not desired:
            return
        parser = parse_okx_option_trades if venue == 'okx' else parse_paradex_option_trades
        groups = self._instrument_streams.setdefault(venue, [])
        existing = set()
        updates = []
        for messages in groups:
            kept = []
            for message in messages:
                names = [arg['instFamily'] for arg in message['args']] if venue == 'okx' else [message['params']['channel'][7:]]
                names = [name for name in names if name in desired]
                if not names:
                    continue
                existing.update(names)
                if venue == 'okx' and len(names) != len(message['args']):
                    self._subscription_id += 1
                    message = {**message, 'id': f'o{self._subscription_id}', 'args': [{'channel': 'option-trades', 'instType': 'OPTION', 'instFamily': name} for name in names]}
                kept.append(message)
            updates.append(kept)
        batch_size = 100 if venue == 'okx' else 1
        for batch in self._chunks(sorted(desired - existing), batch_size):
            self._subscription_id += 1
            message = ({'id': f'o{self._subscription_id}', 'op': 'subscribe',
                        'args': [{'channel': 'option-trades', 'instType': 'OPTION', 'instFamily': name} for name in batch]} if venue == 'okx' else
                       {'jsonrpc': '2.0', 'method': 'subscribe', 'id': self._subscription_id,
                        'params': {'channel': f'trades.{batch[0]}'}})
            if not updates or (venue == 'paradex' and len(updates[-1]) >= 190):
                updates.append([])
            updates[-1].append(message)
        for index, messages in enumerate(updates):
            if index < len(groups):
                if messages != groups[index]:
                    connector.update_websocket_subscriptions(groups[index], messages)
            else:
                groups.append(messages)
                options = {'heartbeat': 'ping', 'heartbeat_interval': 20.0} if venue == 'okx' else {}
                connector._websocket(connector.ws_url, messages,
                    lambda payload, venue=venue, parser=parser: self._handle_payload(venue, parser, payload),
                    subscription_interval=.4 if venue == 'okx' else .1, **options)
        self._subscribed[venue].update(roots)

    def _subscribe(self, venue: str, roots: Iterable[str]) -> None:
        if venue not in _STREAMING_VENUES:
            return  # Legacy parsers/descriptors never authorize a retired live subscription.
        requested_roots = {str(root).upper() for root in roots}
        if venue in {'okx', 'paradex'}:
            self._sync_instrument_streams(venue, requested_roots | self._subscribed[venue], CONNECTORS.public(venue))
            return
        requested = sorted(requested_roots - self._subscribed[venue])
        if not requested:
            return
        connector = CONNECTORS.public(venue)
        subscriptions: list[tuple[dict[str, object], object, dict[str, object]]] = []
        if venue == "bybit":
            subscription = {"op": "subscribe", "args": [f"publicTrade.{root}" for root in requested]}
            parser = parse_bybit_option_trades
        elif venue == "deribit":
            # Deribit groups public trade channels by settlement currency.
            # BTC/ETH channels cover inverse books while the USDC channel
            # carries BTC_USDC, ETH_USDC and SOL_USDC options.  Subscribe to
            # the shared stablecoin book once per socket generation.
            currency_roots = {
                root if root in {"BTC", "ETH", "USDC"} else "USDC"
                for root in requested_roots
            }
            currency_roots.add("USDC")
            currencies = sorted(currency_roots - self._subscribed[venue])
            if not currencies:
                self._subscribed[venue].update(requested_roots)
                return
            subscription = {
                "jsonrpc": "2.0", "id": 21, "method": "public/subscribe",
                # Deribit documents `raw` as authenticated-only. The public
                # hub deliberately uses the public 100 ms aggregation channel.
                "params": {"channels": [f"trades.option.{currency}.100ms" for currency in currencies]},
            }
            parser = parse_deribit_option_trades
        elif venue == "gate":
            subscription = {
                "time": int(datetime.now(timezone.utc).timestamp()),
                "channel": "options.ul_trades", "event": "subscribe",
                "payload": [f"{root}_USDT" for root in requested],
            }
            parser = parse_gate_option_trades
        elif venue == "binance":
            # Binance Options publishes one trade stream per underlying asset,
            # not one stream per option contract. The public SDK documents the
            # canonical form as ``btcusdt@optionTrade``.
            subscription = {
                "method": "SUBSCRIBE",
                "params": [f"{root.lower()}usdt@optionTrade" for root in requested],
                "id": 1,
            }
            parser = parse_binance_option_trades
        elif venue == "delta":
            subscription = {"type": "subscribe", "payload": {"channels": [{"name": "trades", "symbols": ["all"]}]}}
            parser = parse_delta_option_trades
        elif venue == "bullish":
            if self._subscribed[venue]:
                self._subscribed[venue].update(requested)
                return
            connector.subscribe_ticks()
            connector.subscribe_trades(None, lambda payload: self._handle_payload(
                venue, connector.websocket_trade_frame, payload))
            self._subscribed[venue].update(requested)
            return
        elif venue == "delta_global":
            # This category subscription already includes all current/future
            # roots. New catalogue assets must not open another shared socket.
            if self._subscribed[venue]:
                self._subscribed[venue].update(requested)
                return
            subscription = {"type": "subscribe", "payload": {"channels": [
                {"name": "all_trades", "symbols": ["call_options", "put_options"]}]}}
            parser = connector.websocket_trade_frame
        else:  # Derive v3 has a four-connection IP limit; retain one hub socket.
            parser = parse_derive_option_trades
            desired = list(self._derive_messages)
            for root in requested:
                self._subscription_id += 1
                desired.append({'id': self._subscription_id, 'method': 'subscribe',
                                'params': {'channels': [f'trades.option.{root}']}})
            if self._derive_messages:
                connector.update_websocket_subscriptions(self._derive_messages, desired)
            else:
                self._derive_messages[:] = desired
                connector._websocket(connector.ws_url, self._derive_messages,
                    lambda payload: self._handle_payload(venue, parser, payload), subscription_interval=.1)
            self._subscribed[venue].update(requested)
            return
        if not subscriptions:
            socket_options = {"heartbeat": {"op": "ping"}} if venue in {"bybit", "aevo"} else {}
            subscriptions.append((subscription, parser, socket_options))
        for subscription, parser, socket_options in subscriptions:
            connector._websocket(  # shared internal transport; no browser socket per module
                connector.ws_url,
                subscription,
                lambda payload, venue=venue, parser=parser: self._handle_payload(venue, parser, payload),
                **socket_options,
            )
        if venue == "deribit":
            self._subscribed[venue].update(requested_roots)
            self._subscribed[venue].update(currencies)
        else:
            self._subscribed[venue].update(requested)

    def _ensure_subscriptions(self) -> None:
        for venue, roots in self._discovered_roots().items():
            try:
                connector = CONNECTORS.public(venue)
                status = connector.websocket_status()
                # A worker can die before its first connection (DNS, TLS,
                # proxy). Forget only that dead registration so the bounded
                # supervisor below can create a replacement.
                if self._subscribed[venue] and int(status.get("workers") or 0) == 0:
                    self._subscribed[venue].clear()
                    self._instrument_streams.pop(venue, None)
                    if venue == 'derive':
                        self._derive_messages.clear()
                self._subscribe(venue, roots)
            except Exception:
                LOG.warning("Unable to start %s option WebSocket subscription", venue, exc_info=False)

    def _drain(self, *, publishing: bool = False) -> pd.DataFrame:
        with self._guard:
            frames = [*self._active_frames, *self._buffer]
            self._active_frames = tuple(frames) if publishing else ()
            self._buffer.clear()
        usable = [frame.dropna(axis=1, how="all") for frame in frames if not frame.empty]
        return pd.concat(usable, ignore_index=True) if usable else pd.DataFrame()

    @staticmethod
    def _publication_delta_rows(frame: pd.DataFrame) -> list[dict[str, object]]:
        if frame.empty:
            return []
        if not any(column in frame.columns for column in _PUBLICATION_DELTA_COLUMNS):
            return []
        projected = frame.reindex(columns=_PUBLICATION_DELTA_COLUMNS).tail(_PUBLICATION_DELTA_LIMIT).copy()
        return json.loads(projected.to_json(orient="records", date_format="iso"))

    def _run(self) -> None:
        self._ensure_subscriptions()
        last_persist = monotonic()
        last_discovery = monotonic()
        last_reconcile = monotonic() - self.reconcile_seconds
        while not self._stop.wait(self.flush_seconds):
            if monotonic() - last_discovery >= 30.0:
                self._ensure_subscriptions()
                last_discovery = monotonic()
            if monotonic() - last_reconcile >= self.reconcile_seconds:
                if self._schedule_reconcile():
                    last_reconcile = monotonic()
            batch = self._drain(publishing=True)
            if batch.empty:
                continue
            if self._stop.is_set():
                break
            enriched = enrich_realtime_publication_batch(batch)
            if self._stop.is_set():
                break
            venues = sorted(enriched["exchange"].astype(str).str.lower().unique())
            persist = monotonic() - last_persist >= self.persist_seconds
            publish_started = monotonic()
            publish_metrics = publish_realtime_market_flow_observations(venues, enriched, persist=False)
            publish_seconds = monotonic() - publish_started
            publication_frame = attach_retained_realtime_side_volumes(enriched)
            delta_rows = self._publication_delta_rows(publication_frame)
            completeness = _publication_field_completeness(publication_frame)
            with self._guard:
                self._active_frames = ()
                self._publish_sequence += 1
                self._last_publish_at = datetime.now(timezone.utc).isoformat()
                self._last_publish_rows = len(enriched)
                self._last_publish_seconds = publish_seconds
                self._last_publish_venues = tuple(venues)
                self._last_publish_metrics = dict(publish_metrics)
                self._last_publish_completeness = completeness
                self._last_publish_delta = delta_rows
                self._last_publish_delta_truncated = len(delta_rows) < len(enriched)
            if persist or self._stop.is_set():
                self._schedule_persist(catch_up=self._stop.is_set())
                last_persist = monotonic()

    def publication_cursor(self) -> dict[str, object]:
        """Return the latest in-memory batch commit without connector I/O."""

        with self._guard:
            return {
                "sequence": self._publish_sequence,
                "published_at": self._last_publish_at,
                "published_rows": self._last_publish_rows,
                "publish_seconds": self._last_publish_seconds,
                "venues": list(self._last_publish_venues),
                "publish_metrics": dict(self._last_publish_metrics),
                "field_completeness": dict(self._last_publish_completeness),
            }

    def publication_delta(self, after_sequence: int | None = None) -> dict[str, object]:
        """Return the latest JSON-ready trade delta if the caller has not seen it."""

        with self._guard:
            sequence = self._publish_sequence
            include_delta = sequence > 0 and (after_sequence is None or int(after_sequence) < sequence)
            delta = [dict(row) for row in self._last_publish_delta] if include_delta else []
            return {
                "sequence": sequence,
                "published_at": self._last_publish_at,
                "published_rows": self._last_publish_rows,
                "publish_seconds": self._last_publish_seconds,
                "venues": list(self._last_publish_venues),
                "publish_metrics": dict(self._last_publish_metrics),
                "field_completeness": dict(self._last_publish_completeness),
                "delta": delta,
                "delta_rows": len(delta),
                "delta_truncated": self._last_publish_delta_truncated if include_delta else False,
            }

    def status(self) -> dict[str, object]:
        with self._guard:
            thread = self._thread
            subscribed = {key: sorted(value) for key, value in self._subscribed.items()}
            last_event = dict(self._last_event_at)
            rows = dict(self._rows)
            raw_messages = dict(self._raw_messages)
            empty_messages = dict(self._empty_messages)
            parse_errors = dict(self._parse_errors)
            last_raw_message_at = dict(self._last_raw_message_at)
            last_message_kind = dict(self._last_message_kind)
            buffered = sum(len(frame) for frame in self._buffer)
            buffered_batches = len(self._buffer)
            dropped_batches = self._dropped_batches
            dropped_rows = self._dropped_rows
            buffer_max_occupancy = self._buffer_max_occupancy
            backpressure_reconciliation = sorted(self._backpressure_reconciliation_venues)
            sequence_incomplete = sorted(self._sequence_incomplete_venues)
            sequence_gap_count = dict(self._sequence_gap_count)
            sequence_missing_count = dict(self._sequence_missing_count)
            last_sequence_gap_at = dict(self._last_sequence_gap_at)
            heuristic_identity_rows = self._heuristic_identity_rows
            heuristic_identity_collisions = self._heuristic_identity_collisions
            reconciled_connections = dict(self._reconciled_connections)
            last_reconciled_at = dict(self._last_reconciled_at)
            reconciliation_coverage = dict(self._reconciliation_coverage)
            publication = {
                "publish_sequence": self._publish_sequence,
                "last_publish_at": self._last_publish_at,
                "last_publish_rows": self._last_publish_rows,
                "last_publish_delta_rows": len(self._last_publish_delta),
                "last_publish_seconds": self._last_publish_seconds,
                "last_publish_venues": list(self._last_publish_venues),
                "last_publish_metrics": dict(self._last_publish_metrics),
                "last_publish_field_completeness": dict(self._last_publish_completeness),
                "last_persist_at": self._last_persist_at,
                "last_persist_rows": self._last_persist_rows,
                "last_persist_seconds": self._last_persist_seconds,
                "last_persist_error": self._last_persist_error,
                "last_periodic_reconcile_at": self._last_periodic_reconcile_at,
                "last_periodic_reconcile_rows": self._last_periodic_reconcile_rows,
                "last_periodic_reconcile_seconds": self._last_periodic_reconcile_seconds,
                "last_periodic_reconcile_error": self._last_periodic_reconcile_error,
            }
        transports: dict[str, dict[str, object]] = {}
        for venue in _STREAMING_VENUES:
            connector = CONNECTORS.public(venue)
            status = getattr(connector, "websocket_status", None)
            transports[venue] = status() if callable(status) else {
                "state": "UNAVAILABLE",
                "connected_at": None,
                "last_message_at": None,
                "connections": 0,
            }
        delivery_observations: dict[str, dict[str, object]] = {}
        now = datetime.now(timezone.utc)
        for venue in _STREAMING_VENUES:
            transport = transports.get(venue, {})
            transport_state = str(transport.get("state") or "UNAVAILABLE").upper()
            last_error = str(transport.get("last_error") or "")
            event_at = last_event.get(venue)
            event_age: float | None = None
            if event_at:
                try:
                    parsed = datetime.fromisoformat(str(event_at).replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    event_age = max(0.0, (now - parsed).total_seconds())
                except (TypeError, ValueError):
                    event_age = None
            connected = (
                transport_state == "CONNECTED"
                and int(transport.get("connections") or 0) > 0
                and int(transport.get("workers") or 0) > 0
            )
            if not connected:
                observation = transport_state
            elif last_error.lower().startswith("protocol:"):
                observation = "PROTOCOL_ERROR"
            elif parse_errors.get(venue, 0) and not rows.get(venue, 0):
                observation = "PARSER_ERROR"
            elif not transport.get('subscriptions_confirmed', False):
                observation = 'SUBSCRIPTION_UNCONFIRMED'
            elif rows.get(venue, 0) and (event_age is None or event_age <= 300.0):
                observation = "LIVE_EVENTS"
            elif rows.get(venue, 0):
                observation = "SUBSCRIBED_QUIET"
            elif raw_messages.get(venue, 0):
                observation = "SUBSCRIBED_QUIET"
            else:
                observation = "CONNECTED_WAITING"
            delivery_observations[venue] = {
                "state": observation,
                "transport_state": transport_state,
                "normalized_rows": rows.get(venue, 0),
                "raw_messages": raw_messages.get(venue, 0),
                "empty_messages": empty_messages.get(venue, 0),
                "parse_errors": parse_errors.get(venue, 0),
                "last_event_at": event_at,
                "last_event_age_seconds": round(event_age, 3) if event_age is not None else None,
                "last_message_kind": last_message_kind.get(venue),
                "last_error": transport.get("last_error"),
            }
        delivery = self.delivery_plan(MARKET_EXCHANGES)
        return {
            "running": bool(thread and thread.is_alive() and not self._stop.is_set()),
            "venues": list(_STREAMING_VENUES),
            "subscribed_roots": subscribed,
            "last_event_at": last_event,
            "observed_rows": rows,
            "raw_messages": raw_messages,
            "empty_messages": empty_messages,
            "parse_errors": parse_errors,
            "last_raw_message_at": last_raw_message_at,
            "last_message_kind": last_message_kind,
            "buffered_rows": buffered,
            "buffered_batches": buffered_batches,
            "dropped_batches": dropped_batches,
            "dropped_rows": dropped_rows,
            "buffer_max_occupancy": buffer_max_occupancy,
            "backpressure_reconciliation_required": bool(backpressure_reconciliation),
            "backpressure_reconciliation_venues": backpressure_reconciliation,
            "sequence_completeness_state": "INCOMPLETE" if sequence_incomplete else "COMPLETE",
            "sequence_incomplete_venues": sequence_incomplete,
            "sequence_gap_count": sequence_gap_count,
            "sequence_missing_count": sequence_missing_count,
            "last_sequence_gap_at": last_sequence_gap_at,
            "heuristic_identity_rows": heuristic_identity_rows,
            "heuristic_identity_collisions": heuristic_identity_collisions,
            "transports": transports,
            "delivery_observations": delivery_observations,
            "reconciled_connections": reconciled_connections,
            "last_reconciled_at": last_reconciled_at,
            "reconciliation_coverage": reconciliation_coverage,
            **publication,
            **delivery,
        }

    def completeness_status(self) -> dict[str, object]:
        """Return the lightweight loss indicators needed by flow responses."""
        with self._guard:
            incomplete = sorted(self._sequence_incomplete_venues)
            reconciliation = sorted(self._backpressure_reconciliation_venues)
            dropped_rows = int(self._dropped_rows)
            return {
                "state": "INCOMPLETE" if incomplete or reconciliation or dropped_rows else "COMPLETE",
                "sequence_incomplete_venues": incomplete,
                "sequence_gap_count": dict(self._sequence_gap_count),
                "sequence_missing_count": dict(self._sequence_missing_count),
                "dropped_rows": dropped_rows,
                "backpressure_reconciliation_venues": reconciliation,
            }


PUBLIC_OPTION_TRADE_HUB = PublicOptionTradeHub()
