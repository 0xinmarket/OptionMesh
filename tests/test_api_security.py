from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

import pytest
import pandas as pd
from fastapi import HTTPException, WebSocketException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import api
from app.services.market_models import MarketSnapshot


def _issued_session() -> str:
    with api._sessions_guard:
        api._issued_sessions.clear()
    return str(api.bootstrap(None)["session_id"])


def _ws_protocols(session_id: str) -> list[str]:
    return ["optionmesh.v1", f"optionmesh.session.{session_id}"]


def _test_client(base_url: str = "http://127.0.0.1:8080"):
    return TestClient(api.app, base_url=base_url)


@pytest.fixture
def synchronous_live_flow(monkeypatch):
    """Exercise the financial/page builder directly; async delivery has its own integration tests."""
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, builder,
                        _usable, cold_payload=None: builder())


def test_health_response_has_no_legacy_vault_state(monkeypatch: pytest.MonkeyPatch) -> None:
    response = api.health(None)

    assert set(response) == {"session_id", "market_venues", "available_venues"}
    assert response["market_venues"] == list(api.MARKET_EXCHANGES)


def test_bootstrap_does_not_wait_for_full_collector_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_status", lambda _: (_ for _ in ()).throw(AssertionError("full status is not bootstrap work")))

    response = api.bootstrap(None)

    assert response["session_id"]
    assert response["service_state"] == "SYNCHRONIZING"
    assert response["market_venues"] == list(api.MARKET_EXCHANGES)
    assert response["collector"]["running"] is True


def test_bootstrap_defers_background_collection_but_health_probe_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    foreground_signals: list[str] = []
    monkeypatch.setattr(
        api.MARKET_COLLECTOR,
        "note_foreground_activity",
        lambda: foreground_signals.append("bootstrap"),
    )
    client = _test_client()

    health_response = client.get("/api/v1/health")
    bootstrap_response = client.get("/api/v1/bootstrap")

    assert health_response.status_code == 200
    assert bootstrap_response.status_code == 200
    assert foreground_signals == ["bootstrap"]


def test_bootstrap_ignores_unissued_client_supplied_session() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()

    response = api.bootstrap("client-supplied-token-that-is-long-enough")

    assert response["session_id"] != "client-supplied-token-that-is-long-enough"
    assert api._find_issued_session("client-supplied-token-that-is-long-enough", refresh=False) is None
    assert api._find_issued_session(str(response["session_id"]), refresh=False) == response["session_id"]


def test_health_ignores_unissued_client_supplied_session(monkeypatch: pytest.MonkeyPatch) -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    monkeypatch.setattr(api, "_status", lambda session_id: {
        "session_id": session_id,
        "market_venues": list(api.MARKET_EXCHANGES),
        "available_venues": [],
    })

    response = api.health("client-supplied-token-that-is-long-enough")

    assert response["session_id"] != "client-supplied-token-that-is-long-enough"
    assert api._find_issued_session("client-supplied-token-that-is-long-enough", refresh=False) is None
    assert api._find_issued_session(str(response["session_id"]), refresh=False) == response["session_id"]


def test_session_validation_at_capacity_does_not_evict_live_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_MAX_ISSUED_SESSIONS", 2)
    with api._sessions_guard:
        api._issued_sessions.clear()
    first = api._issue_session()
    second = api._issue_session()

    assert len(api._issued_sessions) == 2
    assert api._find_issued_session(first, refresh=False) == first
    assert set(api._issued_sessions) == {first, second}


def test_session_refresh_extends_expiration_without_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1_000.0]
    monkeypatch.setattr(api, "time", lambda: clock[0])
    with api._sessions_guard:
        api._issued_sessions.clear()
    session_id = api._issue_session()
    initial_expiry = api._issued_sessions[session_id]
    clock[0] += 60.0

    assert api._find_issued_session(session_id, refresh=True) == session_id
    assert api._issued_sessions[session_id] > initial_expiry
    assert api._issued_sessions[session_id] == clock[0] + api._SESSION_TTL_SECONDS


def test_public_market_session_boundary_still_allows_anonymous_reads() -> None:
    session_id, venues = api._require_session(None)

    assert session_id == "public"
    assert venues == list(api.MARKET_EXCHANGES)


def test_private_connection_routes_are_not_registered() -> None:
    route_paths = {
        getattr(route, "path", "")
        for route in api.app.routes
    }

    assert "/api/connections" not in route_paths
    assert "/api/v1/connections" not in route_paths
    assert "/api/connections/{exchange}" not in route_paths
    assert "/api/v1/connections/{exchange}" not in route_paths


def test_removed_connection_endpoints_do_not_mint_sessions() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    response = client.get("/api/v1/connections")

    assert response.status_code == 404
    assert api._issued_sessions == {}


def test_http_browser_context_guard_allows_absent_origin_and_rejects_bad_metadata() -> None:
    class Request:
        url = type("Url", (), {"scheme": "http", "netloc": "127.0.0.1:8080", "path": "/api/v1/bootstrap"})()

        def __init__(self, headers: dict[str, str]) -> None:
            self.headers = headers

    assert api._http_browser_context_allowed(Request({})) is True
    assert api._http_browser_context_allowed(Request({"origin": "http://127.0.0.1:8080"})) is True
    assert api._http_browser_context_allowed(Request({"host": "evil.example", "origin": "http://evil.example"})) is False
    assert api._http_browser_context_allowed(Request({"host": "evil.example"})) is False
    assert api._http_browser_context_allowed(Request({"host": "localhost:8080", "origin": "http://127.0.0.1:5174"})) is True
    assert api._http_browser_context_allowed(Request({"origin": "null"})) is False
    assert api._http_browser_context_allowed(Request({"origin": "http://"})) is False
    assert api._http_browser_context_allowed(Request({"sec-fetch-site": "cross-site"})) is False


def test_cross_site_bootstrap_is_rejected_before_session_issuance() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    response = client.get("/api/v1/bootstrap", headers={"Origin": "http://evil.local"})

    assert response.status_code == 403
    assert api._issued_sessions == {}


def test_cross_site_fetch_metadata_is_rejected_before_session_issuance() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    response = client.get("/api/v1/health", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403
    assert api._issued_sessions == {}


def test_invalid_present_http_origin_is_rejected_before_session_issuance() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    null_origin = client.get("/api/v1/bootstrap", headers={"Origin": "null"})
    malformed = client.get("/api/v1/bootstrap", headers={"Origin": "http://"})

    assert null_origin.status_code == 403
    assert malformed.status_code == 403
    assert api._issued_sessions == {}


def test_allowed_dev_origin_bootstrap_mints_session_and_sets_exact_cors_header() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    response = client.get("/api/v1/bootstrap", headers={"Origin": "http://127.0.0.1:5174"})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5174"
    assert api._find_issued_session(response.json()["session_id"], refresh=False) == response.json()["session_id"]


def test_same_origin_bootstrap_works_without_dev_cors_header() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    response = client.get("/api/v1/bootstrap", headers={"Origin": "http://127.0.0.1:8080"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    assert api._find_issued_session(response.json()["session_id"], refresh=False) == response.json()["session_id"]


def test_same_origin_bootstrap_with_evil_host_is_rejected_before_session_issuance() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client("http://evil.example")

    response = client.get("/api/v1/bootstrap", headers={"Origin": "http://evil.example"})

    assert response.status_code == 403
    assert api._issued_sessions == {}


def test_allowed_dev_origin_with_evil_host_is_rejected_before_session_issuance() -> None:
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client("http://evil.example")

    response = client.get("/api/v1/bootstrap", headers={"Origin": "http://127.0.0.1:5174"})

    assert response.status_code == 403
    assert api._issued_sessions == {}


def test_cors_preflight_is_exact_not_localhost_wildcard() -> None:
    client = _test_client()

    allowed = client.options(
        "/api/v1/bootstrap",
        headers={
            "Origin": "http://localhost:5174",
            "Access-Control-Request-Method": "GET",
        },
    )
    rejected = client.options(
        "/api/v1/bootstrap",
        headers={
            "Origin": "http://localhost:5999",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5174"
    assert rejected.headers.get("access-control-allow-origin") is None


def test_health_keeps_live_transport_separate_from_stale_dataset_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        api.METADATA,
        "venue_statuses",
        lambda: [{
            "exchange": "deribit",
            "state": "LIVE",
            "last_success_at": now,
            "updated_at": now,
        }],
    )
    monkeypatch.setattr(
        api.METADATA,
        "coverage_diagnostics",
        lambda: [{
            "exchange": "deribit",
            "dataset": "option_chain",
            "underlying": "BTC",
            "row_count": 10,
            "freshness": "STALE",
            "age_seconds": 900.0,
        }],
    )
    monkeypatch.setattr(
        api.MARKET_COLLECTOR,
        "status",
        lambda: {
            "running": True,
            "writer": True,
            "last_cycle_at": now,
            "last_cycle_seconds": 10.0,
            "last_success": {"deribit:BTC": now},
            "last_observed_at": {},
        },
    )
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "status",
        lambda: {"running": True, "transports": {"deribit": {"state": "RECONNECTING"}}},
    )
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "stats", lambda: {})

    response = api.health_v1(None)

    assert response["service_state"] == "LIVE"
    assert response["venue_states"]["deribit"] == "LIVE"
    assert response["coverage_summary"] == {
        "fresh": 0,
        "delayed": 0,
        "stale": 1,
        "empty": 0,
        "current": 0,
        "total": 1,
    }


def test_health_reports_mixed_coverage_without_marking_live_transport_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        api.METADATA,
        "venue_statuses",
        lambda: [{
            "exchange": "deribit",
            "state": "LIVE",
            "last_success_at": now,
            "updated_at": now,
        }],
    )
    monkeypatch.setattr(
        api.METADATA,
        "coverage_diagnostics",
        lambda: [
            {
                "exchange": "deribit", "dataset": "option_chain",
                "underlying": "BTC", "row_count": 10,
                "freshness": "FRESH", "age_seconds": 30.0,
            },
            {
                "exchange": "deribit", "dataset": "option_chain",
                "underlying": "ETH", "row_count": 10,
                "freshness": "STALE", "age_seconds": 900.0,
            },
        ],
    )
    monkeypatch.setattr(
        api.MARKET_COLLECTOR,
        "status",
        lambda: {
            "running": True,
            "writer": True,
            "last_cycle_at": now,
            "last_cycle_seconds": 10.0,
            "last_success": {"deribit:BTC": now},
            "last_observed_at": {},
        },
    )
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "status",
        lambda: {"running": True, "transports": {"deribit": {"state": "CONNECTED"}}},
    )
    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "stats", lambda: {})

    response = api.health_v1(None)

    assert response["service_state"] == "LIVE"
    assert response["venue_states"]["deribit"] == "LIVE"
    assert response["coverage_summary"]["current"] == 1
    assert response["coverage_summary"]["total"] == 2


def test_market_update_websocket_publishes_option_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    observed_at = datetime.now(timezone.utc).isoformat()
    session_id = _issued_session()
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "publication_delta",
        lambda _after_sequence=None: {
            "sequence": 7,
            "published_at": observed_at,
            "published_rows": 3,
            "publish_seconds": 0.01,
            "venues": ["deribit"],
            "publish_metrics": {"rows": 3},
            "delta": [{"exchange": "deribit", "trade_id": "t-1"}],
            "delta_rows": 1,
            "delta_truncated": False,
        },
    )
    monkeypatch.setattr(
        api.MARKET_COLLECTOR,
        "status",
        lambda: {"running": True, "writer": True, "last_cycle_at": None},
    )
    monkeypatch.setattr(
        api,
        "load_public_quotes_cached_first",
        lambda: type("Quotes", (), {"quotes": {"BTC": 101.0, "ETH": 21.0, "SOL": 6.0}, "updated_at": observed_at})(),
    )

    class OneShotWebSocket:
        accepted = False
        headers = {"sec-websocket-protocol": ", ".join(_ws_protocols(session_id))}
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        def __init__(self) -> None:
            self.messages: list[dict[str, object]] = []

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True
            self.accepted_subprotocol = subprotocol

        async def send_json(self, payload: dict[str, object]) -> None:
            self.messages.append(payload)
            raise RuntimeError("client disconnected")

    websocket = OneShotWebSocket()
    asyncio.run(api.realtime_market_update_stream(websocket))  # type: ignore[arg-type]
    message = websocket.messages[0]

    assert websocket.accepted is True
    assert websocket.accepted_subprotocol == "optionmesh.v1"
    assert message["type"] == "market_delta"
    assert message["source"] == "option_websocket"
    assert message["state"] == "CONNECTED"
    assert message["sequence"] == 7
    assert message["published_rows"] == 3
    assert message["delta"] == [{"exchange": "deribit", "trade_id": "t-1"}]
    assert message["quotes"] == {"BTC": 101.0, "ETH": 21.0, "SOL": 6.0}


def test_websocket_rejects_invalid_session_before_accept() -> None:
    class Socket:
        accepted = False
        headers = {"sec-websocket-protocol": ", ".join(_ws_protocols("client-supplied-token-that-is-long-enough"))}
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    socket = Socket()

    with pytest.raises(WebSocketException) as caught:
        asyncio.run(api.realtime_market_update_stream(socket))  # type: ignore[arg-type]

    assert caught.value.code == 1008
    assert socket.accepted is False


def test_websocket_rejects_browser_origin_outside_allowlist_before_accept() -> None:
    session_id = _issued_session()

    class Socket:
        accepted = False
        headers = {
            "origin": "http://localhost:5999",
            "sec-websocket-protocol": ", ".join(_ws_protocols(session_id)),
        }
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    socket = Socket()

    with pytest.raises(WebSocketException) as caught:
        asyncio.run(api.realtime_market_update_stream(socket))  # type: ignore[arg-type]

    assert caught.value.code == 1008
    assert socket.accepted is False


def test_websocket_rejects_invalid_present_origin_before_accept() -> None:
    session_id = _issued_session()

    class Socket:
        accepted = False
        headers = {
            "origin": "null",
            "sec-websocket-protocol": ", ".join(_ws_protocols(session_id)),
        }
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    socket = Socket()

    with pytest.raises(WebSocketException) as caught:
        asyncio.run(api.realtime_market_update_stream(socket))  # type: ignore[arg-type]

    assert caught.value.code == 1008
    assert socket.accepted is False


def test_websocket_rejects_malformed_present_origin_before_accept() -> None:
    session_id = _issued_session()

    class Socket:
        accepted = False
        headers = {
            "origin": "http://",
            "sec-websocket-protocol": ", ".join(_ws_protocols(session_id)),
        }
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    socket = Socket()

    with pytest.raises(WebSocketException) as caught:
        asyncio.run(api.realtime_market_update_stream(socket))  # type: ignore[arg-type]

    assert caught.value.code == 1008
    assert socket.accepted is False


def test_websocket_allows_same_origin_without_browser_dev_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = _issued_session()
    monkeypatch.setattr(api, "_configured_dev_origins", lambda: ["http://127.0.0.1:5174"])
    monkeypatch.setattr(api, "_acquire_market_update_stream", lambda: (_ for _ in ()).throw(RuntimeError("stop after auth")))

    class Socket:
        accepted = False
        headers = {
            "origin": "http://127.0.0.1:49152",
            "sec-websocket-protocol": ", ".join(_ws_protocols(session_id)),
        }
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:49152"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    with pytest.raises(RuntimeError, match="stop after auth"):
        asyncio.run(api.realtime_market_update_stream(Socket()))  # type: ignore[arg-type]


def test_testclient_websocket_rejects_invalid_session_before_accept() -> None:
    client = _test_client()

    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(
            "ws://127.0.0.1:8080/api/v1/ws/market-updates",
            subprotocols=_ws_protocols("client-supplied-token-that-is-long-enough"),
            headers={"Origin": "http://127.0.0.1:8080"},
        ):
            pass

    assert caught.value.code == 1008


def test_testclient_websocket_rejects_bad_origin_before_accept() -> None:
    session_id = _issued_session()
    client = _test_client()

    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(
            "ws://127.0.0.1:8080/api/v1/ws/market-updates",
            subprotocols=_ws_protocols(session_id),
            headers={"Origin": "http://evil.local"},
        ):
            pass

    assert caught.value.code == 1008


def test_testclient_websocket_same_origin_evil_host_is_rejected_before_accept() -> None:
    session_id = _issued_session()
    before = dict(api._issued_sessions)
    client = _test_client("http://evil.example")

    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(
            "ws://evil.example/api/v1/ws/market-updates",
            subprotocols=_ws_protocols(session_id),
            headers={"Origin": "http://evil.example"},
        ):
            pass

    assert caught.value.code == 1008
    assert api._issued_sessions == before


def test_testclient_candle_websocket_same_origin_evil_host_is_rejected_before_accept() -> None:
    session_id = _issued_session()
    before = dict(api._issued_sessions)
    client = _test_client("http://evil.example")

    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(
            "ws://evil.example/api/v1/ws/candles?symbol=BTC&interval=5m",
            subprotocols=_ws_protocols(session_id),
            headers={"Origin": "http://evil.example"},
        ):
            pass

    assert caught.value.code == 1008
    assert api._issued_sessions == before


def test_testclient_websocket_accepts_valid_session_with_non_secret_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    observed_at = datetime.now(timezone.utc).isoformat()
    session_id = _issued_session()
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "publication_delta",
        lambda _after_sequence=None: {
            "sequence": 1,
            "published_at": observed_at,
            "published_rows": 1,
            "publish_seconds": 0.01,
            "venues": ["deribit"],
            "publish_metrics": {"rows": 1},
            "delta": [{"exchange": "deribit", "trade_id": "t-1"}],
            "delta_rows": 1,
            "delta_truncated": False,
        },
    )
    monkeypatch.setattr(api.MARKET_COLLECTOR, "status", lambda: {"running": True, "writer": True})
    monkeypatch.setattr(
        api,
        "load_public_quotes_cached_first",
        lambda: type("Quotes", (), {"quotes": {"BTC": 101.0}, "updated_at": observed_at})(),
    )
    client = _test_client()

    with client.websocket_connect(
        "ws://127.0.0.1:8080/api/v1/ws/market-updates",
        subprotocols=_ws_protocols(session_id),
        headers={"Origin": "http://127.0.0.1:8080"},
    ) as socket:
        assert socket.accepted_subprotocol == "optionmesh.v1"
        assert "session" not in str(socket.accepted_subprotocol)
        message = socket.receive_json()

    assert message["type"] == "market_delta"
    assert message["quotes"] == {"BTC": 101.0}


def test_market_update_quota_is_released_when_accept_fails() -> None:
    session_id = _issued_session()
    with api._market_update_ws_guard:
        api._market_update_ws_active = 0

    class Socket:
        headers = {"sec-websocket-protocol": ", ".join(_ws_protocols(session_id))}
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            raise RuntimeError("accept failed")

    asyncio.run(api.realtime_market_update_stream(Socket()))  # type: ignore[arg-type]

    assert api._market_update_stats()["active_connections"] == 0


def test_idle_market_update_disconnect_releases_quota_without_waiting_for_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = _issued_session()
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "publication_delta", lambda _sequence: {"sequence": 0})
    monkeypatch.setattr(api.MARKET_COLLECTOR, "status", lambda: {})
    monkeypatch.setattr(api, "_read_model_publication", lambda: (0, "chain"))
    monkeypatch.setattr(api, "load_public_quotes_cached_first", lambda: type("Quotes", (), {"quotes": {}, "updated_at": None})())
    with api._market_update_ws_guard:
        api._market_update_ws_active = 0

    class Socket:
        headers = {"sec-websocket-protocol": ", ".join(_ws_protocols(session_id))}
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            pass

        async def send_json(self, payload: dict[str, object]) -> None:
            assert payload["type"] == "heartbeat"

        async def receive(self) -> dict[str, object]:
            return {"type": "websocket.disconnect", "code": 1000}

    async def disconnect() -> None:
        await asyncio.wait_for(api.realtime_market_update_stream(Socket()), timeout=0.75)  # type: ignore[arg-type]

    asyncio.run(disconnect())
    assert api._market_update_stats()["active_connections"] == 0


def test_raw_venue_selection_preserves_authorized_order() -> None:
    available = ["deribit", "okx", "bybit", "binance"]

    assert api._select_market_venues(available, ["BYBIT", "deribit", "bybit"]) == ["deribit", "bybit"]
    assert api._select_market_venues(available, None) == available


def test_raw_venue_selection_rejects_empty_or_unknown_values() -> None:
    with pytest.raises(HTTPException) as empty:
        api._select_market_venues(["deribit", "okx"], [])
    with pytest.raises(HTTPException) as unknown:
        api._select_market_venues(["deribit", "okx"], ["deribit", "not-a-venue"])

    assert empty.value.status_code == 400
    assert unknown.value.status_code == 400


def test_market_wide_flow_alert_keeps_canonical_underlying(monkeypatch: pytest.MonkeyPatch) -> None:
    alert_time = pd.Timestamp("2026-08-10T01:20:16Z")
    chain = pd.DataFrame([{
        "exchange": "deribit", "instrument": "ETH-26MAR27-1300-P", "underlying": "ETH",
        "expiry": "2027-03-26", "strike": 1300.0, "option_type": "P", "dte": 228.0,
        "bid": 0.0415, "ask": 0.0435, "mark": 0.0425, "open_interest": 1596.0,
        "underlying_price": 1952.54, "volume_24h": 250.0,
    }])
    trades = pd.DataFrame([{
        "exchange": "deribit", "instrument": "ETH-26MAR27-1300-P", "underlying": "ETH",
        "timestamp": alert_time + pd.Timedelta(1, unit="s"), "price": 0.043, "size": 1.0, "side": "BID",
    }])
    alerts = pd.DataFrame([{
        "exchange": "deribit", "instrument": "ETH-26MAR27-1300-P", "underlying": "ETH",
        "timestamp": alert_time, "count": 5, "premium_usd": 20_878.11, "rule": "RepeatedHits",
    }])
    snapshot = MarketSnapshot(chain=chain, scope="RAW · MULTI-TICKER", exchanges=("deribit",))

    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (snapshot, trades))
    monkeypatch.setattr(api, "repeated_hits", lambda _: alerts)

    response = api.flow_alerts("ALL", None)
    row = response["alerts"][0]

    assert row["underlying"] == "ETH"
    assert row["expiry"] == "2027-03-26"
    assert row["strike"] == 1300.0
    assert "underlying_x" not in row
    assert "underlying_y" not in row


def test_flow_alert_enriches_from_exact_trigger_print_not_latest_contract_print(monkeypatch: pytest.MonkeyPatch) -> None:
    alert_time = pd.Timestamp("2026-08-10T01:20:16Z")
    chain = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26MAR27-70000-C", "underlying": "BTC",
        "expiry": "2027-03-26", "strike": 70_000.0, "option_type": "C", "dte": 228.0,
        "bid_usd": 100.0, "ask_usd": 110.0, "mark_iv": 55.0, "open_interest": 1000.0,
        "underlying_price": 68_000.0, "volume_24h": 250.0,
    }])
    trades = pd.DataFrame([
        {
            "exchange": "deribit", "instrument": "BTC-26MAR27-70000-C", "underlying": "BTC",
            "timestamp": alert_time, "price": 105.0, "price_usd": 105.0,
            "size": 2.0, "side": "ASK", "premium_usd": 210.0,
        },
        {
            "exchange": "deribit", "instrument": "BTC-26MAR27-70000-C", "underlying": "BTC",
            "timestamp": alert_time + pd.Timedelta(10, unit="s"), "price": 99.0, "price_usd": 99.0,
            "size": 3.0, "side": "BID", "premium_usd": 297.0,
        },
    ])
    alerts = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26MAR27-70000-C", "underlying": "BTC",
        "timestamp": alert_time, "side": "ASK", "count": 3, "premium_usd": 1_200.0, "rule": "RepeatedHits",
    }])
    snapshot = MarketSnapshot(chain=chain, scope="RAW · MULTI-TICKER", exchanges=("deribit",))

    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (snapshot, trades))
    monkeypatch.setattr(api, "repeated_hits", lambda _: alerts)

    response = api.flow_alerts("ALL", None)
    row = response["alerts"][0]

    assert row["price_usd"] == 105.0
    assert row["ask_volume"] == 2.0
    assert row["bid_volume"] == 3.0
    assert row["ask_premium_usd"] == 210.0
    assert row["bid_premium_usd"] == 297.0


def test_live_flow_cursor_paginates_stably_without_overlap() -> None:
    trades = pd.DataFrame([
        {"event_id": "a", "timestamp": "2026-08-10T01:20:16Z", "size": 1.0},
        {"event_id": "b", "timestamp": "2026-08-10T01:20:16Z", "size": 1.0},
        {"event_id": "c", "timestamp": "2026-08-10T01:20:16Z", "size": 1.0},
        {"event_id": "d", "timestamp": "2026-08-10T01:20:15Z", "size": 1.0},
    ])
    ordered = trades.copy()
    ordered["_timestamp_ns"] = api._timestamp_ns_series(ordered)
    ordered = ordered.sort_values(["_timestamp_ns", "event_id"], ascending=[False, True], kind="mergesort")

    first_page = ordered.head(2)
    cursor = api._flow_cursor_value(first_page.iloc[-1])
    second_page = api._apply_flow_cursor(ordered, cursor).head(2)

    assert first_page["event_id"].tolist() == ["a", "b"]
    assert second_page["event_id"].tolist() == ["c", "d"]
    assert set(first_page["event_id"]).isdisjoint(second_page["event_id"])


def test_live_flow_route_uses_complete_retained_window(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    chain = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "expiry": "2026-09-26",
        "strike": 80_000.0,
        "option_type": "C",
    }])
    trades = pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "BTC-26SEP26-80000-C",
            "underlying": "BTC",
            "timestamp": now.isoformat(),
            "event_id": "event-new",
            "trade_id": "trade-new",
            "price": .001,
            "price_currency": "UNDERLYING",
            "underlying_price": 100_000.,
            "spot_source": "trade_payload",
            "spot_observed_at": now.isoformat(),
            "contract_multiplier": 1.,
            "size": 1.0,
            "side": "ASK",
            "premium_usd": 100.0,
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-26SEP26-80000-C",
            "underlying": "BTC",
            "timestamp": (now - pd.Timedelta(1, unit="s")).isoformat(),
            "event_id": "event-old",
            "trade_id": "trade-old",
            "price": .0009,
            "price_currency": "UNDERLYING",
            "underlying_price": 100_000.,
            "spot_source": "trade_payload",
            "spot_observed_at": (now - pd.Timedelta(1, unit="s")).isoformat(),
            "contract_multiplier": 1.,
            "size": 2.0,
            "side": "BID",
            "premium_usd": 180.0,
        },
    ])
    trades.attrs.update({
        "window_complete": True,
        "partitions_read": 3,
        "read_errors": (),
    })
    snapshot = MarketSnapshot(chain=chain, scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())
    calls: list[tuple[str, tuple[str, ...], int]] = []

    def complete(symbol: str, venues: list[str], _session: str, since: int) -> tuple[MarketSnapshot, pd.DataFrame]:
        calls.append((symbol, tuple(venues), since))
        return snapshot, trades

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "load_complete_flow_snapshot", complete)
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "completeness_status",
        lambda: {"state": "COMPLETE", "dropped_rows": 0},
    )
    monkeypatch.setattr(
        api,
        "load_flow_snapshot",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("truncated hot path used")),
    )
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view(symbol="BTC", days=1, limit=1, cursor=None, x_terminal_session=None, venues=None)

    assert calls and calls[0][0] == "BTC"
    assert response["summary"]["prints"] == 2
    assert response["summary"]["premium_usd"] == 280.0
    assert response["returned_count"] == 1
    assert response["has_more"] is True
    assert response["window"]["complete"] is True
    assert response["window"]["page_complete"] is False
    assert response["window"]["partitions_read"] == 3
    assert response["window"]["collection"]["state"] == "COMPLETE"


def test_live_flow_route_returns_partial_hot_tape_when_complete_window_is_slow(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    chain = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "expiry": "2026-09-26",
        "strike": 80_000.0,
        "option_type": "C",
        "timestamp": now.isoformat(),
    }])
    hot = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "event_id": "hot-event",
        "trade_id": "hot-trade",
        "price": 100.0,
        "size": 1.0,
        "side": "ASK",
        "premium_usd": 100.0,
    }])

    observed_timeouts: list[float | None] = []

    class PendingFuture:
        def result(self, timeout=None):
            observed_timeouts.append(timeout)
            raise api.FutureTimeout()

        def add_done_callback(self, _callback):
            return None

    class Repository:
        def latest_frame(self, _layer: str, _exchange: str, dataset: str) -> pd.DataFrame:
            return chain.copy() if dataset == "market_option_chain_raw" else pd.DataFrame()

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_submit_flow_window_task", lambda *_args: PendingFuture())
    monkeypatch.setattr(api, "MarketRepository", Repository)
    monkeypatch.setattr(api, "cached_market_trades", lambda _symbol, _venues: hot.copy())
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "completeness_status",
        lambda: {"state": "COMPLETE", "dropped_rows": 0},
    )
    with api._view_cache_guard:
        api._view_cache.clear()
    with api._flow_window_cache_guard:
        api._flow_window_cache.clear()
        api._flow_window_inflight.clear()

    try:
        response = api.live_flow_view(symbol="BTC", days=1, limit=50, cursor=None, x_terminal_session=None, venues=None)
    finally:
        with api._flow_window_cache_guard:
            api._flow_window_cache.clear()
            api._flow_window_inflight.clear()

    assert response["returned_count"] == 1
    assert response["summary"]["prints"] == 1
    assert response["window"]["complete"] is False
    assert response["window"]["completeness_scope"] == "hot_tape_partial_fallback"
    assert response["window"]["read_errors"] == ["complete_flow_snapshot_pending"]
    assert observed_timeouts == [api._FLOW_WINDOW_SYNC_BUDGET_SECONDS]
    assert api._FLOW_WINDOW_SYNC_BUDGET_SECONDS <= 1.5
    assert response["meta"]["data_state"] == "PARTIAL"
    assert response["meta"]["data_state"] != "READY"
    assert response["meta"]["completeness"]["complete"] is False
    assert response["meta"]["completeness"]["received"] == 1
    assert response["meta"]["sources"]["requested"] == ["deribit"]
    assert response["meta"]["sources"]["failed"] == []  # history loading is not a failed venue
    assert "complete_flow_snapshot_pending" in response["meta"]["missing_reasons"]


def test_live_flow_cold_fallback_keeps_retained_trades_when_hot_tape_is_nonempty(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    chain = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26SEP27-80000-C", "underlying": "BTC",
        "expiry": "2027-09-26", "timestamp": now.isoformat(),
    }])
    retained = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26SEP27-80000-C", "underlying": "BTC",
        "timestamp": (now - pd.Timedelta(1, unit="min")).isoformat(), "trade_id": "retained",
        "price": 100.0, "size": 1.0, "premium_usd": 100.0,
    }])
    hot = retained.assign(timestamp=now.isoformat(), trade_id="hot", premium_usd=None)

    class Repository:
        def latest_frame(self, _layer, _exchange, dataset):
            return chain.copy() if dataset == "market_option_chain_raw" else retained.copy()

    monkeypatch.setattr(api, "MarketRepository", Repository)
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: hot.copy())

    _, trades = api._hot_live_flow_window(
        "BTC", ["deribit"], int((now - pd.Timedelta(1, unit="D")).timestamp() * 1000)
    )

    assert set(trades["trade_id"]) == {"retained", "hot"}
    assert trades.loc[trades["trade_id"].eq("retained"), "premium_usd"].item() == 100.0
    assert trades.attrs["window_complete"] is False


def test_live_flow_uses_newly_published_chain_before_window_cache_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    old = MarketSnapshot(pd.DataFrame({"instrument": ["old"]}), "RAW", ("deribit",), published_at="2026-09-19T16:00:00Z")
    current = MarketSnapshot(pd.DataFrame({"instrument": ["current"]}), "RAW", ("deribit",), published_at="2026-09-19T16:01:00Z")
    trades = pd.DataFrame({"instrument": ["current"]})
    trades.attrs["window_complete"] = False
    monkeypatch.setattr(api, "cached_market_raw_chain", lambda _venues: current)
    monkeypatch.setattr(api, "flow_enrichment_chain", lambda chain, _venues, _trades: chain)
    monkeypatch.setattr(api, "enrich_flow_trades", lambda rows, chain, **_: rows.assign(matched=chain.iloc[0]["instrument"]))

    selected, enriched = api._enriched_flow_window(old, trades, ["deribit"])

    assert selected is current
    assert enriched["matched"].tolist() == ["current"]
    assert enriched.attrs["window_complete"] is False


def test_live_flow_summary_keeps_all_missing_sums_unavailable(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    trades = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "event_id": "missing-event",
        "trade_id": "missing-trade",
        "price": 100.0,
        "size": None,
        "premium_usd": None,
        "side": "ASK",
    }])
    trades.attrs.update({"window_complete": True, "partitions_read": 1, "read_errors": ()})
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE", "dropped_rows": 0})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view(symbol="BTC", days=1, limit=50, cursor=None, x_terminal_session=None, venues=None)

    assert response["summary"]["prints"] == 1
    assert response["summary"]["size"] is None
    assert response["summary"]["size_state"] == "UNAVAILABLE"
    assert response["summary"]["size_measured"] == 0
    assert response["summary"]["size_missing"] == 1
    assert response["summary"]["premium_usd"] is None
    assert response["summary"]["premium_usd_state"] == "UNAVAILABLE"
    assert response["summary"]["premium_usd_missing"] == 1
    assert response["field_coverage"]["premium_usd"] == {"total": 1, "missing": 1}
    assert "trade_fields_incomplete" in response["meta"]["missing_reasons"]


def test_live_flow_summary_marks_absent_columns_unavailable_for_non_empty_window(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    trades = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "event_id": "absent-event",
        "trade_id": "absent-trade",
        "price": 100.0,
        "side": "ASK",
    }])
    trades.attrs.update({"window_complete": True, "partitions_read": 1, "read_errors": ()})
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE", "dropped_rows": 0})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view(symbol="BTC", days=1, limit=50, cursor=None, x_terminal_session=None, venues=None)

    assert response["summary"]["prints"] == 1
    assert response["summary"]["size"] is None
    assert response["summary"]["size_state"] == "UNAVAILABLE"
    assert response["summary"]["size_measured"] == 0
    assert response["summary"]["size_missing"] == 1
    assert response["summary"]["size_total"] == 1
    assert response["summary"]["premium_usd"] is None
    assert response["summary"]["premium_usd_state"] == "UNAVAILABLE"
    assert response["summary"]["premium_usd_measured"] == 0
    assert response["summary"]["premium_usd_missing"] == 1
    assert response["summary"]["premium_usd_total"] == 1


def test_live_flow_summary_marks_mixed_sums_partial(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    trades = pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "BTC-26SEP26-80000-C",
            "underlying": "BTC",
            "timestamp": now.isoformat(),
            "event_id": "measured-event",
            "trade_id": "measured-trade",
            "price": 100.0,
            "size": 2.0,
            "premium_usd": 200.0,
            "side": "ASK",
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-26SEP26-80000-C",
            "underlying": "BTC",
            "timestamp": (now - pd.Timedelta(1, unit="s")).isoformat(),
            "event_id": "missing-event",
            "trade_id": "missing-trade",
            "price": 90.0,
            "size": None,
            "premium_usd": None,
            "side": "BID",
        },
    ])
    trades.attrs.update({"window_complete": True, "partitions_read": 1, "read_errors": ()})
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE", "dropped_rows": 0})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view(symbol="BTC", days=1, limit=50, cursor=None, x_terminal_session=None, venues=None)

    assert response["summary"]["prints"] == 2
    assert response["summary"]["size"] == 2.0
    assert response["summary"]["size_state"] == "PARTIAL"
    assert response["summary"]["size_measured"] == 1
    assert response["summary"]["size_missing"] == 1
    assert response["summary"]["premium_usd"] == 200.0
    assert response["summary"]["premium_usd_state"] == "PARTIAL"
    assert response["summary"]["premium_usd_measured"] == 1
    assert response["summary"]["premium_usd_missing"] == 1


def test_option_volume_history_exposes_factual_bucket_states(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC").floor("5min")
    trades = pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "BTC-C",
            "underlying": "BTC",
            "timestamp": now.isoformat(),
            "option_type": "CALL",
            "size": 2.0,
            "premium_usd": 20.0,
            "side": "ASK",
            "underlying_price": 100.0,
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-UNKNOWN",
            "underlying": "BTC",
            "timestamp": (now + pd.Timedelta(1, unit="m")).isoformat(),
            "option_type": "STRADDLE",
            "size": 5.0,
            "volume_underlying": 99.0,
            "premium_usd": 50.0,
            "premium_notional_usd": 1234.0,
            "side": "",
            "underlying_price": 110.0,
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-P",
            "underlying": "BTC",
            "timestamp": (now + pd.Timedelta(5, unit="m")).isoformat(),
            "option_type": "P",
            "size": 0.0,
            "premium_usd": 0.0,
            "side": "MID",
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-P-BAD",
            "underlying": "BTC",
            "timestamp": (now + pd.Timedelta(6, unit="m")).isoformat(),
            "option_type": "PUT",
            "size": -3.0,
            "premium_usd": -30.0,
            "side": "BID",
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-C-NO-SIZE",
            "underlying": "BTC",
            "timestamp": (now + pd.Timedelta(10, unit="m")).isoformat(),
            "option_type": "C",
            "volume_underlying": 100.0,
            "premium_notional_usd": 2_000.0,
            "side": "BUY",
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-C-BAD-TIME",
            "underlying": "BTC",
            "timestamp": "not-a-time",
            "option_type": "C",
            "size": 10.0,
            "premium_usd": 100.0,
            "side": "ASK",
        },
    ])
    trades.attrs.update({"window_complete": True, "partitions_read": 1, "read_errors": ()})
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE", "dropped_rows": 0})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.option_volume_history_view(symbol="BTC", days=1, interval_minutes=5, x_terminal_session=None, venues=None)

    assert response["meta"]["missing_reasons"] == ["invalid_timestamp"]
    assert response["meta"]["completeness"]["received"] == 3
    assert response["window"]["complete"] is False
    assert response["window"]["collection"]["state"] == "COMPLETE"
    assert response["window"]["missing_reasons"] == ["invalid_timestamp"]
    assert response["window"]["print_count"] == 5
    assert response["window"]["bucket_count"] == 3
    first, second, third = response["records"]
    assert first["prints"] == 2
    assert first["call_volume"] == 2.0
    assert first["call_volume_state"] == "PARTIAL"
    assert first["call_volume_missing"] == 1
    assert first["put_volume"] is None
    assert first["put_volume_state"] == "UNAVAILABLE"
    assert first["net_premium_usd"] == 20.0
    assert first["net_premium"] == 20.0
    assert first["net_premium_usd_state"] == "PARTIAL"
    assert first["net_premium_usd_missing"] == 1
    assert first["call_net_premium_usd"] == 20.0
    assert first["call_net_premium_usd_state"] == "PARTIAL"
    assert first["put_net_premium_usd"] is None
    assert first["put_net_premium_usd_state"] == "UNAVAILABLE"
    assert first["underlying_price"] == 105.0

    assert second["prints"] == 2
    assert second["call_volume"] == 0.0
    assert second["call_volume_state"] == "KNOWN_EMPTY"
    assert second["put_volume"] == 0.0
    assert second["put_volume_state"] == "PARTIAL"
    assert second["put_volume_missing"] == 1
    assert second["net_premium_usd"] == 0.0
    assert second["net_premium_usd_state"] == "PARTIAL"
    assert second["call_net_premium_usd"] == 0.0
    assert second["call_net_premium_usd_state"] == "KNOWN_EMPTY"
    assert second["put_net_premium_usd"] == 0.0
    assert second["put_net_premium_usd_state"] == "PARTIAL"

    assert third["call_volume"] is None
    assert third["call_volume_state"] == "UNAVAILABLE"
    assert third["call_volume_missing"] == 1
    assert third["net_premium_usd"] is None
    assert third["net_premium_usd_state"] == "UNAVAILABLE"
    assert third["call_net_premium_usd"] is None
    assert third["call_net_premium_usd_state"] == "UNAVAILABLE"


def test_option_volume_history_empty_window_is_known_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC").floor("5min")
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())
    trades = pd.DataFrame(columns=["timestamp", "underlying", "option_type", "size", "premium_usd", "side"])
    trades.attrs.update({"window_complete": True, "partitions_read": 1, "read_errors": ()})

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE", "dropped_rows": 0})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.option_volume_history_view(symbol="BTC", days=1, interval_minutes=5, x_terminal_session=None, venues=None)

    assert response["records"] == []
    assert response["meta"]["completeness"]["complete"] is True
    assert response["meta"]["completeness"]["received"] == 0
    assert response["window"]["print_count"] == 0
    assert response["window"]["bucket_count"] == 0


def test_option_volume_history_missing_size_column_is_unavailable_not_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC").floor("5min")
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())
    trades = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "option_type": "C",
        "volume_underlying": 100.0,
        "volume_24h": 200.0,
        "volume": 300.0,
        "premium_usd": 10.0,
        "side": "ASK",
    }])
    trades.attrs.update({"window_complete": True, "partitions_read": 1, "read_errors": ()})

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE", "dropped_rows": 0})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.option_volume_history_view(symbol="BTC", days=1, interval_minutes=5, x_terminal_session=None, venues=None)

    row = response["records"][0]
    assert row["call_volume"] is None
    assert row["call_volume_state"] == "UNAVAILABLE"
    assert row["call_volume_missing"] == 1
    assert row["net_premium_usd"] == 10.0
    assert response["meta"]["completeness"]["received"] == 1
    assert response["window"]["print_count"] == 1


def test_option_volume_history_empty_incomplete_window_is_not_known_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC").floor("5min")
    snapshot = MarketSnapshot(chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat())
    trades = pd.DataFrame(columns=["timestamp", "underlying", "option_type", "premium_usd", "side"])
    trades.attrs.update({
        "window_complete": False,
        "partitions_read": 0,
        "read_errors": ("journal_timeout", "journal_timeout", "incomplete_collection"),
        "completeness_scope": "retained_event_journal_plus_hot_tape",
    })

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "INCOMPLETE", "dropped_rows": 2})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.option_volume_history_view(symbol="BTC", days=1, interval_minutes=5, x_terminal_session=None, venues=None)

    assert response["records"] == []
    assert response["window"]["complete"] is False
    assert response["window"]["read_errors"] == ["journal_timeout", "journal_timeout", "incomplete_collection"]
    assert response["window"]["missing_reasons"] == ["journal_timeout", "incomplete_collection"]
    assert response["window"]["collection"]["state"] == "INCOMPLETE"
    assert response["meta"]["data_state"] == "PARTIAL"
    assert response["meta"]["missing_reasons"] == ["journal_timeout", "incomplete_collection"]


def test_interval_flow_route_marks_partial_window_meta_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    chain = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "open_interest": 10.0,
        "volume_24h": 20.0,
    }])
    trades = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "price": 100.0,
        "size": 1.0,
        "side": "ASK",
        "premium_usd": 100.0,
    }])
    trades.attrs.update({
        "window_complete": False,
        "read_errors": ("complete_flow_snapshot_pending",),
        "completeness_scope": "hot_tape_partial_fallback",
    })
    snapshot = MarketSnapshot(
        chain=chain,
        scope="RAW MULTI-TICKER HOT TAPE PARTIAL",
        exchanges=("deribit",),
        failures=("complete_flow_snapshot_pending",),
        state=api.DataState.PARTIAL_HISTORY,
        updated_at=now.isoformat(),
    )

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))

    response = api.interval_flow_view(symbol="BTC", hours=1, limit=50, x_terminal_session=None, venues=None)

    assert response["meta"]["data_state"] == "PARTIAL"
    assert response["meta"]["data_state"] != "READY"
    assert response["meta"]["completeness"]["complete"] is False
    assert response["meta"]["sources"]["requested"] == ["deribit"]
    assert response["meta"]["sources"]["failed"] == []  # partial history remains explicit above
    assert response["rows"][0]["interval_vol_oi"] == 0.1
    assert response["rows"][0]["total_vol_oi"] == 2.0
    assert response["rows"][0]["interval_vol_oi_basis"] == "native_interval_volume_per_native_open_interest"
    assert response["rows"][0]["total_vol_oi_basis"] == "native_volume_24h_per_native_open_interest"


def test_interval_flow_ratios_use_matching_units(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    chain = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "open_interest": 2.0,
        "volume_24h": 4.0,
        "open_interest_underlying": 200.0,
        "volume_underlying": 400.0,
    }])
    trades = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "size": 1.0,
        "side": "ASK",
        "premium_usd": 100.0,
    }])
    trades.attrs.update({"window_complete": True})
    snapshot = MarketSnapshot(chain=chain, scope="RAW MULTI-TICKER", exchanges=("deribit",), updated_at=now.isoformat())

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))

    response = api.interval_flow_view(symbol="BTC", hours=1, limit=50, x_terminal_session=None, venues=None)
    row = response["rows"][0]

    assert row["total_vol_oi"] == 2.0
    assert row["total_vol_oi_basis"] == "underlying_volume_per_underlying_open_interest"
    assert row["interval_vol_oi"] == 0.5
    assert row["interval_vol_oi_basis"] == "native_interval_volume_per_native_open_interest"


def test_interval_flow_missing_ratio_columns_returns_null_without_500(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    chain = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
    }])
    trades = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-26SEP26-80000-C",
        "underlying": "BTC",
        "timestamp": now.isoformat(),
        "size": 1.0,
        "side": "ASK",
        "premium_usd": 100.0,
    }])
    trades.attrs.update({"window_complete": True})
    snapshot = MarketSnapshot(chain=chain, scope="RAW MULTI-TICKER", exchanges=("deribit",), updated_at=now.isoformat())

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))

    response = api.interval_flow_view(symbol="BTC", hours=1, limit=50, x_terminal_session=None, venues=None)
    row = response["rows"][0]

    assert row["total_vol_oi"] is None
    assert row["total_vol_oi_basis"] is None
    assert row["interval_vol_oi"] is None
    assert row["interval_vol_oi_basis"] is None


def test_flow_window_background_scan_uses_daemon_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    from threading import current_thread

    observed: list[bool] = []
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))

    def complete(*_args):
        observed.append(current_thread().daemon)
        return snapshot, pd.DataFrame()

    monkeypatch.setattr(api, "load_complete_flow_snapshot", complete)
    with api._flow_window_cache_guard:
        api._flow_window_inflight.clear()
        api._flow_window_cache.clear()

    future = api._flow_window_future("daemon-contract", "BTC", ["deribit"], "test", 0)

    assert future.result(timeout=2)[0] is snapshot
    assert observed == [True]


@pytest.mark.parametrize("with_cursor", [False, True])
@pytest.mark.parametrize("index_kind", ["range", "offset", "duplicate"])
def test_live_flow_releases_full_window_before_enriching_page(monkeypatch, with_cursor, index_kind, synchronous_live_flow):
    import weakref

    now = pd.Timestamp.now(tz="UTC").floor("min")
    source = pd.DataFrame({
        "exchange": ["deribit"] * 60, "underlying": ["BTC"] * 60,
        "instrument": ["BTC-30OCT26-80000-C"] * 60,
        "timestamp": [(now - pd.Timedelta(60 - i, unit="s")).isoformat() for i in range(60)],
        "trade_id": [str(i) for i in range(60)], "event_id": [f"event-{i:03}" for i in range(60)],
        "price": [100.] * 60, "size": [1.] * 60,
        "premium_usd": [None] + [100.] * 59,
    })
    source.attrs.update({"window_complete": True, "partitions_read": 2})
    if index_kind == "offset":
        source.index = range(100, 160)
    elif index_kind == "duplicate":
        source.index = [1] * len(source)
    before = source.copy()
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",), updated_at=now.isoformat())
    retained = []
    identity = api.with_trade_event_ids
    metadata = api._flow_underlying_metadata
    apply_cursor = api._apply_flow_cursor
    attach = api.attach_observed_side_volumes
    copy_frame = pd.DataFrame.copy
    shaping = False

    def copy_without_full_window(frame, *args, **kwargs):
        assert not (shaping and len(frame) > 50 and len(frame.columns) >= len(source.columns)), (
            "cursor/totals shaping copies the entire wide journal"
        )
        return copy_frame(frame, *args, **kwargs)

    def load_window(*_):
        nonlocal shaping
        result = source.copy()
        retained.append(weakref.ref(result))
        shaping = True
        return snapshot, result

    def describe(frame):
        retained.append(weakref.ref(frame))
        return metadata(frame)

    def paginate(frame, cursor):
        result = apply_cursor(frame, cursor)
        retained.extend((weakref.ref(frame), weakref.ref(result)))
        return result

    def enrich_page(frame):
        assert retained and all(reference() is None for reference in retained), (
            "consumed full-window frames still retained during page enrichment"
        )
        return attach(frame)

    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", load_window)
    monkeypatch.setattr(api, "_view_cache", {})
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE"})
    monkeypatch.setattr(api, "_flow_underlying_metadata", describe)
    monkeypatch.setattr(api, "_apply_flow_cursor", paginate)
    monkeypatch.setattr(api, "attach_observed_side_volumes", enrich_page)
    cursor = api._flow_cursor_value({
        "_timestamp_ns": pd.Timestamp(source.iloc[49]["timestamp"]).value,
        "event_id": identity(source).iloc[49]["event_id"],
    }) if with_cursor else None
    monkeypatch.setattr(pd.DataFrame, "copy", copy_without_full_window)
    result = api.live_flow_view("BTC", 1, 50, cursor, None, None)

    assert result["summary"]["prints"] == 60
    assert result["summary"]["size"] == 60.
    assert result["summary"]["premium_usd"] == 5900.
    assert result["summary"]["premium_usd_missing"] == 1
    assert result["underlying_counts"] == {"BTC": 60}
    assert result["window"]["complete"] is True
    assert result["window"]["partitions_read"] == 2
    expected_ids = list(range(48, -1, -1)) if with_cursor else list(range(59, 9, -1))
    assert [row["trade_id"] for row in result["trades"]] == [str(i) for i in expected_ids]
    assert result["has_more"] is not with_cursor
    assert bool(result["next_cursor"]) is not with_cursor
    assert source.columns.tolist()[-1] == "premium_usd"
    shaping = False
    pd.testing.assert_frame_equal(source, before, check_exact=True)


def test_retained_flow_scans_are_serial_and_queued_scan_can_be_cancelled(monkeypatch):
    from threading import Event, Semaphore

    entered, release, second_entered = Event(), Event(), Event()
    calls = []

    def scan(symbol, *_):
        calls.append(symbol)
        if symbol == "BTC":
            entered.set()
            assert release.wait(3)
        else:
            second_entered.set()
        return None, pd.DataFrame()

    monkeypatch.setattr(api, "_FLOW_WINDOW_SCAN_SLOTS", Semaphore(1), raising=False)
    monkeypatch.setattr(api, "load_complete_flow_snapshot", scan)
    first = api._submit_flow_window_task("BTC", [], "test", 0)
    assert entered.wait(1)
    second = api._submit_flow_window_task("ETH", [], "test", 0)
    try:
        assert not second_entered.wait(.1), "Retained scans overlap and multiply journal allocations"
        assert second.cancel(), "A queued scan must remain cancellable during shutdown"
    finally:
        release.set()
        first.result(timeout=3)
    assert calls == ["BTC"]


@pytest.mark.parametrize("refresh_enrichment", [False, True])
def test_api_flow_window_reuses_one_owned_publication_without_rescanning(monkeypatch, refresh_enrichment):
    from concurrent.futures import Future

    now = pd.Timestamp.now(tz="UTC")
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",), updated_at=now.isoformat())
    trades = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "underlying": "BTC",
        "timestamp": now.isoformat(), "trade_id": "one", "price": 75., "size": 1.,
    }])
    trades.attrs.update({"window_complete": True, "read_errors": (), "partitions_read": 2})
    scans, publications = [], []
    put = api._flow_window_cache_put

    def publish(*args):
        publications.append(args[0])
        return put(*args)

    def scan(*args):
        scans.append(args)
        future = Future()
        future.set_result((snapshot, trades))
        return future

    monkeypatch.setattr(api, "_flow_window_cache", {})
    monkeypatch.setattr(api, "_flow_window_inflight", {})
    monkeypatch.setattr(api, "_submit_flow_window_task", scan)
    monkeypatch.setattr(api, "_flow_window_cache_put", publish)
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: pd.DataFrame())
    # Real enrichment owns its result; this stand-in must preserve that boundary.
    monkeypatch.setattr(api, "_enriched_flow_window", lambda snapshot, frame, _venues, *, copy=True: (snapshot, frame.copy() if copy else frame))
    since = int((now - pd.Timedelta(1, unit="D")).timestamp() * 1000)
    returned, first = api._load_live_flow_window("BTC", ["deribit"], "test", 1, since, refresh_enrichment)
    assert returned is snapshot
    first.loc[0, "price"] = 999.
    for _ in range(2):
        returned, reused = api._load_live_flow_window("BTC", ["deribit"], "test", 1, since, refresh_enrichment)
        assert returned is snapshot
        assert reused.price.tolist() == [75.]
        assert reused.attrs == {"window_complete": True, "read_errors": (), "partitions_read": 2}
    assert len(scans) == len(api._flow_window_cache) == 1
    assert len(publications) == 1, "The reader republishes the same complete journal already published by its callback"
    assert not api._flow_window_inflight


@pytest.mark.parametrize("delivery", ["cache", "scan", "pending"])
def test_flow_chart_projection_owns_only_requested_existing_columns(monkeypatch, delivery):
    from concurrent.futures import Future

    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    journal = pd.DataFrame({"size": [2.], "price": [75.], "unused_contract_payload": ["retained"]})
    journal.attrs.update(window_complete=True, partitions_read=3, read_errors=())
    future = Future()
    if delivery != "pending":
        future.set_result((snapshot, journal))
    monkeypatch.setattr(api, "_flow_window_cache_get", lambda _: (snapshot, journal, False) if delivery == "cache" else None)
    monkeypatch.setattr(api, "_flow_window_future", lambda *_: future)
    monkeypatch.setattr(api, "_FLOW_WINDOW_SYNC_BUDGET_SECONDS", 0)
    monkeypatch.setattr(api, "_hot_live_flow_window", lambda *_: (snapshot, journal.copy()))
    monkeypatch.setattr(api, "_enriched_flow_window", lambda snap, frame, _, **_kwargs: (snap, frame))

    returned, projected = api._load_live_flow_window("BTC", ["deribit"], "isolated", 7, 0, False, ("size", "missing"))

    assert returned is snapshot
    assert projected.columns.tolist() == ["size"], "Missing inputs must not be fabricated by a projection"
    assert projected.attrs == journal.attrs
    projected.loc[0, "size"] = 999.
    assert journal["size"].tolist() == [2.], "Chart responses must never mutate the published journal"


def test_volume_buckets_do_not_group_unused_contract_columns(monkeypatch):
    frame = pd.DataFrame({"option_type": ["C", "P"], "size": [2., 3.],
                          "premium_usd": [20., 30.], "side": ["BUY", "SELL"],
                          "underlying_price": [100., 110.], "unused_contract_payload": ["large", "large"]})
    timestamps = pd.Series(pd.to_datetime(["2026-10-01T12:00Z", "2026-10-01T12:01Z"]))
    metric = api._option_bucket_metric

    def measured(rows, **kwargs):
        assert "unused_contract_payload" not in rows, "Each bucket copies unrelated contract fields"
        return metric(rows, **kwargs)

    monkeypatch.setattr(api, "_option_bucket_metric", measured)
    result = api._option_volume_history_records(frame, timestamps, 5)

    assert result["prints"].tolist() == [2]
    assert result["call_volume"].tolist() == [2.]
    assert result["put_volume"].tolist() == [3.]
    assert result["net_premium_usd"].tolist() == [-10.]
    assert result["underlying_price"].tolist() == [105.]
    assert frame["unused_contract_payload"].tolist() == ["large", "large"]
    assert "_bucket" not in frame


def test_flow_publication_keeps_inflight_until_immutable_cache_ready(monkeypatch):
    from concurrent.futures import Future

    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    trades = pd.DataFrame({"price": [75.], "size": [1.]})
    pending = Future()
    scans, waiting = [], []
    put = api._flow_window_cache_put

    def scan(*args):
        scans.append(args)
        return pending if len(scans) == 1 else Future()

    def publish(key, snapshot, frame):
        # A second reader arrives before the expensive immutable copy is ready.
        waiting.append(api._flow_window_future(key, "BTC", ["deribit"], "test", 0))
        return put(key, snapshot, frame)

    monkeypatch.setattr(api, "_flow_window_cache", {})
    monkeypatch.setattr(api, "_flow_window_inflight", {})
    monkeypatch.setattr(api, "_submit_flow_window_task", scan)
    monkeypatch.setattr(api, "_flow_window_cache_put", publish)
    publications = []
    monkeypatch.setattr(api, "_mark_read_model_publication", publications.append)

    first = api._flow_window_future("atomic-flow", "BTC", ["deribit"], "test", 0)
    pending.set_result((snapshot, trades))

    assert waiting == [first], "Publication exposes a cache/inflight gap and starts another full history scan"
    assert len(scans) == 1
    assert not api._flow_window_inflight
    assert publications == ["flow-history"]
    cached = api._flow_window_cache["atomic-flow"][2]
    assert cached is not trades
    trades.loc[0, "price"] = 99.
    assert cached.price.tolist() == [75.]


def test_obsolete_flow_worker_cannot_replace_a_newer_publication(monkeypatch):
    from concurrent.futures import Future

    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    current = pd.DataFrame({"price": [95.]})
    stale, replacement = Future(), Future()
    stale.set_result((snapshot, pd.DataFrame({"price": [75.]})))
    monkeypatch.setattr(api, "_flow_window_cache", {"same-scope": (api.time(), snapshot, current)})
    monkeypatch.setattr(api, "_flow_window_inflight", {"same-scope": replacement})
    publications = []
    monkeypatch.setattr(api, "_mark_read_model_publication", publications.append)

    api._flow_window_complete_loaded("same-scope", stale)

    assert api._flow_window_cache["same-scope"][2] is current
    assert api._flow_window_inflight["same-scope"] is replacement
    assert publications == []


@pytest.mark.parametrize("refresh_enrichment", [False, True])
def test_flow_reader_rechecks_publication_before_starting_a_scan(monkeypatch, refresh_enrichment):
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    trades = pd.DataFrame({"price": [75.], "size": [1.]})
    trades.attrs.update(window_complete=True, partitions_read=2)
    put = api._flow_window_cache_put
    monkeypatch.setattr(api, "_flow_window_cache", {})
    monkeypatch.setattr(api, "_flow_window_inflight", {})

    def cache_miss(key):
        # Publication happens after this reader observed a miss, before submission.
        put(key, snapshot, trades)
        return None

    monkeypatch.setattr(api, "_flow_window_cache_get", cache_miss)
    monkeypatch.setattr(api, "_submit_flow_window_task", lambda *_: pytest.fail(
        "A fresh publication already exists; starting another full scan is redundant"
    ))
    monkeypatch.setattr(api, "_enriched_flow_window", lambda snapshot, frame, _: (snapshot, frame.copy()))
    returned, result = api._load_live_flow_window("BTC", ["deribit"], "test", 1, 0, refresh_enrichment)

    assert returned is snapshot
    assert result.price.tolist() == [75.]
    assert result.attrs == trades.attrs
    result.loc[0, "price"] = 999.
    assert next(iter(api._flow_window_cache.values()))[2].price.tolist() == [75.]
    assert not api._flow_window_inflight


@pytest.mark.parametrize("failure", ["scan", "publication"])
def test_failed_flow_publication_preserves_previous_cache_and_releases_slot(monkeypatch, failure):
    from concurrent.futures import Future

    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    previous = pd.DataFrame({"price": [95.]})
    future = Future()
    if failure == "scan":
        future.set_exception(OSError("isolated journal read failed"))
    else:
        future.set_result((snapshot, pd.DataFrame({"price": [75.]})))

        def failed_copy(*_):
            raise OSError("isolated immutable publication failed")

        monkeypatch.setattr(api, "_flow_window_cache_put", failed_copy)
    monkeypatch.setattr(api, "_flow_window_cache", {"failed": (api.time(), snapshot, previous)})
    monkeypatch.setattr(api, "_flow_window_inflight", {"failed": future})
    publications = []
    monkeypatch.setattr(api, "_mark_read_model_publication", publications.append)

    if failure == "publication":
        with pytest.raises(OSError, match="immutable publication failed"):
            api._flow_window_complete_loaded("failed", future)
    else:
        api._flow_window_complete_loaded("failed", future)

    assert api._flow_window_cache["failed"][2] is previous
    assert not api._flow_window_inflight
    assert publications == []


@pytest.mark.parametrize("refresh_enrichment", [False, True])
def test_simultaneous_flow_readers_share_one_publication_and_owned_responses(monkeypatch, refresh_enrichment):
    from concurrent.futures import Future, ThreadPoolExecutor
    from threading import Barrier

    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    trades = pd.DataFrame({"price": [75.], "size": [1.]})
    trades.attrs.update(window_complete=True, partitions_read=2)
    pending, ready = Future(), Barrier(5)
    scans, publications = [], []
    future_for, put = api._flow_window_future, api._flow_window_cache_put

    def scan(*args):
        scans.append(args)
        return pending

    def wait_for_readers(*args):
        future = future_for(*args)
        ready.wait(timeout=5)
        return future

    def publish(*args):
        publications.append(args[0])
        return put(*args)

    monkeypatch.setattr(api, "_flow_window_cache", {})
    monkeypatch.setattr(api, "_flow_window_inflight", {})
    monkeypatch.setattr(api, "_submit_flow_window_task", scan)
    monkeypatch.setattr(api, "_flow_window_future", wait_for_readers)
    monkeypatch.setattr(api, "_flow_window_cache_put", publish)
    monkeypatch.setattr(api, "_enriched_flow_window", lambda snapshot, frame, _: (snapshot, frame.copy()))
    with ThreadPoolExecutor(max_workers=4) as readers:
        requests = [readers.submit(api._load_live_flow_window, "BTC", ["deribit"], "test", 1, 0,
                                   refresh_enrichment) for _ in range(4)]
        ready.wait(timeout=5)
        pending.set_result((snapshot, trades))
        responses = [request.result(timeout=5) for request in requests]

    assert len(scans) == len(publications) == 1
    assert not api._flow_window_inflight
    for returned, frame in responses:
        assert returned is snapshot
        assert frame.price.tolist() == [75.]
        assert frame.attrs == trades.attrs
        frame.loc[0, "price"] = 999.
    assert trades.price.tolist() == [75.]
    assert next(iter(api._flow_window_cache.values()))[2].price.tolist() == [75.]


@pytest.mark.parametrize("stale", [False, True])
@pytest.mark.parametrize("with_hot", [False, True])
def test_cached_flow_enrichment_reuses_only_the_owned_merged_journal(monkeypatch, stale, with_hot):
    retained = pd.DataFrame({"exchange": ["deribit"], "underlying": ["BTC"],
        "instrument": ["BTC-C"], "trade_id": ["old"], "price": [75.], "size": [1.],
        "received_timestamp": ["2026-10-03T08:00:01Z"]})
    retained.attrs.update(window_complete=True, read_errors=(), partitions_read=3)
    hot = retained.assign(trade_id="hot", price=80.) if with_hot else pd.DataFrame()
    before, hot_before = retained.copy(deep=True), hot.copy(deep=True)
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    key = api._view_identity("live-flow-window", "BTC", ["deribit"], 1)
    monkeypatch.setattr(api, "_flow_window_cache", {key: (
        api.time() - (api._FLOW_WINDOW_CACHE_SECONDS + 1 if stale else 0), snapshot, retained)})
    monkeypatch.setattr(api, "_flow_window_future", lambda *_: None)
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: hot)
    monkeypatch.setattr(api, "cached_market_raw_chain", lambda *_: None)
    monkeypatch.setattr(api, "flow_enrichment_chain", lambda chain, *_: chain)
    merge, copy_frame = api._merge_cached_flow_hot, pd.DataFrame.copy
    owned = None
    copies = []

    def merged(*args):
        nonlocal owned
        owned = merge(*args)
        return owned

    def tracked_copy(frame, *args, **kwargs):
        if frame is owned:
            copies.append(frame)
        return copy_frame(frame, *args, **kwargs)

    monkeypatch.setattr(api, "_merge_cached_flow_hot", merged)
    monkeypatch.setattr(pd.DataFrame, "copy", tracked_copy)
    returned, result = api._load_live_flow_window("BTC", ["deribit"], "test", 1, 0)
    assert copies == [], "The response already owns the merged journal; enrichment must not recopy it"
    assert result is owned and result is not retained
    assert returned is snapshot
    assert result.price.tolist() == ([75., 80.] if with_hot else [75.])
    assert result.attrs["window_complete"] is not stale
    result.loc[0, "price"] = 999.
    result.attrs["window_complete"] = "changed"
    pd.testing.assert_frame_equal(retained, before, check_exact=True)
    pd.testing.assert_frame_equal(hot, hot_before, check_exact=True)
    assert retained.attrs == before.attrs


@pytest.mark.parametrize("owned", [False, True])
def test_flow_enrichment_default_preserves_borrowed_publications(monkeypatch, owned):
    source = pd.DataFrame({"exchange": ["deribit"], "instrument": ["BTC-C"],
        "underlying": ["BTC"], "price": [75.], "size": [1.],
        "received_timestamp": ["2026-10-03T08:00:01Z"]})
    source.attrs.update(window_complete=True, partitions_read=3)
    before = source.copy(deep=True)
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",))
    monkeypatch.setattr(api, "cached_market_raw_chain", lambda *_: None)
    monkeypatch.setattr(api, "flow_enrichment_chain", lambda chain, *_: chain)
    kwargs = {"copy": False} if owned else {}
    returned, result = api._enriched_flow_window(snapshot, source, ["deribit"], **kwargs)
    assert returned is snapshot
    assert (result is source) is owned
    assert result.price.tolist() == [75.]
    assert result.attrs == before.attrs
    if not owned:
        pd.testing.assert_frame_equal(source, before, check_exact=True)
        result.loc[0, "price"] = 999.
        assert source.price.tolist() == [75.]


@pytest.mark.parametrize("stale", [False, True])
@pytest.mark.parametrize("with_hot", [False, True])
@pytest.mark.parametrize("refresh_enrichment", [False, True])
def test_cached_flow_copies_only_at_the_owned_response_boundary(monkeypatch, stale, with_hot, refresh_enrichment):
    now = pd.Timestamp.now(tz="UTC")
    retained = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "underlying": "BTC",
        "timestamp": now.isoformat(), "trade_id": "retained", "price": 75., "size": 1.,
    }])
    retained.attrs.update({"window_complete": True, "read_errors": ("venue_unavailable",), "partitions_read": 2})
    hot = retained.copy()
    hot.loc[0, "trade_id"] = "hot"
    hot.loc[0, "price"] = 80.
    before, hot_before = retained.copy(), hot.copy()
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",), updated_at=now.isoformat())
    key = api._view_identity("live-flow-window", "BTC", ["deribit"], 1)
    monkeypatch.setattr(api, "_flow_window_cache", {
        key: (api.time() - (api._FLOW_WINDOW_CACHE_SECONDS + 1 if stale else 0), snapshot, retained),
    })
    refreshes = []
    replacement = retained.copy()
    replacement.loc[0, "price"] = 95.

    def publish_refresh(*args):
        refreshes.append(args)
        api._flow_window_cache[key] = (api.time(), snapshot, replacement)

    monkeypatch.setattr(api, "_flow_window_future", publish_refresh)
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: hot if with_hot else pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_raw_chain", lambda *_: None)
    monkeypatch.setattr(api, "flow_enrichment_chain", lambda chain, *_: chain)
    copy_frame, enrich = pd.DataFrame.copy, api.enrich_flow_trades
    enriching = False
    owned = None
    cache_copies = 0

    def guarded_copy(frame, *args, **kwargs):
        nonlocal cache_copies
        if frame is retained and not enriching and kwargs.get("deep", True) is not None:
            cache_copies += 1
            assert not with_hot or not refresh_enrichment, "A concatenated response needs no extra cache copy"
        assert frame is not owned, "Freshness marking copies the already owned response"
        return copy_frame(frame, *args, **kwargs)

    def real_enrichment(frame, chain, **kwargs):
        nonlocal enriching, owned
        enriching = True
        try:
            owned = enrich(frame, chain, **kwargs)
            return owned
        finally:
            enriching = False

    monkeypatch.setattr(pd.DataFrame, "copy", guarded_copy)
    monkeypatch.setattr(api, "enrich_flow_trades", real_enrichment)
    returned, result = api._load_live_flow_window(
        "BTC", ["deribit"], "test", 1, 0, refresh_enrichment,
    )

    assert returned is snapshot
    assert cache_copies == (0 if refresh_enrichment and with_hot else 1)
    assert len(refreshes) == int(stale)
    assert result.trade_id.tolist() == (["retained", "hot"] if with_hot and refresh_enrichment else ["retained"])
    assert result.price.tolist() == ([75., 80.] if with_hot and refresh_enrichment else [75.])
    assert result.attrs["window_complete"] is not stale
    assert result.attrs["read_errors"] == (("venue_unavailable", "complete_flow_snapshot_refreshing") if stale else ("venue_unavailable",))
    assert result.attrs["partitions_read"] == 2
    if refresh_enrichment:
        assert result is owned
        assert result.price_usd.isna().all()  # No verified currency/conversion inputs.
    if stale:
        assert result.attrs["completeness_scope"] == "stale_retained_event_journal_plus_hot_tape"
    result.loc[0, "price"] = 999.
    result.attrs["window_complete"] = "changed"
    pd.testing.assert_frame_equal(retained, before, check_exact=True)
    pd.testing.assert_frame_equal(hot, hot_before, check_exact=True)
    assert retained.attrs == before.attrs
    assert api._flow_window_cache[key][2].price.tolist() == ([95.] if stale else [75.])


@pytest.mark.parametrize("duplicate_index", [False, True])
def test_hot_flow_merge_identifies_its_owned_journal_without_another_wide_copy(monkeypatch, duplicate_index):
    retained = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "trade_id": "old",
         "price": 75., "size": 1., "retained_only": "fact", "empty": None},
        {"exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "trade_id": "revised",
         "price": 80., "size": 2., "retained_only": "fact", "empty": None},
    ], index=[17, 17] if duplicate_index else [17, 23])
    hot = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-30OCT26-80000-C", "trade_id": "revised",
         "price": 85., "size": 3., "hot_only": "revision", "empty": None},
        {"exchange": "bybit", "instrument": "BTC-30OCT26-80000-C", "trade_id": "old",
         "price": 90., "size": 4., "hot_only": "new", "empty": None},
    ], index=[9, 9] if duplicate_index else [9, 14])
    retained.attrs = {"window_complete": True, "partitions_read": 3}
    hot.attrs = {"window_complete": False}
    retained_before, hot_before = retained.copy(), hot.copy()
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: hot)
    monkeypatch.setattr(api, "with_trade_event_ids", lambda *_: pytest.fail(
        "The concatenated journal is already owned; identifying it must not copy all columns again"
    ))

    merged = api._merge_cached_flow_hot(retained, "BTC", ["deribit", "bybit"])

    assert merged.trade_id.tolist() == ["old", "revised", "old"]
    assert merged.price.tolist() == [75., 85., 90.]
    assert merged.event_id.tolist() == [
        "deribit|BTC-30OCT26-80000-C|trade_id:old",
        "deribit|BTC-30OCT26-80000-C|trade_id:revised",
        "bybit|BTC-30OCT26-80000-C|trade_id:old",
    ]
    assert "empty" not in merged
    assert merged.index.equals(pd.RangeIndex(3))
    assert merged.attrs == retained.attrs
    merged.loc[0, "price"] = -1.
    pd.testing.assert_frame_equal(retained, retained_before, check_exact=True)
    pd.testing.assert_frame_equal(hot, hot_before, check_exact=True)


def test_api_ready_skips_redundant_persisted_market_warmup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        api,
        "_warm_persisted_market_views",
        lambda: pytest.fail("startup warmup must stay off the READY path"),
    )
    monkeypatch.setattr(api.METADATA, "initialize", lambda: None)
    monkeypatch.setattr(api.MARKET_COLLECTOR, "start", lambda: None)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "start", lambda: None)
    monkeypatch.setattr(api, "_shutdown_market_services", lambda: None)

    async def exercise() -> None:
        async with api.lifespan(None):
            pass

    asyncio.run(exercise())


def test_live_flow_large_requested_limit_is_returned_as_a_cursor_page(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    snapshot = MarketSnapshot(
        chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat()
    )
    trades = pd.DataFrame([
        {
            "exchange": "deribit", "instrument": f"BTC-26SEP26-{strike}-C", "underlying": "BTC",
            "timestamp": (now - pd.Timedelta(offset, unit="s")).isoformat(),
            "trade_id": f"trade-{offset}", "price": 100.0, "size": 1.0,
        }
        for offset, strike in enumerate((80_000, 81_000))
    ])
    trades.attrs.update({"window_complete": True, "read_errors": (), "partitions_read": 1})
    monkeypatch.setattr(api, "_LIVE_FLOW_PAGE_MAX", 1)
    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, trades))
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "completeness_status",
        lambda: {"state": "COMPLETE", "dropped_rows": 0},
    )
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view(
        symbol="BTC", days=1, limit=5_000, cursor=None,
        x_terminal_session=None, venues=None,
    )

    assert response["returned_count"] == 1
    assert response["has_more"] is True
    assert response["next_cursor"]
    assert response["window"]["requested_limit"] == 5_000
    assert response["window"]["page_limit"] == 1


def test_live_flow_page_budget_covers_market_tide_workspace() -> None:
    assert api._LIVE_FLOW_PAGE_MAX >= 8_000


def test_stale_complete_flow_window_is_served_with_hot_events_while_refresh_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    snapshot = MarketSnapshot(
        chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat()
    )
    retained = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26SEP26-80000-C", "underlying": "BTC",
        "timestamp": (now - pd.Timedelta(2, unit="min")).isoformat(), "event_id": "retained",
        "trade_id": "retained", "price": 90.0, "size": 1.0,
    }])
    retained.attrs.update({"window_complete": True, "read_errors": (), "partitions_read": 3})
    hot = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26SEP26-81000-C", "underlying": "BTC",
        "timestamp": now.isoformat(), "event_id": "hot", "trade_id": "hot",
        "price": 100.0, "size": 2.0,
    }])
    submitted: list[tuple[object, ...]] = []

    class PendingFuture:
        def add_done_callback(self, _callback):
            return None

    def submit(*args):
        submitted.append(args)
        return PendingFuture()

    venues = ["deribit"]
    key = api._view_identity("live-flow-window", "BTC", venues, 1)
    monkeypatch.setattr(api, "_submit_flow_window_task", submit)
    monkeypatch.setattr(api, "cached_market_trades", lambda _symbol, _venues: hot.copy())
    with api._flow_window_cache_guard:
        api._flow_window_cache[key] = (
            api.time() - api._FLOW_WINDOW_CACHE_SECONDS - 1,
            snapshot,
            retained,
        )
        api._flow_window_inflight.clear()
    try:
        loaded_snapshot, loaded = api._load_live_flow_window(
            "BTC", venues, "test", 1, int((now - pd.Timedelta(1, unit="D")).timestamp() * 1000)
        )
        _, historical = api._load_live_flow_window(
            "BTC", venues, "test", 1,
            int((now - pd.Timedelta(1, unit="D")).timestamp() * 1000), False,
        )
    finally:
        with api._flow_window_cache_guard:
            api._flow_window_cache.clear()
            api._flow_window_inflight.clear()

    assert loaded_snapshot is snapshot
    assert set(loaded["trade_id"]) == {"retained", "hot"}
    assert loaded.attrs["window_complete"] is False
    assert loaded.attrs["completeness_scope"] == "stale_retained_event_journal_plus_hot_tape"
    assert loaded.attrs["read_errors"] == ("complete_flow_snapshot_refreshing",)
    assert set(historical["trade_id"]) == {"retained"}
    assert submitted


def test_live_flow_route_marks_stale_complete_window_as_refreshing(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    snapshot = MarketSnapshot(
        chain=pd.DataFrame(), scope="RAW", exchanges=("deribit",), updated_at=now.isoformat()
    )
    retained = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26SEP26-80000-C", "underlying": "BTC",
        "timestamp": now.isoformat(), "event_id": "retained", "trade_id": "retained",
        "price": 90.0, "size": 1.0, "premium_usd": 90.0,
    }])
    retained.attrs.update({
        "window_complete": False,
        "read_errors": ("complete_flow_snapshot_refreshing",),
        "partitions_read": 3,
        "completeness_scope": "stale_retained_event_journal_plus_hot_tape",
    })

    monkeypatch.setattr(api, "_require_session", lambda _session: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, retained))
    monkeypatch.setattr(
        api.PUBLIC_OPTION_TRADE_HUB,
        "completeness_status",
        lambda: {"state": "COMPLETE", "dropped_rows": 0},
    )
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view(symbol="BTC", days=1, limit=50, cursor=None, x_terminal_session=None, venues=None)

    assert response["window"]["complete"] is False
    assert response["window"]["completeness_scope"] == "stale_retained_event_journal_plus_hot_tape"
    assert response["window"]["read_errors"] == ["complete_flow_snapshot_refreshing"]
    assert response["summary"]["prints"] == 1


def test_desktop_secret_guards_bootstrap_before_session_issuance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_DESKTOP_SECRET", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    rejected = client.get("/api/v1/bootstrap")
    accepted = client.get("/api/v1/bootstrap", headers={"X-OptionMesh-Desktop-Secret": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"})

    assert rejected.status_code == 401
    assert accepted.status_code == 200
    assert api._find_issued_session(accepted.json()["session_id"], refresh=False) == accepted.json()["session_id"]
    assert len(api._issued_sessions) == 1


def test_desktop_websocket_requires_launch_secret_before_accept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_DESKTOP_SECRET", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    session_id = _issued_session()

    class Socket:
        accepted = False
        headers = {"sec-websocket-protocol": ", ".join(_ws_protocols(session_id))}
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    socket = Socket()

    with pytest.raises(WebSocketException) as caught:
        asyncio.run(api.realtime_market_update_stream(socket))  # type: ignore[arg-type]

    assert caught.value.code == 1008
    assert "desktop" in str(caught.value.reason)
    assert socket.accepted is False


def test_desktop_websocket_accepts_secret_protocol_without_echoing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_DESKTOP_SECRET", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    session_id = _issued_session()
    monkeypatch.setattr(api, "_acquire_market_update_stream", lambda: (_ for _ in ()).throw(RuntimeError("stop after auth")))

    class Socket:
        accepted = False
        headers = {
            "sec-websocket-protocol": ", ".join([
                *_ws_protocols(session_id),
                "optionmesh.desktop.AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            ])
        }
        url = type("Url", (), {"scheme": "ws", "netloc": "127.0.0.1:8000"})()

        async def accept(self, subprotocol: str | None = None) -> None:
            self.accepted = True

    with pytest.raises(RuntimeError, match="stop after auth"):
        asyncio.run(api.realtime_market_update_stream(Socket()))  # type: ignore[arg-type]


def test_desktop_shutdown_requires_secret_and_signals_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_DESKTOP_SECRET", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    monkeypatch.setattr(api, "_desktop_shutdown_requested", api.Event())
    monkeypatch.setattr(api, "_desktop_shutdown_complete", api.Event())
    called: list[str] = []
    monkeypatch.setattr(api, "_shutdown_market_services", lambda: called.append("durable drain"))
    monkeypatch.setattr(api.app.state, "request_shutdown", lambda: called.append("exit server"), raising=False)
    client = _test_client()

    rejected = client.post("/api/desktop/shutdown")
    accepted = client.post("/api/desktop/shutdown", headers={"X-OptionMesh-Desktop-Secret": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"})

    assert rejected.status_code == 401
    assert accepted.status_code == 200
    assert accepted.json() == {"shutdown": "requested"}
    assert called == ["durable drain", "exit server"]
    assert api._desktop_shutdown_requested.is_set()


def test_default_shutdown_budget_allows_active_writer_and_final_tape_flush(monkeypatch):
    clock = [0.]
    calls = []
    monkeypatch.setattr(api, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(api, "_cancel_flow_window_tasks", lambda: calls.append("cancel"))
    for service, label in ((api.PUBLIC_OPTION_TRADE_HUB, "hub"),
                           (api.MARKET_COLLECTOR, "collector"), (api.CONNECTORS, "connectors")):
        monkeypatch.setattr(service, "request_stop", lambda name=label: calls.append("signal " + name))

    def stop(label, duration):
        calls.append(label)
        clock[0] += duration

    monkeypatch.setattr(api.PUBLIC_SPOT_CANDLE_HUB, "close", lambda: stop("candles", .2))
    def stop_collector(*, timeout=3.):
        assert timeout == 3., "Derived collection must leave time for factual tape persistence"
        stop("collector", 3.)

    monkeypatch.setattr(api.MARKET_COLLECTOR, "stop", stop_collector)
    def wait_background(*, timeout):
        assert timeout > 0., "Derived publications use the budget remaining after factual persistence"
        stop("background publications", .25)

    monkeypatch.setattr(api, "wait_for_market_refreshes", wait_background, raising=False)
    monkeypatch.setattr(api.CONNECTORS, "close_all", lambda: stop("connectors", 2.))

    def persist(*, timeout):
        assert timeout >= 28., "The writer and final atomic flush cannot finish in the remaining budget"
        stop("writer and final flush", 28.)

    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "close", persist)
    monkeypatch.setattr(api, "_run_shutdown_step", lambda _name, callback, _deadline: callback())
    api._shutdown_market_services()
    assert calls == ["cancel", "signal hub", "signal collector", "signal connectors",
                     "candles", "connectors", "collector", "writer and final flush", "background publications"]


def test_desktop_auth_does_not_accept_authorization_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    monkeypatch.setattr(api, "_DESKTOP_SECRET", secret)
    with api._sessions_guard:
        api._issued_sessions.clear()
    client = _test_client()

    response = client.get("/api/v1/bootstrap", headers={"Authorization": f"Bearer {secret}"})

    assert response.status_code == 401
    assert api._issued_sessions == {}


def test_live_flow_lists_underlyings_for_full_window_before_pagination(monkeypatch: pytest.MonkeyPatch, synchronous_live_flow) -> None:
    now = pd.Timestamp.now(tz="UTC")
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",), updated_at=now.isoformat())
    trades = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C", "timestamp": now.isoformat(), "size": 1, "price": 1},
        {"exchange": "deribit", "underlying": "ETH", "instrument": "ETH-C", "timestamp": now.isoformat(), "size": 1, "price": 1},
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-P", "timestamp": now.isoformat(), "size": 1, "price": 1},
    ])
    trades.attrs["window_complete"] = True
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_: (snapshot, trades))
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE"})
    with api._view_cache_guard:
        api._view_cache.clear()

    response = api.live_flow_view("ALL", 1, 1, None, None, None)

    assert response["returned_count"] == 1
    assert response["available_underlyings"] == ["BTC", "ETH"]
    assert response["underlying_counts"] == {"BTC": 2, "ETH": 1}


def test_interval_flow_aggregated_uses_factual_medians_and_comparable_volume(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC").floor("min")
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit", "okx"), updated_at=now.isoformat())
    trades = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C", "timestamp": now.isoformat(), "expiry": "2026-10-01", "strike": 70_000., "option_type": "C", "contract_multiplier": 1., "size": 1., "price": 100., "price_usd": 100., "underlying_price": 60_000., "premium_usd": 100., "side": "ASK"},
        {"exchange": "okx", "underlying": "BTC", "instrument": "BTC-C", "timestamp": now.isoformat(), "expiry": "2026-10-01", "strike": 70_000., "option_type": "C", "contract_multiplier": 1., "size": 2., "price": 120., "price_usd": 120., "underlying_price": 62_000., "premium_usd": 240., "side": "BID"},
    ])
    trades.attrs["window_complete"] = True
    monkeypatch.setattr(api, "_retained_trade_dates", lambda _venues: [])
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_: (snapshot, trades))

    response = api._interval_flow_payload("ALL", True, ["deribit", "okx"], 1, 50, "AGGREGATED")
    row = response["rows"][0]

    assert response["scope"].startswith("AGGREGATED")
    assert response["chain_scope"] == "RAW"
    assert row["venues"] == ["deribit", "okx"]
    assert row["venue_count"] == 2
    assert row["volume"] == 3.0
    assert row["premium_usd"] == 340.0
    assert row["price"] == 110.0
    assert row["underlying_price"] == 61_000.0


@pytest.mark.parametrize("multiplier", [0., -1., float("inf"), -float("inf"), None])
def test_interval_flow_aggregated_refuses_invalid_conversion_proof(monkeypatch, multiplier):
    now = pd.Timestamp("2026-08-06T10:00:00Z")
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit", "okx"), updated_at=now.isoformat())
    trades = pd.DataFrame([
        {"exchange": venue, "underlying": "BTC", "instrument": f"{venue}-C",
         "timestamp": now.isoformat(), "expiry": "2026-10-01", "strike": 70_000.,
         "option_type": "C", "contract_multiplier": multiplier, "size": 1.,
         "price": 100., "price_usd": 100., "premium_usd": 100., "side": "ASK"}
        for venue in ("deribit", "okx")
    ])
    monkeypatch.setattr(api, "_retained_trade_dates", lambda _: [])
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_: (snapshot, trades))
    row = api._interval_flow_payload("ALL", True, ["deribit", "okx"], 1, 50, "AGGREGATED")["rows"][0]
    assert row["volume"] is None
    assert row["ask_volume_pct"] is None
    assert row["premium_usd"] == 200.


@pytest.mark.parametrize("value", [float("inf"), -float("inf"), float("nan")])
def test_flow_summary_never_claims_nonfinite_values_as_measured(value):
    scalar = api._finite_sum_summary(value)
    assert scalar == {"sum": None, "measured": 0, "missing": 1, "total": 1, "state": "UNAVAILABLE"}
    partial = api._finite_sum_summary(pd.Series([20., value]))
    assert partial == {"sum": 20., "measured": 1, "missing": 1, "total": 2, "state": "PARTIAL"}


def test_flow_summary_overflow_is_unavailable_not_a_known_infinite_total():
    summary = api._finite_sum_summary(pd.Series([1e308, 1e308]))
    assert summary["sum"] is None
    assert summary["state"] == "UNAVAILABLE"


def test_interval_flow_aggregated_does_not_merge_incomplete_contract_identities(monkeypatch: pytest.MonkeyPatch) -> None:
    now = pd.Timestamp.now(tz="UTC").floor("min")
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit", "okx"), updated_at=now.isoformat())
    trades = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "instrument": "DERIBIT-UNKNOWN", "timestamp": now.isoformat(), "option_type": "C", "contract_multiplier": 1., "size": 1., "price": 100., "premium_usd": 100.},
        {"exchange": "okx", "underlying": "BTC", "instrument": "OKX-UNKNOWN", "timestamp": now.isoformat(), "option_type": "C", "contract_multiplier": 1., "size": 2., "price": 120., "premium_usd": 240.},
    ])
    trades.attrs["window_complete"] = True
    monkeypatch.setattr(api, "_retained_trade_dates", lambda _venues: [])
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_: (snapshot, trades))

    response = api._interval_flow_payload("ALL", True, ["deribit", "okx"], 1, 50, "AGGREGATED")

    assert [row["venues"] for row in response["rows"]] == [["deribit"], ["okx"]]
    assert [row["premium_usd"] for row in response["rows"]] == [100.0, 240.0]


def test_interval_flow_date_uses_retained_window_and_partition_navigation(monkeypatch: pytest.MonkeyPatch) -> None:
    selected = date(2026, 8, 26)
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",), updated_at="2026-08-26T00:00:00Z")
    trades = pd.DataFrame([{
        "exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C",
        "timestamp": "2026-08-26T12:00:00Z", "expiry": "2026-10-01",
        "strike": 70_000., "option_type": "C", "size": 1., "price": 100.,
    }])
    calls: list[tuple[list[str], int, int]] = []
    monkeypatch.setattr(api, "_retained_trade_dates", lambda _venues: ["2026-08-25", "2026-08-26", "2026-08-28"])
    monkeypatch.setattr(api, "_hot_live_flow_window", lambda *_: (snapshot, pd.DataFrame()))
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_: pytest.fail("historical navigation must not wait for a live venue refresh"))
    monkeypatch.setattr(api, "_retained_trade_window", lambda venues, since, until: (calls.append((venues, since, until)) or trades))

    response = api._interval_flow_payload("ALL", True, ["deribit"], 24, 50, "RAW", selected)

    assert calls == [(["deribit"], 1_787_702_400_000, 1_787_788_799_999)]
    assert response["previous_date"] == "2026-08-25"
    assert response["next_date"] == "2026-08-28"
    assert response["available_date_start"] == "2026-08-25"
    assert response["available_date_end"] == "2026-08-28"


def test_retained_trade_dates_discovers_partitions_without_reading_every_parquet(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "CACHE_ROOT", tmp_path)
    event_file = tmp_path / "normalized" / "deribit" / "trades" / "date=2026-08-26" / "hour=12" / "events.parquet"
    event_file.parent.mkdir(parents=True)
    event_file.write_bytes(b"PAR1")
    empty_file = tmp_path / "normalized" / "deribit" / "trades" / "date=2026-08-27" / "hour=12" / "events.parquet"
    empty_file.parent.mkdir(parents=True)
    empty_file.touch()
    monkeypatch.setattr(pd, "read_parquet", lambda *_args, **_kwargs: pytest.fail("date discovery must not read parquet contents"))

    assert api._retained_trade_dates(["deribit", "okx"]) == ["2026-08-26"]


def test_interval_flow_rolling_window_can_navigate_to_latest_retained_date(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("deribit",), updated_at="2026-08-28T00:00:00Z")
    monkeypatch.setattr(api, "_retained_trade_dates", lambda _venues: ["2026-08-25", "2026-08-28"])
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args: (snapshot, pd.DataFrame()))

    response = api._interval_flow_payload("ALL", True, ["deribit"], 24, 50)

    assert response["previous_date"] == "2026-08-28"
    assert response["next_date"] is None


def test_partial_flow_refresh_keeps_richer_baseline() -> None:
    baseline = {
        "meta": {"completeness": {"complete": True}},
        "alerts": [{"event_id": "old", "exchange": "deribit", "instrument": "BTC-C", "timestamp": "2026-08-30T10:00:00Z"}],
    }
    candidate = {
        "meta": {"completeness": {"complete": False}},
        "alerts": [{"event_id": "new", "exchange": "binance", "instrument": "BTC-C", "timestamp": "2026-08-30T10:01:00Z"}],
    }

    merged = api._merge_partial_flow_payload("flow-alerts", baseline, candidate)

    assert merged is baseline


def test_partial_flow_refresh_accepts_candidate_when_baseline_is_partial() -> None:
    baseline = {"meta": {"completeness": {"complete": False}}, "alerts": [{"event_id": "old"}]}
    candidate = {"meta": {"completeness": {"complete": False}}, "alerts": [{"event_id": "new"}]}

    assert api._merge_partial_flow_payload("flow-alerts", baseline, candidate) is candidate


def test_retained_journal_refresh_publishes_new_hot_observations() -> None:
    baseline = {"meta": {"completeness": {"complete": True}}, "rows": [{"timestamp": "old"}]}
    candidate = {
        "meta": {"completeness": {"complete": False, "scope": "stale_retained_event_journal_plus_hot_tape"}},
        "rows": [{"timestamp": "old"}, {"timestamp": "new"}],
    }
    assert api._merge_partial_flow_payload("interval-flow", baseline, candidate) is candidate


def test_live_flow_publishes_new_hot_page_while_complete_journal_loads() -> None:
    baseline = {"updated_at": "2026-10-05T21:00:00Z",
                "meta": {"completeness": {"complete": True}},
                "trades": [{"event_id": "old"}]}
    candidate = {"updated_at": "2026-10-05T22:00:00Z",
                 "meta": {"completeness": {"complete": False, "scope": "hot_tape_partial_fallback"}},
                 "trades": [{"event_id": "new"}], "window": {"complete": False}}
    assert api._merge_partial_flow_payload("live-flow", baseline, candidate) is candidate
    assert candidate["window"]["complete"] is False
    assert baseline["trades"] == [{"event_id": "old"}]
    empty = {**candidate, "trades": []}
    assert api._merge_partial_flow_payload("live-flow", baseline, empty) is baseline
    older = {**candidate, "updated_at": "2026-10-05T20:00:00Z"}
    assert api._merge_partial_flow_payload("live-flow", baseline, older) is baseline
    undated = {**candidate, "updated_at": None}
    assert api._merge_partial_flow_payload("live-flow", baseline, undated) is baseline
    # Other modules keep their richer complete windows until their scan is ready.
    assert api._merge_partial_flow_payload("flow-alerts", baseline, candidate) is baseline


def test_trade_sources_distinguishes_explicit_retained_fresh_and_unknown() -> None:
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("binance", "deribit"))
    trades = pd.DataFrame({"exchange": ["binance", "deribit"]})

    trades.attrs["retained_exchanges"] = ("binance",)
    assert api._flow_trade_sources(trades, ["binance", "deribit"], snapshot)["retained"] == ["binance"]

    trades.attrs.clear()
    trades.attrs["fresh_exchanges"] = ("binance",)
    assert api._flow_trade_sources(trades, ["binance", "deribit"], snapshot)["retained"] == ["deribit"]

    trades.attrs.clear()
    assert api._flow_trade_sources(trades, ["binance", "deribit"], snapshot)["retained"] == ["binance", "deribit"]
