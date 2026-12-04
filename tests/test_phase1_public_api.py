from __future__ import annotations

import json

import pandas as pd

from app import api
from app.core.capabilities import DataState
from app.services.market import MarketSnapshot


def test_quote_projection_preserves_aggregate_economic_families(monkeypatch) -> None:
    frame = pd.DataFrame([
        {"exchange": "aggregated", "underlying": "BTC", "instrument": "spot-C",
         "expiry": "2027-03-31", "strike": 100000., "option_type": "C",
         "pricing_basis": "SPOT_PREMIUM", "aggregation_contract_terms": ""},
        {"exchange": "aggregated", "underlying": "BTC", "instrument": "forward-C",
         "expiry": "2027-03-31", "strike": 100000., "option_type": "C",
         "pricing_basis": "FORWARD_PREMIUM", "aggregation_contract_terms": "USDC|USDC|FUTURES_STYLE_MARGINED_OPTION"},
    ])
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "bullish"]))
    monkeypatch.setattr(api, "load_chain", lambda *_: MarketSnapshot(
        frame, "AGGREGATED · LIVE", ("deribit", "bullish"), (), DataState.LIVE, pd.Timestamp.now(tz="UTC").isoformat()))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_: pd.DataFrame())
    monkeypatch.setattr(api, "calculate_exposures", lambda value: value)
    identities = []

    def build(_name, identity, _ttl, builder, _usable, _pending):
        identities.append(identity)
        return builder()

    monkeypatch.setattr(api, "_read_model_payload", build)
    response = api.option_chain("BTC", "AGGREGATED", None, venues=None, view="quotes")
    payload = json.loads(response.body)
    rows = [dict(zip(payload["record_columns"], row)) for row in payload["records"]]
    assert [row["pricing_basis"] for row in rows] == frame.pricing_basis.tolist()
    assert [row["aggregation_contract_terms"] for row in rows] == frame.aggregation_contract_terms.tolist()
    assert "quotes-v2" in identities[0]


def test_v1_health_exposes_public_market_mode_without_credentials(monkeypatch) -> None:
    payload = api.health_v1(None)
    assert payload["market_data_mode"] == "PUBLIC"
    assert payload["market_venues"] == [
        "deribit",
        "okx",
        "bybit",
        "binance",
        "gate",
        "delta",
        "derive",
        "paradex",
        "coincall",
        "delta_global",
        "bullish",
        "thalex",
    ]
    assert "authenticated_venues" not in payload
    assert "configured_venues" not in payload


def test_public_chain_does_not_require_saved_credentials(monkeypatch) -> None:
    frame = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-TEST", "underlying": "BTC"}])
    observed_at = pd.Timestamp.now(tz="UTC").isoformat()
    # Keep the unit test independent from any persisted startup view created by
    # a locally running terminal.  This test exercises the public source path,
    # not the SQLite fast path.
    monkeypatch.setattr(api, "_read_chain_view", lambda _key: None)
    monkeypatch.setattr(api, "_write_chain_view", lambda _key, _payload: None)
    with api._chain_view_guard:
        api._chain_source_inflight.clear()
    monkeypatch.setattr(api, "load_chain", lambda symbol, venues, mode, session: MarketSnapshot(frame, mode, tuple(venues), (), DataState.LIVE, observed_at))
    monkeypatch.setattr(api, "_chain_risk_history", lambda _symbol: pd.DataFrame(columns=["timestamp", "spot"]))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "_load_chain_payload_with_budget", api._chain_payload_from_source)
    response = api.option_chain("BTC", "RAW", None)
    assert response["state"] == "LIVE"
    assert response["venues"] == [
        "deribit",
        "okx",
        "bybit",
        "binance",
        "gate",
        "delta",
        "derive",
        "paradex",
        "coincall",
        "delta_global",
        "bullish",
        "thalex",
    ]
    assert response["meta"]["schema_version"] == 2
    assert response["meta"]["data_state"] == "READY"
    assert response["meta"]["sources"]["succeeded"] == [
        "deribit",
        "okx",
        "bybit",
        "binance",
        "gate",
        "delta",
        "derive",
        "paradex",
        "coincall",
        "delta_global",
        "bullish",
        "thalex",
    ]
    assert response["meta"]["completeness"]["received"] == 1


def test_public_chain_cold_start_returns_partial_payload_when_source_is_slow(monkeypatch) -> None:
    frame = pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-TEST",
        "underlying": "BTC",
        "timestamp": "2026-08-08T00:00:00Z",
    }])

    class PendingFuture:
        def result(self, timeout=None):
            raise api.FutureTimeout()

        def add_done_callback(self, _callback):
            return None

    monkeypatch.setattr(api, "_read_chain_view", lambda _key: None)
    monkeypatch.setattr(api, "_submit_chain_source_task", lambda *_args: PendingFuture())
    monkeypatch.setattr(api, "_chain_risk_history", lambda _symbol: pd.DataFrame(columns=["timestamp", "spot"]))
    monkeypatch.setattr(api, "cached_market_trades", lambda _symbol, _venues: pd.DataFrame())
    with api._chain_view_guard:
        api._chain_source_inflight.clear()

    try:
        response = api.option_chain("BTC", "RAW", None)
    finally:
        with api._chain_view_guard:
            api._chain_source_inflight.clear()

    assert response["state"] == "SYNCHRONIZING"
    assert response["records"] == []
    assert "SOURCE REFRESH PENDING" in response["scope"]
    assert response["meta"]["data_state"] == "SYNCHRONIZING"
    assert response["meta"]["data_state"] != "READY"
    assert response["meta"]["completeness"]["complete"] is False
    assert response["meta"]["completeness"]["received"] == 0
    assert response["meta"]["sources"]["failed"] == []
    assert response["meta"]["missing_reasons"] == ["source_refresh_pending"]


def test_chain_ready_view_rejects_pre_unit_fix_schema(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", tmp_path)
    key = "btc-raw"
    path = api._chain_view_path(key)
    path.write_text(json.dumps({"records": [{"instrument": "BTC-USD_UM-TEST"}]}), encoding="utf-8")

    assert api._read_chain_view(key) is None

    api._write_chain_view(key, {"records": [{"instrument": "BTC-USD_UM-TEST"}]})

    payload = api._read_chain_view(key)
    assert payload is not None
    assert payload["_chain_view_schema_version"] == api._CHAIN_VIEW_SCHEMA_VERSION


def test_chain_source_refresh_publishes_raw_and_aggregate_from_one_generation(monkeypatch) -> None:
    frame = pd.DataFrame([{"exchange": "deribit", "instrument": "BTC-TEST", "underlying": "BTC"}])
    raw = MarketSnapshot(
        frame, "RAW · LIVE", ("deribit",), (), DataState.LIVE,
        "2026-08-10T12:00:00Z", generation_id="generation-1",
    )
    aggregated = MarketSnapshot(
        frame.assign(exchange="AGGREGATED"), "AGGREGATED · LIVE", ("deribit",), (), DataState.LIVE,
        "2026-08-10T12:00:00Z", generation_id="generation-1",
    )
    writes: dict[str, dict[str, object]] = {}
    persisted_views: dict[str, dict[str, object]] = {}
    publications: list[str] = []
    published_views: list[set[str]] = []
    def published(name, _payload=None):
        publications.append(name)
        published_views.append(set(writes))
    monkeypatch.setattr(api, "_mark_read_model_publication", published)
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: raw)
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda _snapshot: aggregated)
    monkeypatch.setattr(api, "_chain_risk_history", lambda _symbol: pd.DataFrame())
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(
        api, "chain_response",
        lambda _symbol, snapshot, *_args, **_kwargs: {
            "scope": snapshot.scope, "generation_id": snapshot.generation_id, "records": [{}],
        },
    )
    def write(key, payload):
        writes[key] = payload
        persisted_views[key] = payload
    monkeypatch.setattr(api, "_write_chain_view", write)
    monkeypatch.setattr(api, "_chain_view_metadata", lambda key: persisted_views.get(key))

    api._refresh_chain_view_from_source("requested-key", "BTC", ["deribit"], "RAW", "older")

    assert set(writes) == {
        api._chain_view_key("BTC", "RAW", ["deribit"]),
        api._chain_view_key("BTC", "AGGREGATED", ["deribit"]),
    }
    assert {payload["generation_id"] for payload in writes.values()} == {"generation-1"}
    assert published_views == [set(writes)]
    assert publications == ["chain"]
    # The newest venue timestamp can stay constant while other rows advance.
    # A different generation must still publish both views and notify clients.
    writes.clear()
    api._refresh_chain_view_from_source("requested-key", "BTC", ["deribit"], "RAW", raw.updated_at, "generation-0")
    assert len(writes) == 2
    assert publications == ["chain"] * 2
    # A current RAW view does not prove that its aggregated sibling was
    # published. Recover an interrupted pair even if collection is unchanged.
    persisted_views[api._chain_view_key("BTC", "AGGREGATED", ["deribit"])] = {"generation_id": "older"}
    api._refresh_chain_view_from_source("requested-key", "BTC", ["deribit"], "RAW", raw.updated_at, "generation-1")
    assert len(writes) == 2
    assert publications == ["chain"] * 3
    assert {payload["generation_id"] for payload in persisted_views.values()} == {"generation-1"}
    forced = []
    monkeypatch.setattr(api, "refresh_chain_snapshot", lambda *_args, **_kwargs: forced.append(True) or raw)
    writes.clear()
    api._refresh_chain_view_from_source("requested-key", "BTC", ["deribit"], "RAW", raw.updated_at, "generation-1")
    assert not writes
    assert not forced
    assert publications == ["chain"] * 3
    # A failed second write must not wake clients with a half-published pair.
    publications.clear()
    def fail_aggregate_write(key, payload):
        if key == api._chain_view_key("BTC", "AGGREGATED", ["deribit"]):
            raise OSError("isolated second-view write failure")
        writes[key] = payload
    monkeypatch.setattr(api, "_write_chain_view", fail_aggregate_write)
    api._refresh_chain_view_from_source("requested-key", "BTC", ["deribit"], "RAW", "older")
    assert not publications


def test_chain_refresh_coalesces_modes_and_publication_echoes(monkeypatch) -> None:
    starts = []
    clock = [100.0]
    class FakeThread:
        def __init__(self, **kwargs):
            self.args = kwargs["args"]
        def start(self):
            starts.append(self.args)
    monkeypatch.setattr(api, "Thread", FakeThread)
    monkeypatch.setattr(api, "monotonic", lambda: clock[0])
    monkeypatch.setattr(api, "_chain_source_checked_at", {})
    monkeypatch.setattr(api, "_chain_source_pending", {})
    monkeypatch.setattr(api, "_chain_view_refreshing", set())
    api._schedule_chain_source_refresh("raw-key", "BTC", ["deribit"], "RAW", "old", "gen-1")
    api._schedule_chain_source_refresh("agg-key", "BTC", ["deribit"], "AGGREGATED", "old", "gen-1")
    assert len(starts) == 1
    api._chain_view_refreshing.clear()
    api._schedule_chain_source_refresh("raw-key", "BTC", ["deribit"], "RAW", "new", "gen-2")
    assert len(starts) == 1
    clock[0] += 15
    api._schedule_chain_source_refresh("raw-key", "BTC", ["deribit"], "RAW", "new", "gen-2")
    assert len(starts) == 2
