"""Realtime public spot trades aggregated into durable OHLCV candles.

REST candle history remains the deterministic bootstrap and offline fallback.
This module supplies only the moving edge of the chart. Public venue streams
are owned by a process-wide hub and shared by every browser/module subscriber;
they are never owned by an individual HTTP/WebSocket request. Closed buckets
are UPSERTed into the single SQLite market store.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from threading import Event, RLock, Thread
from time import monotonic
from typing import Callable

import pandas as pd
import websocket as websocket_client

from app.data.repository import MarketRepository


LOG = logging.getLogger(__name__)

INTERVAL_SECONDS = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1_800,
    "1h": 3_600, "2h": 7_200, "4h": 14_400, "6h": 21_600,
    "12h": 43_200, "1d": 86_400, "1w": 604_800,
}

# A connected socket can occasionally remain open while a venue stops sending
# application data. Spot markets trade 24/7, so silently presenting that state
# as live is worse than failing over to the next public venue.
UPSTREAM_TRADE_IDLE_SECONDS = 45.0
DEFAULT_MAX_SUBSCRIBERS = 24
DEFAULT_MAX_SUBSCRIBERS_PER_SYMBOL = 8
DEFAULT_MAX_SYMBOLS = 6
DEFAULT_MAX_INTERVALS_PER_SYMBOL = 4


class HubQuotaError(RuntimeError):
    """Deterministic local stream rejection without exposing client input."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(frozen=True)
class SpotTrade:
    timestamp_ms: int
    price: float
    size: float
    source: str
    aggressor_side: str | None = None
    trade_id: int | None = None


def parse_bybit_trades(payload: dict[str, object]) -> list[SpotTrade]:
    if not str(payload.get("topic", "")).startswith("publicTrade."):
        return []
    rows = payload.get("data", [])
    if not isinstance(rows, list):
        return []
    parsed: list[SpotTrade] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            raw_side = str(row.get("S", "")).strip().lower()
            side = "buy" if raw_side == "buy" else "sell" if raw_side == "sell" else None
            parsed.append(SpotTrade(int(row["T"]), float(row["p"]), abs(float(row["v"])), "BYBIT", side))
        except (KeyError, TypeError, ValueError):
            continue
    return [trade for trade in parsed if trade.price > 0 and trade.size >= 0]


def parse_binance_trades(payload: dict[str, object]) -> list[SpotTrade]:
    if payload.get("e") not in {"trade", "aggTrade"}:
        return []
    try:
        maker_side = payload.get("m")
        side = "sell" if maker_side is True else "buy" if maker_side is False else None
        raw_trade_id = payload.get("a") if payload.get("e") == "aggTrade" else payload.get("t")
        trade_id = int(raw_trade_id) if raw_trade_id is not None else None
        trade = SpotTrade(int(payload.get("T") or payload["E"]), float(payload["p"]), abs(float(payload["q"])), "BINANCE", side, trade_id)
    except (KeyError, TypeError, ValueError):
        return []
    return [trade] if trade.price > 0 and trade.size >= 0 else []


def parse_okx_trades(payload: dict[str, object]) -> list[SpotTrade]:
    argument = payload.get("arg")
    if not isinstance(argument, dict) or argument.get("channel") != "trades":
        return []
    rows = payload.get("data", [])
    if not isinstance(rows, list):
        return []
    parsed: list[SpotTrade] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            raw_side = str(row.get("side", "")).strip().lower()
            side = "buy" if raw_side == "buy" else "sell" if raw_side == "sell" else None
            parsed.append(SpotTrade(int(row["ts"]), float(row["px"]), abs(float(row["sz"])), "OKX", side))
        except (KeyError, TypeError, ValueError):
            continue
    return [trade for trade in parsed if trade.price > 0 and trade.size >= 0]


def parse_coinbase_trades(payload: dict[str, object]) -> list[SpotTrade]:
    if payload.get("channel") != "market_trades":
        return []
    events = payload.get("events", [])
    if not isinstance(events, list):
        return []
    parsed: list[SpotTrade] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        trades = event.get("trades", [])
        if not isinstance(trades, list):
            continue
        for row in trades:
            if not isinstance(row, dict):
                continue
            try:
                timestamp_ms = int(pd.Timestamp(row["time"]).timestamp() * 1_000)
                parsed.append(SpotTrade(timestamp_ms, float(row["price"]), abs(float(row["size"])), "COINBASE"))
            except (KeyError, TypeError, ValueError):
                continue
    return [trade for trade in parsed if trade.price > 0 and trade.size >= 0]


def _bucket_start_ms(timestamp_ms: int, interval: str) -> int:
    seconds = INTERVAL_SECONDS[interval]
    timestamp_seconds = timestamp_ms // 1_000
    if interval == "1w":
        observed = datetime.fromtimestamp(timestamp_seconds, tz=timezone.utc)
        monday = observed.replace(hour=0, minute=0, second=0, microsecond=0)
        monday = monday - pd.Timedelta(days=monday.weekday())
        return int(monday.timestamp() * 1_000)
    return timestamp_seconds // seconds * seconds * 1_000


class LiveCandleAccumulator:
    """Aggregate ordered public trades and persist only completed buckets."""

    def __init__(self, symbol: str, interval: str, repository: MarketRepository | None = None) -> None:
        if interval not in INTERVAL_SECONDS:
            raise ValueError(f"Unsupported candle interval: {interval}")
        self.symbol = symbol.upper()
        self.interval = interval
        self.repository = repository or MarketRepository()
        self.current: dict[str, object] | None = None

    def _new_candle(self, trade: SpotTrade, bucket_ms: int) -> dict[str, object]:
        return {
            "timestamp": pd.Timestamp(bucket_ms, unit="ms", tz="UTC").isoformat(),
            "open": trade.price, "high": trade.price, "low": trade.price,
            "close": trade.price, "volume": trade.size,
            "symbol": self.symbol, "interval": self.interval, "source": trade.source,
        }

    def add(self, trade: SpotTrade) -> tuple[dict[str, object] | None, dict[str, object] | None]:
        bucket_ms = _bucket_start_ms(trade.timestamp_ms, self.interval)
        current_ms = -1 if self.current is None else int(pd.Timestamp(self.current["timestamp"]).timestamp() * 1_000)
        if self.current is None or bucket_ms > current_ms:
            closed = self.current
            self.current = self._new_candle(trade, bucket_ms)
            if closed is not None:
                self.repository.state_store.upsert_candles(pd.DataFrame([closed]))
            return dict(self.current), dict(closed) if closed is not None else None
        if bucket_ms < current_ms:
            return None, None
        self.current["high"] = max(float(self.current["high"]), trade.price)
        self.current["low"] = min(float(self.current["low"]), trade.price)
        self.current["close"] = trade.price
        self.current["volume"] = float(self.current["volume"]) + trade.size
        self.current["source"] = trade.source
        return dict(self.current), None


@dataclass(frozen=True)
class _Provider:
    name: str
    url: str
    subscription: dict[str, object] | None
    parser: Callable[[dict[str, object]], list[SpotTrade]]


def _providers(symbol: str) -> tuple[_Provider, ...]:
    compact = symbol.upper()
    return (
        _Provider(
            "BYBIT", "wss://stream.bybit.com/v5/public/spot",
            {"op": "subscribe", "args": [f"publicTrade.{compact}USDT"]}, parse_bybit_trades,
        ),
        _Provider(
            "BINANCE", f"wss://stream.binance.com:9443/ws/{compact.lower()}usdt@trade",
            None, parse_binance_trades,
        ),
        _Provider(
            "OKX", "wss://ws.okx.com:8443/ws/v5/public",
            {"op": "subscribe", "args": [{"channel": "trades", "instId": f"{compact}-USDT"}]}, parse_okx_trades,
        ),
        _Provider(
            "COINBASE", "wss://advanced-trade-ws.coinbase.com",
            {"type": "subscribe", "product_ids": [f"{compact}-USD"], "channel": "market_trades"}, parse_coinbase_trades,
        ),
    )


class PublicSpotStream:
    """Managed upstream stream with Bybit -> Binance -> OKX failover."""

    def __init__(
        self,
        symbol: str,
        on_trade: Callable[[SpotTrade], None],
        on_status: Callable[[dict[str, object]], None],
    ) -> None:
        self.symbol = symbol.upper()
        self.on_trade = on_trade
        self.on_status = on_status
        self._stop = Event()
        self._guard = RLock()
        self._socket: websocket_client.WebSocketApp | None = None
        self._thread: Thread | None = None

    def start(self) -> Thread:
        if self._thread is not None and self._thread.is_alive():
            return self._thread
        self._thread = Thread(target=self._run, daemon=True, name=f"spot-{self.symbol}-ws")
        self._thread.start()
        return self._thread

    def close(self) -> None:
        self._stop.set()
        with self._guard:
            socket = self._socket
        if socket is not None:
            # Match option sockets: send CLOSE without waiting on a remote peer.
            socket.close(timeout=0)

    def _run(self) -> None:
        providers = _providers(self.symbol)
        attempt = 0
        while not self._stop.is_set():
            provider = providers[attempt % len(providers)]
            opened = False
            last_trade_monotonic = monotonic()
            watchdog_stop = Event()

            def on_open(socket: websocket_client.WebSocketApp) -> None:
                nonlocal opened, last_trade_monotonic
                opened = True
                last_trade_monotonic = monotonic()
                if provider.subscription is not None:
                    socket.send(json.dumps(provider.subscription))
                self.on_status({"type": "status", "state": "CONNECTED", "provider": provider.name})

            def on_message(_: websocket_client.WebSocketApp, message: str) -> None:
                nonlocal last_trade_monotonic
                try:
                    payload = json.loads(message)
                    if not isinstance(payload, dict):
                        return
                    trades = provider.parser(payload)
                    if trades:
                        last_trade_monotonic = monotonic()
                    for trade in trades:
                        self.on_trade(trade)
                except (json.JSONDecodeError, TypeError, ValueError):
                    LOG.debug("Discarded malformed %s spot message", provider.name)

            def on_error(_: websocket_client.WebSocketApp, error: object) -> None:
                reason = f"{type(error).__name__}: {str(error)[:180]}"
                LOG.warning("%s spot WebSocket error: %s", provider.name, reason)
                self.on_status({"type": "status", "state": "RECONNECTING", "provider": provider.name, "reason": reason})

            socket = websocket_client.WebSocketApp(
                provider.url, on_open=on_open, on_message=on_message, on_error=on_error,
            )
            with self._guard:
                self._socket = socket

            def watch_upstream() -> None:
                while not self._stop.is_set() and not watchdog_stop.wait(5.0):
                    if not opened:
                        continue
                    if monotonic() - last_trade_monotonic <= UPSTREAM_TRADE_IDLE_SECONDS:
                        continue
                    self.on_status({
                        "type": "status", "state": "RECONNECTING", "provider": provider.name,
                        "reason": "UPSTREAM_TRADE_IDLE",
                    })
                    socket.close()
                    return

            watchdog = Thread(target=watch_upstream, daemon=True, name=f"spot-{self.symbol}-{provider.name.lower()}-watchdog")
            watchdog.start()
            try:
                socket.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as error:  # websocket-client transports vary by platform
                LOG.warning("%s spot stream stopped (%s)", provider.name, type(error).__name__)
            finally:
                watchdog_stop.set()
                with self._guard:
                    if self._socket is socket:
                        self._socket = None
            if self._stop.is_set():
                break
            attempt += 1
            delay = 1.0 if opened else min(2.0 ** min(attempt, 5), 30.0)
            self.on_status({"type": "status", "state": "RECONNECTING", "provider": provider.name})
            self._stop.wait(delay)


@dataclass
class _HubSubscriber:
    interval: str
    callback: Callable[[dict[str, object]], None]


@dataclass
class _HubEntry:
    stream: PublicSpotStream
    subscribers: dict[int, _HubSubscriber]
    accumulators: dict[str, LiveCandleAccumulator]
    status: dict[str, object]


class SpotCandleSubscription:
    """Idempotent handle returned to an internal market-event consumer."""

    def __init__(self, hub: "PublicSpotCandleHub", symbol: str, token: int) -> None:
        self._hub = hub
        self._symbol = symbol
        self._token = token
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._hub.unsubscribe(self._symbol, self._token)


class PublicSpotCandleHub:
    """Process-wide event bus for shared public spot collection.

    One upstream connection is opened per selected symbol, irrespective of the
    number of browser tabs or modules consuming it. Each requested interval is
    accumulated once and the resulting candle event is fanned out to all of
    its subscribers. This is intentionally in-process for the local terminal;
    the same contract can later sit behind Redis/NATS for a multi-instance web
    deployment without changing frontend APIs.
    """

    def __init__(
        self,
        stream_factory: Callable[[str, Callable[[SpotTrade], None], Callable[[dict[str, object]], None]], PublicSpotStream] = PublicSpotStream,
        accumulator_factory: Callable[[str, str], LiveCandleAccumulator] = LiveCandleAccumulator,
        *,
        max_subscribers: int = DEFAULT_MAX_SUBSCRIBERS,
        max_subscribers_per_symbol: int = DEFAULT_MAX_SUBSCRIBERS_PER_SYMBOL,
        max_symbols: int = DEFAULT_MAX_SYMBOLS,
        max_intervals_per_symbol: int = DEFAULT_MAX_INTERVALS_PER_SYMBOL,
    ) -> None:
        self._stream_factory = stream_factory
        self._accumulator_factory = accumulator_factory
        self._max_subscribers = max(1, max_subscribers)
        self._max_subscribers_per_symbol = max(1, max_subscribers_per_symbol)
        self._max_symbols = max(1, max_symbols)
        self._max_intervals_per_symbol = max(1, max_intervals_per_symbol)
        self._guard = RLock()
        self._entries: dict[str, _HubEntry] = {}
        self._next_token = 0

    def _subscriber_count(self) -> int:
        return sum(len(entry.subscribers) for entry in self._entries.values())

    @staticmethod
    def _deliver(callback: Callable[[dict[str, object]], None], event: dict[str, object]) -> None:
        try:
            callback(event)
        except Exception:
            LOG.exception("Shared spot event subscriber failed")

    def subscribe(
        self,
        symbol: str,
        interval: str,
        callback: Callable[[dict[str, object]], None],
    ) -> SpotCandleSubscription:
        normalized_symbol = symbol.upper()
        if interval not in INTERVAL_SECONDS:
            raise ValueError(f"Unsupported candle interval: {interval}")
        start_stream: PublicSpotStream | None = None
        token: int | None = None
        created_symbol = False
        with self._guard:
            entry = self._entries.get(normalized_symbol)
            total_subscribers = self._subscriber_count()
            if entry is None and len(self._entries) >= self._max_symbols:
                raise HubQuotaError("MAX_SYMBOLS", "active symbol quota exceeded")
            if total_subscribers >= self._max_subscribers:
                raise HubQuotaError("MAX_SUBSCRIBERS", "realtime candle subscriber quota exceeded")
            if entry is not None and len(entry.subscribers) >= self._max_subscribers_per_symbol:
                raise HubQuotaError("MAX_SUBSCRIBERS_PER_SYMBOL", "symbol subscriber quota exceeded")
            if (
                entry is not None
                and interval not in entry.accumulators
                and len(entry.accumulators) >= self._max_intervals_per_symbol
            ):
                raise HubQuotaError("MAX_INTERVALS_PER_SYMBOL", "symbol interval quota exceeded")
            if entry is None:
                stream = self._stream_factory(
                    normalized_symbol,
                    lambda trade: self._on_trade(normalized_symbol, trade),
                    lambda status: self._on_status(normalized_symbol, status),
                )
                entry = _HubEntry(
                    stream=stream, subscribers={}, accumulators={},
                    status={"type": "status", "state": "CONNECTING", "provider": None},
                )
                self._entries[normalized_symbol] = entry
                start_stream = stream
                created_symbol = True
            accumulator = entry.accumulators.get(interval)
            try:
                if accumulator is None:
                    accumulator = self._accumulator_factory(normalized_symbol, interval)
                    entry.accumulators[interval] = accumulator
                self._next_token += 1
                token = self._next_token
                entry.subscribers[token] = _HubSubscriber(interval, callback)
                status = {**entry.status, "shared_upstream": True, "subscriber_count": len(entry.subscribers)}
                current = dict(accumulator.current) if accumulator.current is not None else None
                last_trade_at = entry.status.get("last_trade_at")
            except Exception:
                if created_symbol:
                    self._entries.pop(normalized_symbol, None)
                    if start_stream is not None:
                        start_stream.close()
                raise
        try:
            self._deliver(callback, status)
            if current is not None:
                self._deliver(callback, {
                    "type": "candle", "state": "LIVE", "provider": current.get("source"),
                    "symbol": normalized_symbol, "interval": interval,
                    "observed_at": last_trade_at or datetime.now(timezone.utc).isoformat(),
                    "last_trade_at": last_trade_at, "closed_timestamp": None, "record": current,
                    "shared_upstream": True,
                })
            if start_stream is not None:
                start_stream.start()
        except Exception:
            if token is not None:
                self.unsubscribe(normalized_symbol, token)
            raise
        return SpotCandleSubscription(self, normalized_symbol, token)

    def unsubscribe(self, symbol: str, token: int) -> None:
        stream: PublicSpotStream | None = None
        with self._guard:
            entry = self._entries.get(symbol)
            if entry is None:
                return
            entry.subscribers.pop(token, None)
            if not entry.subscribers:
                self._entries.pop(symbol, None)
                stream = entry.stream
            else:
                active_intervals = {subscriber.interval for subscriber in entry.subscribers.values()}
                for interval in list(entry.accumulators):
                    if interval not in active_intervals:
                        entry.accumulators.pop(interval, None)
        if stream is not None:
            stream.close()

    def _on_status(self, symbol: str, status: dict[str, object]) -> None:
        with self._guard:
            entry = self._entries.get(symbol)
            if entry is None:
                return
            # Provider reconnect/status messages should not erase the last
            # factual trade timestamp used by health and late subscribers.
            entry.status = {**entry.status, **status}
            callbacks = [subscriber.callback for subscriber in entry.subscribers.values()]
            event = {**status, "symbol": symbol, "shared_upstream": True, "subscriber_count": len(callbacks)}
        for callback in callbacks:
            self._deliver(callback, event)

    def _on_trade(self, symbol: str, trade: SpotTrade) -> None:
        last_trade_at = datetime.fromtimestamp(trade.timestamp_ms / 1_000, timezone.utc).isoformat()
        with self._guard:
            entry = self._entries.get(symbol)
            if entry is None:
                return
            entry.status = {
                **entry.status,
                "state": "CONNECTED",
                "provider": trade.source,
                "last_trade_at": last_trade_at,
            }
            by_interval: dict[str, list[Callable[[dict[str, object]], None]]] = {}
            for subscriber in entry.subscribers.values():
                by_interval.setdefault(subscriber.interval, []).append(subscriber.callback)
            work = [
                (interval, entry.accumulators[interval], callbacks)
                for interval, callbacks in by_interval.items()
            ]
        for interval, accumulator, callbacks in work:
            current, closed = accumulator.add(trade)
            if current is None:
                continue
            event: dict[str, object] = {
                "type": "candle", "state": "LIVE", "provider": trade.source,
                "symbol": symbol, "interval": interval,
                "observed_at": last_trade_at, "last_trade_at": last_trade_at,
                "closed_timestamp": closed.get("timestamp") if closed is not None else None,
                "record": current, "shared_upstream": True,
            }
            for callback in callbacks:
                self._deliver(callback, event)

    def stats(self) -> dict[str, object]:
        with self._guard:
            symbols = {
                symbol: {
                    "subscribers": len(entry.subscribers),
                    "intervals": sorted(entry.accumulators),
                    "provider": entry.status.get("provider"),
                    "state": entry.status.get("state", "CONNECTING"),
                    "last_trade_at": entry.status.get("last_trade_at"),
                }
                for symbol, entry in self._entries.items()
            }
            return {
                "symbols": symbols,
                "quotas": {
                    "max_subscribers": self._max_subscribers,
                    "max_subscribers_per_symbol": self._max_subscribers_per_symbol,
                    "max_symbols": self._max_symbols,
                    "max_intervals_per_symbol": self._max_intervals_per_symbol,
                    "active_subscribers": self._subscriber_count(),
                    "active_symbols": len(self._entries),
                },
            }

    def close(self) -> None:
        with self._guard:
            streams = [entry.stream for entry in self._entries.values()]
            self._entries.clear()
        for stream in streams:
            stream.close()


PUBLIC_SPOT_CANDLE_HUB = PublicSpotCandleHub()
