from __future__ import annotations

from threading import Event, Thread
from time import monotonic
from types import SimpleNamespace

import pandas as pd

from app.core.capabilities import DataState
from app.services import market


def test_quote_scheduler_stopped_does_not_start_new_network_work(monkeypatch):
    monkeypatch.setattr(market, "CONNECTORS", SimpleNamespace(stopping=True))
    monkeypatch.setattr(market, "_quote_refreshing", False)
    monkeypatch.setattr(market, "Thread", lambda **_: (_ for _ in ()).throw(
        AssertionError("quote refresh created after stop")))
    market._refresh_public_quotes_in_background(("BTC",))
    assert market._quote_refreshing is False


def test_shutdown_waits_for_quote_refresh_without_restarting_it(monkeypatch):
    import pytest
    registry = SimpleNamespace(stopping=False)
    entered, release = Event(), Event()
    monkeypatch.setattr(market, "CONNECTORS", registry)
    monkeypatch.setattr(market, "_quote_refreshing", False)
    monkeypatch.setattr(market, "_quote_refresh_thread", None)
    monkeypatch.setattr(market, "_market_refresh_thread", None)
    calls = []

    def refresh(assets):
        calls.append(assets)
        entered.set()
        assert release.wait(2)

    monkeypatch.setattr(market, "load_public_quotes", refresh)
    market._refresh_public_quotes_in_background(("BTC",))
    try:
        assert entered.wait(2)
        registry.stopping = True
        with pytest.raises(TimeoutError, match="public-quotes-refresh"):
            market.wait_for_market_refreshes(timeout=.001)
        market._refresh_public_quotes_in_background(("ETH",))
    finally:
        release.set()
        market.wait_for_market_refreshes(timeout=2)
    assert calls == [("BTC",)]
    assert market._quote_refreshing is False
    assert not market._quote_refresh_thread.is_alive()


class _Repository:
    cached = pd.DataFrame()
    written = pd.DataFrame()

    def write_raw(self, *_: object) -> None: pass

    def write_frame(self, _: str, __: str, dataset: str, frame: pd.DataFrame) -> None:
        if dataset == "underlying_quotes":
            type(self).written = frame.copy()

    def latest_frame(self, _: str, __: str, dataset: str) -> pd.DataFrame:
        return type(self).cached.copy() if dataset == "underlying_quotes" else pd.DataFrame()


def _connector(prices: dict[str, float]):
    class Connector:
        def __init__(self, _: dict[str, str]) -> None:
            self.raw_events: list[dict[str, object]] = []

        def get_underlying_quote(self, symbol: str) -> float | None:
            self.raw_events.append({"symbol": symbol, "value": prices.get(symbol)})
            return prices.get(symbol)

        def close(self) -> None: pass

    return Connector


class _OfflineConnector:
    def __init__(self, _: dict[str, str]) -> None:
        self.raw_events: list[dict[str, object]] = []

    def get_underlying_quote(self, _: str) -> float | None:
        raise RuntimeError("offline")

    def close(self) -> None: pass


def test_public_quotes_use_live_provider_median_and_persist(monkeypatch) -> None:
    _Repository.cached = pd.DataFrame()
    _Repository.written = pd.DataFrame()
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_quote_cache", None)
    monkeypatch.setitem(market.CONNECTOR_TYPES, "deribit", _connector({"BTC": 100, "ETH": 20, "SOL": 5}))
    monkeypatch.setitem(market.CONNECTOR_TYPES, "okx", _connector({"BTC": 102, "ETH": 22, "SOL": 7}))
    monkeypatch.setitem(market.CONNECTOR_TYPES, "bybit", _connector({"BTC": 101, "ETH": 21, "SOL": 6}))

    snapshot = market.load_public_quotes()

    assert snapshot.quotes == {"BTC": 101.0, "ETH": 21.0, "SOL": 6.0}
    assert snapshot.state is DataState.LIVE
    assert snapshot.scope == "PUBLIC"
    assert set(snapshot.sources) == {"deribit", "okx", "bybit"}
    assert set(_Repository.written["underlying"]) == {"BTC", "ETH", "SOL"}


def test_public_quotes_fall_back_to_last_real_local_values(monkeypatch) -> None:
    _Repository.cached = pd.DataFrame([
        {"underlying": "BTC", "price": 99.0},
        {"underlying": "ETH", "price": 19.0},
        {"underlying": "SOL", "price": 4.0},
    ])
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_quote_cache", None)
    for exchange in ("deribit", "okx", "bybit"):
        monkeypatch.setitem(market.CONNECTOR_TYPES, exchange, _OfflineConnector)

    snapshot = market.load_public_quotes()

    assert snapshot.quotes == {"BTC": 99.0, "ETH": 19.0, "SOL": 4.0}
    assert snapshot.state is DataState.PARTIAL_HISTORY
    assert snapshot.scope == "PUBLIC · LOCAL CACHE"


def test_cached_first_quotes_return_stale_snapshot_without_network_wait(monkeypatch) -> None:
    snapshot = market.PublicQuotes(
        {"BTC": 101.0, "ETH": 21.0, "SOL": 6.0},
        ("deribit",),
        (),
        DataState.LIVE,
        "PUBLIC",
        "2026-08-15T12:00:00Z",
    )
    monkeypatch.setattr(market, "_quote_cache", (0.0, snapshot))
    scheduled: list[tuple[str, ...]] = []
    monkeypatch.setattr(market, "_refresh_public_quotes_in_background", scheduled.append)

    result = market.load_public_quotes_cached_first()

    assert result is snapshot
    assert scheduled == [("BTC", "ETH", "SOL")]


def test_cached_first_quotes_do_not_wait_for_inflight_network_refresh(monkeypatch) -> None:
    snapshot = market.PublicQuotes(
        {"BTC": 101.0, "ETH": 21.0, "SOL": 6.0},
        ("deribit",),
        (),
        DataState.LIVE,
        "PUBLIC",
        "2026-08-15T12:00:00Z",
    )
    entered = Event()
    release = Event()

    class SlowConnector:
        def __init__(self, _: dict[str, str]) -> None:
            self.raw_events: list[dict[str, object]] = []

        def get_underlying_quote(self, symbol: str) -> float:
            entered.set()
            release.wait(timeout=2)
            return {"BTC": 100.0, "ETH": 20.0, "SOL": 5.0}[symbol]

        def close(self) -> None: pass

    _Repository.cached = pd.DataFrame()
    monkeypatch.setattr(market, "MarketRepository", _Repository)
    monkeypatch.setattr(market, "_quote_cache", (0.0, snapshot))
    monkeypatch.setattr(market, "_quote_refreshing", False)
    monkeypatch.setattr(market, "_refresh_public_quotes_in_background", lambda *_: None)
    for exchange in ("deribit", "okx", "bybit"):
        monkeypatch.setitem(market.CONNECTOR_TYPES, exchange, SlowConnector)

    thread = Thread(target=market.load_public_quotes, daemon=True)
    thread.start()
    assert entered.wait(timeout=1)

    started = monotonic()
    result = market.load_public_quotes_cached_first()
    elapsed = monotonic() - started

    release.set()
    thread.join(timeout=1)
    assert result is snapshot
    assert elapsed < 0.1
