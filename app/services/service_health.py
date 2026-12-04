"""Pure service-health reduction helpers.

Venue failures are reported independently from the availability of the shared
market-data service.  One unsupported or temporarily unavailable venue must
not make current observations from the other venues look historical.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def summarize_transport_health(
    transports: dict[str, dict[str, Any]],
    *,
    hub_running: bool,
) -> tuple[str, list[str], dict[str, str]]:
    """Reduce every process-level venue socket without hiding partial failure."""
    states = {
        str(venue).lower(): str(status.get("state") or "STOPPED").upper()
        for venue, status in transports.items()
    }
    degraded = sorted(venue for venue, state in states.items() if state != "CONNECTED")
    connected = sum(state == "CONNECTED" for state in states.values())
    if states and connected == len(states):
        overall = "CONNECTED"
    elif connected:
        overall = "DEGRADED"
    elif hub_running:
        overall = "RECONNECTING"
    else:
        overall = "FAILED"
    return overall, degraded, states


def summarize_service_health(
    statuses: Iterable[dict[str, Any]],
    *,
    collector_running: bool,
    collector_writer: bool,
    observations_current: bool = True,
) -> tuple[str, list[str], dict[str, str]]:
    rows = list(statuses)
    venue_states = {
        str(row.get("exchange") or "unknown").lower(): str(row.get("effective_state") or row.get("state") or "SYNCHRONIZING").upper()
        for row in rows
    }
    degraded = sorted(
        exchange for exchange, state in venue_states.items() if state not in {"LIVE", "SYNCHRONIZING"}
    )
    live_count = sum(state == "LIVE" for state in venue_states.values())

    # Transport health and dataset coverage are deliberately separate.  The
    # service is LIVE as soon as its single shared collector/writer is healthy
    # and at least one venue is producing current observations.
    if collector_running and collector_writer and observations_current and live_count:
        service_state = "LIVE"
    elif live_count:
        service_state = "STALE"
    elif venue_states and all(state == "FAILED" for state in venue_states.values()):
        service_state = "FAILED"
    elif any(state in {"STALE", "PARTIAL_HISTORY", "CACHE_FALLBACK"} for state in venue_states.values()):
        service_state = "STALE"
    elif venue_states:
        service_state = "SYNCHRONIZING"
    else:
        service_state = "SYNCHRONIZING"
    return service_state, degraded, venue_states


def reconcile_source_health_with_transports(
    statuses: Iterable[dict[str, Any]],
    transport_states: dict[str, str],
) -> list[dict[str, Any]]:
    """Prefer a fresh central socket over a symbol-scoped REST failure.

    Chain coverage is underlying-specific: a healthy venue may simply not list
    HYPE, ADA, or another requested root.  The shared WebSocket transport is
    venue-scoped and is therefore the authoritative liveness signal whenever
    it is connected.  REST-only venues keep their explicit source state.
    """
    reconciled: list[dict[str, Any]] = []
    normalized_transports = {
        str(venue).lower(): str(state).upper()
        for venue, state in transport_states.items()
    }
    for status in statuses:
        row = dict(status)
        exchange = str(row.get("exchange") or "").lower()
        if normalized_transports.get(exchange) == "CONNECTED":
            row["effective_state"] = "LIVE"
            row["health_basis"] = "CONNECTED_WEBSOCKET"
        reconciled.append(row)
    return reconciled
