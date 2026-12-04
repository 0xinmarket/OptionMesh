from __future__ import annotations

import asyncio

import pandas as pd
import pytest
import requests

from app import api
from app.core.capabilities import DataState
from app.services.market_models import CandleHistory
from app.services import market


@pytest.mark.parametrize("origin", ["BYBIT", "BYBIT · LOCAL CACHE"])
def test_async_refresh_respects_existing_network_cache_without_freezing_disk_restore(monkeypatch, origin):
    from types import SimpleNamespace
    key = ("BTC", "5m", 50)
    frame = market._canonical_candles([{"timestamp": 1720000000000, "close": 101}], "BTC", "5m", "BYBIT")
    history = CandleHistory(frame, "BTC", "5m", origin, DataState.LIVE, "2024-07-03T09:46:40+00:00")
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=False))
    monkeypatch.setattr(market, "_candle_cache", {key: (market.monotonic(), history)})
    monkeypatch.setattr(market, "_candle_refreshing", {("BTC", "5m")})
    if origin == "BYBIT":
        monkeypatch.setattr(market, "MarketRepository", lambda: pytest.fail("Fresh online history was re-read and rewritten"))
    else:
        calls = []
        monkeypatch.setattr(market, "_load_public_candles_network_first", lambda *args, **kwargs: calls.append(kwargs))
    market._refresh_public_candles(key)
    if origin != "BYBIT":
        assert calls == [{"force_refresh": True}]
    assert market._candle_cache[key][1].updated_at == history.updated_at
    assert not market._candle_refreshing


def test_stopping_cancels_queued_candle_network_work_but_keeps_retained_data(monkeypatch):
    from types import SimpleNamespace
    key = ("BTC", "5m", 50)
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(market, "_candle_refreshing", {("BTC", "5m")})
    monkeypatch.setattr(market, "_load_public_candles_network_first", lambda *a, **k: pytest.fail("Queued network request started during shutdown"))
    monkeypatch.setattr(market, "_candle_refresh_executor", SimpleNamespace(submit=lambda *a: pytest.fail("New candle job enqueued during shutdown")))
    market._refresh_public_candles(key)
    market._schedule_candle_refresh(key)
    assert not market._candle_refreshing


class _Repository:
    cached = pd.DataFrame()
    written = pd.DataFrame()
    raw_payload: object | None = None

    def write_raw(self, _: str, __: str, payload: object) -> None:
        type(self).raw_payload = payload

    def write_frame(self, _: str, __: str, ___: str, frame: pd.DataFrame) -> None:
        type(self).written = frame.copy()

    def latest_frame(self, _: str, __: str, ___: str, *, candle_limit=None) -> pd.DataFrame:
        return type(self).cached.copy()


def test_retained_candles_push_requested_window_to_storage_without_network(monkeypatch):
    calls = []
    facts = market._canonical_candles([
        {"timestamp": 1720000000000 + index * 300000, "close": 101, "open": 100,
         "high": 102, "low": 99, "volume": 1} for index in range(600)
    ], "BTC", "5m", "BYBIT")

    class Repository:
        def latest_frame(self, layer, exchange, dataset, *, candle_limit=None):
            calls.append((layer, exchange, dataset, candle_limit))
            assert candle_limit == 400, "Window not passed to the storage reader"
            return facts.tail(candle_limit).reset_index(drop=True)

    monkeypatch.setattr(market, "MarketRepository", Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_schedule_candle_refresh", lambda *_: pytest.fail("Unexpected refresh"))
    snapshot = market.load_public_candles_cache_first("BTC", "5m", 400, refresh_on_miss=False)
    assert calls == [("normalized", "all", "spot_candles_btc_5m", 400)]
    pd.testing.assert_frame_equal(snapshot.candles, facts.tail(400).reset_index(drop=True), check_exact=True)
    assert snapshot.source == "BYBIT · LOCAL CACHE"
    snapshot.candles.loc[0, "close"] = 999
    assert market._candle_cache[("BTC", "5m", 400)][1].candles.close.eq(101).all()


def _bybit_page() -> dict[str, object]:
    return {
        "retCode": 0,
        "result": {
            "list": [
                ["1720000300000", "101", "104", "100", "103", "12", "1236"],
                ["1720000000000", "100", "102", "99", "101", "10", "1010"],
            ]
        },
    }


def _bybit_eth_page() -> dict[str, object]:
    return {
        "retCode": 0,
        "result": {
            "list": [
                ["1787778300000", "2465.49", "2469.29", "2461.50", "2466.32", "213.96529", "526998.12"],
                ["1787778000000", "2460.71", "2463.54", "2458.65", "2462.12", "238.70631", "587649.44"],
            ]
        },
    }


def _bybit_btc_valued_page() -> dict[str, object]:
    return {
        "retCode": 0,
        "result": {
            "list": [
                ["1787778300000", "78910.00", "79020.00", "78840.00", "78992.50", "12.0", "947910.0"],
            ]
        },
    }


@pytest.fixture(autouse=True)
def _disable_candle_reference(monkeypatch) -> None:
    monkeypatch.setattr(market, "_candle_reference_price", lambda *_: None)


def test_public_candles_parse_sort_and_persist(monkeypatch) -> None:
    _Repository.cached = pd.DataFrame()
    _Repository.written = pd.DataFrame()
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_request_json", lambda *_: _bybit_page())

    snapshot = market.load_public_candles("btc", "5m", 50)

    assert snapshot.source == "BYBIT"
    assert snapshot.state is DataState.PARTIAL_HISTORY
    assert list(snapshot.candles["close"]) == [101, 103]
    assert snapshot.candles["timestamp"].is_monotonic_increasing
    assert set(snapshot.candles["symbol"]) == {"BTC"}
    assert not _Repository.written.empty


def test_public_candles_requests_eth_pair_and_retains_eth_payload_values(monkeypatch) -> None:
    _Repository.cached = pd.DataFrame()
    _Repository.written = pd.DataFrame()
    calls: list[dict[str, str]] = []
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_candle_reference_price", lambda symbol: 2_460.0 if symbol == "ETH" else None)

    def request_json(_: str, params: dict[str, str]) -> object:
        calls.append(dict(params))
        return _bybit_eth_page()

    monkeypatch.setattr(market, "_request_json", request_json)

    snapshot = market.load_public_candles("eth", "5m", 50)

    assert calls[0]["symbol"] == "ETHUSDT"
    assert snapshot.symbol == "ETH"
    assert snapshot.source == "BYBIT"
    assert list(snapshot.candles["close"]) == [2462.12, 2466.32]
    assert set(_Repository.written["symbol"]) == {"ETH"}


def test_public_candles_rejects_eth_labelled_btc_price_payload(monkeypatch) -> None:
    _Repository.cached = pd.DataFrame()
    _Repository.written = pd.DataFrame()
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_candle_reference_price", lambda symbol: 2_460.0 if symbol == "ETH" else None)
    monkeypatch.setattr(market, "_request_json", lambda *_: _bybit_btc_valued_page())

    with pytest.raises(RuntimeError, match="ETH public candle close 78992.50 is inconsistent"):
        market.load_public_candles("ETH", "5m", 50)

    assert _Repository.written.empty


def test_public_candles_skip_polluted_eth_cache_and_reload_real_eth_payload(monkeypatch) -> None:
    _Repository.cached = market._canonical_candles(
        [{"timestamp": 1787778300000, "open": 78910, "high": 79020, "low": 78840, "close": 78992.5, "volume": 12}],
        "ETH",
        "5m",
        "BYBIT",
    )
    _Repository.written = pd.DataFrame()
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_candle_reference_price", lambda symbol: 2_460.0 if symbol == "ETH" else None)
    monkeypatch.setattr(market, "_request_json", lambda *_: _bybit_eth_page())

    snapshot = market.load_public_candles("ETH", "5m", 50)

    assert snapshot.state is DataState.PARTIAL_HISTORY
    assert snapshot.source == "BYBIT"
    assert snapshot.candles.iloc[-1]["close"] == 2466.32
    assert set(_Repository.written["symbol"]) == {"ETH"}


def test_public_candles_fall_back_to_persisted_cache(monkeypatch) -> None:
    cached = market._canonical_candles(
        [{"timestamp": 1720000000000, "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}],
        "BTC",
        "5m",
        "OKX",
    )
    _Repository.cached = cached
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_schedule_candle_refresh", lambda *_: None)
    monkeypatch.setattr(market, "_request_json", lambda *_: (_ for _ in ()).throw(requests.ConnectionError("offline")))

    snapshot = market._load_public_candles_network_first("BTC", "5m", 50)

    assert snapshot.state is DataState.PARTIAL_HISTORY
    assert snapshot.source == "OKX · LOCAL CACHE"
    assert snapshot.candles.iloc[0]["close"] == 101
    assert snapshot.updated_at == "2024-07-03T09:46:40+00:00"
    assert snapshot.attempted_sources == ("BYBIT", "OKX", "BINANCE")
    assert snapshot.failed_sources == ("BYBIT", "OKX", "BINANCE")


def test_public_candles_serve_persisted_before_network(monkeypatch) -> None:
    cached = market._canonical_candles(
        [{"timestamp": 1720000000000, "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}],
        "BTC",
        "5m",
        "OKX",
    )
    _Repository.cached = cached
    scheduled: list[tuple[str, str, int]] = []
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_candle_cache", {})
    monkeypatch.setattr(market, "_schedule_candle_refresh", lambda key: scheduled.append(key))
    monkeypatch.setattr(market, "_request_json", lambda *_: (_ for _ in ()).throw(AssertionError("network must be background-only")))

    snapshot = market.load_public_candles("BTC", "5m", 50)

    assert snapshot.state is DataState.PARTIAL_HISTORY
    assert snapshot.candles.iloc[0]["close"] == 101
    assert scheduled == [("BTC", "5m", 50)]


def test_public_candle_refresh_failure_keeps_last_factual_history(monkeypatch) -> None:
    key = ("BTC", "5m", 50)
    frame = market._canonical_candles(
        [{"timestamp": 1720000000000, "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}],
        "BTC", "5m", "BYBIT",
    )
    history = CandleHistory(frame, "BTC", "5m", "BYBIT", DataState.LIVE, "2024-07-03T09:46:40+00:00")
    monkeypatch.setattr(
        market, "_load_public_candles_network_first",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("providers unavailable")),
    )
    market._candle_cache[key] = (0.0, history)
    try:
        market._refresh_public_candles(key)
        retained = market._candle_cache[key][1]
    finally:
        market._candle_cache.pop(key, None)

    assert retained.updated_at == history.updated_at
    assert retained.candles.equals(history.candles)


def test_candle_api_cold_miss_returns_synchronizing_without_network_wait(monkeypatch) -> None:
    called: list[tuple[str, str, int, bool]] = []

    def cache_first(symbol: str, interval: str, limit: int, *, refresh_retained: bool) -> CandleHistory:
        called.append((symbol, interval, limit, refresh_retained))
        return CandleHistory(pd.DataFrame(), symbol, interval, "LOCAL CACHE MISS · REFRESHING", DataState.SYNCHRONIZING)

    monkeypatch.setattr(api, "load_public_candles_cache_first", cache_first)
    monkeypatch.setattr(api, "load_public_candles", lambda *_: (_ for _ in ()).throw(AssertionError("network fallback must not run")))

    payload = asyncio.run(api.candle_history("BTC", "5m", 50))

    assert called == [("BTC", "5m", 50, True)]
    assert payload["state"] == "SYNCHRONIZING"
    assert payload["records"] == []


def test_candle_api_metadata_uses_factual_buckets_and_latest_timestamp(monkeypatch) -> None:
    frame = pd.DataFrame({
        "timestamp": ["2026-09-01T00:00:00Z", "2026-09-01T00:10:00Z", "2026-09-01T00:10:00Z"],
        "open": [100.0, 101.0, 101.0], "high": [101.0, 102.0, 102.0],
        "low": [99.0, 100.0, 100.0], "close": [100.5, 101.5, 101.5], "volume": [1.0, 2.0, 2.0],
    })
    snapshot = CandleHistory(
        frame, "BTC", "5m", "BYBIT", DataState.LIVE, "not-a-candle-time",
        ("BYBIT", "OKX"), ("BYBIT",),
    )
    monkeypatch.setattr(api, "load_public_candles_cache_first", lambda *_args, **_kwargs: snapshot)

    payload = asyncio.run(api.candle_history("BTC", "5m", 50))

    assert payload["updated_at"] == "2026-09-01T00:10:00+00:00"
    assert payload["meta"] == {
        "requested_limit": 50,
        "returned_records": 3,
        "earliest_observation": "2026-09-01T00:00:00+00:00",
        "latest_observation": "2026-09-01T00:10:00+00:00",
        "expected_buckets": 3,
        "missing_buckets": 1,
        "duplicate_buckets": 1,
        "volume_unit": "BTC",
        "attempted_sources": ["BYBIT", "OKX"],
        "failed_sources": ["BYBIT"],
    }
