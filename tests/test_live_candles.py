from __future__ import annotations

import pandas as pd
import pytest

from app.services.live_candles import (
    HubQuotaError,
    LiveCandleAccumulator,
    PublicSpotCandleHub,
    PublicSpotStream,
    SpotTrade,
    parse_binance_trades,
    parse_bybit_trades,
    parse_coinbase_trades,
    parse_okx_trades,
)


class _StateStore:
    def __init__(self) -> None:
        self.frames: list[pd.DataFrame] = []

    def upsert_candles(self, frame: pd.DataFrame) -> int:
        self.frames.append(frame.copy())
        return len(frame)


def test_spot_stream_close_does_not_wait_for_peer_acknowledgement():
    from unittest.mock import Mock
    stream = PublicSpotStream("BTC", lambda *_: None, lambda *_: None)
    stream._socket = Mock()
    stream.close()
    assert stream._stop.is_set()
    stream._socket.close.assert_called_once_with(timeout=0)


class _Repository:
    def __init__(self) -> None:
        self.state_store = _StateStore()


def test_public_trade_parsers_preserve_price_size_and_exchange_time() -> None:
    bybit = parse_bybit_trades({"topic": "publicTrade.BTCUSDT", "data": [{"T": "1000", "p": "101.5", "v": "2", "S": "Buy"}]})
    binance = parse_binance_trades({"e": "trade", "T": 2000, "p": "102.5", "q": "3", "m": True})
    okx = parse_okx_trades({"arg": {"channel": "trades"}, "data": [{"ts": "3000", "px": "103.5", "sz": "4", "side": "sell"}]})
    coinbase = parse_coinbase_trades({"channel": "market_trades", "events": [{"type": "update", "trades": [{"time": "1970-01-01T00:00:04Z", "price": "104.5", "size": "5"}]}]})

    assert bybit == [SpotTrade(1000, 101.5, 2.0, "BYBIT", "buy")]
    assert binance == [SpotTrade(2000, 102.5, 3.0, "BINANCE", "sell")]
    assert okx == [SpotTrade(3000, 103.5, 4.0, "OKX", "sell")]
    assert coinbase == [SpotTrade(4000, 104.5, 5.0, "COINBASE")]


def test_accumulator_updates_active_bucket_and_persists_only_closed_bucket() -> None:
    repository = _Repository()
    accumulator = LiveCandleAccumulator("btc", "1m", repository=repository)  # type: ignore[arg-type]

    first, _ = accumulator.add(SpotTrade(60_001, 100.0, 2.0, "BYBIT"))
    updated, _ = accumulator.add(SpotTrade(90_000, 105.0, 3.0, "BYBIT"))
    next_candle, closed = accumulator.add(SpotTrade(120_001, 102.0, 4.0, "BYBIT"))

    assert first is not None and first["open"] == 100.0
    assert updated is not None
    assert (updated["open"], updated["high"], updated["low"], updated["close"], updated["volume"]) == (100.0, 105.0, 100.0, 105.0, 5.0)
    assert next_candle is not None and next_candle["open"] == 102.0
    assert closed is not None and closed["close"] == 105.0
    assert len(repository.state_store.frames) == 1
    assert repository.state_store.frames[0].iloc[0]["close"] == 105.0


def test_accumulator_ignores_late_trade_that_would_rewrite_history() -> None:
    accumulator = LiveCandleAccumulator("BTC", "1m", repository=_Repository())  # type: ignore[arg-type]
    accumulator.add(SpotTrade(120_001, 100.0, 1.0, "BYBIT"))
    current, closed = accumulator.add(SpotTrade(60_001, 999.0, 1.0, "BYBIT"))
    assert current is None
    assert closed is None


class _FakeStream:
    instances: list["_FakeStream"] = []

    def __init__(self, symbol: str, on_trade, on_status) -> None:
        self.symbol = symbol
        self.on_trade = on_trade
        self.on_status = on_status
        self.started = 0
        self.closed = 0
        self.instances.append(self)

    def start(self):
        self.started += 1
        self.on_status({"type": "status", "state": "CONNECTED", "provider": "FAKE"})
        return None

    def close(self) -> None:
        self.closed += 1


class _FailingStartStream(_FakeStream):
    def start(self):
        self.started += 1
        raise RuntimeError("stream start failed")


def test_hub_shares_one_upstream_and_fans_out_interval_candles() -> None:
    _FakeStream.instances.clear()
    hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
    )
    one_minute: list[dict[str, object]] = []
    five_minutes: list[dict[str, object]] = []

    first = hub.subscribe("btc", "1m", one_minute.append)
    second = hub.subscribe("BTC", "5m", five_minutes.append)

    assert len(_FakeStream.instances) == 1
    assert _FakeStream.instances[0].started == 1
    _FakeStream.instances[0].on_trade(SpotTrade(300_001, 101.0, 2.0, "FAKE"))

    assert [event["interval"] for event in one_minute if event.get("type") == "candle"] == ["1m"]
    assert [event["interval"] for event in five_minutes if event.get("type") == "candle"] == ["5m"]
    stats = hub.stats()
    assert stats["symbols"]["BTC"]["subscribers"] == 2
    assert stats["symbols"]["BTC"]["last_trade_at"] == "1970-01-01T00:05:00.001000+00:00"
    assert stats["quotas"]["active_subscribers"] == 2

    first.close()
    assert _FakeStream.instances[0].closed == 0
    second.close()
    assert _FakeStream.instances[0].closed == 1
    assert hub.stats()["quotas"]["active_subscribers"] == 0
    assert hub.stats()["symbols"] == {}


def test_hub_subscription_close_is_idempotent() -> None:
    _FakeStream.instances.clear()
    hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
    )
    subscription = hub.subscribe("ETH", "1m", lambda event: None)
    subscription.close()
    subscription.close()
    assert _FakeStream.instances[0].closed == 1


def test_hub_total_subscriber_quota_is_released_after_close() -> None:
    _FakeStream.instances.clear()
    hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
        max_subscribers=1,
    )

    first = hub.subscribe("BTC", "1m", lambda event: None)
    with pytest.raises(HubQuotaError) as rejected:
        hub.subscribe("ETH", "1m", lambda event: None)

    assert rejected.value.code == "MAX_SUBSCRIBERS"
    first.close()
    second = hub.subscribe("ETH", "1m", lambda event: None)
    second.close()


def test_hub_symbol_and_interval_quotas_are_released_after_close() -> None:
    _FakeStream.instances.clear()
    per_symbol_hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
        max_subscribers=4,
        max_subscribers_per_symbol=1,
    )
    first = per_symbol_hub.subscribe("BTC", "1m", lambda event: None)
    with pytest.raises(HubQuotaError) as per_symbol:
        per_symbol_hub.subscribe("BTC", "1m", lambda event: None)
    first.close()
    released_symbol = per_symbol_hub.subscribe("BTC", "1m", lambda event: None)
    released_symbol.close()

    symbol_hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
        max_subscribers=4,
        max_symbols=1,
    )
    first_symbol = symbol_hub.subscribe("BTC", "1m", lambda event: None)
    with pytest.raises(HubQuotaError) as active_symbols:
        symbol_hub.subscribe("ETH", "1m", lambda event: None)
    first_symbol.close()
    released_active_symbol = symbol_hub.subscribe("ETH", "1m", lambda event: None)
    released_active_symbol.close()

    interval_hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
        max_subscribers=4,
        max_subscribers_per_symbol=4,
        max_symbols=1,
        max_intervals_per_symbol=1,
    )
    second = interval_hub.subscribe("BTC", "5m", lambda event: None)
    with pytest.raises(HubQuotaError) as intervals:
        interval_hub.subscribe("BTC", "15m", lambda event: None)
    second.close()
    released = interval_hub.subscribe("ETH", "1m", lambda event: None)
    released.close()

    assert per_symbol.value.code == "MAX_SUBSCRIBERS_PER_SYMBOL"
    assert active_symbols.value.code == "MAX_SYMBOLS"
    assert intervals.value.code == "MAX_INTERVALS_PER_SYMBOL"


def test_hub_releases_unused_interval_accumulator_while_symbol_remains_active() -> None:
    _FakeStream.instances.clear()
    hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
        max_intervals_per_symbol=2,
    )

    released_interval = hub.subscribe("BTC", "1m", lambda event: None)
    retained = hub.subscribe("BTC", "5m", lambda event: None)
    released_interval.close()
    replacement = hub.subscribe("BTC", "15m", lambda event: None)
    with pytest.raises(HubQuotaError) as interval_limit:
        hub.subscribe("BTC", "1m", lambda event: None)
    retained.close()
    replacement.close()

    assert interval_limit.value.code == "MAX_INTERVALS_PER_SYMBOL"
    assert hub.stats()["symbols"] == {}


def test_hub_start_failure_rolls_back_subscriber_and_closes_stream() -> None:
    _FailingStartStream.instances.clear()
    hub = PublicSpotCandleHub(
        stream_factory=_FailingStartStream,  # type: ignore[arg-type]
        accumulator_factory=lambda symbol, interval: LiveCandleAccumulator(symbol, interval, repository=_Repository()),
    )

    with pytest.raises(RuntimeError, match="stream start failed"):
        hub.subscribe("BTC", "1m", lambda event: None)

    assert hub.stats()["symbols"] == {}
    assert hub.stats()["quotas"]["active_subscribers"] == 0
    assert _FakeStream.instances[0].closed == 1
    assert _FailingStartStream.instances[0].closed == 1


def test_hub_accumulator_failure_rolls_back_new_symbol_entry() -> None:
    _FakeStream.instances.clear()

    def fail_accumulator(_symbol: str, _interval: str):
        raise RuntimeError("accumulator failed")

    hub = PublicSpotCandleHub(
        stream_factory=_FakeStream,  # type: ignore[arg-type]
        accumulator_factory=fail_accumulator,
    )

    with pytest.raises(RuntimeError, match="accumulator failed"):
        hub.subscribe("BTC", "1m", lambda event: None)

    assert hub.stats()["symbols"] == {}
    assert hub.stats()["quotas"]["active_subscribers"] == 0
