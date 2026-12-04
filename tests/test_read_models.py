from __future__ import annotations

from datetime import date

import asyncio
import json
import time
from threading import Event, Semaphore
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest

from app import api
from app.api_models import VolatilityIndexResponse
from app.core.capabilities import DataState
from app.services.market_models import MarketSnapshot

pytestmark = pytest.mark.usefixtures("isolated_vi_view")


def _reset_read_models(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(api, "_READ_MODEL_ROOT", tmp_path)
    monkeypatch.setattr(api.CONNECTORS, "_stopping", False)
    with api._read_model_guard:
        api._read_model_memory.clear()
        api._read_model_inflight.clear()


@pytest.mark.parametrize("seconds", [30, 180, 900])
def test_vi_cached_age_uses_market_timestamp_not_rebuild_clock(seconds):
    observed = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(seconds=seconds)).isoformat()
    original = {"timestamp": observed, "published_at": pd.Timestamp.now(tz="UTC").isoformat(),
                "generation_id": "factual", "data_age_seconds": 1., "current": {"vi": 42.}}
    result = api._flow_view_freshness(original)
    assert result["data_age_seconds"] is not None
    assert seconds <= result["data_age_seconds"] < seconds + 2
    assert result["timestamp"] == observed
    assert result["generation_id"] == "factual"
    assert original["data_age_seconds"] == 1.


def test_oi_history_is_nonblocking_bounded_and_preserves_factual_values(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    slots = Semaphore(2)
    monkeypatch.setattr(api, "_OI_REST_BACKFILL_SLOTS", slots)
    release, first_started, second_started = Event(), Event(), Event()
    def load(symbol, **kwargs):
        (first_started if symbol == "BTC" else second_started).set()
        assert release.wait(3)
        if symbol == "ETH": raise ValueError("corrupt local history")
        assert kwargs == {"limit": 96, "resolution": "snapshot", "scope_id": "btc-scope"}
        return pd.DataFrame([{"timestamp": "2026-10-05T10:00:00Z", "volume_contributors": "C:deribit|P:deribit",
                              "call_volume": 0., "put_volume": None, "history_origin": "OBSERVED"}])
    monkeypatch.setattr(api, "load_option_metric_history", load)
    try:
        started = time.perf_counter()
        assert api._cached_oi_volume_history("BTC", "btc-scope").empty
        assert time.perf_counter()-started < .25
        assert first_started.wait(1)
        assert api._cached_oi_volume_history("BTC", "btc-scope").empty  # Same flight releases its spare permit.
        assert api._cached_oi_volume_history("ETH", "eth-scope").empty
        assert second_started.wait(1)
        assert api._cached_oi_volume_history("SOL", "sol-scope").empty
        assert api._read_model_key("oi-volume-history-v1", "SOL", "sol-scope") not in api._read_model_inflight
    finally:
        release.set()
        for symbol, scope in (("BTC", "btc-scope"), ("ETH", "eth-scope")):
            _wait_for_read_model_idle(api._read_model_key("oi-volume-history-v1", symbol, scope))
    result = api._cached_oi_volume_history("BTC", "btc-scope")
    assert len(result) == 1 and result.iloc[0].call_volume == 0.
    assert result.iloc[0].put_volume is None
    assert result.iloc[0].volume_contributors == "C:deribit|P:deribit"
    assert slots.acquire(blocking=False) and slots.acquire(blocking=False)
    slots.release(); slots.release()


@pytest.mark.parametrize("cancel", [True, False])
def test_oi_reference_slot_released_on_shutdown_or_thread_start_failure(tmp_path, monkeypatch, cancel):
    _reset_read_models(monkeypatch, tmp_path)
    slots, queued = Semaphore(1), []
    monkeypatch.setattr(api, "_OI_REST_BACKFILL_SLOTS", slots)
    class DeferredThread:
        def __init__(self, *, target, args, **_): self.target, self.args = target, args
        def start(self):
            if not cancel: raise RuntimeError("thread start unavailable")
            queued.append(self)
    monkeypatch.setattr(api, "Thread", DeferredThread)
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pytest.fail("No cancelled worker may read history"))
    if cancel:
        assert api._cached_oi_volume_history("BTC", "cancel-scope").empty
        monkeypatch.setattr(api.CONNECTORS, "_stopping", True)
        queued[0].target(*queued[0].args)
    else:
        with pytest.raises(RuntimeError, match="thread start unavailable"):
            api._cached_oi_volume_history("BTC", "cancel-scope")
    assert not api._read_model_inflight
    assert slots.acquire(blocking=False)
    slots.release()


@pytest.mark.parametrize("name", ["market-chain", "exposure-table", "venue-exposure"])
def test_cached_market_views_age_without_rewriting_the_publication(tmp_path, monkeypatch, name):
    _reset_read_models(monkeypatch, tmp_path)
    observed = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).isoformat()
    view = {"updated_at": observed, "scope": "RAW · LIVE", "freshness": "LIVE",
            "data_age_seconds": 1., "generation_id": "unchanged-generation",
            "records": [{"mark_iv": None}],
            "meta": {"data_state": "READY", "scope": "RAW · LIVE", "freshness_ms": 1000}}
    before = json.loads(json.dumps(view))
    key = api._read_model_key(name, "market-age-proof")
    api._write_read_model(key, name, view)
    response = api._read_model_payload(name, ("market-age-proof",), 60.,
        lambda: pytest.fail("Ageing a warm view must not rebuild it"))
    assert response["data_age_seconds"] >= 1200
    assert response["meta"]["freshness_ms"] >= 1_200_000
    assert response["freshness"] == "LAST AVAILABLE"
    assert response["meta"]["data_state"] == "STALE"
    assert response["updated_at"] == observed
    assert response["generation_id"] == "unchanged-generation"
    assert response["records"] is view["records"]
    assert view == before


def test_live_flow_cold_response_does_not_wait_for_complete_window(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api.CONNECTORS, "_stopping", False)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    started, release = Event(), Event()
    now = pd.Timestamp.now(tz="UTC")
    snapshot = MarketSnapshot(pd.DataFrame(), "RAW", ("okx",), updated_at=now.isoformat())
    trades = pd.DataFrame([{"exchange": "okx", "underlying": "BTC", "instrument": "BTC-C",
                           "timestamp": now.isoformat(), "trade_id": "observed", "size": 2., "premium_usd": 42.}])
    trades.attrs["window_complete"] = True

    def load(*_):
        started.set()
        release.wait(2)
        return snapshot, trades.copy()

    monkeypatch.setattr(api, "_load_live_flow_window", load)
    monkeypatch.setattr(api.PUBLIC_OPTION_TRADE_HUB, "completeness_status", lambda: {"state": "COMPLETE"})
    key = api._read_model_key("live-flow", "BTC", 1, 50, "", "okx")
    begin = time.perf_counter()
    try:
        first = api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
        elapsed = time.perf_counter() - begin
        assert started.wait(1)
        assert elapsed < .25
        assert first["updating"] is True
        assert first["trades"] == []
        assert first["updated_at"] is None
        assert first["window"]["complete"] is False
        assert first["summary"]["size"] is None
        assert first["summary"]["size_state"] == "UNAVAILABLE"
        assert "prints" not in first["summary"]
    finally:
        release.set()
        _wait_for_read_model_idle(key)
    final = api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
    assert final["summary"]["prints"] == 1
    assert final["summary"]["premium_usd"] == 42.
    assert final["trades"][0]["trade_id"] == "observed"
    assert final["window"]["complete"] is True
    assert api._read_model_path(key).is_file()


def test_live_flow_warm_response_reads_publication_not_full_journal(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    key = api._read_model_key("live-flow", "BTC", 1, 50, "", "okx")
    old = {"symbol": "BTC", "scope": "RAW", "venues": ["okx"],
           "updated_at": "2026-08-26T08:00:00Z", "chain_updated_at": "2026-08-26T08:00:00Z",
           "chain_scope": "RAW", "freshness": "LIVE", "data_age_seconds": 1.,
           "trades": [{"trade_id": "published"}], "summary": {"prints": 900, "premium_usd": 42.},
           "window": {"complete": True},
           "meta": {"data_state": "READY", "observed_at": "2026-08-26T08:00:00Z", "freshness_ms": 1000,
                    "generation": {"legacy_state": "LIVE"}, "missing_reasons": []}}
    api._write_read_model(key, "live-flow", old)
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_: pytest.fail("HTTP reader reloaded full journal"))
    response = api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
    assert response["trades"] == old["trades"]
    assert response["summary"] == old["summary"]
    assert response["updated_at"] == old["updated_at"]
    assert response["freshness"] == "CACHE_FALLBACK"
    assert response["data_age_seconds"] > 600
    assert response["meta"]["freshness_ms"] > 600_000
    assert response["meta"]["data_state"] == "STALE"
    assert old["freshness"] == "LIVE"  # borrowed publication stays immutable
    assert old["meta"]["data_state"] == "READY"


@pytest.mark.parametrize("name", ["delta-flow", "interval-flow", "flow-alerts", "overview-flow"])
@pytest.mark.parametrize("quiet_live_feed", [False, True])
def test_cached_flow_views_age_without_mutating_factual_publication(tmp_path, monkeypatch, name, quiet_live_feed):
    _reset_read_models(monkeypatch, tmp_path)
    now = pd.Timestamp.now(tz="UTC")
    old_clock = (now - pd.Timedelta(minutes=20)).isoformat()
    view = {"updated_at": old_clock, "chain_updated_at": now.isoformat() if quiet_live_feed else old_clock,
            "chain_scope": "RAW · MULTI-TICKER", "scope": "RAW · MULTI-TICKER · LIVE",
            "freshness": "LIVE", "data_age_seconds": 1., "rows": [{"net_delta": 0., "premium": None}],
            "meta": {"data_state": "READY", "generated_at": old_clock, "observed_at": old_clock,
                     "freshness_ms": 1000, "generation": {"id": "factual"}}}
    stored = {"views": {"RAW": view, "AGGREGATED": view}} if name == "delta-flow" else view
    before = json.loads(json.dumps(stored))
    key = api._read_model_key(name, "age-proof")
    api._write_read_model(key, name, stored)
    response = api._read_model_payload(name, ("age-proof",), 60.,
        lambda: pytest.fail("Ageing a hot view must not replay its journal"))
    actual = response["views"]["RAW"] if name == "delta-flow" else response
    assert actual["freshness"] == ("LIVE" if quiet_live_feed else "CACHE_FALLBACK")
    assert actual["data_age_seconds"] >= 1200
    assert actual["feed_age_seconds"] < 5 if quiet_live_feed else actual["feed_age_seconds"] >= 1200
    assert actual["meta"]["freshness_ms"] >= 1_200_000
    assert actual["meta"]["data_state"] == ("READY" if quiet_live_feed else "STALE")
    assert actual["updated_at"] == actual["meta"]["generated_at"] == old_clock
    assert actual["rows"] == view["rows"]
    assert stored == before


def test_live_flow_stale_publication_refreshes_once_and_is_scope_isolated(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx", "deribit"]))
    key = api._read_model_key("live-flow", "BTC", 1, 50, "", "okx")
    old = {"symbol": "BTC", "scope": "RAW", "venues": ["okx"], "updated_at": None,
           "trades": [{"trade_id": "old"}], "meta": {}, "window": {"complete": True},
           "summary": {"prints": 900, "premium_usd": 42.}}
    api._write_read_model(key, "live-flow", old, stored_at=api.time() - 120)
    started, release = Event(), Event()
    calls = []

    def build(symbol, venues, days, limit, cursor):
        calls.append((symbol, venues, days, limit, cursor))
        started.set()
        release.wait(2)
        return {**old, "symbol": symbol, "trades": [{"trade_id": "new"}]}

    monkeypatch.setattr(api, "_live_flow_payload", build)
    begin = time.perf_counter()
    try:
        first = api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
        assert started.wait(1)
        second = api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
        assert time.perf_counter() - begin < .25
        assert first["trades"] == second["trades"] == old["trades"]
        assert first["updating"] is second["updating"] is True
        assert calls == [("BTC", ["okx"], 1, 50, None)]
    finally:
        release.set()
        _wait_for_read_model_idle(key)
    assert api.live_flow_view("BTC", 1, 50, None, None, ["okx"])["trades"] == [{"trade_id": "new"}]
    # Different symbol, sources, page size, cursor and period never reuse BTC/OKX.
    for symbol, venues, days, limit, cursor in (
        ("ETH", ["okx"], 1, 50, None), ("BTC", ["deribit"], 1, 50, None),
        ("BTC", ["okx"], 2, 50, None), ("BTC", ["okx"], 1, 51, None),
        ("BTC", ["okx"], 1, 50, api._flow_cursor_value(pd.Series({"_timestamp_ns": 1, "event_id": "cursor"}))),
    ):
        result = api.live_flow_view(symbol, days, limit, cursor, None, venues)
        assert result["trades"] == []
        other_key = api._read_model_key("live-flow", symbol, days, limit, cursor or "", *sorted(venues))
        _wait_for_read_model_idle(other_key)
    assert len(calls) == 6


def test_read_model_shutdown_refuses_new_builds_and_late_publication(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("unit", "stop")
    api._write_read_model(key, "unit", {"value": "old"})
    before = api._read_model_path(key).read_bytes()
    started, release = Event(), Event()
    publications = []
    monkeypatch.setattr(api, "_mark_read_model_publication", publications.append)

    def build():
        started.set()
        release.wait(2)
        return {"value": "new"}

    assert api._schedule_read_model_refresh(key, "unit", build, lambda _: True)
    assert started.wait(1)
    try:
        monkeypatch.setattr(api.CONNECTORS, "_stopping", True)
        assert not api._schedule_read_model_refresh("other", "unit", build, lambda _: True)
    finally:
        release.set()
        _wait_for_read_model_idle(key)
    assert api._read_model_path(key).read_bytes() == before
    assert api._read_model_snapshot(key)[1] == {"value": "old"}
    assert publications == []


def test_live_flow_build_error_is_not_known_empty(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    monkeypatch.setattr(api, "_live_flow_payload", lambda *_: (_ for _ in ()).throw(RuntimeError("unavailable")))
    key = api._read_model_key("live-flow", "BTC", 1, 50, "", "okx")
    api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
    _wait_for_read_model_idle(key)
    response = api.live_flow_view("BTC", 1, 50, None, None, ["okx"])
    assert response["window"]["complete"] is False
    assert response["summary"]["premium_usd"] is None
    assert response["summary"]["premium_usd_state"] == "UNAVAILABLE"
    assert "live_flow_snapshot_unavailable" in response["meta"]["missing_reasons"]


def test_live_flow_rejects_invalid_cursor_before_background_work(tmp_path, monkeypatch):
    from fastapi import HTTPException
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    calls = []
    monkeypatch.setattr(api, "_schedule_read_model_refresh", lambda *args: calls.append(args))
    with pytest.raises(HTTPException) as error:
        api.live_flow_view("BTC", 1, 50, "invalid-cursor", None, ["okx"])
    assert error.value.status_code == 400
    assert calls == []


def _wait_for_read_model_idle(key: str, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with api._read_model_guard:
            if key not in api._read_model_inflight:
                return
        time.sleep(0.01)
    raise AssertionError(f"read model refresh still running for {key}")


def _volatility_payload() -> dict[str, object]:
    return {
        "mode": "AGGREGATED",
        "generation_id": "test-generation",
        "published_at": "2026-08-26T08:00:00Z",
        "selected_venues": ["okx"],
        "meta": {
            "index_coverage": {
                "requested_venues": ["okx"], "candidate_venues": ["okx"],
                "contributing_venues": ["okx"], "unavailable_by_venue": {},
                "near_term_contributors": ["okx"], "next_term_contributors": ["okx"],
                "eligible_strikes": 20,
            },
            "price_history": {
                "sampling": "5m", "rows": 9000, "coverage_from": None,
                "coverage_to": None, "expected_coverage_days": 30.0,
                "completeness_state": "LIVE", "source": "OKX",
            },
        },
        "symbol": "BTC",
        "index_name": "VI30",
        "display_name": "BTC VI30",
        "history_scope_id": "vi-history-scope-btc-aggregated-okx-30d",
        "target_days": 30.0,
        "timestamp": "2026-08-26T08:00:00Z",
        "data_age_seconds": 1.0,
        "current": {
            "vi": 42.0,
            "rv": 30.0,
            "vi30": 42.0,
            "rv30": 30.0,
            "drift_vol_points": 12.0,
            "variance_risk_premium": 0.4,
        },
        "consolidated": {
            "value": 42.0,
            "state": "OK",
            "venues": ["okx"],
            "near_term": None,
            "next_term": None,
        },
        "by_venue": [],
        "history": [],
        "methodology": {
            "family": "VIX_STYLE",
            "version": "test",
            "year_days": 365,
            "risk_free_rate": 0.0,
            "rv_sampling": "5m",
            "target_days": 30.0,
        },
        "quality": {
            "state": "OK",
            "warnings": [],
            "coverage_from": None,
            "coverage_to": None,
        },
    }


def test_read_model_cold_cache_builds_and_persists(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0

    def build() -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"value": "cold", "records": [1]}

    payload = api._read_model_payload("unit", ("cold",), 60.0, build)
    key = api._read_model_key("unit", "cold")

    assert payload == {"value": "cold", "records": [1]}
    assert calls == 1
    assert api._read_model_path(key).is_file()


def test_cold_follower_timeout_never_starts_a_second_builder(tmp_path, monkeypatch):
    from fastapi import HTTPException
    _reset_read_models(monkeypatch, tmp_path)
    class ShortWaitEvent(Event):
        def wait(self, timeout=None):
            return super().wait(.02)
    monkeypatch.setattr(api, "Event", ShortWaitEvent)
    started, release = Event(), Event()
    calls = []
    def build():
        calls.append(1)
        started.set()
        assert release.wait(2)
        return {"records": ["completed"]}
    with ThreadPoolExecutor(max_workers=1) as pool:
        leader = pool.submit(api._read_model_payload, "unit", ("slow",), 60., build)
        assert started.wait(1)
        try:
            with pytest.raises(HTTPException) as failure:
                api._read_model_payload("unit", ("slow",), 60., build)
            assert failure.value.status_code == 503
            assert failure.value.headers["Retry-After"] == "1"
            assert calls == [1]
        finally:
            release.set()
        assert leader.result(timeout=2) == {"records": ["completed"]}
    assert api._read_model_payload("unit", ("slow",), 60., build) == {"records": ["completed"]}
    assert calls == [1]


def test_publication_uses_its_writer_not_another_scope_context(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    first = {"symbol": "BTC", "scope": "RAW", "generation_id": "writer-A", "requested_venues": ["okx"]}
    other = {"symbol": "ETH", "scope": "AGGREGATED", "generation_id": "writer-B", "requested_venues": ["bybit"]}
    # A pauses just before announcing its completed write; B writes meanwhile.
    api._write_read_model("writer-A", "unit", first)
    release, started = Event(), Event()
    mark = api._mark_read_model_publication
    def interleaved(name, payload=None):
        started.set()
        assert release.wait(2)
        mark(name, payload)
    monkeypatch.setattr(api, "_mark_read_model_publication", interleaved)
    api._schedule_read_model_refresh("writer-A", "unit", lambda: dict(first), lambda _: True)
    assert started.wait(1)
    try:
        api._write_read_model("writer-B", "unit", other)
    finally:
        release.set()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and api._read_model_publication_metadata.get("generation_id") != "writer-A":
        time.sleep(.01)
    event = api._read_model_publication_metadata
    assert event["symbol"] == "BTC" and event["generation_id"] == "writer-A"
    assert event["requested_venues"] == ["okx"]
    assert "records" not in event


def test_history_only_publication_does_not_claim_the_last_market_scope():
    api._mark_read_model_publication("chain", {"symbol": "ETH", "generation_id": "quotes"})
    api._mark_read_model_publication("chain")
    assert "generation_id" not in api._read_model_publication_metadata
    assert "symbol" not in api._read_model_publication_metadata


@pytest.mark.parametrize('schema', [2, 3])
def test_read_model_rejects_pre_normalization_totals_without_removing_file(tmp_path, monkeypatch, schema):
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("market-chain", "ALL", "AGGREGATED")
    path = api._read_model_path(key)
    contents = json.dumps({"read_model": {"schema_version": schema, "stored_at": api.time()},
                           "payload": {"records": [{"open_interest_underlying": 100}]}}).encode()
    path.write_bytes(contents)
    assert api._read_model_from_disk(key) is None
    assert api._read_model_from_memory(key) is None
    assert path.read_bytes() == contents


def test_read_model_stale_snapshot_is_served_and_refresh_is_single_flight(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("unit", "stale")
    api._write_read_model(key, "unit", {"value": "old", "records": [1]}, stored_at=api.time() - 120.0)
    started = Event()
    release = Event()
    calls = 0

    def build() -> dict[str, object]:
        nonlocal calls
        calls += 1
        started.set()
        release.wait(timeout=2.0)
        return {"value": "new", "records": [2]}

    first = api._read_model_payload("unit", ("stale",), 0.01, build)
    assert started.wait(timeout=1.0)
    second = api._read_model_payload("unit", ("stale",), 0.01, build)

    assert first == {"value": "old", "records": [1]}
    assert second == {"value": "old", "records": [1]}
    assert calls == 1

    release.set()
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()
    refreshed = api._read_model_payload("unit", ("stale",), 60.0, build)
    assert refreshed == {"value": "new", "records": [2]}


def test_read_model_refresh_error_preserves_previous_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("unit", "error")
    api._write_read_model(key, "unit", {"value": "old", "records": [1]}, stored_at=api.time() - 120.0)

    def build() -> dict[str, object]:
        raise RuntimeError("refresh failed")

    payload = api._read_model_payload("unit", ("error",), 0.01, build)
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()

    assert payload == {"value": "old", "records": [1]}
    assert api._read_model_payload("unit", ("error",), 60.0, build) == {"value": "old", "records": [1]}


def test_read_model_refresh_empty_payload_preserves_previous_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("unit", "empty")
    api._write_read_model(key, "unit", {"value": "old", "records": [1]}, stored_at=api.time() - 120.0)

    payload = api._read_model_payload(
        "unit",
        ("empty",),
        0.01,
        lambda: {"value": "empty", "records": []},
        lambda candidate: bool(candidate.get("records")),
    )
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()

    assert payload == {"value": "old", "records": [1]}
    assert api._read_model_payload("unit", ("empty",), 60.0, lambda: {"value": "new"}) == {"value": "old", "records": [1]}


def test_read_model_reloads_persisted_snapshot_after_memory_clear(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0

    def build() -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"value": "disk", "records": [1]}

    api._read_model_payload("unit", ("disk",), 60.0, build)
    with api._read_model_guard:
        api._read_model_memory.clear()

    payload = api._read_model_payload("unit", ("disk",), 60.0, build)

    assert payload == {"value": "disk", "records": [1]}
    assert calls == 1


def _exposure_table_payload(greek: str = "gamma", cells: list[dict[str, object]] | None = None) -> dict[str, object]:
    rows = cells if cells is not None else [{"strike": 70000.0, "expiry": "2026-09-01", "value": 1.0}]
    return {
        "symbol": "BTC",
        "state": DataState.LIVE.value,
        "sync_state": "READY",
        "scope": "RAW · DERIBIT",
        "venues": ["deribit"],
        "updated_at": "2026-08-12T12:00:00Z",
        "assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
        "greek": greek,
        "spot": 68000.0,
        "available_expiries": ["2026-09-01"],
        "dte_min": 0,
        "dte_max": 3650,
        "minimum": 1.0,
        "maximum": 1.0,
        "coverage": {
            "source_contracts": 1,
            "usable_contracts": 1,
            "strikes": 1,
            "expiries": 1,
            "discovered_cells": 1,
            "usable_cells": len(rows),
            "missing_value_cells": max(0, 1 - len(rows)),
            "expected_cells": 1,
            "observed_cells": len(rows),
            "missing_cells": max(0, 1 - len(rows)),
            "coverage_ratio": len(rows),
        },
        "cells": rows,
    }


def test_exposure_table_endpoint_uses_versioned_read_model_identity(monkeypatch) -> None:
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "okx", "bybit"]))
    captured: dict[str, object] = {}

    def read_model(name, identity_parts, ttl, factory, validator):
        captured.update({"name": name, "identity": identity_parts, "ttl": ttl})
        payload = factory()
        assert validator(payload) is True
        return payload

    monkeypatch.setattr(api, "_read_model_payload", read_model)
    monkeypatch.setattr(api, "_exposure_table_payload", lambda *_args, **_kwargs: _exposure_table_payload())

    response = api.exposure_table_view("btc", "RAW", "gamma", "2026-09-01", 1, 30, None, ["okx", "deribit"])

    assert response["symbol"] == "BTC"
    assert captured == {
        "name": "exposure-table",
        "identity": (api._EXPOSURE_TABLE_READ_MODEL_CONTRACT, "BTC", "RAW", "gamma", "2026-09-01", 1, 30, "deribit", "okx"),
        "ttl": 5.0,
    }


def test_exposure_table_read_model_hit_skips_heavy_builder_and_reloads_disk(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    calls = 0

    def build(symbol, venues, mode, greek, expiry, dte_min, dte_max):
        nonlocal calls
        calls += 1
        assert (symbol, venues, mode, expiry, dte_min, dte_max) == ("BTC", ["deribit"], "RAW", None, 0, 3650)
        return _exposure_table_payload(greek)

    monkeypatch.setattr(api, "_exposure_table_payload", build)

    first = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    second = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    with api._read_model_guard:
        api._read_model_memory.clear()
    from_disk = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])

    assert first == second == from_disk
    assert calls == 1


def test_exposure_table_read_model_isolates_filter_identity(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    calls: list[tuple[str, str | None, int, int]] = []

    def build(_symbol, _venues, _mode, greek, expiry, dte_min, dte_max):
        calls.append((greek, expiry, dte_min, dte_max))
        return _exposure_table_payload(greek)

    monkeypatch.setattr(api, "_exposure_table_payload", build)

    api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    api.exposure_table_view("BTC", "RAW", "delta", None, 0, 3650, None, ["deribit"])
    api.exposure_table_view("BTC", "RAW", "gamma", "2026-09-01", 0, 3650, None, ["deribit"])
    api.exposure_table_view("BTC", "RAW", "gamma", None, 1, 30, None, ["deribit"])
    api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])

    assert calls == [
        ("gamma", None, 0, 3650),
        ("delta", None, 0, 3650),
        ("gamma", "2026-09-01", 0, 3650),
        ("gamma", None, 1, 30),
    ]


def test_exposure_table_read_model_preserves_last_payload_on_transient_empty_refresh(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    key = api._read_model_key("exposure-table", api._EXPOSURE_TABLE_READ_MODEL_CONTRACT, "BTC", "RAW", "gamma", "ALL", 0, 3650, "deribit")
    old_payload = _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": 2.0}])
    api._write_read_model(key, "exposure-table", old_payload, stored_at=api.time() - 120.0)

    def transient_empty(*_args, **_kwargs):
        payload = _exposure_table_payload(cells=[])
        payload["state"] = DataState.PARTIAL_HISTORY.value
        payload["sync_state"] = "PARTIAL"
        payload["coverage"] = {"discovered_cells": 1, "usable_cells": 0, "missing_value_cells": 1, "expected_cells": 1, "observed_cells": 0, "missing_cells": 1, "coverage_ratio": 0.0}
        return payload

    monkeypatch.setattr(api, "_exposure_table_payload", transient_empty)

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()
    stored = api._read_model_from_disk(key)

    assert response == old_payload
    assert stored is not None
    assert stored[1] == old_payload


def test_exposure_table_read_model_publishes_complete_matrix_from_partial_history(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    key = api._read_model_key("exposure-table", api._EXPOSURE_TABLE_READ_MODEL_CONTRACT, "BTC", "RAW", "gamma", "ALL", 0, 3650, "deribit")
    old_payload = _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": 2.0}])
    api._write_read_model(key, "exposure-table", old_payload, stored_at=api.time() - 120.0)
    current = _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": 3.0}])
    current.update({"state": DataState.PARTIAL_HISTORY.value, "sync_state": "PARTIAL", "updated_at": "2026-08-12T12:01:00Z"})
    monkeypatch.setattr(api, "_exposure_table_payload", lambda *_args, **_kwargs: current)

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()

    assert response == old_payload
    assert api._read_model_from_disk(key)[1] == current


def test_exposure_table_read_model_rejects_live_cells_with_only_null_values(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    key = api._read_model_key("exposure-table", api._EXPOSURE_TABLE_READ_MODEL_CONTRACT, "BTC", "RAW", "gamma", "ALL", 0, 3650, "deribit")
    old_payload = _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": 2.0}])
    api._write_read_model(key, "exposure-table", old_payload, stored_at=api.time() - 120.0)
    monkeypatch.setattr(
        api,
        "_exposure_table_payload",
        lambda *_args, **_kwargs: _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": None}]),
    )

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()

    assert response == old_payload
    assert api._read_model_from_disk(key)[1] == old_payload


def test_exposure_table_read_model_publishes_factual_cells_without_filling_unknown_cell(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("exposure-table", "partial-factual")
    old = _exposure_table_payload(cells=[{"strike": 68000., "expiry": "2026-09-01", "value": 2.}])
    api._write_read_model(key, "exposure-table", old, stored_at=api.time()-120)
    current = _exposure_table_payload(cells=[
        {"strike": 68000., "expiry": "2026-09-01", "value": 3.},
        {"strike": 69000., "expiry": "2026-09-01", "value": None},
    ])
    current.update({"updated_at": "2026-08-12T12:01:00Z", "generation_id": "new-factual-generation",
                    "coverage": {"discovered_cells": 2, "usable_cells": 1, "missing_value_cells": 1, "coverage_ratio": 0.5}})
    api._read_model_payload("exposure-table", ("partial-factual",), 5,
                            lambda: current, api._exposure_table_payload_usable)
    _wait_for_read_model_idle(key)
    stored = api._read_model_from_disk(key)[1]
    assert stored == current, "One unknown cell must not freeze all observed cells on an old generation"
    assert stored["cells"][1]["value"] is None


def test_exposure_table_read_model_accepts_terminal_or_new_live_factual_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    key = api._read_model_key("exposure-table", api._EXPOSURE_TABLE_READ_MODEL_CONTRACT, "BTC", "RAW", "gamma", "ALL", 0, 3650, "deribit")
    old_payload = _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": 2.0}, {"strike": 70000.0, "expiry": "2026-09-01", "value": 1.0}])
    api._write_read_model(key, "exposure-table", old_payload, stored_at=api.time() - 120.0)
    terminal = _exposure_table_payload(cells=[])
    terminal["sync_state"] = "NO_DATA"
    monkeypatch.setattr(api, "_exposure_table_payload", lambda *_args, **_kwargs: terminal)

    api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()
    assert api._read_model_from_disk(key)[1] == terminal
    api._write_read_model(key, "exposure-table", old_payload, stored_at=api.time() - 120.0)
    fresh_payload = _exposure_table_payload(cells=[{"strike": 68000.0, "expiry": "2026-09-01", "value": 3.0}])
    monkeypatch.setattr(api, "_exposure_table_payload", lambda *_args, **_kwargs: fresh_payload)

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])
    _wait_for_read_model_idle(key)
    with api._read_model_guard:
        api._read_model_memory.clear()

    assert api._read_model_from_disk(key)[1] == fresh_payload
    assert response == old_payload


def test_overview_flow_endpoint_uses_persisted_read_model(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0
    snapshot = MarketSnapshot(
        pd.DataFrame(),
        "RAW OKX",
        ("okx",),
        (),
        DataState.LIVE,
        "2026-08-26T08:01:00Z",
    )
    trades = pd.DataFrame([{
        "exchange": "okx",
        "instrument": "BTC-USD_UM-260826-68000-C",
        "timestamp": "2026-08-26T08:01:00Z",
        "price": 120.0,
        "size": 2.0,
        "side": "BUY",
        "option_type": "C",
        "premium_usd": 240.0,
        "contract_multiplier": 0.01,
        "underlying_price": 67_900.0,
    }])

    def load_flow(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return snapshot, trades

    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    monkeypatch.setattr(api, "_load_live_flow_window", load_flow)

    first = api.overview_flow_view("BTC", 1, 5, None, ["okx"])
    with api._read_model_guard:
        api._read_model_memory.clear()
    second = api.overview_flow_view("BTC", 1, 5, None, ["okx"])

    assert calls == 1
    assert first["records"] == second["records"]
    assert first["records"][0]["calls"] == 0.02


def test_volatility_index_endpoint_uses_read_model_and_preserves_response_model(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def read_model(name, identity_parts, *_args):
        captured["name"] = name
        captured["identity_parts"] = identity_parts
        return _volatility_payload()

    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    monkeypatch.setattr(api, "_read_model_payload", read_model)

    response = asyncio.run(api.volatility_index("BTC", 30.0, "AGGREGATED", None, None))

    assert captured["name"] == "volatility-index"
    assert captured["identity_parts"] == ("BTC", "AGGREGATED", 30.0, "independent-history-v6-current-closed-rv", "recorded", "okx")
    assert VolatilityIndexResponse(**response).symbol == "BTC"
    assert "reference" not in response


def test_vi_quote_publication_refreshes_visible_scope_without_another_ui_request(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_vi_visible_model", None, raising=False)
    monkeypatch.setattr(api, "_vi_pending_snapshot", None, raising=False)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx", "deribit"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda *_args: _volatility_payload())
    captured = []
    def build(_symbol, _target, _venues, mode, *, raw_snapshot=None, **_kwargs):
        captured.append(raw_snapshot)
        return {**_volatility_payload(), "mode": mode, "generation_id": raw_snapshot.generation_id,
                "timestamp": raw_snapshot.updated_at}
    monkeypatch.setattr(api, "_volatility_index_payload", build)
    asyncio.run(api.volatility_index("BTC", 30., "RAW", None, ["okx"], "recorded"))
    raw = api.MarketSnapshot(pd.DataFrame({"exchange": ["okx", "deribit"],
        "timestamp": ["2026-10-19T00:00:00Z", "2026-10-19T00:00:01Z"]}), "RAW", ("okx", "deribit"),
        updated_at="2026-10-19T00:00:01Z", requested_venues=("okx", "deribit"), generation_id="new-quotes")
    api._refresh_visible_vi("BTC", raw)
    key = api._read_model_key("volatility-index", "BTC", "RAW", 30., api._VOLATILITY_INDEX_READ_MODEL_CONTRACT, "recorded", "okx")
    _wait_for_read_model_idle(key)
    assert len(captured) == 1
    assert captured[0].chain.exchange.tolist() == ["okx"]
    assert pd.Timestamp(captured[0].updated_at) == pd.Timestamp("2026-10-19T00:00:00Z")
    assert api._read_model_snapshot(key)[1]["generation_id"] == "new-quotes"
    api._refresh_visible_vi("ETH", raw)
    assert len(captured) == 1
    monkeypatch.setattr(api, "monotonic", lambda: float("inf"))
    api._refresh_visible_vi("BTC", raw)
    assert len(captured) == 1  # Expired viewport lease must not create background work.


@pytest.mark.parametrize("fail_first", [False, True])
def test_vi_keeps_one_latest_pending_generation_and_releases_flight_on_error(tmp_path, monkeypatch, fail_first):
    _reset_read_models(monkeypatch, tmp_path)
    started, release = Event(), Event()
    calls = []
    key = api._read_model_key("volatility-index", "pending-unit")
    def build(snapshot):
        calls.append(snapshot.generation_id)
        if len(calls) == 1:
            started.set()
            assert release.wait(2)
            if fail_first:
                raise RuntimeError("controlled first failure")
        return {**_volatility_payload(), "generation_id": snapshot.generation_id, "timestamp": snapshot.updated_at}
    monkeypatch.setattr(api, "_vi_visible_model", (key, "BTC", build, api.monotonic()))
    def snapshot(index):
        return MarketSnapshot(pd.DataFrame(), "RAW", (), updated_at=f"2026-10-19T00:00:0{index}Z", generation_id=f"g{index}")
    api._refresh_visible_vi("BTC", snapshot(1))
    assert started.wait(1)
    api._refresh_visible_vi("BTC", snapshot(2))
    api._refresh_visible_vi("BTC", snapshot(3))
    api._refresh_visible_vi("BTC", snapshot(2))  # Late older arrival cannot replace the pending latest.
    release.set()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        stored = api._read_model_snapshot(key)
        if stored and stored[1]["generation_id"] == "g3":
            break
        time.sleep(.01)
    _wait_for_read_model_idle(key)
    assert calls == ["g1", "g3"]
    assert api._vi_pending_snapshot is None
    assert api._read_model_snapshot(key)[1]["generation_id"] == "g3"


def test_vi_retains_newer_market_clock_when_an_old_generation_finishes_late():
    baseline = {**_volatility_payload(), "timestamp": "2026-10-19T00:01:00Z", "generation_id": "new"}
    candidate = {**_volatility_payload(), "timestamp": "2026-10-19T00:00:00Z", "generation_id": "old"}
    result = api._merge_partial_flow_payload("volatility-index", baseline, candidate)
    assert result["generation_id"] == "new"
    assert result["timestamp"] == baseline["timestamp"]


def test_vi_current_view_does_not_wait_for_slow_metric_history(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    entered, release = Event(), Event()
    def history(*_args, **_kwargs):
        entered.set()
        assert release.wait(2)
        return pd.DataFrame({"timestamp": ["2026-10-19T00:00:00Z"], "vi_value": [40.]})
    monkeypatch.setattr(api, "load_option_metric_history", history)
    try:
        assert api._vi_metric_history("BTC", "slow-metrics").empty
        assert entered.wait(1)
    finally:
        release.set()
    _wait_for_read_model_idle(api._read_model_key("vi-metrics", "BTC", "slow-metrics", api.RV_METHODOLOGY_VERSION))
    assert api._vi_metric_history("BTC", "slow-metrics").vi_value.tolist() == [40.]


def test_volatility_index_history_scope_identity_does_not_read_legacy_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    legacy_key = api._read_model_key("volatility-index", "BTC", "AGGREGATED", 30.0, "okx")
    legacy_payload = {**_volatility_payload(), "history_scope_id": "legacy-scope", "timestamp": "2026-08-26T07:00:00Z"}
    api._write_read_model(legacy_key, "volatility-index", legacy_payload, stored_at=api.time())
    calls = 0

    def build() -> dict[str, object]:
        nonlocal calls
        calls += 1
        return _volatility_payload()

    payload = api._read_model_payload(
        "volatility-index",
        ("BTC", "AGGREGATED", 30.0, "provenance-v3", "okx"),
        60.0,
        build,
    )

    assert calls == 1
    assert payload["history_scope_id"] == "vi-history-scope-btc-aggregated-okx-30d"
    assert payload["timestamp"] == "2026-08-26T08:00:00Z"


def test_market_chain_second_request_uses_materialized_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(_venues, mode, view, limit) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "symbol": "ALL",
            "scope": mode,
            "venues": ["okx"],
            "state": "LIVE",
            "updated_at": "2026-08-26T08:00:00Z",
            "analytics": {},
            "records": [{"exchange": "okx", "instrument": f"BTC-{view}-{limit}"}],
        }

    monkeypatch.setattr(api, "_market_chain_payload", build)

    first = api.market_chain("RAW", "OI", 500, None, None, ["okx"])
    assert first["state"] == "SYNCHRONIZING"
    _wait_for_read_model_idle(api._read_model_key("market-chain", "ALL", "RAW", "OI", "oi-history-scope-v18-side-totals", 500, "okx"))
    second = api.market_chain("RAW", "OI", 500, None, None, ["okx"])
    third = api.market_chain("RAW", "OI", 500, None, None, ["okx"])

    assert calls == 1
    assert second == third
    assert second["records"] == [{"exchange": "okx", "instrument": "BTC-OI-500"}]


def test_market_chain_cold_request_does_not_wait_for_history_producer(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    entered, release = Event(), Event()
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(*_args):
        entered.set()
        assert release.wait(2)
        return {"symbol": "ALL", "scope": "RAW", "state": "LIVE", "records": [{"instrument": "verified"}]}

    monkeypatch.setattr(api, "_market_chain_payload", build)
    key = api._read_model_key("market-chain", "ALL", "RAW", "SCREENER", "screener-delta-v4-volume-units", "ALL", "okx")
    try:
        started = time.monotonic()
        response = api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])
        assert time.monotonic() - started < .5
        assert entered.wait(1)
        assert response["state"] == "SYNCHRONIZING" and response["records"] == []
        assert response["generation_id"] is None and response["updated_at"] == ""
        assert response["requested_venues"] == ["okx"] and response["venues"] == []
        assert response["completeness"]["complete"] is False
    finally:
        release.set()
        _wait_for_read_model_idle(key)
    assert api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])["records"] == [{"instrument": "verified"}]


@pytest.mark.parametrize("failure", [False, True])
def test_market_chain_cold_completion_is_empty_or_failed_not_perpetually_pending(tmp_path, monkeypatch, failure):
    from fastapi import HTTPException

    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(*_args):
        if failure:
            raise RuntimeError("private implementation detail")
        return {"symbol": "ALL", "scope": "RAW", "state": "LIVE", "records": []}

    monkeypatch.setattr(api, "_market_chain_payload", build)
    assert api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])["state"] == "SYNCHRONIZING"
    key = api._read_model_key("market-chain", "ALL", "RAW", "SCREENER", "screener-delta-v4-volume-units", "ALL", "okx")
    _wait_for_read_model_idle(key)
    if failure:
        with pytest.raises(HTTPException) as error:
            api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])
        assert error.value.status_code == 502
        assert "private" not in error.value.detail
        stored_at = api._read_model_snapshot(key)[0]
        monkeypatch.setattr(api, "time", lambda: stored_at + 8.)
        monkeypatch.setattr(api, "_market_chain_payload", lambda *_: {"records": [{"instrument": "recovered"}]})
        with pytest.raises(HTTPException):
            api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])
        _wait_for_read_model_idle(key)
        assert api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])["records"] == [{"instrument": "recovered"}]
    else:
        result = api.market_chain("RAW", "SCREENER", None, None, None, ["okx"])
        assert result["records"] == [] and result["state"] == "LIVE"
        assert not result.get("updating")


def test_market_chain_failure_retains_market_clock_without_a_false_publication(tmp_path, monkeypatch):
    _reset_read_models(monkeypatch, tmp_path)
    retained = {"records": [{"instrument": "factual"}], "generation_id": "g1", "updated_at": "2026-10-01T00:00Z"}
    key = api._read_model_key("market-chain", "retained")
    api._write_read_model(key, "market-chain", retained, stored_at=1.)
    published = []
    monkeypatch.setattr(api, "_mark_read_model_publication", published.append)
    failure = {"records": [], "state": "FAILED", "_market_chain_error": True}
    result = api._read_model_payload("market-chain", ("retained",), 0., lambda: failure)
    _wait_for_read_model_idle(key)
    assert result == retained and api._read_model_snapshot(key) == (1., retained)
    assert published == []


def test_market_chain_oi_ignores_pre_delta_volume_unit_cache(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["delta"]))
    api._read_model_payload(
        "market-chain",
        ("ALL", "RAW", "OI", "oi-history-scope-v11-delta-volume-units", 500, "delta"),
        60.0,
        lambda: {"records": [{"instrument": "old-delta-volume"}]},
    )
    monkeypatch.setattr(
        api,
        "_market_chain_payload",
        lambda *_args: {"records": [{"instrument": "corrected-delta-volume"}]},
    )

    payload = api.market_chain("RAW", "OI", 500, None, None, ["delta"])
    assert payload["records"] == []
    _wait_for_read_model_idle(api._read_model_key("market-chain", "ALL", "RAW", "OI", "oi-history-scope-v18-side-totals", 500, "delta"))
    payload = api.market_chain("RAW", "OI", 500, None, None, ["delta"])
    assert payload["records"][0]["instrument"] == "corrected-delta-volume"


def test_interval_flow_second_request_uses_materialized_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(symbol, _market_wide, _venues, hours, limit, _mode="RAW", _date=None) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "symbol": symbol,
            "scope": "RAW OKX",
            "venues": ["okx"],
            "state": "LIVE",
            "updated_at": "2026-08-26T08:00:00Z",
            "rows": [{"exchange": "okx", "bucket": f"{hours}-{limit}"}],
        }

    monkeypatch.setattr(api, "_interval_flow_payload", build)

    first = api.interval_flow_view("ALL", 24, 1_000, None, ["okx"])
    second = api.interval_flow_view("ALL", 24, 1_000, None, ["okx"])

    assert calls == 1
    assert first == second


def test_interval_flow_read_models_separate_mode_and_date(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(symbol, _market_wide, _venues, _hours, _limit, mode="RAW", selected_date=None) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"symbol": symbol, "mode": mode, "date": str(selected_date), "rows": [{"bucket": "ok"}]}

    monkeypatch.setattr(api, "_interval_flow_payload", build)

    api.interval_flow_view("ALL", 24, 1_000, None, ["okx"])
    api.interval_flow_view("ALL", 24, 1_000, None, ["okx"])
    api.interval_flow_view("ALL", 24, 1_000, None, ["okx"], "AGGREGATED")
    api.interval_flow_view("ALL", 24, 1_000, None, ["okx"], "RAW", date(2026, 8, 26))

    assert calls == 3


def test_delta_flow_second_request_uses_materialized_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(symbol, _venues, days, interval) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "symbol": symbol,
            "scope": "RAW OKX",
            "venues": ["okx"],
            "state": "LIVE",
            "updated_at": "2026-08-26T08:00:00Z",
            "interval_minutes": interval,
            "rows": [{"bucket": f"{days}-{interval}", "signed_delta_usd": 42.0}],
        }

    monkeypatch.setattr(api, "_delta_flow_payload", build)

    first = api.delta_flow_view("BTC", 7, 5, None, ["okx"])
    second = api.delta_flow_view("BTC", 7, 5, None, ["okx"])

    assert calls == 1
    assert first == second


def test_venue_exposure_profile_second_request_uses_materialized_snapshot(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    calls = 0
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))

    def build(symbol, greek, expiry, dte_max, display, lookback, _venues, mode) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "symbol": symbol,
            "greek": greek,
            "expiry": expiry,
            "dte_max": dte_max,
            "display": display,
            "lookback_minutes": lookback,
            "mode": mode,
            "rows": [{"strike": 68_000.0, "value": 1.0}],
        }

    monkeypatch.setattr(api, "_venue_exposure_profile_payload", build)

    first = api.venue_exposure_profile_view("BTC", "gamma", None, 3650, "absolute", 0, None, ["okx"])
    second = api.venue_exposure_profile_view("BTC", "gamma", None, 3650, "absolute", 0, None, ["okx"])
    aggregated = api.venue_exposure_profile_view("BTC", "gamma", None, 3650, "absolute", 0, None, ["okx"], "AGGREGATED")

    assert calls == 2
    assert first == second
    assert aggregated["mode"] == "AGGREGATED"


def test_flow_alerts_stale_snapshot_refreshes_without_blocking(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("flow-alerts", "ALL", 500, "okx")
    old_payload = {
        "symbol": "ALL",
        "scope": "RAW OKX",
        "venues": ["okx"],
        "state": "LIVE",
        "updated_at": "2026-08-26T08:00:00Z",
        "diagnostics": {},
        "alerts": [{"exchange": "okx", "instrument": "BTC-OLD"}],
    }
    api._write_read_model(key, "flow-alerts", old_payload, stored_at=api.time() - 120.0)
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    started = Event()
    release = Event()
    calls = 0

    def build(_symbol, _market_wide, _venues, _limit) -> dict[str, object]:
        nonlocal calls
        calls += 1
        started.set()
        release.wait(timeout=2.0)
        return {
            **old_payload,
            "alerts": [{"exchange": "okx", "instrument": "BTC-NEW"}],
        }

    monkeypatch.setattr(api, "_flow_alerts_payload", build)

    started_at = time.perf_counter()
    try:
        first = api.flow_alerts("ALL", 500, None, ["okx"])
        elapsed = time.perf_counter() - started_at
        second = api.flow_alerts("ALL", 500, None, ["okx"])
    finally:
        release.set()

    assert first == old_payload
    assert second == old_payload
    assert elapsed < 0.2
    assert started.wait(timeout=1.0)
    assert calls == 1
    _wait_for_read_model_idle(key)


def test_flow_alerts_empty_diagnostic_snapshot_is_usable_read_model(tmp_path, monkeypatch) -> None:
    _reset_read_models(monkeypatch, tmp_path)
    key = api._read_model_key("flow-alerts", "ALL", 500, "okx")
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    calls = 0

    def build(_symbol, _market_wide, _venues, _limit) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "symbol": "ALL",
            "scope": "RAW OKX",
            "venues": ["okx"],
            "state": "NO_DATA",
            "updated_at": "2026-08-26T08:00:00Z",
            "diagnostics": {"incoming_prints": 3, "real_option_prints": 3, "qualifying_patterns": 0},
            "alerts": [],
        }

    monkeypatch.setattr(api, "_flow_alerts_payload", build)

    first = api.flow_alerts("ALL", 500, None, ["okx"])
    second = api.flow_alerts("ALL", 500, None, ["okx"])

    assert first == second
    assert calls == 1
    assert api._read_model_snapshot(key) is not None
