from __future__ import annotations

from datetime import datetime, timezone
from threading import Event, Thread, Timer
from time import monotonic

import pandas as pd
import pytest

from app.data.schemas import canonicalize_observations, enrich_trade_notional
from app.services.market import attach_retained_realtime_side_volumes
from app.services.live_options import (
    PublicOptionTradeHub,
    _publication_field_completeness,
    enrich_realtime_publication_batch,
    parse_aevo_option_trades,
    parse_binance_option_trades,
    parse_bybit_option_trades,
    parse_delta_option_trades,
    parse_deribit_option_trades,
    parse_derive_option_trades,
    parse_gate_option_trades,
    parse_okx_option_trades,
    parse_paradex_option_trades,
)


def test_deribit_hub_uses_public_100ms_channel(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class Connector:
        ws_url = "wss://example.invalid/ws"

        def _websocket(self, url, subscription, callback):
            captured.update(url=url, subscription=subscription, callback=callback)

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    hub = PublicOptionTradeHub()
    hub._subscribe("deribit", ["BTC", "ETH"])

    channels = captured["subscription"]["params"]["channels"]
    assert channels == [
        "trades.option.BTC.100ms",
        "trades.option.ETH.100ms",
        "trades.option.USDC.100ms",
    ]
    assert all(not channel.endswith(".raw") for channel in channels)

    # The shared USDC settlement channel is registered once even when a new
    # underlying is discovered later.
    hub._subscribe("deribit", ["BTC", "ETH", "SOL"])
    assert captured["subscription"]["params"]["channels"] == [
        "trades.option.BTC.100ms",
        "trades.option.ETH.100ms",
        "trades.option.USDC.100ms",
    ]
    assert "SOL" in hub._subscribed["deribit"]


def test_bybit_hub_configures_application_heartbeat(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class Connector:
        ws_url = "wss://example.invalid/ws"

        def _websocket(self, url, subscription, callback, **kwargs):
            captured.update(
                url=url,
                subscription=subscription,
                callback=callback,
                kwargs=kwargs,
            )

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    hub = PublicOptionTradeHub()
    hub._subscribe("bybit", ["BTC", "ETH"])

    assert captured["subscription"]["args"] == ["publicTrade.BTC", "publicTrade.ETH"]
    assert captured["kwargs"]["heartbeat"] == {"op": "ping"}


def test_hub_distinguishes_protocol_messages_from_decoded_trades() -> None:
    hub = PublicOptionTradeHub()

    hub._handle_payload("okx", lambda _payload: pd.DataFrame(), {"event": "subscribe"})
    hub._handle_payload(
        "okx",
        lambda _payload: pd.DataFrame([{"exchange": "okx", "instrument": "BTC-X"}]),
        {"arg": {"channel": "trades"}, "data": [{"tradeId": "1"}]},
    )

    status = hub.status()
    assert status["raw_messages"]["okx"] == 2
    assert status["empty_messages"]["okx"] == 1
    assert status["parse_errors"].get("okx", 0) == 0
    assert status["observed_rows"]["okx"] == 1
    assert status["last_message_kind"]["okx"] == "OBJECT"


def test_hub_counts_parser_failures_without_stopping_the_stream() -> None:
    hub = PublicOptionTradeHub()

    def broken_parser(_payload):
        raise ValueError("schema changed")

    hub._handle_payload("gate", broken_parser, {"channel": "options.ul_trades"})

    status = hub.status()
    assert status["raw_messages"]["gate"] == 1
    assert status["parse_errors"]["gate"] == 1
    assert status["observed_rows"].get("gate", 0) == 0


def test_parse_bybit_option_trade_root_stream() -> None:
    frame = parse_bybit_option_trades({
        "topic": "publicTrade.BTC",
        "ts": 1_786_700_000_000,
        "data": [{
            "i": "42", "s": "BTC-15AUG26-65000-C", "S": "Buy",
            "p": "0.012", "v": "0.4", "mIv": "0.55", "iP": "65000",
            "T": 1_786_700_000_000,
        }],
    })
    assert len(frame) == 1
    assert frame.iloc[0]["underlying"] == "BTC"
    assert frame.iloc[0]["side"] == "BUY"
    assert frame.iloc[0]["mark_iv"] == pytest.approx(55.0)


def test_parse_deribit_option_trade_currency_stream() -> None:
    frame = parse_deribit_option_trades({
        "params": {
            "channel": "trades.option.ETH.raw",
            "data": [{
                "trade_id": "d1", "instrument_name": "ETH-15AUG26-2000-P",
                "price": 0.01, "amount": 2, "direction": "sell",
                "iv": 48.2, "index_price": 1900,
                "timestamp": 1_786_700_000_000,
            }],
        }
    })
    assert len(frame) == 1
    assert frame.iloc[0]["option_type"] == "P"
    assert frame.iloc[0]["side"] == "SELL"
    assert frame.iloc[0]["underlying_price"] == 1900


def test_parse_gate_underlying_trade_stream_preserves_signed_aggressor() -> None:
    frame = parse_gate_option_trades({
        "channel": "options.ul_trades", "event": "update",
        "result": {
            "id": 9, "contract": "SOL_USDT-20260815-80-C",
            "price": "2.5", "size": "-3", "create_time_ms": 1_786_700_000_000,
        },
    })
    assert len(frame) == 1
    assert frame.iloc[0]["underlying"] == "SOL"
    assert frame.iloc[0]["side"] == "SELL"
    assert frame.iloc[0]["size"] == 3
    assert pd.notna(frame.iloc[0]["timestamp"])


def test_parse_okx_option_trade_stream() -> None:
    frame = parse_okx_option_trades({
        "arg": {"channel": "option-trades", "instType": "OPTION", "instFamily": "BTC-USD"},
        "data": [{
            "tradeId": "o1", "instId": "BTC-USD-260815-65000-C",
            "px": "0.012", "sz": "2", "side": "buy",
            "fillVol": "0.55", "idxPx": "65000", "ts": "1786700000000",
        }],
    })
    assert len(frame) == 1
    assert frame.iloc[0]["underlying"] == "BTC"
    assert frame.iloc[0]["side"] == "BUY"
    assert frame.iloc[0]["mark_iv"] == pytest.approx(55.0)


def test_parse_binance_option_trade_stream_and_combined_wrapper() -> None:
    frame = parse_binance_option_trades({
        "stream": "btc-260815-65000-c@trade",
        "data": {
            "e": "trade", "E": 1_786_700_000_000,
            "s": "BTC-260815-65000-C", "t": 7,
            "p": "123", "q": "-0.5", "S": "-1",
        },
    })
    assert len(frame) == 1
    assert frame.iloc[0]["underlying"] == "BTC"
    assert frame.iloc[0]["side"] == "SELL"
    assert frame.iloc[0]["size"] == pytest.approx(0.5)


def test_parse_delta_global_trade_filters_non_options_and_maps_buyer_role() -> None:
    frame = parse_delta_option_trades({
        "type": "trades", "p": "120", "r": "t", "s": 3,
        "sy": "C-BTC-65000-150826", "t": 1_786_700_000_000_000,
    })
    assert len(frame) == 1
    assert frame.iloc[0]["expiry"] == "20260815"
    assert frame.iloc[0]["side"] == "BUY"
    assert parse_delta_option_trades({
        "type": "trades", "sy": "BTCUSD", "p": "65000", "s": 1,
    }).empty


def test_parse_derive_currency_trade_stream_accepts_jsonrpc_wrapper() -> None:
    frame = parse_derive_option_trades({
        "method": "subscription",
        "params": {
            "channel": "trades.option.ETH",
            "data": [{
                "trade_id": "r1", "instrument_name": "ETH-20260815-2000-P",
                "trade_price": "20", "trade_amount": "4", "direction": "sell",
                "index_price": "1900", "timestamp": 1_786_700_000_000,
            }],
        },
    })
    assert len(frame) == 1
    assert frame.iloc[0]["underlying"] == "ETH"
    assert frame.iloc[0]["option_type"] == "P"


def test_parse_aevo_instrument_trade_stream() -> None:
    frame = parse_aevo_option_trades({
        "channel": "trades:BTC-25SEP26-70000-C", "data": [{
            "trade_id": "a1", "instrument_name": "BTC-25SEP26-70000-C",
            "instrument_type": "OPTION", "side": "buy", "price": "4000",
            "amount": "0.1", "iv": "0.45", "created_timestamp": 1_787_237_380_643_000_000,
        }],
    })
    assert len(frame) == 1
    assert frame.iloc[0].exchange == "aevo"
    assert frame.iloc[0].mark_iv == 45


def test_parse_paradex_jsonrpc_trade_stream() -> None:
    frame = parse_paradex_option_trades({
        "jsonrpc": "2.0", "method": "subscription", "params": {
            "channel": "trades.BTC-USD-25SEP26-70000-C",
            "data": {"id": "p1", "market": "BTC-USD-25SEP26-70000-C", "side": "SELL", "size": "0.05", "price": "4100", "created_at": 1_787_237_380_643},
        },
    })
    assert len(frame) == 1
    assert frame.iloc[0].exchange == "paradex"
    assert frame.iloc[0].side == "SELL"


def test_hub_builds_global_and_currency_subscriptions(monkeypatch) -> None:
    captured: list[dict[str, object]] = []

    class Connector:
        ws_url = "wss://example.invalid/ws"

        def _websocket(self, _url, subscription, _callback, **_kwargs):
            captured.append(subscription)

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    hub = PublicOptionTradeHub()
    hub._subscribe("delta", ["BTC", "ETH"])
    hub._subscribe("derive", ["BTC", "ETH"])

    assert captured[0]["payload"]["channels"] == [{"name": "trades", "symbols": ["all"]}]
    assert [channel for request in captured[1] for channel in request["params"]["channels"]] == ["trades.option.BTC", "trades.option.ETH"]


def test_hub_batches_instrument_scoped_venues(monkeypatch) -> None:
    captured: list[tuple[dict[str, object], dict[str, object]]] = []

    class Connector:
        ws_url = "wss://example.invalid/ws"

        def _websocket(self, _url, subscription, _callback, **kwargs):
            captured.append((subscription, kwargs))

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    monkeypatch.setattr(
        PublicOptionTradeHub,
        "_cached_instruments",
        staticmethod(lambda venue, _roots: [f"BTC-USD-260815-{index}-C" for index in range(1, 102)] + ["BTC-USDC-260815-65000-P"]),
    )
    hub = PublicOptionTradeHub()
    hub._subscribe("okx", ["BTC"])

    assert len(captured) == 1
    messages, options = captured[0]
    assert messages == [{'id': 'o1', 'op': 'subscribe', 'args': [
        {'channel': 'option-trades', 'instType': 'OPTION', 'instFamily': 'BTC-USD'},
        {'channel': 'option-trades', 'instType': 'OPTION', 'instFamily': 'BTC-USDC'},
    ]}]
    assert options["heartbeat"] == "ping"
    assert options["subscription_interval"] == pytest.approx(0.4)


def test_hub_uses_binance_underlying_option_trade_streams(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class Connector:
        ws_url = "wss://example.invalid/public/ws"

        def _websocket(self, _url, subscription, _callback, **kwargs):
            captured.update(subscription=subscription, kwargs=kwargs)

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    hub = PublicOptionTradeHub()
    hub._subscribe("binance", ["BTC", "ETH", "SOL"])

    assert captured["subscription"]["params"] == [
        "btcusdt@optionTrade", "ethusdt@optionTrade", "solusdt@optionTrade",
    ]


def test_hub_does_not_reactivate_retired_aevo_from_legacy_instruments(monkeypatch) -> None:
    captured: list[tuple[list[dict[str, object]], dict[str, object]]] = []

    class Connector:
        ws_url = "wss://example.invalid"

        def _websocket(self, _url, subscription, _callback, **kwargs):
            captured.append((subscription, kwargs))

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    monkeypatch.setattr(
        PublicOptionTradeHub,
        "_cached_instruments",
        staticmethod(lambda _venue, _roots: [f"BTC-27JAN27-{index}-C" for index in range(1, 102)]),
    )
    hub = PublicOptionTradeHub()
    hub._subscribe("aevo", ["BTC"])

    assert captured == []


def test_hub_partitions_paradex_catalogue_below_channel_limit(monkeypatch) -> None:
    captured: list[tuple[list[dict[str, object]], dict[str, object]]] = []

    class Connector:
        ws_url = "wss://example.invalid/v1"

        def _websocket(self, _url, subscription, _callback, **kwargs):
            captured.append((subscription, kwargs))

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    monkeypatch.setattr(
        PublicOptionTradeHub,
        "_cached_instruments",
        staticmethod(lambda _venue, _roots: [f"BTC-USD-270101-{index}-C" for index in range(1, 402)]),
    )
    hub = PublicOptionTradeHub()
    hub._subscribe("paradex", ["BTC"])

    assert len(captured) == 3
    assert all(len(messages) <= 190 for messages, _ in captured)
    assert sum(len(messages) for messages, _ in captured) == 401
    assert all(options["subscription_interval"] == pytest.approx(0.1) for _, options in captured)


def test_hub_routes_connected_socket_first_and_rest_only_venue_to_fallback(monkeypatch) -> None:
    class Connector:
        def __init__(self, status: dict[str, object]) -> None:
            self._status = status

        def websocket_status(self) -> dict[str, object]:
            return dict(self._status)

    now = datetime.now(timezone.utc).isoformat()
    connectors = {
        "deribit": Connector({
            "state": "CONNECTED",
            "subscriptions_confirmed": True,
            "connections": 1,
            "workers": 1,
            "total_connections": 1,
            "last_pong_at": now,
            "connected_at": now,
        }),
        "bit": Connector({"state": "UNAVAILABLE"}),
    }
    monkeypatch.setattr(
        "app.services.live_options.CONNECTORS.public",
        lambda venue: connectors[venue],
    )
    hub = PublicOptionTradeHub()
    plan = hub.delivery_plan(("deribit", "bit"))

    assert plan["websocket_primary_venues"] == ["deribit"]
    assert plan["rest_fallback_venues"] == ["bit"]
    assert plan["reconciliation_venues"] == ["deribit"]
    assert plan["rest_trade_venues"] == ["bit", "deribit"]

    hub._subscribed['deribit'] = {'BTC'}
    stamp = int(pd.Timestamp(now).timestamp() * 1000)
    hub.acknowledge_reconciliation([{'venue': 'deribit', 'underlying': 'BTC', 'generation': 1,
        'gap_revision': 0, 'complete': True, 'since': stamp - 1, 'until': stamp + 1}])
    reconciled = hub.delivery_plan(("deribit", "bit"))
    assert reconciled["reconciliation_venues"] == []
    assert reconciled["rest_trade_venues"] == ["bit"]


def test_hub_ignores_late_reconciliation_after_stop_without_reopening_connectors(monkeypatch) -> None:
    hub = PublicOptionTradeHub()
    hub._reconciled_connections["deribit"] = 1
    hub._sequence_incomplete_venues.add("deribit")
    hub._backpressure_reconciliation_venues.add("deribit")
    hub.request_stop()

    def stopped_connector(_venue):
        raise AssertionError("A late gap-fill callback must not access stopped connectors")

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", stopped_connector)
    hub.acknowledge_reconciliation(["deribit"])
    assert hub._reconciled_connections == {"deribit": 1}
    assert hub._sequence_incomplete_venues == {"deribit"}
    assert hub._backpressure_reconciliation_venues == {"deribit"}
    assert hub._last_reconciled_at == {}


def test_hub_does_not_schedule_a_new_reconciliation_after_stop(monkeypatch) -> None:
    hub = PublicOptionTradeHub()
    hub.request_stop()
    calls = []
    monkeypatch.setattr(hub, "_reconcile_recent_deribit", lambda: calls.append(True))
    assert hub._schedule_reconcile() is False
    assert hub._reconcile_thread is None
    assert calls == []


def test_hub_stops_between_reconciliation_roots_without_losing_received_facts(monkeypatch) -> None:
    hub = PublicOptionTradeHub()
    fetched, persisted = [], []
    frame = pd.DataFrame([{"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-30NOV26-60000-C",
                           "trade_id": "received-before-stop", "timestamp": pd.Timestamp("2026-10-03T18:00:00Z"),
                           "price": 12., "size": 2.}])

    class Connector:
        def get_trades(self, symbol, **_kwargs):
            fetched.append(symbol)
            hub.request_stop()
            return frame

        def websocket_status(self):
            return {'total_connections': 1}

    monkeypatch.setattr("app.services.live_options.CONNECTORS.public", lambda _venue: Connector())
    monkeypatch.setattr("app.services.live_options.MarketRepository.write_frame",
                        lambda _self, _layer, _venue, _dataset, rows, **_kwargs: persisted.append(rows.copy()))
    assert hub._reconcile_recent_deribit() == 1
    assert fetched == ["BTC"]
    assert persisted[0].trade_id.tolist() == ["received-before-stop"]
    assert hub._drain().trade_id.tolist() == ["received-before-stop"]
    assert hub._last_reconciled_at == {}


def test_hub_falls_back_when_socket_heartbeat_is_stale(monkeypatch) -> None:
    class Connector:
        def websocket_status(self) -> dict[str, object]:
            return {
                "state": "CONNECTED",
                "subscriptions_confirmed": True,
                "connections": 1,
                "workers": 1,
                "total_connections": 1,
                "last_pong_at": "2026-01-01T00:00:00+00:00",
            }

    monkeypatch.setattr(
        "app.services.live_options.CONNECTORS.public", lambda _venue: Connector()
    )
    plan = PublicOptionTradeHub().delivery_plan(("deribit",), stale_after_seconds=30)
    assert plan["websocket_primary_venues"] == []
    assert plan["rest_fallback_venues"] == ["deribit"]
    assert plan["reason_by_venue"]["deribit"] == "SOCKET_HEARTBEAT_STALE"


def test_hub_falls_back_when_connected_socket_rejects_subscription(monkeypatch) -> None:
    class Connector:
        def websocket_status(self) -> dict[str, object]:
            return {
                "state": "CONNECTED",
                "connections": 1,
                "workers": 1,
                "total_connections": 1,
                "last_pong_at": datetime.now(timezone.utc).isoformat(),
                "last_error": "protocol: invalid channel",
            }

    monkeypatch.setattr(
        "app.services.live_options.CONNECTORS.public", lambda _venue: Connector()
    )
    plan = PublicOptionTradeHub().delivery_plan(("deribit",))
    assert plan["websocket_primary_venues"] == []
    assert plan["rest_fallback_venues"] == ["deribit"]
    assert plan["reason_by_venue"]["deribit"] == "SOCKET_PROTOCOL_ERROR"


def test_hub_publication_cursor_is_lightweight_and_monotonic() -> None:
    hub = PublicOptionTradeHub()
    initial = hub.publication_cursor()
    assert initial == {
        "sequence": 0,
        "published_at": None,
        "published_rows": 0,
        "publish_seconds": 0.0,
        "venues": [],
        "publish_metrics": {},
        "field_completeness": {},
    }

    with hub._guard:
        hub._publish_sequence = 3
        hub._last_publish_at = "2026-08-18T15:00:00+00:00"
        hub._last_publish_rows = 12
        hub._last_publish_seconds = 0.025
        hub._last_publish_venues = ("bybit", "deribit")

    cursor = hub.publication_cursor()
    assert cursor["sequence"] == 3
    assert cursor["published_rows"] == 12
    assert cursor["venues"] == ["bybit", "deribit"]


def test_hub_publication_delta_is_bounded_and_json_safe() -> None:
    frame = pd.DataFrame([
        {
            "exchange": "okx",
            "trade_id": f"t-{index}",
            "instrument": f"BTC-USD_UM-260826-{68000 + index}-C",
            "timestamp": pd.Timestamp("2026-08-26T08:00:00Z") + pd.Timedelta(index, unit="s"),
            "strike": 68_000.0 + index,
            "option_type": "C",
            "price": float("nan") if index == 505 else 100.0 + index,
            "size": 1.0,
            "premium_usd": 100.0,
            "internal_only": "not published",
        }
        for index in range(506)
    ])

    delta = PublicOptionTradeHub._publication_delta_rows(frame)

    assert len(delta) == 500
    assert delta[0]["trade_id"] == "t-6"
    assert delta[-1]["trade_id"] == "t-505"
    assert delta[-1]["timestamp"].startswith("2026-08-26T08:08:25")
    assert delta[-1]["price"] is None
    assert "internal_only" not in delta[-1]


def test_realtime_publication_batch_joins_latest_chain_and_observed_volumes(monkeypatch) -> None:
    chain = pd.DataFrame([{
        "exchange": "OKX",
        "instrument": "BTC-USD_UM-260826-68000-C",
        "underlying": "BTC",
        "expiry": "2026-08-26",
        "dte": 0.25,
        "strike": 68_000.0,
        "option_type": "C",
        "underlying_price": 67_900.0,
        "bid": 95.0,
        "ask": 105.0,
        "bid_usd": 95.0,
        "ask_usd": 105.0,
        "open_interest": 1_234.0,
        "volume_24h": 456.0,
        "contract_multiplier": 0.1,
        "price_currency": "USD",
    }])

    class Repository:
        def latest_frame(self, *_args):
            return chain

    monkeypatch.setattr("app.services.live_options.MarketRepository", lambda: Repository())
    monkeypatch.setattr("app.services.live_options._chain_lookup_cached_at", 0.0)
    monkeypatch.setattr("app.services.live_options._chain_lookup_frame", pd.DataFrame())
    monkeypatch.setattr(
        "app.services.live_options.enrich_realtime_option_trades",
        lambda frame: canonicalize_observations(enrich_trade_notional(frame)),
    )
    batch = pd.DataFrame([{
        "exchange": "okx",
        "trade_id": "t-1",
        "instrument": "btc-usd_um-260826-68000-c",
        "underlying": "BTC",
        "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
        "price": 100.0,
        "size": 2.0,
        "side": "BUY",
    }])

    enriched = enrich_realtime_publication_batch(batch)
    published = attach_retained_realtime_side_volumes(enriched)
    row = PublicOptionTradeHub._publication_delta_rows(published)[0]
    completeness = _publication_field_completeness(published)

    assert row["dte"] == pytest.approx(0.25)
    assert row["underlying_price"] == pytest.approx(67_900.0)
    assert row["bid"] == pytest.approx(95.0)
    assert row["ask"] == pytest.approx(105.0)
    assert row["price_usd"] == pytest.approx(100.0)
    assert row["premium_usd"] == pytest.approx(20.0)
    assert row["volume_24h"] == pytest.approx(456.0)
    assert row["open_interest"] == pytest.approx(1_234.0)
    assert row["side"] == "ASK"
    assert row["ask_volume"] == pytest.approx(2.0)
    assert row["bid_volume"] == pytest.approx(0.0)
    assert row["quote_volume_basis"] == "OBSERVED_PRINTS_DELTA_BATCH"
    assert completeness["dte"] == {"present": 1, "total": 1}
    assert completeness["bid_volume"] == {"present": 1, "total": 1}


def test_realtime_publication_delta_preserves_nulls_when_chain_is_unavailable(monkeypatch) -> None:
    scheduled: list[tuple[str, str]] = []

    class Repository:
        def latest_frame(self, *_args):
            return pd.DataFrame()

    monkeypatch.setattr("app.services.live_options.MarketRepository", lambda: Repository())
    monkeypatch.setattr(
        "app.services.market.schedule_flow_enrichment_refresh",
        lambda exchange, symbol: scheduled.append((exchange, symbol)),
    )
    monkeypatch.setattr("app.services.live_options._chain_lookup_cached_at", 0.0)
    monkeypatch.setattr("app.services.live_options._chain_lookup_frame", pd.DataFrame())
    monkeypatch.setattr(
        "app.services.live_options.enrich_realtime_option_trades",
        lambda frame: canonicalize_observations(enrich_trade_notional(frame)),
    )
    batch = pd.DataFrame([{
        "exchange": "deribit",
        "trade_id": "t-2",
        "instrument": "BTC-26AUG26-68000-C",
        "underlying": "BTC",
        "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
        "price": 100.0,
        "size": 1.0,
        "side": "",
    }])

    row = PublicOptionTradeHub._publication_delta_rows(
        attach_retained_realtime_side_volumes(enrich_realtime_publication_batch(batch))
    )[0]

    assert row["bid"] is None
    assert row["ask"] is None
    assert row["open_interest"] is None
    assert row["volume_24h"] is None
    assert row["bid_volume"] is None
    assert row["ask_volume"] is None
    assert row["neutral_volume"] == pytest.approx(1.0)
    assert row.get("bid_premium_usd") is None
    assert row.get("ask_premium_usd") is None
    if row.get("neutral_premium_usd") is not None:
        assert row["neutral_premium_usd"] == pytest.approx(row["premium_usd"])
    assert scheduled == [("deribit", "BTC")]


def test_realtime_publication_chain_lookup_uses_short_ttl_projection(monkeypatch) -> None:
    calls = 0
    chain = pd.DataFrame([{
        "exchange": "okx",
        "instrument": "BTC-USD_UM-260826-68000-C",
        "dte": 1.0,
        "bid": 1.0,
        "ask": 2.0,
        "internal_only": "drop me",
    }])

    class Repository:
        def latest_frame(self, *_args):
            nonlocal calls
            calls += 1
            return chain

    monkeypatch.setattr("app.services.live_options.MarketRepository", lambda: Repository())
    monkeypatch.setattr("app.services.live_options._chain_lookup_cached_at", 0.0)
    monkeypatch.setattr("app.services.live_options._chain_lookup_frame", pd.DataFrame())

    first = enrich_realtime_publication_batch(pd.DataFrame([{
        "exchange": "okx", "instrument": "BTC-USD_UM-260826-68000-C",
        "underlying": "BTC", "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
        "price": 1.0, "size": 1.0,
    }]))
    second = enrich_realtime_publication_batch(pd.DataFrame([{
        "exchange": "okx", "instrument": "BTC-USD_UM-260826-68000-C",
        "underlying": "BTC", "timestamp": pd.Timestamp("2026-08-26T08:00:01Z"),
        "price": 1.0, "size": 1.0,
    }]))

    assert calls == 1
    assert "internal_only" not in first.columns
    assert "internal_only" not in second.columns


@pytest.mark.parametrize("fragment_kind", ["unrelated", "older", "newer"])
@pytest.mark.parametrize("quote_clock", [True, False])
def test_realtime_publication_preserves_quote_clock_with_filtered_fragments(monkeypatch, fragment_kind, quote_clock):
    from app.services import live_options, market

    quote_at = pd.Timestamp("2026-08-26T08:00:00Z")
    trade_at = quote_at + pd.Timedelta(seconds=2)
    chain = pd.DataFrame([{
        "exchange": "okx", "instrument": "BTC-WANTED", "bid_usd": 42.,
        "timestamp": quote_at, "internal_only": "not needed for live prints",
    }])
    fragment = chain.assign(
        instrument="BTC-UNRELATED" if fragment_kind == "unrelated" else "BTC-WANTED",
        timestamp=quote_at + pd.Timedelta(seconds=1 if fragment_kind == "newer" else -1),
        bid_usd=43.,
    )
    if not quote_clock:
        chain = chain.drop(columns="timestamp")
        fragment = fragment.drop(columns="timestamp")
    before = chain.copy(deep=True)
    monkeypatch.setattr(live_options.MarketRepository, "latest_frame", lambda *_args: chain)
    monkeypatch.setattr(live_options, "_chain_lookup_cached_at", 0.)
    monkeypatch.setattr(live_options, "_chain_lookup_frame", pd.DataFrame())
    monkeypatch.setattr(live_options, "enrich_realtime_option_trades", lambda value: value)
    monkeypatch.setattr(live_options, "enrich_flow_trades", lambda value, *_args: value)
    monkeypatch.setattr(market, "_flow_chain_fragments", {("okx", "BTC"): (market.monotonic(), fragment)})
    batch = pd.DataFrame([{
        "exchange": "okx", "instrument": "BTC-WANTED", "underlying": "BTC",
        "timestamp": trade_at, "side": "BUY", "price": 44., "size": 1.,
    }])
    result = live_options.enrich_realtime_publication_batch(batch)

    expected = 43. if fragment_kind == "newer" or (not quote_clock and fragment_kind == "older") else 42.
    assert result.bid_usd.item() == expected
    assert result.timestamp.item() == trade_at, "A quote clock must never replace the trade clock"
    assert "internal_only" not in result
    lookup = live_options._latest_canonical_chain()
    assert ("timestamp" in lookup) is quote_clock
    if quote_clock:
        assert lookup.timestamp.item() == quote_at
    pd.testing.assert_frame_equal(chain, before)


def test_realtime_publication_overlay_is_only_built_for_the_observed_batch(monkeypatch):
    from app.services import live_options
    chain = pd.DataFrame([
        {"exchange": "okx", "instrument": "BTC-WANTED", "bid": 1., "ask": 2.},
        {"exchange": "okx", "instrument": "BTC-UNRELATED", "bid": 3., "ask": 4.},
    ])
    monkeypatch.setattr(live_options.MarketRepository, "latest_frame", lambda *_args: chain)
    monkeypatch.setattr(live_options, "_chain_lookup_cached_at", 0.)
    monkeypatch.setattr(live_options, "_chain_lookup_frame", pd.DataFrame())
    monkeypatch.setattr(live_options, "enrich_realtime_option_trades", lambda value: value)
    monkeypatch.setattr(live_options, "enrich_flow_trades", lambda value, *_args: value)
    calls = []

    def overlay(value, venues, trades=None):
        assert trades is not None, "Do not rebuild all contracts before the batch-specific overlay"
        calls.append((venues, trades.instrument.tolist()))
        return value.loc[value.instrument.isin(trades.instrument)].copy()

    monkeypatch.setattr(live_options, "flow_enrichment_chain", overlay)
    result = live_options.enrich_realtime_publication_batch(pd.DataFrame([
        {"exchange": "okx", "instrument": "BTC-WANTED", "underlying": "BTC", "side": "BUY"},
    ]))
    assert calls == [(["okx"], ["BTC-WANTED"])]
    assert result.bid.item() == 1.


@pytest.mark.parametrize("published", [False, True])
def test_subscription_discovery_reuses_published_raw_generation_without_mutation(monkeypatch, published) -> None:
    from types import SimpleNamespace
    from app.services import live_options

    chain = pd.DataFrame([
        {"exchange": "okx", "underlying": "BTC", "instrument": "BTC-LIVE", "expiry": "2030-01-01", "internal_only": "large payload"},
        {"exchange": "okx", "underlying": "BTC", "instrument": "BTC-EXPIRED", "expiry": "2020-01-01", "internal_only": "large payload"},
        {"exchange": "okx", "underlying": "DOGE", "instrument": "DOGE-LIVE", "expiry": "2030-01-01", "internal_only": "large payload"},
        {"exchange": "gate", "underlying": "ETH", "instrument": "ETH-LIVE", "expiry": "2030-01-01", "internal_only": "large payload"},
    ])
    original = chain.copy(deep=True)
    monkeypatch.setattr(live_options, "cached_market_raw_chain", lambda venues: SimpleNamespace(chain=chain) if published else None)
    reads = []

    class Repository:
        def latest_frame(self, *args):
            reads.append(args)
            return chain

    monkeypatch.setattr(live_options, "MarketRepository", Repository)
    hub = PublicOptionTradeHub()
    assert "DOGE" in hub._discovered_roots()["okx"]
    assert hub._cached_instruments("okx", ["btc"]) == ["BTC-LIVE"]
    assert hub._cached_instruments("okx", ["DOGE"]) == ["DOGE-LIVE"]
    assert len(reads) == (0 if published else 3)
    pd.testing.assert_frame_equal(chain, original)


def test_retained_realtime_side_volumes_use_market_flow_window(monkeypatch) -> None:
    from app.services import market

    retained = pd.DataFrame([
        {
            "exchange": "okx", "instrument": "BTC-USD_UM-260826-68000-C",
            "underlying": "BTC", "timestamp": "2026-08-26T08:00:00Z",
            "price": 100.0, "size": 3.0, "side": "BID", "premium_usd": 300.0,
        },
        {
            "exchange": "okx", "instrument": "BTC-USD_UM-260826-68000-C",
            "underlying": "BTC", "timestamp": "2026-08-26T08:00:01Z",
            "price": 101.0, "size": 2.0, "side": "ASK", "premium_usd": 202.0,
        },
    ])
    current = pd.DataFrame([retained.iloc[1].to_dict()])
    with market._market_flow_guard:
        previous = dict(market._market_flow_cache)
        market._market_flow_cache.clear()
        market._market_flow_cache[("okx",)] = (0.0, retained)
    try:
        result = attach_retained_realtime_side_volumes(current)
    finally:
        with market._market_flow_guard:
            market._market_flow_cache.clear()
            market._market_flow_cache.update(previous)

    row = result.iloc[0]
    assert row["bid_volume"] == pytest.approx(3.0)
    assert row["ask_volume"] == pytest.approx(2.0)
    assert row["quote_volume_basis"] == "OBSERVED_PRINTS_RETAINED_WINDOW"


def test_retained_realtime_side_volumes_filters_large_overlapping_caches_before_dedup(monkeypatch) -> None:
    from app.services import market

    irrelevant = pd.DataFrame([
        {
            "exchange": "deribit", "instrument": f"BTC-OTHER-{index}-C",
            "underlying": "BTC", "timestamp": "2026-08-26T08:00:00Z",
            "price": 1.0, "size": 1.0, "side": "BID", "premium_usd": 1.0,
        }
        for index in range(2_000)
    ])
    relevant = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-26AUG26-68000-C",
        "underlying": "BTC", "timestamp": "2026-08-26T08:00:01Z",
        "price": 100.0, "size": 3.0, "side": "BID", "premium_usd": 300.0,
    }])
    retained = pd.concat([irrelevant, relevant], ignore_index=True)
    current = relevant.assign(
        timestamp="2026-08-26T08:00:02Z", price=101.0, size=2.0,
        side="ASK", premium_usd=202.0,
    )
    dedup_input_sizes: list[int] = []
    original_deduplicate = market._deduplicate_trades

    def record_deduplicate(frame: pd.DataFrame) -> pd.DataFrame:
        dedup_input_sizes.append(len(frame))
        return original_deduplicate(frame)

    monkeypatch.setattr(market, "_deduplicate_trades", record_deduplicate)
    with market._market_flow_guard:
        previous = dict(market._market_flow_cache)
        market._market_flow_cache.clear()
        market._market_flow_cache[("deribit", "okx")] = (0.0, retained)
        market._market_flow_cache[("deribit",)] = (0.0, retained.copy())
    try:
        result = attach_retained_realtime_side_volumes(current)
    finally:
        with market._market_flow_guard:
            market._market_flow_cache.clear()
            market._market_flow_cache.update(previous)

    assert max(dedup_input_sizes) == 2
    assert result.iloc[0]["bid_volume"] == pytest.approx(3.0)
    assert result.iloc[0]["ask_volume"] == pytest.approx(2.0)


def test_hub_close_returns_bounded_when_publication_thread_is_still_running(monkeypatch) -> None:
    release = Event()
    flushed: list[bool] = []
    hub = PublicOptionTradeHub()
    hub._thread = Thread(target=lambda: release.wait(timeout=1), daemon=True)
    hub._thread.start()
    monkeypatch.setattr(hub, "_flush_and_persist_final", lambda: flushed.append(True))
    try:
        started = monotonic()
        with pytest.raises(TimeoutError, match="not confirmed"):
            hub.close(timeout=0.01)
        elapsed = monotonic() - started
    finally:
        release.set()
        hub._thread.join(timeout=1)

    assert elapsed < 0.2
    assert flushed == []


def test_hub_publication_delta_honors_after_sequence() -> None:
    hub = PublicOptionTradeHub()
    with hub._guard:
        hub._publish_sequence = 9
        hub._last_publish_at = "2026-08-26T08:00:00+00:00"
        hub._last_publish_rows = 1
        hub._last_publish_venues = ("okx",)
        hub._last_publish_delta = [{"exchange": "okx", "trade_id": "t-1"}]

    fresh = hub.publication_delta(after_sequence=8)
    seen = hub.publication_delta(after_sequence=9)

    assert fresh["sequence"] == 9
    assert fresh["delta"] == [{"exchange": "okx", "trade_id": "t-1"}]
    assert fresh["delta_rows"] == 1
    assert seen["sequence"] == 9
    assert seen["delta"] == []
    assert seen["delta_rows"] == 0


def test_hub_persistence_worker_is_bounded(monkeypatch) -> None:
    entered = Event()
    release = Event()

    def persist(**_checkpoint) -> int:
        entered.set()
        release.wait(timeout=1)
        return 42

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub = PublicOptionTradeHub()
    assert hub._schedule_persist() is True
    assert entered.wait(timeout=1)
    assert hub._schedule_persist() is False
    release.set()
    assert hub._persist_thread is not None
    hub._persist_thread.join(timeout=1)
    status = hub.status()
    assert status["last_persist_rows"] == 42
    assert status["last_persist_error"] is None


def test_close_drains_a_writer_created_by_the_last_reconciliation(tmp_path, monkeypatch):
    from app.data import repository
    from app.services import market

    monkeypatch.setattr(repository, 'CACHE_ROOT', tmp_path)
    monkeypatch.setattr(market, '_market_flow_cache', {})
    hub = PublicOptionTradeHub()
    hub._started_once = True
    entered, release, finished = Event(), Event(), Event()
    late = pd.DataFrame([{'exchange': 'bybit', 'instrument': 'BTC-C', 'trade_id': 'late',
        'timestamp': pd.Timestamp('2026-10-20T12:00Z'), 'price': 2., 'size': 1.}])
    persist = market.persist_realtime_market_flow_snapshot
    def write(pending=None, **_checkpoint):
        entered.set()
        assert release.wait(1)
        result = persist(pending, **_checkpoint)
        finished.set()
        return result
    monkeypatch.setattr('app.services.live_options.persist_realtime_market_flow_snapshot', write)
    join_writer = hub._join_persist_thread
    def drain_writer(timeout=None):
        if entered.is_set():
            release.set()
        return join_writer(timeout)
    def drain_reconciliation(timeout=None):
        hub._accept('bybit', late)
        assert entered.wait(1)
        return True
    overlaps = []
    flush = hub._flush_and_persist_final
    def final_flush():
        overlaps.append(not finished.is_set())
        release.set()
        assert finished.wait(1)
        flush()
    monkeypatch.setattr(hub, '_join_persist_thread', drain_writer)
    monkeypatch.setattr(hub, '_join_reconcile_thread', drain_reconciliation)
    monkeypatch.setattr(hub, '_flush_and_persist_final', final_flush)
    try:
        hub.close(timeout=2)
        assert overlaps == [False], 'Final flush must not race the writer created by the last producer'
        restored = pd.read_parquet(tmp_path / 'normalized/bybit/trades/date=2026-10-20/hour=12/events.parquet')
        assert restored.trade_id.tolist() == ['late'] and restored.price.tolist() == [2.]
    finally:
        release.set()
        hub._join_persist_thread(timeout=2)


@pytest.mark.parametrize("rest_publication", [False, True])
def test_stop_reuses_a_successful_periodic_write_only_if_all_publishers_are_unchanged(monkeypatch, rest_publication):
    hub = PublicOptionTradeHub()
    hub._started_once = True
    hub._publish_sequence = 1
    entered, release = Event(), Event()
    revision, writes = [1], []
    monkeypatch.setattr("app.services.live_options.market_flow_revision", lambda: revision[0], raising=False)
    def persist(**_checkpoint):
        writes.append(revision[0])
        if len(writes) == 1:
            entered.set()
            assert release.wait(2)
        return 1
    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    assert hub._schedule_persist()
    assert entered.wait(1)
    try:
        if rest_publication:
            revision[0] += 1  # REST can advance independently of the hub sequence.
        hub.request_stop()
        release.set()
        assert hub._join_persist_thread(timeout=2)
        hub.close(timeout=2)
        assert writes == ([1, 2] if rest_publication else [1])
    finally:
        release.set()


def test_stop_checkpoint_uses_the_revision_actually_captured_by_the_writer(monkeypatch):
    hub = PublicOptionTradeHub()
    hub._started_once = True
    hub._publish_sequence = 1
    revision = [0]
    monkeypatch.setattr("app.services.live_options.market_flow_revision", lambda: revision[0])
    def persist(*, market_checkpoint=None):
        revision[0] = 1  # A publication won the race before the writer's capture.
        if market_checkpoint is not None:
            market_checkpoint.update(revision=1, rows=1)
        return 1
    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub._persist_snapshot()
    assert hub._stop_market_revision == 1
    assert hub._stop_persistence_covered()


@pytest.mark.parametrize("writer_active", [False, True])
def test_stop_checkpoints_published_facts_before_slow_service_closers(monkeypatch, writer_active):
    entered, release, completed = Event(), Event(), Event()
    current = ["before"]
    persisted = []

    def persist(**_checkpoint):
        captured = current[0]
        if writer_active and not persisted:
            entered.set()
            assert release.wait(timeout=2)
        persisted.append(captured)
        if captured == "published":
            completed.set()
        return 1

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub = PublicOptionTradeHub()
    hub._started_once = True
    hub._publish_sequence = 1
    if writer_active:
        assert hub._schedule_persist()
        assert entered.wait(timeout=1)
    current[0] = "published"
    hub._publish_sequence += 1
    try:
        started = monotonic()
        hub.request_stop()
        hub.request_stop()  # API route and lifespan may both signal shutdown.
        assert monotonic() - started < 0.2, "stop signaling must not wait for disk"
        release.set()
        assert completed.wait(timeout=1), "published facts must not wait for other service closers"
        assert hub._persist_thread is not None
        hub._persist_thread.join(timeout=1)
        assert not hub._persist_thread.is_alive()
        assert persisted == (["before", "published"] if writer_active else ["published"])
    finally:
        release.set()
        if hub._persist_thread is not None:
            hub._persist_thread.join(timeout=1)


@pytest.mark.parametrize("late_fact", [False, True])
def test_stop_writer_repeats_only_when_its_checkpoint_does_not_cover_new_inputs(monkeypatch, late_fact):
    hub = PublicOptionTradeHub()
    first = pd.DataFrame([{"exchange": "bybit", "instrument": "BTC-30NOV26-60000-C", "trade_id": "first",
                           "timestamp": pd.Timestamp("2026-10-03T18:00:00Z"), "price": 12., "size": 2.}])
    hub._accept("bybit", first)
    hub._started_once = True
    writes = []

    def persist(pending, **_checkpoint):
        writes.append(pending.trade_id.tolist())
        if len(writes) == 1:
            if late_fact:
                hub._accept("bybit", first.assign(trade_id="late"))
            else:
                hub._schedule_persist(catch_up=True)
        return len(pending)

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub.request_stop()
    assert hub._join_persist_thread(timeout=1)
    assert writes == ([["first"], ["first", "late"]] if late_fact else [["first"]])
    assert hub._stop_checkpoint == (0, 2 if late_fact else 1)


@pytest.mark.parametrize("blocked_at", ["discovery", "enrichment"])
@pytest.mark.parametrize("writer_active", [False, True])
def test_stop_checkpoints_unpublished_and_late_native_facts_while_worker_is_blocked(tmp_path, monkeypatch, blocked_at, writer_active):
    from app.data import repository
    from app.services import market

    entered, release, disk_entered, disk_release = Event(), Event(), Event(), Event()
    saved, late_saved = Event(), Event()
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(market, "_market_flow_cache", {})
    persist = market.persist_realtime_market_flow_snapshot
    writes = []

    def disk_write(pending=None, **_checkpoint):
        if writer_active and not writes:
            disk_entered.set()
            assert disk_release.wait(timeout=6)
        rows = persist(pending, **_checkpoint)
        writes.append(rows)
        if pending is not None and not pending.empty:
            ids = set(pending.trade_id)
            if "accepted" in ids:
                saved.set()
            if "late" in ids:
                late_saved.set()
        return rows

    def hold():
        entered.set()
        assert release.wait(timeout=6)

    def enrich(frame):
        if blocked_at == "enrichment":
            hold()
        return frame

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", disk_write)
    monkeypatch.setattr("app.services.live_options.enrich_realtime_publication_batch", enrich)
    monkeypatch.setattr("app.services.live_options.publish_realtime_market_flow_observations",
                        lambda *_args, **_kwargs: pytest.fail("new screen publication after stop"))
    hub = PublicOptionTradeHub(flush_seconds=.25)
    monkeypatch.setattr(hub, "_ensure_subscriptions", hold if blocked_at == "discovery" else lambda: None)
    monkeypatch.setattr(hub, "_schedule_reconcile", lambda: False)
    first = pd.DataFrame([{
        "exchange": "bybit", "instrument": "BTC-30NOV26-60000-C", "underlying": "BTC",
        "trade_id": "accepted", "timestamp": pd.Timestamp("2026-10-03T18:00:00Z"),
        "price": 12., "size": 2., "side": "BUY",
    }])
    hub._accept("bybit", first)
    if writer_active:
        assert hub._schedule_persist()
        assert disk_entered.wait(timeout=2)
    hub.start()
    try:
        assert entered.wait(timeout=2)
        assert hub.publication_cursor()["sequence"] == 0
        started = monotonic()
        hub.request_stop()
        assert monotonic() - started < .2
        disk_release.set()
        assert saved.wait(timeout=2), "accepted facts must persist before the blocked worker can finish"
        assert hub._thread is not None and hub._thread.is_alive()
        # Transport callbacks can finish after the stop signal, before quiescence.
        hub._accept("bybit", first.assign(trade_id="late", timestamp=pd.Timestamp("2026-10-03T18:00:01Z")))
        assert late_saved.wait(timeout=2), "late accepted facts must not wait for the final close step"
        events = pd.read_parquet(tmp_path / "normalized/bybit/trades/date=2026-10-03/hour=18/events.parquet")
        assert set(events.trade_id) == {"accepted", "late"} and len(events) == 2
        assert events.set_index("trade_id")["price"].to_dict() == {"accepted": 12., "late": 12.}
        assert hub.publication_cursor()["sequence"] == 0
    finally:
        release.set()
        disk_release.set()
        hub.close(timeout=2)
        if hub._thread is not None:
            hub._thread.join(timeout=2)
        if hub._persist_thread is not None:
            hub._persist_thread.join(timeout=2)
    assert not hub._thread.is_alive()
    assert hub.publication_cursor()["sequence"] == 0
    assert len(repository.MarketRepository().latest_frame("normalized", "bybit", "trades")) == 2
    pd.testing.assert_frame_equal(first, first.assign(price=12.))


def test_failed_stop_checkpoint_does_not_duplicate_inputs_still_owned_by_the_worker(monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise OSError("checkpoint disk unavailable")

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", fail)
    hub = PublicOptionTradeHub()
    hub._started_once = True
    first = pd.DataFrame([{
        "exchange": "bybit", "instrument": "BTC-30NOV26-60000-C", "trade_id": "active",
        "timestamp": pd.Timestamp("2026-10-03T18:00:00Z"), "price": 12., "size": 2.,
    }])
    hub._accept("bybit", first)
    hub._drain(publishing=True)
    hub.request_stop()
    assert hub._join_persist_thread(timeout=2)
    hub._accept("bybit", first.assign(trade_id="late"))
    assert hub._join_persist_thread(timeout=2)
    assert hub.status()["last_persist_error"] == "checkpoint disk unavailable"
    retained = hub._drain()
    assert retained.trade_id.tolist() == ["active", "late"]


@pytest.mark.parametrize("changed_publication", [False, True])
def test_final_flush_reuses_only_a_successful_unchanged_stop_checkpoint(monkeypatch, changed_publication) -> None:
    writes = []
    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot",
                        lambda **_checkpoint: writes.append(True) or 1)
    hub = PublicOptionTradeHub()
    hub._started_once = True
    hub._publish_sequence = 1
    hub.request_stop()
    assert hub._join_persist_thread(timeout=1)
    if changed_publication:
        hub._publish_sequence += 1
    hub.close(timeout=1)
    assert len(writes) == (2 if changed_publication else 1)


def test_failed_stop_checkpoint_is_retried_by_final_flush(monkeypatch) -> None:
    writes = []
    def persist(**_checkpoint):
        writes.append(True)
        if len(writes) == 1:
            raise OSError("controlled checkpoint failure")
        return 1
    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub = PublicOptionTradeHub()
    hub._started_once = True
    hub._publish_sequence = 1
    hub.request_stop()
    assert hub._join_persist_thread(timeout=1)
    hub.close(timeout=1)
    assert len(writes) == 2
    assert hub.status()["last_persist_error"] is None


def test_hub_close_waits_for_active_writer_before_final_flush(monkeypatch) -> None:
    entered = Event()
    release = Event()
    calls: list[str] = []

    def persist(**_checkpoint) -> int:
        calls.append("persist")
        if len(calls) == 1:
            entered.set()
            release.wait(timeout=1)
        return 1

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub = PublicOptionTradeHub()
    assert hub._schedule_persist()
    assert entered.wait(timeout=1)
    timer = Timer(0.1, release.set)
    timer.start()
    try:
        started = monotonic()
        hub.close(timeout=1.0)
        elapsed = monotonic() - started
    finally:
        timer.cancel()

    assert elapsed >= 0.08
    assert calls == ["persist", "persist"]


def test_hub_close_skips_final_flush_when_writer_exceeds_deadline(monkeypatch) -> None:
    entered = Event()
    release = Event()
    calls: list[str] = []

    def persist(**_checkpoint) -> int:
        calls.append("persist")
        entered.set()
        release.wait(timeout=1)
        return 1

    monkeypatch.setattr("app.services.live_options.persist_realtime_market_flow_snapshot", persist)
    hub = PublicOptionTradeHub()
    assert hub._schedule_persist()
    assert entered.wait(timeout=1)
    try:
        started = monotonic()
        with pytest.raises(TimeoutError, match="not confirmed"):
            hub.close(timeout=0.01)
        elapsed = monotonic() - started
    finally:
        release.set()
        assert hub._persist_thread is not None
        hub._persist_thread.join(timeout=1)

    assert elapsed < 0.2
    assert calls == ["persist"]


def test_hub_close_bounds_blocked_final_flush(monkeypatch) -> None:
    entered = Event()
    release = Event()
    hub = PublicOptionTradeHub()

    def blocked_flush() -> None:
        entered.set()
        release.wait(timeout=1)

    monkeypatch.setattr(hub, "_flush_and_persist_final", blocked_flush)
    try:
        started = monotonic()
        with pytest.raises(TimeoutError, match="not confirmed"):
            hub.close(timeout=0.01)
        elapsed = monotonic() - started
    finally:
        release.set()

    assert entered.wait(timeout=0.3)
    assert elapsed < 0.2


def test_repeated_close_joins_the_same_pending_final_writer(monkeypatch):
    entered, release = Event(), Event()
    calls = []
    hub = PublicOptionTradeHub()
    def persist():
        calls.append("facts")
        entered.set()
        release.wait(timeout=1)
    monkeypatch.setattr(hub, "_flush_and_persist_final", persist)
    try:
        with pytest.raises(TimeoutError): hub.close(timeout=.01)
        assert entered.wait(timeout=.2)
        original = hub._final_flush_thread
        with pytest.raises(TimeoutError): hub.close(timeout=.01)
        assert hub._final_flush_thread is original and calls == ["facts"]
    finally:
        release.set()
        hub._final_flush_thread.join(timeout=1)


def test_hub_close_journals_pending_facts_without_rebuilding_a_browser_delta(tmp_path, monkeypatch) -> None:
    from app.data import repository
    from app.services import market

    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    # This retrodated fixture tests shutdown durability, not daily expiry;
    # a neighboring asynchronous publication can otherwise prune it mid-check.
    monkeypatch.setattr(repository.MarketRepository, "_schedule_retention", lambda _self: None)
    monkeypatch.setattr(market, "_market_flow_cache", {})
    monkeypatch.setattr("app.services.live_options.enrich_realtime_publication_batch", lambda *_: pytest.fail("browser enrichment during exit"))
    monkeypatch.setattr("app.services.live_options.publish_realtime_market_flow_observations", lambda *_args, **_kwargs: pytest.fail("browser publication during exit"))
    hub = PublicOptionTradeHub()
    hub._accept("deribit", pd.DataFrame([{
        "exchange": "deribit",
        "instrument": "BTC-30AUG29-60000-C",
        "trade_id": "t-1",
        "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
        "price": 1.0,
        "size": 1.0,
        "side": "BUY",
    }]))

    hub.close()

    events = pd.read_parquet(tmp_path / "normalized/deribit/trades/date=2026-08-26/hour=08/events.parquet")
    assert events["trade_id"].tolist() == ["t-1"]
    assert events["price"].tolist() == [1.0]
    status = hub.status()
    assert status["buffered_rows"] == 0
    assert status["last_persist_rows"] == 1
    assert status["last_persist_error"] is None


def test_final_drain_keeps_published_and_unpublished_native_events_after_restart(tmp_path, monkeypatch) -> None:
    from app.data import repository
    from app.services import market

    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    published = pd.DataFrame([{
        "exchange": "bybit", "instrument": "BTC-30NOV26-60000-C", "underlying": "BTC",
        "trade_id": "published", "timestamp": pd.Timestamp("2026-10-03T18:00:00Z"),
        "price": 12.0, "size": 2.0, "side": "BUY", "premium_usd": 24.0,
    }])
    pending = published.drop(columns="premium_usd").assign(
        trade_id="pending", timestamp=pd.Timestamp("2026-10-03T18:00:01Z"), price=13.0,
    )
    monkeypatch.setattr(market, "_market_flow_cache", {("bybit",): (1., published)})
    monkeypatch.setattr("app.services.live_options.enrich_realtime_publication_batch", lambda *_: pytest.fail("derived rebuild before saving source facts"))
    hub = PublicOptionTradeHub()
    hub._accept("bybit", pd.concat([pending, pending], ignore_index=True))
    hub.close()
    monkeypatch.setattr(market, "_market_flow_cache", {})
    disk = repository.MarketRepository()
    restored = disk.read_trade_events("bybit", int(pd.Timestamp("2026-10-03T18:00:00Z").timestamp() * 1000),
                                    int(pd.Timestamp("2026-10-03T18:01:00Z").timestamp() * 1000))
    assert set(restored.trade_id) == {"published", "pending"} and len(restored) == 2
    assert restored.set_index("trade_id").loc["pending", "price"] == 13.
    assert restored.set_index("trade_id").loc["published", "premium_usd"] == 24.
    assert pd.isna(restored.set_index("trade_id").loc["pending", "premium_usd"])
    assert set(disk.latest_frame("normalized", "bybit", "trades").trade_id) == {"published", "pending"}
    assert set(disk.latest_frame("derived", "all", "market_trades").trade_id) == {"published", "pending"}
    assert hub.status()["last_persist_error"] is None


def test_final_drain_retains_pending_facts_and_reports_a_failed_journal_write(monkeypatch) -> None:
    def failed_write(*_args, **_kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr("app.services.live_options.MarketRepository.write_frame", failed_write)
    hub = PublicOptionTradeHub()
    hub._accept("bybit", pd.DataFrame([{
        "exchange": "bybit", "trade_id": "pending", "timestamp": pd.Timestamp("2026-10-03T18:00:00Z"),
        "instrument": "BTC-30NOV26-60000-C", "price": 13., "size": 1.,
    }]))
    with pytest.raises(RuntimeError, match="disk unavailable"):
        hub.close()
    assert hub.status()["buffered_rows"] == 1
    assert hub._drain().trade_id.tolist() == ["pending"]


def test_hub_reports_backpressure_and_requests_reconciliation(monkeypatch) -> None:
    class Connector:
        def websocket_status(self) -> dict[str, object]:
            return {
                "state": "CONNECTED",
                "subscriptions_confirmed": True,
                "connections": 1,
                "workers": 1,
                "total_connections": 1,
                "last_pong_at": datetime.now(timezone.utc).isoformat(),
            }

    monkeypatch.setattr(
        "app.services.live_options.CONNECTORS.public", lambda _venue: Connector()
    )
    hub = PublicOptionTradeHub()
    for index in range(5_001):
        hub._accept("deribit", pd.DataFrame([{
            "exchange": "deribit",
            "trade_id": str(index),
            "instrument": "BTC-1-C",
            "timestamp": pd.Timestamp("2026-08-26T08:00:00Z") + pd.Timedelta(index, unit="ms"),
            "price": 1.0,
            "size": 1.0,
            "side": "BUY",
        }]))

    status = hub.status()
    plan = hub.delivery_plan(("deribit",))

    assert status["buffered_batches"] == 5_000
    assert status["dropped_batches"] == 1
    assert status["dropped_rows"] == 1
    assert status["buffer_max_occupancy"] == 5_000
    assert status["backpressure_reconciliation_required"] is True
    assert status["backpressure_reconciliation_venues"] == ["deribit"]
    assert plan["reconciliation_venues"] == ["deribit"]
    assert plan["reason_by_venue"]["deribit"] == "BUFFER_OVERFLOW_REQUIRES_RECONCILIATION"


def test_hub_marks_native_sequence_gap_incomplete_until_reconciled() -> None:
    hub = PublicOptionTradeHub()
    hub._accept("deribit", pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "BTC-30AUG29-60000-C",
            "trade_id": "t-10",
            "trade_sequence": 10,
            "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-30AUG29-60000-C",
            "trade_id": "t-12",
            "trade_sequence": 12,
            "timestamp": pd.Timestamp("2026-08-26T08:00:01Z"),
        },
    ]))

    incomplete = hub.status()
    assert incomplete["sequence_completeness_state"] == "INCOMPLETE"
    assert incomplete["sequence_incomplete_venues"] == ["deribit"]
    assert incomplete["sequence_gap_count"] == {"deribit": 1}
    assert incomplete["sequence_missing_count"] == {"deribit": 1}
    assert "deribit" in incomplete["backpressure_reconciliation_venues"]

    hub.acknowledge_reconciliation(["deribit"])

    reconciled = hub.status()
    assert reconciled["sequence_completeness_state"] == "INCOMPLETE"
    assert reconciled["sequence_incomplete_venues"] == ['deribit']  # No scoped proof was provided.


def test_hub_status_reports_fallback_identity_collisions() -> None:
    hub = PublicOptionTradeHub()
    row = {
        "exchange": "aevo", "instrument": "BTC-1-C",
        "timestamp": pd.Timestamp("2026-08-26T08:00:00Z"),
        "price": 1.0, "size": 2.0, "side": "ASK",
    }
    hub._accept("aevo", pd.DataFrame([row, row]))

    status = hub.status()

    assert status["heuristic_identity_rows"] == 2
    assert status["heuristic_identity_collisions"] == 1


def test_lightweight_completeness_reports_sequence_and_backpressure_loss() -> None:
    hub = PublicOptionTradeHub()
    with hub._guard:
        hub._sequence_incomplete_venues.add("deribit")
        hub._sequence_gap_count["deribit"] = 2
        hub._sequence_missing_count["deribit"] = 3
        hub._backpressure_reconciliation_venues.add("okx")
        hub._dropped_rows = 4

    status = hub.completeness_status()

    assert status == {
        "state": "INCOMPLETE",
        "sequence_incomplete_venues": ["deribit"],
        "sequence_gap_count": {"deribit": 2},
        "sequence_missing_count": {"deribit": 3},
        "dropped_rows": 4,
        "backpressure_reconciliation_venues": ["okx"],
    }


def test_periodic_deribit_reconciliation_overlays_and_deduplicates_native_ids(
    monkeypatch,
) -> None:
    calls: list[tuple[str, int]] = []
    writes: list[tuple[str, str, str, list[str], bool]] = []

    class Connector:
        def get_trades(self, symbol: str, since: int) -> pd.DataFrame:
            calls.append((symbol, since))
            trade_id = "usdc-shared" if symbol in {"BTC", "SOL"} else "eth-native"
            instrument = (
                "BTC_USDC-30AUG29-60000-C"
                if symbol in {"BTC", "SOL"}
                else "ETH-30AUG29-3000-P"
            )
            return pd.DataFrame([{
                "exchange": "deribit",
                "instrument": instrument,
                "underlying": "BTC" if symbol in {"BTC", "SOL"} else "ETH",
                "trade_id": trade_id,
                "trade_sequence": 1,
                "timestamp": pd.Timestamp.now(tz="UTC"),
                "price": 1.0,
                "size": 1.0,
                "side": "BUY",
            }])

        def websocket_status(self) -> dict[str, object]:
            return {"total_connections": 1}

    monkeypatch.setattr(
        "app.services.live_options.CONNECTORS.public", lambda _venue: Connector()
    )
    class Repository:
        def write_frame(
            self,
            layer: str,
            exchange: str,
            dataset: str,
            frame: pd.DataFrame,
            *,
            full_trade_event_window: bool = False,
        ) -> None:
            writes.append((
                layer,
                exchange,
                dataset,
                frame["trade_id"].astype(str).tolist(),
                full_trade_event_window,
            ))

    monkeypatch.setattr("app.services.live_options.MarketRepository", Repository)
    hub = PublicOptionTradeHub(reconcile_lookback_seconds=180)

    rows = hub._reconcile_recent_deribit()
    buffered = hub._drain()

    assert [symbol for symbol, _since in calls] == ["BTC", "ETH", "SOL"]
    assert max(since for _symbol, since in calls) - min(
        since for _symbol, since in calls
    ) < 1_000
    assert rows == 2
    assert set(buffered["trade_id"]) == {"usdc-shared", "eth-native"}
    assert len(writes) == 1
    assert writes[0][:3] == ("normalized", "deribit", "trades")
    assert set(writes[0][3]) == {"usdc-shared", "eth-native"}
    assert writes[0][4] is True
    status = hub.status()
    assert status["last_periodic_reconcile_rows"] == 2
    assert status["last_periodic_reconcile_error"] is None


def test_default_deribit_reconciliation_covers_full_live_flow_window(monkeypatch) -> None:
    captured_since: list[int] = []
    frozen_now = pd.Timestamp("2026-09-08T15:32:44.678Z")

    class Timestamp:
        @staticmethod
        def now(*, tz=None):
            return frozen_now if tz else frozen_now.tz_localize(None)

    class Connector:
        def get_trades(self, _symbol: str, since: int) -> pd.DataFrame:
            captured_since.append(since)
            return pd.DataFrame()

        def websocket_status(self) -> dict[str, object]:
            return {"total_connections": 1}

    monkeypatch.setattr("app.services.live_options.pd.Timestamp", Timestamp)
    monkeypatch.setattr(
        "app.services.live_options.CONNECTORS.public", lambda _venue: Connector()
    )
    hub = PublicOptionTradeHub()

    rows = hub._reconcile_recent_deribit()

    assert rows == 0
    assert captured_since
    expected_since = int((frozen_now.timestamp() - 3_900.0) * 1_000)
    assert set(captured_since) == {expected_since}


def test_started_hub_close_does_not_run_final_deribit_overlay(monkeypatch) -> None:
    calls: list[str] = []
    hub = PublicOptionTradeHub()
    hub._started_once = True

    def fail_reconcile(_lookback=None) -> int:
        raise AssertionError("close must not perform REST reconciliation")

    monkeypatch.setattr(hub, "_reconcile_recent_deribit", fail_reconcile)
    monkeypatch.setattr(hub, "_flush_and_persist_final", lambda: calls.append("flush"))

    hub.close()

    assert calls == ["flush"]


def test_hub_close_skips_final_flush_when_reconciler_exceeds_deadline(monkeypatch) -> None:
    release = Event()
    flushed: list[bool] = []
    hub = PublicOptionTradeHub()
    hub._reconcile_thread = Thread(target=lambda: release.wait(timeout=1), daemon=True)
    hub._reconcile_thread.start()
    monkeypatch.setattr(hub, "_flush_and_persist_final", lambda: flushed.append(True))
    try:
        started = monotonic()
        with pytest.raises(TimeoutError, match="not confirmed"):
            hub.close(timeout=0.01)
        elapsed = monotonic() - started
    finally:
        release.set()
        hub._reconcile_thread.join(timeout=1)

    assert elapsed < 0.2
    assert flushed == []
