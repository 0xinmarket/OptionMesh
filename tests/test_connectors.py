import inspect
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pandas as pd
import pytest

from app.data.connectors import CONNECTOR_TYPES
from app.data.connectors.base_connector import BaseConnector
from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.aevo import AevoConnector
from app.data.connectors.binance import BinanceConnector
from app.data.connectors.bybit import BybitConnector
from app.data.connectors.deribit import DeribitConnector
from app.data.connectors.delta import DeltaConnector
from app.data.connectors.derive import DeriveConnector
from app.data.connectors.gate import GateConnector
from app.data.connectors.okx import OKXConnector
from app.data.connectors.paradex import ParadexConnector
from app.data.schemas import deduplicate_trade_events, enrich_trade_notional, enrich_usd_notional, option_parts
from app.services.live_options import parse_bybit_option_trades, parse_deribit_option_trades


@pytest.fixture(autouse=True)
def legacy_bybit_discovery_fixtures(monkeypatch):
    # These fixtures cover the degraded fallback; native discovery has its own counterexamples.
    def unavailable(_self):
        raise ConnectorError("Native endpoint unavailable in legacy fixture")
    monkeypatch.setattr(BybitConnector, "_native_option_bases", unavailable)


def test_binance_stop_cancels_queued_oi_but_finishes_running_work(monkeypatch):
    connector = BinanceConnector({})
    connector._oi_executor.shutdown(wait=False)
    executor = ThreadPoolExecutor(max_workers=1)
    connector._oi_executor = executor
    entered, release = Event(), Event()
    def running():
        entered.set()
        assert release.wait(2)
        return "completed observation"
    current = executor.submit(running)
    assert entered.wait(2)
    queued = executor.submit(lambda: pytest.fail("Unstarted request should not prolong shutdown"))
    connector._oi_cache[("BTC", "991231")] = (time.monotonic(), {"BTC-contract": (7., pd.Timestamp("2026-10-19T08:00:00Z"))})
    try:
        connector.request_stop()
        assert queued.cancelled() and not current.cancelled()
        monkeypatch.setattr(executor, "submit", lambda *_: pytest.fail("No new OI request after stop"))
        assert connector._cached_open_interest("BTC", {"991231", "991230"})["BTC-contract"][0] == 7.
        monkeypatch.setattr(BinanceConnector, "_market", lambda *_: pytest.fail("No queued HTTP after stop"))
        connector._refresh_open_interest(("BTC", "991230"))
    finally:
        release.set()
        executor.shutdown(wait=True, cancel_futures=True)
    assert current.result() == "completed observation"


def test_binance_retained_oi_does_not_wait_for_unrelated_market_request(monkeypatch) -> None:
    connector = BinanceConnector({})
    entered, release = Event(), Event()
    key = ("BTC", "991231")
    values = {"BTC-991231-100000-C": (12.0, pd.Timestamp("2026-10-02T00:00:00Z"))}
    connector._oi_cache[key] = (time.monotonic(), values)

    def slow_market(_path):
        entered.set()
        assert release.wait(3), "Test failed to release the simulated source"
        return []

    monkeypatch.setattr(connector, "_market", slow_market)
    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = workers.submit(connector._cached_market, "/eapi/v1/ticker", 60.0)
        try:
            assert entered.wait(1)
            retained = workers.submit(connector.open_interest_snapshot, "BTC", {"991231"})
            assert retained.result(timeout=0.5) == values
        finally:
            release.set()
            pending.result(timeout=1)
            connector.close()


def test_usdc_settlement_is_not_promoted_to_underlying() -> None:
    assert option_parts("BTC_USDC-10AUG26-65000-C", "USDC") == {
        "underlying": "BTC", "expiry": "10AUG26", "strike": 65000.0, "option_type": "C",
    }
    assert option_parts("AVAX_USDC-10AUG26-6d1-P", "USDC") == {
        "underlying": "AVAX", "expiry": "10AUG26", "strike": 6.1, "option_type": "P",
    }


def test_okx_usd_um_instruments_parse_contract_terms() -> None:
    assert option_parts("BTC-USD_UM-260826-68000-C", "BTC") == {
        "underlying": "BTC", "expiry": "260826", "strike": 68000.0, "option_type": "C",
    }


def test_all_requested_connectors_are_available() -> None:
    assert set(CONNECTOR_TYPES) == {"deribit", "okx", "bybit", "binance", "gate", "delta", "derive", "aevo", "paradex", "coincall", "delta_global", "bullish", "thalex"}
    for connector in CONNECTOR_TYPES.values():
        assert issubclass(connector, BaseConnector)
        assert not hasattr(connector, "validate_credentials")
        assert "authenticated_rest" not in connector.capabilities().as_dict()
        for method in ("get_option_chain", "get_trades", "get_open_interest", "subscribe_orderbook", "subscribe_trades"):
            assert callable(getattr(connector, method))


def test_aevo_maps_public_mark_greeks_and_trade_history(monkeypatch) -> None:
    connector = AevoConnector({})
    market = {
        "instrument_name": "BTC-25SEP26-80000-C", "instrument_type": "OPTION",
        "underlying_asset": "BTC", "quote_asset": "USDC", "is_active": True,
        "expiry": 1_796_121_600_000_000_000, "strike": "80000", "option_type": "call",
        "mark_price": "1175", "index_price": "72000",
        "greeks": {"iv": "0.43126", "delta": "0.4", "gamma": "0.0001", "theta": "-10", "vega": "5"},
    }
    monkeypatch.setattr(connector, "_markets", lambda symbol=None: [market])
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark == 1175
    assert row.mark_iv == 43.126
    assert row.delta == 0.4
    assert pd.isna(row.open_interest)

    monkeypatch.setattr(connector, "_public", lambda _path, _params=None: [{
        "instrument_name": market["instrument_name"], "asset": "BTC",
        "avg_price": "1180", "amount": "0.02", "side": "buy", "iv": "0.44",
        "created_timestamp": 1_787_232_785_531_725_869,
    }])
    trade = connector.get_trades("BTC").iloc[0]
    assert trade.side == "BUY"
    assert trade.mark_iv == 44


def test_aevo_oi_aggregate_is_kept_separate_from_contract_chain(monkeypatch) -> None:
    connector = AevoConnector({})
    seen = []
    monkeypatch.setattr(connector, "_public", lambda path, params=None: seen.append((path, params)) or {
        "open_interest": {"calls": "3.43", "puts": "59.76", "total": "63.19"},
        "daily_volume_contracts": "0.1",
    })

    result = connector.get_open_interest_aggregate("btc")

    assert seen == [("/statistics", {"asset": "BTC", "instrument_type": "OPTION"})]
    assert result["call_contracts"] == 3.43
    assert result["put_contracts"] == 59.76
    assert result["total_contracts"] == 63.19
    assert result["daily_volume_contracts"] == 0.1
    assert connector.get_open_interest("BTC").empty

    monkeypatch.setattr(connector, "_public", lambda *_args, **_kwargs: {
        "open_interest": {"calls": "3", "puts": "4", "total": "9"},
    })
    with pytest.raises(ConnectorError, match="does not reconcile"):
        connector.get_open_interest_aggregate("BTC")


def test_paradex_maps_summary_greeks_open_interest_and_trades(monkeypatch) -> None:
    connector = ParadexConnector({})
    instrument = {
        "symbol": "BTC-USD-25SEP26-70000-C", "asset_kind": "OPTION",
        "base_currency": "BTC", "quote_currency": "USD", "settlement_currency": "USDC",
        "expiry_at": 1_796_121_600_000, "strike_price": "70000", "option_type": "CALL",
    }
    summary = {
        "symbol": instrument["symbol"], "mark_price": "4139.32", "mark_iv": "0.45",
        "bid": "4100", "ask": "4180", "last_traded_price": "4130",
        "volume_24h": "722000", "open_interest": "12", "created_at": 1_787_237_380_640,
        "underlying_price": "72200", "greeks": {"delta": "0.55", "gamma": "0.0002", "vanna": "0.03"},
    }
    monkeypatch.setattr(connector, "_markets", lambda: [instrument])
    monkeypatch.setattr(connector, "_summaries", lambda: [summary])
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.bid == 4100
    assert row.mark_iv == 45
    assert row.open_interest == 12
    assert row.volume_24h == 10
    assert row.volume_reported_usd == 722000
    assert row.volume_24h_basis == "underlying_equivalent_from_reported_usd"
    assert row.vanna == 0.03

    monkeypatch.setattr(connector, "_public", lambda _path, _params=None: {"results": [{
        "id": "p1", "market": instrument["symbol"], "side": "SELL", "size": "0.05",
        "price": "4139.32", "created_at": 1_787_237_380_643, "trade_type": "BLOCK_TRADE",
    }]})
    trade = connector.get_trades("BTC").iloc[0]
    assert trade.side == "SELL"
    assert trade.trade_type == "BLOCK_TRADE"


def test_paradex_volume_without_factually_observed_spot_stays_missing(monkeypatch) -> None:
    connector = ParadexConnector({})
    monkeypatch.setattr(connector, "_markets", lambda: [{"symbol": "BTC-USD-25SEP26-70000-C", "asset_kind": "OPTION"}])
    monkeypatch.setattr(connector, "_summaries", lambda: [{
        "symbol": "BTC-USD-25SEP26-70000-C", "volume_24h": "722000",
    }])

    row = connector.get_option_chain("BTC").iloc[0]

    assert pd.isna(row.volume_24h)
    assert row.volume_reported_usd == 722000


def test_paradex_historical_trades_require_complete_cursor_window(monkeypatch) -> None:
    connector = ParadexConnector({})
    requested: list[dict[str, str]] = []
    trade = {
        "market": "BTC-USD-25SEP26-70000-C", "side": "BUY", "size": "0.05",
        "price": "100", "created_at": 1787237380643,
    }

    def public(_path: str, params: dict[str, str]) -> dict[str, object]:
        requested.append(dict(params))
        if "cursor" not in params:
            return {"results": [{**trade, "id": "p1"}], "next": "second"}
        return {"results": [{**trade, "id": "p1"}, {**trade, "id": "p2"}], "next": ""}

    monkeypatch.setattr(connector, "_public", public)
    trades = connector.get_historical_trades("BTC", 1787000000000, 1787300000000)

    assert list(trades.trade_id) == ["p1", "p2"]
    assert requested[0]["end_at"] == requested[1]["end_at"] == "1787300000000"
    assert requested[1]["cursor"] == "second"
    with pytest.raises(ConnectorError, match="partial window"):
        connector.get_historical_trades("BTC", 1787000000000, 1787300000000, max_pages=1)


@pytest.mark.parametrize(
    ("connector_type", "invoke"),
    [
        (DeltaConnector, lambda connector: connector._public("/health")),
        (DeribitConnector, lambda connector: connector._public("health")),
    ],
    ids=("delta", "deribit"),
)
def test_public_outage_enters_venue_backoff(monkeypatch, connector_type, invoke) -> None:
    connector = connector_type({})
    calls = 0

    def fail(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        raise ConnectorError("offline")

    monkeypatch.setattr(connector, "_get", fail)
    for _ in range(2):
        with pytest.raises(ConnectorError):
            invoke(connector)

    assert calls == 1


@pytest.mark.parametrize("contract_size", [0.1, 1.0, 10.0])
def test_deribit_chain_does_not_rescale_underlying_quantities(monkeypatch, contract_size) -> None:
    connector = DeribitConnector({})
    responses = {
        "get_currencies": [{"currency": "BTC"}],
        "get_book_summary_by_currency": [{"instrument_name": "BTC-30AUG24-60000-C", "bid_price": "0.1", "ask_price": "0.12", "mark_price": "0.11", "last": "0.11", "mark_iv": "50", "open_interest": "2", "volume": "3", "underlying_price": "60000", "creation_timestamp": 1_700_000_000_000}],
        "get_instruments": [{"instrument_name": "BTC-30AUG24-60000-C", "contract_size": str(contract_size)}],
        "ticker": {"instrument_name": "BTC-30AUG24-60000-C", "greeks": {"delta": "0.42"}},
    }
    monkeypatch.setattr(connector, "_public", lambda method, **_: responses[method])
    chain = connector.get_option_chain("BTC")
    row = chain.iloc[0]
    assert row.mark_iv == 50.0
    assert row.contract_multiplier == 1.0
    assert row.contract_size == contract_size
    assert row.quantity_unit == "UNDERLYING"
    assert row.delta == 0.42
    normalized = enrich_usd_notional(chain, price_is_underlying=True).iloc[0]
    assert normalized.open_interest_underlying == 2.0
    assert normalized.volume_underlying == 3.0
    assert normalized.oi_notional_usd == 120_000.0
    assert normalized.volume_notional_usd == 180_000.0
    assert normalized.premium_notional_usd == pytest.approx(19_800.0)


def test_deribit_rest_and_websocket_amounts_remain_in_underlying_units(monkeypatch) -> None:
    # Deribit amount is base currency, not number of contracts (API market-data docs).
    item = {"trade_id": "d-quantity", "instrument_name": "BTC-30AUG29-60000-C",
            "timestamp": 1_700_000_000_000, "price": .02, "amount": 1.5,
            "index_price": 60_000.0, "direction": "buy"}
    connector = DeribitConnector({})
    monkeypatch.setattr(connector, "_public", lambda _method, **params: {
        "trades": [item] if params["currency"] == "BTC" else []})
    rest = connector.get_trades("BTC")
    stream = parse_deribit_option_trades({"params": {
        "channel": "trades.option.BTC.100ms", "data": [item]}})
    # A contradictory old chain factor must not overwrite a documented native quantity.
    chain = pd.DataFrame([{"exchange": "deribit", "instrument": item["instrument_name"],
                           "contract_multiplier": .1, "price_currency": "UNDERLYING"}])
    for frame in (rest, stream):
        assert frame.iloc[0]["size"] == 1.5
        assert frame.iloc[0].contract_multiplier == 1.0
        assert frame.iloc[0].quantity_unit == "UNDERLYING"
        normalized = enrich_trade_notional(frame, chain).iloc[0]
        assert normalized.price_usd == 1_200.0
        assert normalized.premium_usd == 1_800.0


@pytest.mark.parametrize("venue", ["okx"])
def test_missing_instrument_metadata_does_not_invent_quantity_multiplier(monkeypatch, venue) -> None:
    if venue == "okx":
        connector = OKXConnector({})
        monkeypatch.setattr(connector, "_option_underlyings", lambda _symbol: ["BTC-USD"])
        monkeypatch.setattr(connector, "_public", lambda path, _params: [{
            "instId": "BTC-USD-291230-60000-C", "openInterest": "2", "vol24h": "3",
            "idxPx": "60000", "last": "0.01", "ts": "1700000000000",
        }] if path.endswith("/tickers") else [])
    else:
        connector = BybitConnector({})
        monkeypatch.setattr(connector, "_instrument_pages", lambda _symbol: [])
        monkeypatch.setattr(connector, "_market", lambda _path, _params: [{
            "symbol": "BTC-30DEC29-60000-C", "openInterest": "2", "volume24h": "3",
            "indexPrice": "60000", "markPrice": "100", "time": 1_700_000_000_000,
        }])
    chain = connector.get_option_chain("BTC")
    assert len(chain) == 1  # Keep the native quote, not a fabricated comparable quantity.
    assert pd.isna(chain.iloc[0].contract_multiplier)
    normalized = enrich_usd_notional(chain, price_is_underlying=venue == "okx").iloc[0]
    assert normalized.open_interest == 2.0
    assert normalized.volume_24h == 3.0
    assert pd.isna(normalized.open_interest_underlying)
    assert pd.isna(normalized.oi_notional_usd)


def test_okx_zero_open_interest_does_not_fall_back_to_another_snapshot(monkeypatch) -> None:
    connector = OKXConnector({})
    name = "BTC-USD-291230-60000-C"
    monkeypatch.setattr(connector, "_option_underlyings", lambda _symbol: ["BTC-USD"])
    responses = {
        "/api/v5/market/tickers": [{"instId": name, "openInterest": "9", "vol24h": "3"}],
        "/api/v5/public/instruments": [{"instId": name, "ctVal": "0.01"}],
        "/api/v5/public/open-interest": [{"instId": name, "oi": 0}],
    }
    monkeypatch.setattr(connector, "_public", lambda path, _params: responses.get(path, []))
    assert connector.get_option_chain("BTC").iloc[0].open_interest == 0.0


def test_deribit_native_delta_is_bounded_and_optional(monkeypatch) -> None:
    connector = DeribitConnector({})
    names = [f"BTC-30AUG27-{60000 + index * 1000}-C" for index in range(10)]
    monkeypatch.setattr(connector, "_option_books_for_underlying", lambda _symbol: [(
        "BTC", [{"instrument_name": name, "contract_size": "1"} for name in names],
    )])
    calls: list[str] = []

    def public(method: str, **params):
        if method == "get_book_summary_by_currency":
            return [{"instrument_name": name, "volume": str(index + 1), "open_interest": "1"}
                    for index, name in enumerate(names)]
        calls.append(params["instrument_name"])
        if len(calls) == 1:
            return {"instrument_name": params["instrument_name"], "greeks": {"delta": "0"}}
        raise ConnectorError("ticker unavailable")

    monkeypatch.setattr(connector, "_public", public)
    chain = connector.get_option_chain("BTC")
    assert len(chain) == 10
    assert calls == [names[-1], names[-2]]
    assert chain.loc[chain["instrument"].eq(names[-1]), "delta"].iloc[0] == 0
    assert chain["delta"].notna().sum() == 1

    calls.clear()
    def healthy_public(method: str, **params):
        if method == "get_book_summary_by_currency":
            return [{"instrument_name": name, "volume": str(index + 1), "open_interest": "1"}
                    for index, name in enumerate(names)]
        calls.append(params["instrument_name"])
        return {"instrument_name": params["instrument_name"], "greeks": {"delta": "0.2"}}

    monkeypatch.setattr(connector, "_public", healthy_public)
    chain = connector.get_option_chain("BTC")
    assert len(calls) == 8
    assert chain["delta"].notna().sum() == 8


def test_deribit_optional_greek_failure_does_not_block_other_oi_chains(monkeypatch) -> None:
    connector = DeribitConnector({})

    def public_get(url: str, *, params=None, **_kwargs):
        method = url.rsplit("/", 1)[-1]
        if method == "get_currencies":
            return {"result": [{"currency": "BTC"}, {"currency": "ETH"}]}
        if method == "get_instruments":
            currency = params["currency"]
            return {"result": [{"instrument_name": f"{currency}-30OCT26-50000-C", "contract_size": "1"}]}
        if method == "get_book_summary_by_currency":
            currency = params["currency"]
            return {"result": [{"instrument_name": f"{currency}-30OCT26-50000-C", "open_interest": "2", "volume": "1"}]}
        raise ConnectorError("optional Greek ticker unavailable")

    monkeypatch.setattr(connector, "_get", public_get)
    assert connector.get_option_chain("BTC")["open_interest"].tolist() == [2.0]
    assert connector._backoff_until == 0.0
    assert connector.get_option_chain("ETH")["open_interest"].tolist() == [2.0]


def test_deribit_usdc_book_is_filtered_to_requested_base(monkeypatch) -> None:
    connector = DeribitConnector({})

    def public(method: str, **params):
        currency = params.get("currency")
        if method == "get_currencies":
            return [{"currency": "USDC"}]
        if currency == "AVAX":
            raise ConnectorError("AVAX is settled in USDC")
        if method == "get_instruments":
            return [
                {"instrument_name": "AVAX_USDC-10AUG26-6d1-C", "contract_size": "1"},
                {"instrument_name": "XRP_USDC-10AUG26-3-C", "contract_size": "1"},
            ]
        return [
            {"instrument_name": "AVAX_USDC-10AUG26-6d1-C", "mark_iv": "80", "underlying_price": "6.2"},
            {"instrument_name": "XRP_USDC-10AUG26-3-C", "mark_iv": "70", "underlying_price": "3"},
        ]

    monkeypatch.setattr(connector, "_public", public)
    chain = connector.get_option_chain("AVAX")
    assert chain["underlying"].tolist() == ["AVAX"]
    assert chain["strike"].tolist() == [6.1]


def test_deribit_discovers_settlement_books_from_catalog(monkeypatch) -> None:
    connector = DeribitConnector({})
    calls: list[tuple[str, str | None]] = []

    def public(method: str, **params):
        currency = params.get("currency")
        calls.append((method, currency))
        if method == "get_currencies":
            return [{"currency": "BTC"}, {"currency": "ETH"}, {"currency": "USDC"}]
        if method == "get_instruments" and currency == "USDC":
            return [{"instrument_name": "SOL_USDC-10AUG26-180-C", "contract_size": "1", "settlement_currency": "USDC"}]
        if method == "get_instruments":
            return []
        if method == "get_book_summary_by_currency":
            return [{"instrument_name": "SOL_USDC-10AUG26-180-C", "mark_iv": "80", "underlying_price": "180"}]
        return []

    monkeypatch.setattr(connector, "_public", public)
    chain = connector.get_option_chain("SOL")

    assert chain["instrument"].tolist() == ["SOL_USDC-10AUG26-180-C"]
    assert ("get_book_summary_by_currency", "USDC") in calls
    assert ("get_book_summary_by_currency", "SOL") not in calls


def test_deribit_uses_full_catalog_only_when_target_books_are_empty(monkeypatch) -> None:
    connector = DeribitConnector({})
    calls: list[tuple[str, str | None]] = []

    def public(method: str, **params):
        currency = params.get("currency")
        calls.append((method, currency))
        if method == "get_currencies":
            return [{"currency": "BTC"}, {"currency": "USDC"}, {"currency": "EUR"}]
        if method == "get_instruments":
            return [{"instrument_name": "ABC_EUR-30OCT26-50-C", "contract_size": "1"}] if currency == "EUR" else []
        if method == "get_book_summary_by_currency":
            return [{"instrument_name": "ABC_EUR-30OCT26-50-C", "open_interest": "2", "volume": "0"}]
        return {}

    monkeypatch.setattr(connector, "_public", public)
    assert connector.get_option_chain("ABC")["instrument"].tolist() == ["ABC_EUR-30OCT26-50-C"]
    assert ("get_instruments", "ABC") not in calls
    assert calls.index(("get_instruments", "USDC")) < calls.index(("get_instruments", "EUR"))
    assert ("get_book_summary_by_currency", "EUR") in calls


def test_deribit_reuses_catalog_without_caching_live_book_summaries(monkeypatch) -> None:
    connector = DeribitConnector({})
    calls: list[tuple[str, str | None]] = []
    clock = [1000.0]
    monkeypatch.setattr("app.data.connectors.deribit.monotonic", lambda: clock[0])

    def public(method: str, **params):
        calls.append((method, params.get("currency")))
        if method == "get_currencies":
            return [{"currency": "USDC"}]
        if method == "get_instruments":
            return [{"instrument_name": "HYPE_USDC-30OCT26-50-C", "contract_size": "1"}] if params["currency"] == "USDC" else []
        if method == "get_book_summary_by_currency":
            return [{"instrument_name": "HYPE_USDC-30OCT26-50-C", "open_interest": "2", "volume": "0"}]
        return {}

    monkeypatch.setattr(connector, "_public", public)
    assert len(connector.get_option_chain("HYPE")) == 1
    assert len(connector.get_option_chain("HYPE")) == 1
    assert calls.count(("get_currencies", None)) == 1
    assert ("get_instruments", "HYPE") not in calls
    assert calls.count(("get_instruments", "USDC")) == 1
    assert calls.count(("get_book_summary_by_currency", "USDC")) == 2
    clock[0] += 301
    assert len(connector.get_option_chain("HYPE")) == 1
    assert calls.count(("get_instruments", "USDC")) == 2


def test_deribit_trades_follow_has_more_until_the_window_is_complete(monkeypatch) -> None:
    connector = DeribitConnector({})
    base = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000) - 10_000
    btc_pages = [
        {"has_more": True, "trades": [
            {"trade_id": "3", "trade_seq": 3, "instrument_name": "BTC-30AUG29-60000-C", "timestamp": base + 3_000, "price": .1, "amount": 1},
            {"trade_id": "2", "trade_seq": 2, "instrument_name": "BTC-30AUG29-60000-C", "timestamp": base + 2_000, "price": .1, "amount": 1},
        ]},
        {"has_more": False, "trades": [
            {"trade_id": "1", "trade_seq": 1, "instrument_name": "BTC-30AUG29-60000-C", "timestamp": base + 1_000, "price": .1, "amount": 1},
        ]},
    ]
    usdc_pages = [{"has_more": False, "trades": [
        {"trade_id": "4", "trade_seq": 4, "instrument_name": "BTC_USDC-30AUG29-62000-C", "timestamp": base + 4_000, "price": 1000, "amount": 1},
        {"trade_id": "ignored-sol", "trade_seq": 5, "instrument_name": "SOL_USDC-30AUG29-200-C", "timestamp": base + 4_000, "price": 1, "amount": 1},
    ]}]
    calls: list[tuple[str, str | None]] = []

    def public(method: str, **params):
        calls.append((method, params.get("currency")))
        if method in {"get_currencies", "get_instruments"}:
            raise AssertionError("trade reconciliation must not perform instrument discovery")
        if params.get("currency") == "BTC":
            return btc_pages.pop(0)
        if params.get("currency") == "USDC":
            return usdc_pages.pop(0)
        return {"has_more": False, "trades": []}

    monkeypatch.setattr(connector, "_public", public)

    trades = connector.get_trades("BTC", since=base)

    assert trades["trade_id"].tolist() == ["3", "2", "1", "4"]
    assert not btc_pages
    assert not usdc_pages
    assert ("get_last_trades_by_currency_and_time", "BTC") in calls
    assert ("get_last_trades_by_currency_and_time", "USDC") in calls


def test_deribit_trade_pages_retain_shared_boundary_timestamp(monkeypatch) -> None:
    connector = DeribitConnector({})
    since = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000) - 10_000
    pages = [
        {"has_more": True, "trades": [
            {"trade_id": "3", "instrument_name": "BTC-30AUG29-60000-C", "timestamp": since + 3_000, "price": 1, "amount": 1},
            {"trade_id": "2", "instrument_name": "BTC-30AUG29-60000-C", "timestamp": since + 2_000, "price": 1, "amount": 1},
        ]},
        {"has_more": False, "trades": [
            {"trade_id": "2", "instrument_name": "BTC-30AUG29-60000-C", "timestamp": since + 2_000, "price": 1, "amount": 1},
            {"trade_id": "1", "instrument_name": "BTC-30AUG29-60000-C", "timestamp": since + 2_000, "price": 1, "amount": 1},
        ]},
    ]
    seen_ends: list[int] = []

    def public(_method: str, **params):
        if params["currency"] == "USDC":
            return {"has_more": False, "trades": []}
        seen_ends.append(int(params["end_timestamp"]))
        return pages.pop(0)

    monkeypatch.setattr(connector, "_public", public)
    trades = connector.get_trades("BTC", since=since)

    assert trades["trade_id"].tolist() == ["3", "2", "1"]
    assert seen_ends[1] == since + 2_000


def test_deribit_sol_trades_use_usdc_settlement_without_discovery(monkeypatch) -> None:
    connector = DeribitConnector({})
    base = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000) - 10_000
    calls: list[tuple[str, str | None]] = []

    def public(method: str, **params):
        calls.append((method, params.get("currency")))
        if method in {"get_currencies", "get_instruments"}:
            raise AssertionError("SOL trade reconciliation should go directly to USDC")
        return {"has_more": False, "trades": [
            {"trade_id": "sol-1", "trade_seq": 1, "instrument_name": "SOL_USDC-30AUG29-200-C", "timestamp": base + 1_000, "price": 1, "amount": 2},
            {"trade_id": "btc-1", "trade_seq": 2, "instrument_name": "BTC_USDC-30AUG29-62000-C", "timestamp": base + 1_000, "price": 1000, "amount": 1},
        ]}

    monkeypatch.setattr(connector, "_public", public)

    trades = connector.get_trades("SOL", since=base)

    assert trades["trade_id"].tolist() == ["sol-1"]
    assert calls == [("get_last_trades_by_currency_and_time", "USDC")]


def test_okx_chain_maps_fractional_iv_and_ctval(monkeypatch) -> None:
    connector = OKXConnector({})
    ticker = {"instId": "BTC-USD-240830-60000-C", "bidPx": "0.1", "askPx": "0.12", "last": "0.11", "markVol": "0.5", "openInterest": "2", "vol24h": "3", "idxPx": "60000", "ts": "1700000000000"}
    monkeypatch.setattr(connector, "_public", lambda path, _: [ticker] if path.endswith("tickers") else [{"instId": ticker["instId"], "ctVal": "1", "ctMult": "0.01", "ctValCcy": "BTC"}])
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark_iv == 50.0
    assert row.contract_multiplier == 0.01


def test_okx_chain_enriches_mark_iv_oi_and_index_from_public_option_endpoints(monkeypatch) -> None:
    connector = OKXConnector({})
    instrument = "BTC-USD-240830-60000-C"

    def public(path: str, _params: dict[str, str]) -> list[dict]:
        if path.endswith("tickers") and "index" not in path:
            return [{"instId": instrument, "bidPx": "0.1", "askPx": "0.12", "last": "0.11", "vol24h": "3", "ts": "1700000000000"}]
        if path.endswith("instruments"):
            return [{"instId": instrument, "ctVal": "0.01"}]
        if path.endswith("opt-summary"):
            return [{"instId": instrument, "markPx": "0.115", "markVol": "0.52", "idxPx": "60000", "delta": "0.43", "deltaBS": "0.44"}]
        if path.endswith("mark-price"):
            return [{"instId": instrument, "markPx": "0.115"}]
        if path.endswith("open-interest"):
            return [{"instId": instrument, "oi": "7"}]
        return [{"idxPx": "60000"}]

    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark == 0.115
    assert row.mark_iv == 52
    assert row.open_interest == 7
    assert row.underlying_price == 60_000
    assert row.delta == 0.43


def test_okx_catalog_discovers_each_option_underlying(monkeypatch) -> None:
    connector = OKXConnector({})
    calls: list[tuple[str, dict[str, str]]] = []

    def public(path: str, params: dict[str, str]) -> list:
        calls.append((path, params))
        if path.endswith("underlying"):
            return [["BTC-USD", "ETH-USD"]]
        underlying = params["uly"]
        base = underlying.split("-")[0]
        return [{"instId": f"{base}-USD-241227-50000-C", "uly": underlying, "quoteCcy": "USD", "settleCcy": base}]

    monkeypatch.setattr(connector, "_public", public)
    catalog = connector.list_instruments()
    assert set(catalog["underlying"]) == {"BTC", "ETH"}
    assert [params["uly"] for path, params in calls if path.endswith("instruments")] == ["BTC-USD", "ETH-USD"]


def test_okx_catalog_quote_currency_prefers_explicit_quote_ccy(monkeypatch) -> None:
    connector = OKXConnector({})

    def public(path: str, params: dict[str, str]) -> list:
        if path.endswith("underlying"):
            return [["BTC-USD"]]
        return [{
            "instId": "BTC-USD-241227-50000-C",
            "uly": "BTC-USD",
            "instFamily": "BTC-USDT",
            "quoteCcy": "USD",
            "settleCcy": "BTC",
        }]

    monkeypatch.setattr(connector, "_public", public)
    row = connector.list_instruments().iloc[0]
    assert row.quote_currency == "USD"
    assert row.settlement_currency == "BTC"


def test_okx_catalog_quote_currency_falls_back_to_family_uly_and_instid(monkeypatch) -> None:
    connector = OKXConnector({})

    def public(path: str, params: dict[str, str]) -> list:
        if path.endswith("underlying"):
            return [["BTC-USD", "ETH-USD", "SOL-USD_UM"]]
        underlying = params["uly"]
        if underlying == "BTC-USD":
            return [{"instId": "BTC-USD-241227-50000-C", "instFamily": "BTC-USD", "uly": "", "quoteCcy": "", "settleCcy": "BTC"}]
        if underlying == "ETH-USD":
            return [{"instId": "ETH-USD-241227-5000-C", "instFamily": "", "uly": "ETH-USD", "quoteCcy": "", "settleCcy": "ETH"}]
        return [{"instId": "SOL-USD_UM-241227-500-C", "instFamily": "", "uly": "", "quoteCcy": "", "settleCcy": "USDC"}]

    monkeypatch.setattr(connector, "_public", public)
    catalog = connector.list_instruments().set_index("instrument")
    assert catalog.loc["BTC-USD-241227-50000-C", "quote_currency"] == "USD"
    assert catalog.loc["ETH-USD-241227-5000-C", "quote_currency"] == "USD"
    assert catalog.loc["SOL-USD_UM-241227-500-C", "quote_currency"] == "USD"
    assert catalog.loc["SOL-USD_UM-241227-500-C", "settlement_currency"] == "USDC"


def test_okx_chain_quote_currency_does_not_use_settlement_currency(monkeypatch) -> None:
    connector = OKXConnector({})
    instrument = "BTC-USD_UM-260826-68000-C"

    def public(path: str, params: dict[str, str]) -> list[dict] | list[list[str]]:
        if path.endswith("underlying"):
            return [["BTC-USD_UM"]]
        if path.endswith("tickers") and "index" not in path:
            return [{"instId": instrument, "bidPx": "0.1", "askPx": "0.12", "last": "0.11", "vol24h": "3", "ts": "1700000000000"}]
        if path.endswith("instruments"):
            return [{"instId": instrument, "instFamily": "BTC-USD_UM", "uly": "BTC-USD_UM", "quoteCcy": "", "settleCcy": "BTC", "ctVal": "0.01"}]
        if path.endswith("opt-summary"):
            return [{"instId": instrument, "markPx": "0.11", "markVol": "0.5", "idxPx": "60000"}]
        if path.endswith("open-interest"):
            return [{"instId": instrument, "oi": "7"}]
        if path.endswith("index-tickers"):
            return [{"instId": "BTC-USD_UM", "idxPx": "60000"}]
        return []

    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.quote_currency == "USD"
    assert row.settlement_currency == "BTC"


def test_okx_trades_use_option_family_endpoint(monkeypatch) -> None:
    connector = OKXConnector({})
    calls: list[tuple[str, dict[str, str]]] = []

    def public(path: str, params: dict[str, str]) -> list[dict]:
        calls.append((path, params))
        return [{
            "instId": "BTC-USD-260816-62750-P", "tradeId": "90",
            "px": "0.0016", "sz": "65", "side": "sell",
            "fillVol": "0.42", "idxPx": "62974.1", "ts": "1786731582348",
        }]

    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_trades("BTC").iloc[0]
    assert calls == [
        ("/api/v5/public/underlying", {"instType": "OPTION"}),
        ("/api/v5/public/option-trades", {"instFamily": "BTC-USD"}),
    ]
    assert row.instrument == "BTC-USD-260816-62750-P"
    assert row.trade_id == "90"
    assert row.mark_iv == 42
    assert row.underlying_price == 62974.1


def test_okx_uses_native_underlying_family_for_non_standard_books(monkeypatch) -> None:
    connector = OKXConnector({})
    calls: list[tuple[str, dict[str, str]]] = []
    instrument = "XAU-USD_UM-260826-3000-C"

    def public(path: str, params: dict[str, str]) -> list[dict] | list[list[str]]:
        calls.append((path, params))
        if path.endswith("underlying"):
            return [["BTC-USD", "XAU-USD_UM"]]
        if path.endswith("tickers"):
            return [{"instId": instrument, "bidPx": "100", "askPx": "120", "last": "110", "markVol": "0.5", "vol24h": "3", "ts": "1700000000000"}]
        if path.endswith("instruments"):
            return [{"instId": instrument, "uly": "XAU-USD_UM", "instFamily": "XAU-USD_UM", "ctVal": "100", "ctMult": "1", "ctValCcy": "XAU", "quoteCcy": "USD", "settleCcy": "USD"}]
        if path.endswith("opt-summary"):
            return [{"instId": instrument, "markPx": "111", "markVol": "0.51", "idxPx": "2400"}]
        if path.endswith("open-interest"):
            return [{"instId": instrument, "oi": "7"}]
        if path.endswith("index-tickers"):
            return [{"instId": "XAU-USD_UM", "idxPx": "2400"}]
        return []

    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_option_chain("XAU").iloc[0]

    assert row.instrument == instrument
    assert row.contract_multiplier == 100
    assert row.settlement_currency == "USD"
    assert ("/api/v5/market/tickers", {"instType": "OPTION", "uly": "XAU-USD_UM"}) in calls
    assert ("/api/v5/public/opt-summary", {"instFamily": "XAU-USD_UM"}) in calls


def test_bybit_chain_maps_fractional_iv_and_metadata(monkeypatch) -> None:
    connector = BybitConnector({})
    ticker = {"symbol": "BTC-30AUG24-60000-C", "bid1Price": "100", "ask1Price": "120", "markPrice": "110", "lastPrice": "110", "markIv": "0.5", "delta": "0.25", "openInterest": "2", "volume24h": "3", "indexPrice": "60000", "time": "1700000000000"}
    requested: list[str | None] = []
    monkeypatch.setattr(connector, "_market", lambda endpoint, _: [ticker])
    monkeypatch.setattr(connector, "_instrument_pages", lambda base_coin=None: requested.append(base_coin) or [{"symbol": ticker["symbol"], "contractMultiplier": "0.1"}])
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark_iv == 50.0
    assert row.contract_multiplier == 1.0
    assert row.quantity_unit == "UNDERLYING"
    assert row.delta == 0.25
    assert requested == ["BTC"]


def test_bybit_option_quantity_unit_does_not_require_instrument_metadata(monkeypatch):
    connector = BybitConnector({})
    ticker = {"symbol": "BTC-30OCT26-60000-C", "markPrice": "100", "indexPrice": "60000",
              "openInterest": "2", "volume24h": "3", "time": 1_700_000_000_000}
    monkeypatch.setattr(connector, "_market", lambda *_args: [ticker])
    monkeypatch.setattr(connector, "_instrument_pages", lambda *_args: [])
    row = enrich_usd_notional(connector.get_option_chain("BTC"), price_is_underlying=False).iloc[0]
    assert row.quantity_unit == "UNDERLYING"
    assert row.contract_multiplier == 1.
    assert row.open_interest_underlying == 2.
    assert row.volume_underlying == 3.
    assert row.oi_notional_usd == 120_000.
    assert row.volume_notional_usd == 180_000.


def test_bybit_uses_response_clock_and_keeps_bid_ask_iv(monkeypatch):
    from app.data.schemas import canonicalize_observations
    connector = BybitConnector({})
    ticker = {"symbol": "BTC-30OCT26-60000-C", "markIv": "0.5", "bid1Iv": "0.48", "ask1Iv": "0.53"}
    monkeypatch.setattr(connector, "_get", lambda *args, **kwargs: {"retCode": 0, "time": 1700000000000, "result": {"list": [ticker]}})
    monkeypatch.setattr(connector, "_instrument_pages", lambda *args: [])
    row = connector.get_option_chain("BTC").iloc[0]
    assert (row.bid_iv, row.mark_iv, row.ask_iv) == (48., 50., 53.)
    assert row.timestamp == pd.Timestamp("2023-11-14T22:13:20Z")
    assert row.timestamp_source == "BYBIT_RESPONSE_TIME"
    monkeypatch.setattr(connector, "_get", lambda *args, **kwargs: {"retCode": 0, "result": {"list": [ticker]}})
    local = canonicalize_observations(connector.get_option_chain("BTC")).iloc[0]
    assert local.timestamp_source == "LOCAL_RECEIVED_TIME"
    assert pd.isna(local.exchange_timestamp)
    assert local.timestamp == local.received_timestamp


@pytest.mark.parametrize("venue", ["bybit", "deribit"])
def test_native_option_settlement_survives_catalog_chain_and_normalization(monkeypatch, venue):
    from app.data.schemas import add_dte, canonicalize_observations, expiry_timestamp
    name = "BTC-30OCT26-60000-C"
    settlement = pd.Timestamp("2026-10-30T12:00:00Z")
    native = str(settlement.value // 1_000_000)
    if venue == "bybit":
        connector = BybitConnector({})
        metadata = {"symbol": name, "baseCoin": "BTC", "deliveryTime": native}
        monkeypatch.setattr(connector, "_option_probe_universe", lambda _roots: ())
        monkeypatch.setattr(connector, "_instrument_pages", lambda *_args: [metadata])
        monkeypatch.setattr(connector, "_market", lambda *_args: [{"symbol": name, "markIv": ".5", "time": 1_700_000_000_000}])
    else:
        connector = DeribitConnector({})
        metadata = {"instrument_name": name, "expiration_timestamp": int(native)}
        monkeypatch.setattr(connector, "_catalog", lambda method, *_args: [{"currency": "BTC"}] if method == "get_currencies" else [metadata])
        monkeypatch.setattr(connector, "_option_books_for_underlying", lambda _root: [("BTC", [metadata])])
        monkeypatch.setattr(connector, "_public", lambda *_args, **_kwargs: [{"instrument_name": name, "mark_iv": 50}])
    for frame in (connector.list_instruments(), connector.get_option_chain("BTC")):
        assert "source_expiry" in frame
        assert expiry_timestamp(frame.iloc[0].source_expiry) == settlement
        canonical = canonicalize_observations(frame)
        assert canonical.iloc[0].expiry == settlement.isoformat()
        assert add_dte(canonical, now=settlement - pd.Timedelta(hours=12)).iloc[0].dte == .5


def test_bybit_rest_and_stream_keep_native_identity_index_and_distinct_ivs(monkeypatch):
    connector = BybitConnector({})
    timestamp = 1_700_000_000_000
    sequence = "9007199254740993"
    rest_item = {"execId": "same-execution", "symbol": "BTC-30DEC29-60000-C",
                 "price": "100", "size": "0.4", "side": "Buy", "time": timestamp,
                 "iP": "60000", "mIv": "0.50", "iv": "0.55", "seq": sequence}
    monkeypatch.setattr(connector, "_market", lambda _path, _params: [rest_item])
    rest = connector.get_trades("BTC")
    stream = parse_bybit_option_trades({"topic": "publicTrade.BTC", "data": [{
        "i": rest_item["execId"], "s": rest_item["symbol"], "p": "100", "v": "0.4",
        "S": "Buy", "T": timestamp, "iP": "60000", "mIv": "0.50", "iv": "0.55", "seq": sequence,
    }]})
    for frame in (rest, stream):
        row = frame.iloc[0]
        assert row.trade_id == "same-execution"
        assert row.cross_sequence == sequence  # Cross-sequence is not per-contract continuity.
        assert row.underlying_price == 60_000.0
        assert row.mark_iv == 50.0
        assert row.trade_iv == pytest.approx(55.0)
        assert row.contract_multiplier == 1.
        assert row.quantity_unit == "UNDERLYING"
        assert row.timestamp == pd.Timestamp("2023-11-14T22:13:20Z")
    merged = deduplicate_trade_events(pd.concat([rest, stream], ignore_index=True))
    assert len(merged) == 1
    assert not merged.iloc[0].event_id.startswith("heuristic:")


def test_bybit_catalog_paginates_until_cursor_is_empty(monkeypatch) -> None:
    connector = BybitConnector({})
    monkeypatch.setattr(connector, "_usdc_public_underlyings", lambda: ())

    def get(_url: str, *, params: dict[str, str]) -> dict:
        cursor = params.get("cursor")
        symbol = "BTC-27DEC24-50000-C" if not cursor else "ETH-27DEC24-3000-P"
        return {
            "retCode": 0,
            "result": {
                "list": [{"symbol": symbol, "baseCoin": symbol.split("-")[0], "quoteCoin": "USD", "settleCoin": "USDC"}],
                "nextPageCursor": "page-2" if not cursor else "",
            },
        }

    monkeypatch.setattr(connector, "_get", get)
    catalog = connector.list_instruments()
    assert list(catalog["underlying"]) == ["BTC", "ETH"]


def test_bybit_catalog_discovers_option_bases_from_public_usdc_universe(monkeypatch) -> None:
    connector = BybitConnector({})
    requested_options: list[str | None] = []
    requested_universe: list[dict[str, str]] = []

    def option_pages(base_coin=None):
        requested_options.append(base_coin)
        root = base_coin or "BTC"
        if root not in {"BTC", "ETH", "MNT"}:
            return []
        return [{
            "symbol": f"{root}-27DEC26-100-C-USDT",
            "baseCoin": root,
            "quoteCoin": "USDT",
            "settleCoin": "USDT",
        }]

    def universe_pages(params: dict[str, str]) -> list[dict[str, str]]:
        requested_universe.append(dict(params))
        if params["category"] == "spot":
            return [
                {"symbol": "MNTUSDC", "baseCoin": "MNT", "quoteCoin": "USDC"},
                {"symbol": "IGNOREDUSDT", "baseCoin": "IGNORED", "quoteCoin": "USDT"},
            ]
        return [
            {"symbol": "DOGEUSDC", "baseCoin": "DOGE", "settleCoin": "USDC"},
            {"symbol": "USDCUSDC", "baseCoin": "USDC", "settleCoin": "USDC"},
        ]

    monkeypatch.setattr(connector, "_instrument_pages", option_pages)
    monkeypatch.setattr(connector, "_instrument_info_pages", universe_pages)

    catalog = connector.list_instruments_for_underlyings(["ETH"])

    assert set(catalog["underlying"]) == {"BTC", "ETH", "MNT"}
    assert set(requested_options) == {None, "ETH", "DOGE", "MNT"}
    assert requested_universe == [
        {"category": "spot", "limit": "1000", "quoteCoin": "USDC"},
        {"category": "linear", "limit": "1000", "settleCoin": "USDC"},
    ]


def test_bybit_public_usdc_universe_paginates_and_caches(monkeypatch) -> None:
    connector = BybitConnector({})
    calls: list[dict[str, str]] = []
    clock = {"now": 1000.0}
    monkeypatch.setattr("app.data.connectors.bybit.monotonic", lambda: clock["now"])

    def get(_url: str, *, params: dict[str, str]) -> dict:
        calls.append(dict(params))
        if params["category"] == "spot":
            cursor = params.get("cursor")
            return {
                "retCode": 0,
                "result": {
                    "list": [{"baseCoin": "MNT", "quoteCoin": "USDC"}] if not cursor else [{"baseCoin": "XRP", "quoteCoin": "USDC"}],
                    "nextPageCursor": "page-2" if not cursor else "",
                },
            }
        return {
            "retCode": 0,
            "result": {
                "list": [{"baseCoin": "DOGE", "settleCoin": "USDC"}],
                "nextPageCursor": "",
            },
        }

    monkeypatch.setattr(connector, "_get", get)

    assert connector._usdc_public_underlyings() == ("DOGE", "MNT", "XRP")
    assert connector._usdc_public_underlyings() == ("DOGE", "MNT", "XRP")
    clock["now"] += 301.0
    assert connector._usdc_public_underlyings() == ("DOGE", "MNT", "XRP")
    assert calls == [
        {"category": "spot", "limit": "1000", "quoteCoin": "USDC"},
        {"category": "spot", "limit": "1000", "quoteCoin": "USDC", "cursor": "page-2"},
        {"category": "linear", "limit": "1000", "settleCoin": "USDC"},
        {"category": "spot", "limit": "1000", "quoteCoin": "USDC"},
        {"category": "spot", "limit": "1000", "quoteCoin": "USDC", "cursor": "page-2"},
        {"category": "linear", "limit": "1000", "settleCoin": "USDC"},
    ]


def test_bybit_option_probe_universe_refuses_silent_truncation(monkeypatch) -> None:
    connector = BybitConnector({})
    oversized = tuple(f"A{i}" for i in range(193))
    monkeypatch.setattr(connector, "_usdc_public_underlyings", lambda: oversized)

    with pytest.raises(ConnectorError, match="refusing to truncate silently"):
        connector._option_probe_universe(())


def test_bybit_catalog_expands_dynamic_candidate_underlyings(monkeypatch) -> None:
    connector = BybitConnector({})
    requested: list[str | None] = []
    monkeypatch.setattr(connector, "_usdc_public_underlyings", lambda: ())

    def pages(base_coin=None):
        requested.append(base_coin)
        root = base_coin or "BTC"
        if root == "XAU":
            return []
        return [{
            "symbol": f"{root}-27DEC26-100-C-USDT",
            "baseCoin": root,
            "quoteCoin": "USDT",
            "settleCoin": "USDT",
        }]

    monkeypatch.setattr(connector, "_instrument_pages", pages)
    catalog = connector.list_instruments_for_underlyings(["ETH", "SOL", "XAU"])

    assert set(catalog["underlying"]) == {"BTC", "ETH", "SOL"}
    assert set(requested) == {None, "ETH", "SOL", "XAU"}


def test_binance_chain_maps_fractional_iv_and_metadata(monkeypatch) -> None:
    connector = BinanceConnector({})
    assert connector.ws_url == "wss://fstream.binance.com/public/ws"
    ticker = {"symbol": "BTC-240830-60000-C", "bidPrice": "100", "askPrice": "120", "markPrice": "110", "lastPrice": "110", "markIV": "0.5", "openInterest": "2", "volume": "3", "underlyingPrice": "60000", "time": "1700000000000"}
    monkeypatch.setattr(connector, "_market", lambda path, params=None: [ticker] if path.endswith("ticker") else {"optionSymbols": [{"symbol": ticker["symbol"], "unit": "0.1"}]})
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark_iv == 50.0
    assert row.contract_multiplier == 0.1
    assert row.price_currency == "USDT"
    assert pd.isna(row.open_interest)


def test_binance_reuses_venue_wide_snapshots_across_assets(monkeypatch) -> None:
    connector = BinanceConnector({})
    calls: list[str] = []
    ticker = [
        {"symbol": "BTC-240830-60000-C", "markIV": "0.5"},
        {"symbol": "ETH-240830-3000-C", "markIV": "0.6"},
    ]
    info = {"optionSymbols": [{"symbol": row["symbol"], "unit": "0.1"} for row in ticker]}

    def market(path: str, params=None):
        calls.append(path)
        return ticker if path.endswith("ticker") else info

    monkeypatch.setattr(connector, "_market", market)
    assert len(connector.get_option_chain("BTC")) == 1
    assert len(connector.get_option_chain("ETH")) == 1
    assert calls.count("/eapi/v1/ticker") == 1
    assert calls.count("/eapi/v1/mark") == 1
    assert calls.count("/eapi/v1/exchangeInfo") == 1


def test_binance_oi_uses_exact_contract_and_expiry_without_blocking_chain(monkeypatch) -> None:
    connector = BinanceConnector({})
    expiry = (pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=7)).strftime("%y%m%d")
    instrument = f"BTC-{expiry}-80000-C"
    ticker = {"symbol": instrument, "bidPrice": "100", "time": str(int(pd.Timestamp.now(tz="UTC").timestamp() * 1000))}
    requests = []

    def market(self, path, params=None):
        if path.endswith("openInterest"):
            requests.append(params)
            return [{"symbol": instrument, "sumOpenInterest": "12.5", "timestamp": ticker["time"]}]
        return [ticker] if path.endswith("ticker") else {"optionSymbols": [{"symbol": instrument, "unit": "1"}]}

    monkeypatch.setattr(BinanceConnector, "_market", market)
    monkeypatch.setattr(connector._oi_executor, "submit", lambda *_args: None)
    assert pd.isna(connector.get_option_chain("BTC").iloc[0].open_interest)
    connector._refresh_open_interest(("BTC", expiry))
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.open_interest == 12.5
    assert row.open_interest_observed_at == pd.Timestamp(int(ticker["time"]), unit="ms", tz="UTC")
    assert requests == [{"underlyingAsset": "BTC", "expiration": expiry}]


def test_binance_throttle_failure_enters_backoff(monkeypatch) -> None:
    connector = BinanceConnector({})
    calls = 0

    def market(_path: str, params=None):
        nonlocal calls
        calls += 1
        raise ConnectorError("throttled")

    monkeypatch.setattr(connector, "_market", market)
    for _ in range(2):
        try:
            connector.get_option_chain("BTC")
        except ConnectorError:
            pass
    assert calls == 1


def test_binance_trades_sample_active_calls_and_puts(monkeypatch) -> None:
    connector = BinanceConnector({})
    chain = pd.DataFrame([
        {"instrument": "BTC-260815-62000-P", "option_type": "P", "volume_24h": 200},
        {"instrument": "BTC-260815-63000-C", "option_type": "C", "volume_24h": 250},
        {"instrument": "BTC-260901-90000-C", "option_type": "C", "volume_24h": 0},
    ])
    requested: list[str] = []
    monkeypatch.setattr(connector, "get_option_chain", lambda _symbol: chain)

    def market(_path: str, params=None):
        requested.append(params["symbol"])
        return [{"id": 7, "price": "12", "qty": "2", "isBuyerMaker": False, "time": 1786731368799}]

    monkeypatch.setattr(connector, "_market", market)
    trades = connector.get_trades("BTC")
    assert set(requested) == set(chain["instrument"])
    assert set(trades["option_type"]) == {"C", "P"}
    assert set(trades["side"]) == {"BUY"}


def test_gate_chain_maps_native_symbol_fractional_iv_and_multiplier(monkeypatch) -> None:
    connector = GateConnector({})
    ticker = {"name": "BTC_USDT-20260812-71000-P", "bid1_price": "5700", "ask1_price": "6100", "mark_price": "5900", "last_price": "5800", "mark_iv": "0.3258", "delta": "-0.31", "position_size": "2", "underlying_price": "65000"}
    contract = {"name": ticker["name"], "trade_size": "4", "multiplier": "0.01"}

    def public(path: str, params=None):
        if path.endswith("underlyings"):
            return [{"name": "BTC_USDT"}]
        if path.endswith("trades"):
            return [{"id": 1, "contract": ticker["name"], "size": -12,
                     "create_time": int(pd.Timestamp.now(tz="UTC").timestamp()) - 60}]
        return [ticker] if path.endswith("tickers") else [contract]

    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.underlying == "BTC"
    assert row.expiry == "20260812"
    assert row.strike == 71000
    assert row.option_type == "P"
    assert row.mark_iv == 32.58
    assert row.contract_multiplier == 0.01
    assert row.delta == -0.31
    assert row.volume_24h == 12
    assert row.volume_24h_basis == "public_rest_trades_24h"


@pytest.mark.parametrize("underlying,ct_mult", [("BTC", .01), ("ETH", .1), ("SOL", .1)])
def test_okx_contract_quantity_uses_value_times_native_multiplier(monkeypatch, underlying, ct_mult):
    connector = OKXConnector({})
    name = f"{underlying}-USD-261030-60000-C"
    settlement = pd.Timestamp("2026-10-30T12:00:00Z")
    metadata = {"instId": name, "uly": f"{underlying}-USD", "ctVal": "1",
                "ctMult": str(ct_mult), "ctValCcy": underlying,
                "expTime": str(settlement.value // 1_000_000)}
    def public(path, _params):
        if path.endswith("underlying"):
            return [[f"{underlying}-USD"]]
        if path.endswith("instruments"):
            return [metadata]
        if path.endswith("tickers"):
            return [{"instId": name, "openInterest": "200", "vol24h": "300",
                     "idxPx": "60000", "last": ".01", "ts": "1700000000000"}]
        return []
    monkeypatch.setattr(connector, "_public", public)
    from app.data.schemas import canonicalize_observations, expiry_timestamp
    for frame in (connector.list_instruments(), connector.get_option_chain(underlying)):
        row = frame.iloc[0]
        assert row.contract_multiplier == ct_mult
        assert row.contract_value == 1.
        assert row.contract_size_multiplier == ct_mult
        assert row.contract_value_currency == underlying
        assert expiry_timestamp(row.source_expiry) == settlement
        assert canonicalize_observations(frame).iloc[0].expiry == settlement.isoformat()
    normalized = enrich_usd_notional(connector.get_option_chain(underlying), True).iloc[0]
    assert normalized.open_interest_underlying == 200 * ct_mult
    assert normalized.volume_underlying == 300 * ct_mult


@pytest.mark.parametrize("field,value", [
    ("ctVal", None), ("ctMult", None), ("ctMult", "0"), ("ctMult", "-1"),
    ("ctMult", "inf"), ("ctValCcy", ""), ("ctValCcy", "USD"),
])
def test_okx_missing_invalid_or_foreign_contract_unit_is_not_assumed(monkeypatch, field, value):
    connector = OKXConnector({})
    name = "BTC-USD-261030-60000-C"
    metadata = {"instId": name, "ctVal": "1", "ctMult": ".01", "ctValCcy": "BTC"}
    metadata[field] = value
    monkeypatch.setattr(connector, "_option_underlyings", lambda _: ["BTC-USD"])
    monkeypatch.setattr(connector, "_public", lambda path, _params:
                        [metadata] if path.endswith("instruments") else
                        [{"instId": name, "openInterest": "2", "vol24h": "3"}] if path.endswith("tickers") else [])
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.open_interest == 2.
    assert pd.isna(row.contract_multiplier)


def test_gate_cumulative_trade_size_is_never_reported_as_24h_volume(monkeypatch) -> None:
    connector = GateConnector({})
    name = "BTC_USDT-20260925-115000-C"

    def public(path: str, _params=None):
        if path.endswith("underlyings"):
            return [{"name": "BTC_USDT"}]
        if path.endswith("contracts"):
            return [{"name": name, "trade_size": 25_490, "multiplier": "0.01"}]
        if path.endswith("tickers"):
            return [{"name": name, "position_size": 25_476}]
        return []

    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_option_chain("BTC").iloc[0]

    assert row.volume_24h == 0
    assert row.volume_24h_basis == "public_rest_trades_24h"


def test_gate_trade_normalizes_signed_size_into_side_and_magnitude(monkeypatch) -> None:
    connector = GateConnector({})
    monkeypatch.setattr(connector, "_underlying", lambda _symbol: "BTC_USDT")
    monkeypatch.setattr(connector, "_public", lambda _path, _params=None: [{
        "contract": "BTC_USDT-20260812-71000-P", "price": "100", "size": "-12", "create_time": "1786201712",
    }])
    row = connector.get_trades("BTC").iloc[0]
    assert row.side == "SELL"
    assert row["size"] == 12


def test_gate_historical_trades_require_a_complete_non_overlapping_window(monkeypatch) -> None:
    connector = GateConnector({})
    monkeypatch.setattr(connector, "_underlying", lambda _symbol: "BTC_USDT")
    pages = [[{
        "id": 1, "contract": "BTC_USDT-20260812-71000-P", "price": "100",
        "size": "-12", "create_time": 1_786_201_712,
    }], []]
    monkeypatch.setattr(connector, "_public", lambda _path, _params=None: pages.pop(0))

    trades = connector.get_historical_trades("BTC", 1_786_201_700, 1_786_201_800)

    assert trades[["trade_id", "underlying", "option_type"]].iloc[0].tolist() == ["1", "BTC", "P"]
    assert trades.iloc[0]["size"] == 12


def test_delta_chain_joins_product_metadata_and_microsecond_timestamp(monkeypatch) -> None:
    connector = DeltaConnector({})
    product = {"symbol": "C-BTC-70000-140826", "contract_type": "call_options", "underlying_asset": {"symbol": "BTC"}, "strike_price": "70000", "settlement_time": "2026-08-14T00:00:00Z", "contract_value": "0.01"}
    ticker = {"symbol": product["symbol"], "contract_type": "call_options", "underlying_asset_symbol": "BTC", "quotes": {"best_bid": "10", "best_ask": "12", "mark_iv": "0.5"}, "mark_price": "11", "close": "11", "oi_contracts": "2", "volume": "3", "spot_price": "65000", "timestamp": 1786201712115304}
    monkeypatch.setattr(connector, "_products", lambda: [product])
    future = {**ticker, "symbol": "BTCUSD", "contract_type": "perpetual_futures", "volume": "999999"}
    monkeypatch.setattr(connector, "_public", lambda path, params=None: [ticker, future] if path.endswith("tickers") else [])
    assert len(connector.get_option_chain("BTC")) == 1
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.strike == 70000
    assert row.mark_iv == 50
    assert row.contract_multiplier == 0.01
    assert row.volume_24h == 300
    assert row.volume_24h_basis == "delta_ticker_underlying_divided_by_multiplier"
    assert row.timestamp.year == 2026


def test_delta_product_discovery_rejects_non_option_markets(monkeypatch) -> None:
    connector = DeltaConnector({})
    option = {"symbol": "C-BTC-70000-140826", "contract_type": "call_options", "underlying_asset": {"symbol": "BTC"}}
    future = {"symbol": "BTCUSD", "contract_type": "perpetual_futures", "underlying_asset": {"symbol": "BTC"}}
    monkeypatch.setattr(connector, "_response", lambda *_args, **_kwargs: {"result": [option, future], "meta": {"after": None}})

    assert connector._products() == [option]
    assert connector.list_instruments()["instrument"].tolist() == [option["symbol"]]


def test_derive_chain_batches_tickers_by_expiry(monkeypatch) -> None:
    connector = DeriveConnector({})
    instrument = {"instrument_name": "BTC-20261225-90000-C", "instrument_type": "option", "base_currency": "BTC", "quote_currency": "USDC", "is_active": True, "option_details": {"expiry": 1798156800, "strike": "90000", "option_type": "C"}}
    ticker = {"best_bid_price": "100", "best_ask_price": "120", "mark_price": "110", "index_price": "65000", "timestamp": 1786201744000, "option_pricing": {"iv": "0.7"}, "stats": {"c": "37.679", "v": "2434933.838"}, "open_interest": {"PM2": [{"current_open_interest": "2"}], "SM": [{"current_open_interest": "3"}]}}
    monkeypatch.setattr(connector, "_instruments", lambda currency=None: [instrument])
    monkeypatch.setattr(connector, "_rpc", lambda method, body: {"tickers": {instrument["instrument_name"]: ticker}})
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark_iv == 70
    assert row.open_interest == 5
    assert row.underlying_price == 65000
    assert row.volume_24h == 37.679


def test_derive_currency_discovery_uses_v3_paginated_instruments_endpoint(monkeypatch) -> None:
    connector = DeriveConnector({})
    instrument = {
        "instrument_name": "BTC-20261225-90000-C",
        "instrument_type": "option",
        "base_currency": "BTC",
        "is_active": True,
    }
    calls: list[tuple[str, dict[str, object]]] = []

    def rpc(method: str, body: dict[str, object]) -> object:
        calls.append((method, body))
        return {"instruments": [instrument]}

    monkeypatch.setattr(connector, "_rpc", rpc)
    assert connector._instruments("BTC") == [instrument]
    assert calls == [("get_all_instruments", {
        "currency": "BTC",
        "expired": False,
        "instrument_type": "option",
        "page_size": 1000,
        "page": 1,
    })]


def test_derive_public_trade_history_keeps_one_taker_leg(monkeypatch) -> None:
    connector = DeriveConnector({})
    common = {
        "trade_id": "trade-1", "instrument_name": "BTC-20260925-64000-P",
        "timestamp": 1786731053234, "trade_price": "3305",
        "trade_amount": "0.01553", "index_price": "62993.27",
    }
    monkeypatch.setattr(connector, "_rpc", lambda _method, _body: {
        "trades": [
            {**common, "direction": "sell", "liquidity_role": "maker"},
            {**common, "direction": "buy", "liquidity_role": "taker"},
        ],
        "pagination": {"num_pages": 1},
    })
    trades = connector.get_trades("BTC", since=1786720000000)
    assert len(trades) == 1
    assert trades.iloc[0].trade_id == "trade-1"
    assert trades.iloc[0].side == "BUY"
    assert trades.iloc[0].underlying_price == 62993.27


def test_derive_trade_history_does_not_stop_silently_after_four_pages(monkeypatch) -> None:
    connector = DeriveConnector({})
    requested_pages: list[int] = []

    def rpc(_method: str, body: dict[str, object]) -> object:
        page = int(body["page"])
        requested_pages.append(page)
        return {
            "trades": [{
                "trade_id": f"trade-{page}", "instrument_name": "BTC-20260925-64000-P",
                "timestamp": 1786731053234 + page, "trade_price": "1", "trade_amount": "1",
            }],
            "pagination": {"num_pages": 5},
        }

    monkeypatch.setattr(connector, "_rpc", rpc)
    trades = connector.get_trades("BTC", since=1786720000000)

    assert requested_pages == [1, 2, 3, 4, 5]
    assert len(trades) == 5


def test_derive_trade_history_rejects_a_window_exceeding_the_page_budget(monkeypatch) -> None:
    connector = DeriveConnector({})
    monkeypatch.setattr(connector, "_rpc", lambda *_args: {
        "trades": [{"trade_id": "first"}], "pagination": {"num_pages": 21},
    })

    with pytest.raises(ConnectorError, match="refusing a partial window"):
        connector.get_trades("BTC", since=1786720000000)


def test_non_public_responses_are_never_added_to_the_raw_event_buffer(monkeypatch) -> None:
    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, str]:
            return {"result": "ok"}

    connector = DeribitConnector({})
    monkeypatch.setattr(connector.session, "get", lambda *args, **kwargs: Response())
    connector._get("https://example.invalid/internal", params={"signature": "opaque"}, record_raw=False)
    assert connector.raw_events == []
    connector._get("https://example.invalid/internal", params={"signature": "opaque"})
    connector._get("https://example.invalid/internal", headers={"X-Internal": "opaque"})
    connector._get("https://example.invalid/internal?cursor=opaque")
    assert connector.raw_events == []
    connector._get("https://example.invalid/public", params={"currency": "BTC"})
    assert connector.raw_events[0]["params"] == {"currency": "BTC"}
    assert "headers" not in connector.raw_events[0]


@pytest.mark.parametrize("transport", ["get", "post", "websocket"])
@pytest.mark.parametrize("stop", ["close", "request_stop"])
def test_closed_connector_rejects_late_transport_work(monkeypatch, transport, stop) -> None:
    connector = DeribitConnector({})
    requests = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {}

    def request(*args, **kwargs):
        requests.append(transport)
        return Response()

    class Socket:
        def __init__(self, *args, **kwargs):
            requests.append("websocket")

        def run_forever(self, **kwargs):
            connector._ws_stop.set()  # never leave a test reconnect worker running

        def close(self, **_kwargs):
            pass

    monkeypatch.setattr(connector.session, "get", request)
    monkeypatch.setattr(connector.session, "post", request)
    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", Socket)
    getattr(connector, stop)()
    try:
        with pytest.raises(ConnectorError, match="closed"):
            if transport == "get":
                connector._get("https://example.invalid/public")
            elif transport == "post":
                connector._post_public("https://example.invalid/public", {})
            else:
                connector.subscribe_trades("BTC", lambda _event: None)
        assert requests == []
        assert connector.raw_events == []
        assert connector._ws_stop.is_set()
    finally:
        connector.close()


def test_connector_close_uses_one_join_budget_for_all_shards(monkeypatch) -> None:
    connector = DeribitConnector({})
    clock, budgets = [0.0], []

    class Worker:
        def join(self, timeout):
            budgets.append(timeout)
            clock[0] += timeout

    connector._ws_threads = {Worker() for _ in range(30)}
    monkeypatch.setattr("app.data.connectors.base_connector.monotonic", lambda: clock[0])
    connector.close()
    assert sum(budgets) <= 2.0, "Shard count must not multiply the stop wait"
    assert len(budgets) == 30 and connector._ws_stop.is_set()


def test_connector_close_sends_close_without_waiting_for_remote_frame(monkeypatch) -> None:
    import socket as native_socket
    import websocket
    connector = DeribitConnector({})
    messages, reads, closed = [], [], []

    class Transport:
        def gettimeout(self): return 15
        def settimeout(self, _timeout): pass
        def shutdown(self, how): assert how == native_socket.SHUT_RDWR
        def close(self): closed.append(True)

    core = websocket.WebSocket()
    core.sock, core.connected = Transport(), True
    monkeypatch.setattr(core, "send", lambda _payload, opcode: messages.append(opcode))

    def receive():
        reads.append(True)
        raise RuntimeError("peer does not acknowledge close")

    monkeypatch.setattr(core, "recv_frame", receive)
    app = websocket.WebSocketApp("wss://example.invalid/public")
    app.sock = core
    connector._ws_apps.add(app)
    connector.raw_events.append({"payload": "retained factual response"})
    connector.close()
    assert messages == [websocket.ABNF.OPCODE_CLOSE] and reads == []
    assert closed == [True] and app.sock is None and not app.keep_running
    assert connector.raw_events == [{"payload": "retained factual response"}]


def test_connector_stop_during_socket_creation_does_not_start_transport(monkeypatch) -> None:
    connector = DeribitConnector({})
    connected = []

    class Socket:
        def __init__(self, *args, **kwargs):
            connector.close()

        def run_forever(self, **kwargs):
            connected.append(True)

        def close(self, **_kwargs):
            pass

    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", Socket)
    thread = connector.subscribe_trades("BTC", lambda _event: None)
    thread.join(timeout=1)
    assert not thread.is_alive()
    assert connected == []
    assert connector.websocket_status()["state"] == "STOPPED"


def test_connector_close_stops_managed_websocket_thread(monkeypatch) -> None:
    opened: list[object] = []

    class Socket:
        def __init__(self, _url, **callbacks):
            self.callbacks = callbacks
            self.closed = False
            opened.append(self)

        def send(self, _payload):
            return None

        def run_forever(self, **_kwargs):
            self.callbacks["on_open"](self)
            while not self.closed:
                time.sleep(0.005)

        def close(self, **_kwargs):
            self.closed = True

    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", Socket)
    connector = DeribitConnector({})
    thread = connector.subscribe_trades("BTC-30AUG24-60000-C", lambda _event: None)
    deadline = time.time() + 1
    while not opened and time.time() < deadline:
        time.sleep(0.005)

    connector.close()

    assert opened
    assert not thread.is_alive()


def test_websocket_status_tracks_real_connection_and_pong(monkeypatch) -> None:
    opened: list[object] = []

    class Socket:
        def __init__(self, _url, **callbacks):
            self.callbacks = callbacks
            self.sock = self
            self.connected = False
            opened.append(self)

        def send(self, _payload):
            return None

        def run_forever(self, **_kwargs):
            self.connected = True
            self.callbacks["on_open"](self)
            self.callbacks["on_pong"](self, b"ok")
            while self.connected:
                time.sleep(0.005)

        def close(self, **_kwargs):
            self.connected = False

    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", Socket)
    connector = DeribitConnector({})
    thread = connector.subscribe_trades("BTC-30AUG24-60000-C", lambda _event: None)
    deadline = time.time() + 1
    status = connector.websocket_status()
    while status["state"] != "CONNECTED" and time.time() < deadline:
        time.sleep(0.005)
        status = connector.websocket_status()

    assert status["state"] == "CONNECTED"
    assert status["connections"] == 1
    assert status["workers"] == 1
    assert status["pong_count"] == 1
    assert status["last_pong_at"]

    connector.close()
    assert not thread.is_alive()


def test_websocket_worker_reconnects_after_initial_transport_failure(monkeypatch) -> None:
    attempts = 0

    class Socket:
        def __init__(self, _url, **callbacks):
            self.callbacks = callbacks
            self.sock = self
            self.connected = False

        def send(self, _payload):
            return None

        def run_forever(self, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("temporary network failure")
            self.connected = True
            self.callbacks["on_open"](self)
            while self.connected:
                time.sleep(0.005)

        def close(self, **_kwargs):
            self.connected = False

    monkeypatch.setattr("app.data.connectors.base_connector.websocket.WebSocketApp", Socket)
    connector = DeribitConnector({})
    thread = connector.subscribe_trades("BTC-30AUG24-60000-C", lambda _event: None)
    deadline = time.time() + 2.5
    status = connector.websocket_status()
    while status["state"] != "CONNECTED" and time.time() < deadline:
        time.sleep(0.01)
        status = connector.websocket_status()

    assert attempts >= 2
    assert status["state"] == "CONNECTED"
    assert status["total_connections"] == 1

    connector.close()
    assert not thread.is_alive()
