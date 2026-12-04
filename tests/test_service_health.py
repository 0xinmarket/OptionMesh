from app.services.service_health import (
    reconcile_source_health_with_transports,
    summarize_service_health,
    summarize_transport_health,
)


def test_one_failed_venue_does_not_make_live_shared_service_partial() -> None:
    state, degraded, venue_states = summarize_service_health(
        [
            {"exchange": "deribit", "effective_state": "LIVE"},
            {"exchange": "bit", "effective_state": "FAILED"},
        ],
        collector_running=True,
        collector_writer=True,
    )

    assert state == "LIVE"
    assert degraded == ["bit"]
    assert venue_states == {"deribit": "LIVE", "bit": "FAILED"}


def test_all_failed_venues_report_failed() -> None:
    state, degraded, _ = summarize_service_health(
        [{"exchange": "bit", "effective_state": "FAILED"}],
        collector_running=True,
        collector_writer=True,
    )

    assert state == "FAILED"
    assert degraded == ["bit"]


def test_live_rows_without_writer_are_stale_not_connected() -> None:
    state, _, _ = summarize_service_health(
        [{"exchange": "deribit", "effective_state": "LIVE"}],
        collector_running=True,
        collector_writer=False,
    )

    assert state == "STALE"


def test_old_collector_observations_are_stale_even_when_metadata_is_live() -> None:
    state, _, _ = summarize_service_health(
        [{"exchange": "deribit", "effective_state": "LIVE"}],
        collector_running=True,
        collector_writer=True,
        observations_current=False,
    )

    assert state == "STALE"


def test_transport_health_requires_every_central_venue_socket() -> None:
    state, degraded, states = summarize_transport_health(
        {
            "deribit": {"state": "CONNECTED"},
            "binance": {"state": "RECONNECTING"},
        },
        hub_running=True,
    )

    assert state == "DEGRADED"
    assert degraded == ["binance"]
    assert states == {"deribit": "CONNECTED", "binance": "RECONNECTING"}


def test_transport_health_is_connected_only_when_all_sockets_are_connected() -> None:
    state, degraded, _ = summarize_transport_health(
        {"deribit": {"state": "CONNECTED"}, "okx": {"state": "CONNECTED"}},
        hub_running=True,
    )

    assert state == "CONNECTED"
    assert degraded == []


def test_connected_central_socket_overrides_symbol_scoped_source_failure() -> None:
    statuses = reconcile_source_health_with_transports(
        [
            {"exchange": "okx", "effective_state": "FAILED"},
            {"exchange": "bit", "effective_state": "FAILED"},
        ],
        {"okx": "CONNECTED"},
    )

    state, degraded, venue_states = summarize_service_health(
        statuses,
        collector_running=True,
        collector_writer=True,
    )

    assert state == "LIVE"
    assert degraded == ["bit"]
    assert venue_states == {"okx": "LIVE", "bit": "FAILED"}


def test_reconnecting_socket_does_not_hide_source_failure() -> None:
    statuses = reconcile_source_health_with_transports(
        [{"exchange": "okx", "effective_state": "FAILED"}],
        {"okx": "RECONNECTING"},
    )

    _, degraded, venue_states = summarize_service_health(
        statuses,
        collector_running=True,
        collector_writer=True,
    )

    assert degraded == ["okx"]
    assert venue_states == {"okx": "FAILED"}
