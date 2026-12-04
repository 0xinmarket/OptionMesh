from __future__ import annotations

import json
import pytest
import pandas as pd

from app import api
from app.core.capabilities import DataState
from app.data.aggregator import aggregate_option_chain
from app.data.schemas import enrich_usd_notional
from app.services.market_models import MarketSnapshot
from app.services.market import _price_is_underlying
from app.services.greeks import black_scholes


def test_market_chain_http_encodes_json_ready_snapshot_only_once(monkeypatch):
    from fastapi.testclient import TestClient
    from fastapi import routing

    payload = {"scope": "RAW", "records": [{"mark_iv": None, "delta": -0.2,
                 "exchange": "delta_global", "timestamp": "2026-10-05T23:00:00Z"}],
               "ticker_summaries": [], "meta": {"completeness": {"complete": False}}}
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["delta_global"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda *_args, **_kwargs: payload)
    encode = routing.jsonable_encoder

    def no_second_walk(value, *args, **kwargs):
        assert value is not payload, "The persisted JSON-ready snapshot is recursively converted again"
        return encode(value, *args, **kwargs)

    monkeypatch.setattr(routing, "jsonable_encoder", no_second_walk)
    client = TestClient(api.app, base_url="http://127.0.0.1:8080")
    for path in ("/api/v1/market-chain", "/api/market-chain"):
        response = client.get(path, params={"view": "OI", "mode": "RAW", "limit": 5000})
        assert response.status_code == 200
        assert response.json() == payload
        assert response.headers["content-type"].split(";", 1)[0] == "application/json"


def test_complete_compact_market_chain_preserves_every_contract_and_nullable_value(monkeypatch):
    from fastapi.testclient import TestClient

    facts = [{"instrument": f"BTC-{index}-C", "exchange": "delta_global",
              "delta": None if index == 5000 else 0.2, "volume_underlying": 0.0}
             for index in range(5002)]
    payload = {"scope": "RAW", "records": facts, "ticker_summaries": [], "generation_id": "same-generation"}
    seen = []
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["delta_global"]))
    monkeypatch.setattr(api, "_market_chain_payload", lambda venues, mode, view, limit: seen.append(limit) or payload)
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _identity, _ttl, build, *_args, **_kwargs: build())
    client = TestClient(api.app, base_url="http://127.0.0.1:8080")
    response = client.get("/api/v1/market-chain", params={"mode": "RAW", "view": "SCREENER", "compact": "true"})
    result = response.json()
    columns = result["record_columns"]
    assert [dict(zip(columns, row)) for row in result["records"]] == facts
    assert seen == [None]
    assert result["generation_id"] == payload["generation_id"]
    assert payload["records"] is facts  # The shared default response is not mutated.


def test_compact_oi_keeps_contract_facts_and_complete_ticker_references(monkeypatch):
    facts = [{"instrument": "BTC-C", "open_interest_underlying": 0.0,
              "previous_open_interest_underlying": None, "reference_volume_ticker": 15.0,
              "reference_as_of": "2026-10-06T00:00Z"}]
    summaries = [{"underlying": "BTC", "reference_volume_ticker": 15.0,
                  "reference_as_of": "2026-10-06T00:00Z"}]
    payload = {"records": facts, "ticker_summaries": summaries}
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_market_chain_payload", lambda *_: payload)
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _identity, _ttl, build, *_args, **_kwargs: build())
    result = api.market_chain(mode="RAW", view="OI", compact=True, venues=None)
    assert result["ticker_summaries"] is summaries
    assert dict(zip(result["record_columns"], result["records"][0])) == {
        "instrument": "BTC-C", "open_interest_underlying": 0.0, "previous_open_interest_underlying": None}
    assert payload["records"] is facts and facts[0]["reference_volume_ticker"] == 15.0


def test_oi_ticker_projection_preserves_full_coverage_without_serializing_contracts(monkeypatch):
    from app.services import view_models
    frame = pd.DataFrame([{"exchange": "okx", "instrument": "BTC-C", "underlying": "BTC",
                           "option_type": "C", "open_interest_underlying": 0.0}])
    snapshot = MarketSnapshot(frame, "RAW", ("okx",), state=DataState.LIVE,
                              updated_at=pd.Timestamp.now(tz="UTC").isoformat())
    expected = view_models.snapshot_metadata(snapshot, frame=frame)
    monkeypatch.setattr(view_models, "records", lambda _: (_ for _ in ()).throw(AssertionError("Contracts serialized")))
    result = view_models.market_chain_response(snapshot, frame, include_records=False)
    assert result["records"] == []
    for key in ("field_quality", "venues", "source_count", "updated_at", "generation_id", "completeness"):
        assert result.get(key) == expected.get(key)


def test_oi_summary_parameter_is_opt_in_and_has_a_separate_cache_identity(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    calls, identities = [], []
    def build(*args, **kwargs):
        calls.append((args, kwargs))
        return {"records": [], "ticker_summaries": [{"underlying": "BTC", "all": {"oi": 0.0}}]}
    def read(_name, identity, _ttl, builder, *_args, **_kwargs):
        identities.append(identity)
        return builder()
    monkeypatch.setattr(api, "_market_chain_payload", build)
    monkeypatch.setattr(api, "_read_model_payload", read)
    client = TestClient(api.app, base_url="http://127.0.0.1:8080")
    for summary in (False, True):
        response = client.get("/api/v1/market-chain", params={"mode": "RAW", "view": "OI", "compact": "true", "oi_tickers_only": summary})
        assert response.status_code == 200 and response.json()["ticker_summaries"][0]["all"]["oi"] == 0.0
    assert calls[0][1] == {} and calls[1][1] == {"oi_tickers_only": True}
    assert identities[0] != identities[1]


def test_compact_first_upgrade_borrows_only_the_matching_scope_not_confirmed_no_data(monkeypatch):
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "okx"]))
    pending = {"records": [], "meta": {"data_state": "SYNCHRONIZING"}}
    prior = {"records": [{"instrument": "BTC-C", "open_interest_underlying": 0.0}],
             "updated_at": "2026-10-06T00:00:00Z", "generation_id": "prior"}
    monkeypatch.setattr(api, "_read_model_payload", lambda *_args, **_kwargs: pending)
    reads = []
    monkeypatch.setattr(api, "_read_model_snapshot", lambda key: reads.append(key) or (1.0, prior))
    result = api.market_chain(mode="RAW", view="OI", compact=True, venues=["okx"])
    assert reads == [api._read_model_key("market-chain", "ALL", "RAW", "OI", "oi-history-scope-v18-side-totals", 5000, "okx")]
    assert result["updated_at"] == prior["updated_at"] and result["generation_id"] == "prior"
    assert result["records"] == [["BTC-C", 0.0]] and result["updating"] is True
    pending["meta"]["data_state"] = "NO_DATA"
    assert api.market_chain(mode="RAW", view="OI", compact=True, venues=["okx"]) is pending
    assert len(reads) == 1


def test_market_chain_accepts_deprecated_scope_alias_without_falling_back_to_raw(monkeypatch) -> None:
    observed: dict[str, object] = {}
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["deribit", "okx"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _identity, _ttl, build, _validate, **_kwargs: build())

    def load(venues, mode, session_id):
        observed.update(venues=venues, mode=mode, session_id=session_id)
        return MarketSnapshot(pd.DataFrame(), mode, tuple(venues), (), DataState.LIVE, "2026-08-12T12:00:00Z")

    monkeypatch.setattr(api, "load_market_chain_snapshot", load)
    response = api.market_chain(mode="RAW", scope="AGGREGATED", x_terminal_session=None, venues=None)

    assert observed["mode"] == "AGGREGATED"
    assert response["scope"] == "AGGREGATED"


def test_raw_oi_source_selection_reaches_read_model_and_payload(monkeypatch) -> None:
    observed: list[tuple[object, ...]] = []
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["deribit", "okx", "bybit"]))
    chain = pd.DataFrame([
        {"exchange": venue, "underlying": symbol, "instrument": f"{symbol}-{venue}-C", "timestamp": "2026-09-20T04:00:00Z", "expiry": "2026-09-25", "option_type": "C", "strike": 100.0, "open_interest_underlying": oi, "volume_underlying": 2.0}
        for venue, symbol, oi in (("deribit", "BTC", 10.0), ("okx", "BTC", 20.0), ("bybit", "ETH", 30.0))
    ])
    def read_model(_name, identity, _ttl, build, _validate, **_kwargs):
        observed.append(tuple(identity))
        return build()
    monkeypatch.setattr(api, "_read_model_payload", read_model)
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda venues, mode, _session: MarketSnapshot(
        chain.loc[chain["exchange"].isin(venues)].copy(), mode, tuple(venues), (),
        DataState.LIVE, "2026-09-20T04:00:00Z",
    ))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())

    result = api.market_chain(mode="RAW", view="OI", limit=100, x_terminal_session="session", venues=["bybit", "deribit"])
    assert {(row["underlying"], row["venue"], row["all"]["oi"]) for row in result["ticker_summaries"]} == {
        ("BTC", "deribit", 10.0), ("ETH", "bybit", 30.0),
    }
    assert observed[0][-2:] == ("bybit", "deribit")

    result = api.market_chain(mode="RAW", view="OI", limit=100, x_terminal_session="session", venues=["okx"])
    assert [(row["underlying"], row["venue"], row["all"]["oi"]) for row in result["ticker_summaries"]] == [("BTC", "okx", 20.0)]
    assert observed[0] != observed[1]


def test_okx_price_convention_distinguishes_inverse_and_usd_margined_books() -> None:
    frame = pd.DataFrame([
        {
            "instrument": "BTC-USD-260925-78000-P",
            "settlement_currency": "BTC",
        },
        {
            "instrument": "BTC-USD_UM-260925-78000-P",
            "settlement_currency": "",
        },
        {
            "instrument": "ETH-USD-260925-2500-C",
            "settlement_currency": "USDT",
        },
    ])

    result = _price_is_underlying("okx", frame)

    assert result.tolist() == [True, False, False]


def test_bounded_market_chain_view_preserves_raw_underlying_venue_coverage() -> None:
    rows = pd.DataFrame(
        [
            {
                "underlying": underlying,
                "exchange": exchange,
                "volume_24h": float(index + 1),
                "open_interest": float(index + 2),
                "timestamp": f"2026-08-20T12:{index:02d}:00Z",
            }
            for underlying in ("BTC", "ETH", "ADA")
            for exchange in ("deribit", "gate")
            for index in range(10)
        ]
    )

    bounded = api._bounded_market_chain_view(
        rows, 12, view="SCREENER", mode="RAW"
    )

    assert len(bounded) == 12
    assert set(zip(bounded["underlying"], bounded["exchange"])) == {
        (underlying, exchange)
        for underlying in ("BTC", "ETH", "ADA")
        for exchange in ("deribit", "gate")
    }
    assert not any(column.startswith("_view_") for column in bounded.columns)


def test_market_chain_screener_projection_preserves_delta(monkeypatch) -> None:
    # This projection test must evaluate its own cohort, not a prior async read model.
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _identity, _ttl, build, _validate, **_kwargs: build())
    chain = pd.DataFrame([
        {
            "exchange": "deribit",
            "underlying": "BTC",
            "instrument": "BTC-OBSERVED-C",
            "timestamp": "2026-08-26T08:00:00Z",
            "expiry": "2026-09-01",
            "dte": 6.0,
            "option_type": "C",
            "strike": 70_000.0,
            "underlying_price": 68_000.0,
            "volume_24h": 12.0,
            "open_interest": 44.0,
            "premium_notional_usd": 1_200.0,
            "mark_iv": 52.0,
            "delta": 0.41,
        },
        {
            "exchange": "deribit",
            "underlying": "BTC",
            "instrument": "BTC-MODELED-P",
            "timestamp": "2026-08-26T08:00:00Z",
            "expiry": "2026-09-01",
            "dte": 6.0,
            "option_type": "P",
            "strike": 66_000.0,
            "underlying_price": 68_000.0,
            "volume_24h": 10.0,
            "open_interest": 40.0,
            "premium_notional_usd": 1_100.0,
            "mark_iv": 55.0,
            "delta": float("nan"),
        },
        {
            "exchange": "deribit",
            "underlying": "BTC",
            "instrument": "BTC-INVALID-C",
            "timestamp": "2026-08-26T08:00:00Z",
            "expiry": "2026-09-01",
            "dte": 6.0,
            "option_type": "C",
            "strike": 70_000.0,
            "underlying_price": 68_000.0,
            "volume_24h": 8.0,
            "open_interest": 30.0,
            "premium_notional_usd": 900.0,
            "mark_iv": float("nan"),
            "delta": float("nan"),
        },
    ])
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["deribit"]))
    monkeypatch.setattr(
        api,
        "load_market_chain_snapshot",
        lambda *_args: MarketSnapshot(chain, "RAW", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z"),
    )

    response = api.market_chain(mode="RAW", view="SCREENER", limit=100, x_terminal_session=None, venues=["deribit"])

    rows = {row["instrument"]: row for row in response["records"]}
    expected_modeled = black_scholes(pd.DataFrame([{
        "underlying_price": 68_000.0,
        "strike": 66_000.0,
        "dte": 6.0,
        "mark_iv": 55.0,
        "option_type": "P",
    }])).iloc[0]["delta"]
    assert rows["BTC-OBSERVED-C"]["delta"] == 0.41
    assert rows["BTC-OBSERVED-C"]["delta_source"] == "VENUE_OBSERVED"
    assert rows["BTC-MODELED-P"]["delta"] == expected_modeled
    assert rows["BTC-MODELED-P"]["delta_source"] == "BLACK_SCHOLES_SPOT"
    assert rows["BTC-INVALID-C"]["delta"] is None
    assert rows["BTC-INVALID-C"]["delta_source"] == "UNAVAILABLE"
    assert response["delta_coverage"] == {
        "scope": "returned_records",
        "total": 3,
        "observed": 1,
        "modeled": 1,
        "unavailable": 1,
        "ratio": 0.666667,
        "missing_reasons": {
            "missing_or_invalid_mark_iv": 1,
        },
    }


def test_market_chain_delta_modeling_is_screener_only(monkeypatch) -> None:
    chain = pd.DataFrame([{
        "exchange": "deribit",
        "underlying": "BTC",
        "instrument": "BTC-MODELED-C",
        "timestamp": "2026-08-26T08:00:00Z",
        "expiry": "2026-09-01",
        "dte": 6.0,
        "option_type": "C",
        "strike": 70_000.0,
        "underlying_price": 68_000.0,
        "mark_iv": 52.0,
        "delta": float("nan"),
    }])
    monkeypatch.setattr(
        api,
        "load_market_chain_snapshot",
        lambda *_args: MarketSnapshot(chain, "RAW", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z"),
    )

    response = api._market_chain_payload(["deribit"], "RAW", "FULL", None)

    assert "delta_coverage" not in response
    assert "delta_source" not in response["records"][0]
    assert response["records"][0]["delta"] is None


def test_market_chain_oi_attaches_retained_ticker_volume_averages(monkeypatch) -> None:
    chain = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C",
            "timestamp": "2026-08-26T08:00:00Z", "expiry": "2026-09-01",
            "dte": 6.0, "option_type": "C", "strike": 70_000.0,
            "volume_24h": 30.0, "open_interest": 44.0,
            "volume_underlying": 30.0, "open_interest_underlying": 44.0,
        },
        {
            "exchange": "deribit", "underlying": "BTC", "instrument": "BTC-P",
            "timestamp": "2026-08-26T08:00:00Z", "expiry": "2026-09-01",
            "dte": 6.0, "option_type": "P", "strike": 60_000.0,
            "volume_24h": 20.0, "open_interest": 55.0,
            "volume_underlying": 20.0, "open_interest_underlying": 55.0,
        },
    ])
    history = pd.DataFrame([
        {"timestamp": "2026-08-25T13:00:00Z", "symbol": "BTC", "call_volume": 10.0, "put_volume": 20.0, "volume_contributors": "C:deribit|P:deribit"},
        {"timestamp": "2026-08-25T19:00:00Z", "symbol": "BTC", "call_volume": 30.0, "put_volume": 40.0, "volume_contributors": "C:deribit|P:deribit"},
        {"timestamp": "2026-08-26T01:00:00Z", "symbol": "BTC", "call_volume": 10.0, "put_volume": 20.0, "volume_contributors": "C:deribit|P:deribit"},
        {"timestamp": "2026-08-26T07:00:00Z", "symbol": "BTC", "call_volume": 30.0, "put_volume": 40.0, "volume_contributors": "C:deribit|P:deribit"},
    ])
    monkeypatch.setattr(api, "_require_session", lambda _: ("session", ["deribit"]))
    monkeypatch.setattr(
        api,
        "load_market_chain_snapshot",
        lambda *_args: MarketSnapshot(chain, "RAW", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z"),
    )
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "_cached_oi_volume_history", lambda symbol, _scope: history if symbol == "BTC" else pd.DataFrame())

    response = api._market_chain_payload(["deribit"], "RAW", "OI", 100)
    row = response["records"][0]

    assert row["average_volume_ticker"] == 50.0
    assert row["call_average_volume_ticker"] == 20.0
    assert row["put_average_volume_ticker"] == 30.0
    assert row["average_volume_samples"] == 4
    assert row["average_volume_state"] == "READY"
    assert row["reference_volume_ticker"] == 70.0
    assert row["reference_current_volume_ticker"] == 50.0
    assert row["reference_state"] == "READY"
    assert "delta" not in response["field_quality"]
    assert response["ticker_summaries"][0]["all"]["volume"] == 50.0


def test_oi_average_compares_only_complete_venue_volumes(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C1", "timestamp": "2026-08-26T08:00:00Z", "option_type": "C", "strike": 70_000, "volume_underlying": 10.0, "open_interest": 2.0},
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-P1", "timestamp": "2026-08-26T08:00:00Z", "option_type": "P", "strike": 60_000, "volume_underlying": 20.0, "open_interest": 3.0},
        {"exchange": "delta", "underlying": "BTC", "instrument": "BTC-C2", "timestamp": "2026-08-26T08:00:00Z", "option_type": "C", "strike": 80_000, "volume_underlying": 3.0, "open_interest": 4.0},
        {"exchange": "delta", "underlying": "BTC", "instrument": "BTC-P2", "timestamp": "2026-08-26T08:00:00Z", "option_type": "P", "strike": 50_000, "volume_underlying": None, "open_interest": 5.0},
    ])
    history = pd.DataFrame([
        {"timestamp": timestamp, "call_volume": call, "put_volume": put, "volume_contributors": "C:deribit|P:deribit"}
        for timestamp, call, put in (
            ("2026-08-25T13:00:00Z", 2.0, 4.0),
            ("2026-08-25T19:00:00Z", 4.0, 6.0),
            ("2026-08-26T01:00:00Z", 6.0, 8.0),
            ("2026-08-26T07:00:00Z", 8.0, 10.0),
        )
    ])
    requested_scopes: list[str] = []
    def history_for(_symbol, **kwargs):
        requested_scopes.append(kwargs["scope_id"])
        return history
    monkeypatch.setattr(api, "load_option_metric_history", history_for)
    result = api._attach_oi_volume_averages(chain, mode="RAW", active_venues=["deribit", "delta"])
    summary = api._oi_ticker_summaries(result)[0]

    assert requested_scopes == [api.history_scope_id("BTC", "RAW", ["deribit"], methodology=api.OI_VOLUME_METHODOLOGY_VERSION)]
    assert summary["all"]["volume"] == 33.0
    assert summary["comparison_volume_ticker"] == 30.0
    assert summary["average_volume_ticker"] == 12.0
    assert summary["comparison_venues"] == "deribit"
    assert summary["average_volume_state"] == "READY"
    by_venue = {row["venue"]: row for row in api._oi_ticker_summaries(result, split_by_venue=True)}
    assert by_venue["deribit"]["all"]["volume"] == 30.0
    assert by_venue["deribit"]["comparison_volume_ticker"] == 30.0
    assert by_venue["deribit"]["average_volume_state"] == "READY"
    assert by_venue["deribit"]["reference_volume_ticker"] == 18.0
    assert by_venue["deribit"]["reference_current_volume_ticker"] == 30.0
    assert by_venue["deribit"]["reference_as_of"] == "2026-08-26T07:00:00+00:00"
    assert by_venue["delta"]["all"]["volume"] == 3.0
    assert by_venue["delta"]["comparison_volume_ticker"] is None
    assert by_venue["delta"]["average_volume_state"] == "STALE"
    assert by_venue["delta"]["reference_volume_ticker"] is None
    aggregated = api._attach_oi_volume_averages(
        chain.assign(exchange="aggregated"), mode="AGGREGATED",
        active_venues=["deribit", "delta"], comparison_raw=chain,
    )
    assert api._oi_ticker_summaries(aggregated)[0]["comparison_volume_ticker"] == 30.0
    assert api._oi_ticker_summaries(aggregated)[0]["reference_volume_ticker"] == 18.0


def test_oi_average_tolerates_history_without_venue_dimensions() -> None:
    frame = pd.DataFrame([{
        "underlying": "BTC", "timestamp": "2026-08-26T08:00:00Z",
        "volume_underlying": 10.0, "open_interest_underlying": 20.0,
    }])

    result = api._attach_oi_volume_averages(
        frame, mode="AGGREGATED", active_venues=["deribit"],
        comparison_raw=frame.drop(columns=["timestamp"]),
    )

    assert result.loc[0, "reference_state"] == "STALE"
    assert result.loc[0, "average_volume_state"] == "STALE"
    assert pd.isna(result.loc[0, "reference_volume_ticker"])
    assert pd.isna(result.loc[0, "average_volume_ticker"])


def test_oi_previous_snapshot_needs_only_one_matching_recent_observation(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": "okx", "underlying": "XRP", "instrument": "XRP-C", "timestamp": "2026-08-26T08:00:00Z", "option_type": "C", "strike": 3, "volume_underlying": 10.0, "open_interest": 2.0},
        {"exchange": "okx", "underlying": "XRP", "instrument": "XRP-P", "timestamp": "2026-08-26T08:00:00Z", "option_type": "P", "strike": 2, "volume_underlying": 20.0, "open_interest": 3.0},
    ])
    matching = pd.DataFrame([{"timestamp": "2026-08-26T07:45:00Z", "call_volume": 7.0, "put_volume": 18.0, "volume_contributors": "C:okx|P:okx"}])
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: matching)
    ready = api._oi_ticker_summaries(api._attach_oi_volume_averages(chain, mode="RAW", active_venues=["okx"], comparison_raw=chain), split_by_venue=True)[0]
    assert ready["average_volume_state"] == "WARMING"
    assert ready["reference_state"] == "READY"
    assert ready["reference_volume_ticker"] == 25.0
    assert ready["reference_current_volume_ticker"] == 30.0

    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: matching.assign(volume_contributors="C:okx|P:okx|M:other"))
    unmatched = api._oi_ticker_summaries(api._attach_oi_volume_averages(chain, mode="RAW", active_venues=["okx"], comparison_raw=chain), split_by_venue=True)[0]
    assert unmatched["reference_state"] == "WARMING"
    assert unmatched["reference_volume_ticker"] is None


def test_paradex_raw_oi_ticker_uses_same_public_trade_basis_for_current_and_average(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": "paradex", "underlying": "BTC", "instrument": "BTC-C", "timestamp": "2026-09-19T21:00:00Z",
         "expiry": "2026-09-25", "option_type": "C", "strike": 80_000.0,
         "volume_underlying": 9.8, "open_interest_underlying": 20.0},
        {"exchange": "paradex", "underlying": "BTC", "instrument": "BTC-P", "timestamp": "2026-09-19T21:00:00Z",
         "expiry": "2026-09-25", "option_type": "P", "strike": 75_000.0,
         "volume_underlying": 4.9, "open_interest_underlying": 10.0},
    ])
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_args: MarketSnapshot(
        chain, "RAW", ("paradex",), (), DataState.LIVE, "2026-09-19T21:00:00Z",
    ))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())
    monkeypatch.setattr(api, "_paradex_trade_volume_cached", lambda _symbol: {
        "as_of": "2026-09-19T21:01:00Z",
        "call_volume": 11.0, "put_volume": 5.0,
        "call_average_volume": 20.0, "put_average_volume": 3.0,
    })

    response = api._market_chain_payload(["paradex"], "RAW", "OI", 100)
    summary = response["ticker_summaries"][0]

    assert summary["all"]["volume"] == 16.0
    assert summary["calls"]["volume"] == 11.0
    assert summary["puts"]["volume"] == 5.0
    assert summary["average_volume_ticker"] == 23.0
    assert summary["average_volume_state"] == "READY"
    assert summary["volume_as_of"] == "2026-09-19T21:01:00Z"
    assert response["oi_volume_basis"] == "PARADEX_PUBLIC_EXECUTED_TRADES"
    assert response["records"][0]["volume_underlying"] == 9.8

    mixed_chain = pd.concat([chain, chain.assign(exchange="deribit", volume_underlying=3.0)], ignore_index=True)
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_args: MarketSnapshot(
        mixed_chain, "RAW", ("deribit", "paradex"), (), DataState.LIVE, "2026-09-19T21:00:00Z",
    ))
    mixed = api._market_chain_payload(["deribit", "paradex"], "RAW", "OI", 100)
    by_venue = {row["venue"]: row for row in mixed["ticker_summaries"]}
    assert by_venue["paradex"]["all"]["volume"] == 16.0
    assert by_venue["paradex"]["average_volume_state"] == "READY"
    assert by_venue["deribit"]["all"]["volume"] == 6.0
    assert by_venue["deribit"]["average_volume_state"] != "READY"
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_args: MarketSnapshot(
        chain, "RAW", ("paradex",), (), DataState.LIVE, "2026-09-19T21:00:00Z",
    ))

    monkeypatch.setattr(api, "_paradex_trade_volume_cached", lambda _symbol: {
        "as_of": "2026-09-19T21:02:00Z", "call_volume": 0.0, "put_volume": 0.0,
        "call_average_volume": 0.0, "put_average_volume": 0.0,
    })
    conflicting = api._market_chain_payload(["paradex"], "RAW", "OI", 100)
    assert "oi_volume_basis" not in conflicting
    assert round(conflicting["ticker_summaries"][0]["all"]["volume"], 1) == 14.7


def test_derive_rest_history_only_replaces_derive_raw_ticker(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": venue, "underlying": "BTC", "instrument": f"{venue}-C", "timestamp": "2026-09-20T02:00:00Z",
         "expiry": "2026-09-25", "option_type": "C", "strike": 80_000.0,
         "volume_underlying": 2.0, "open_interest_underlying": 10.0}
        for venue in ("derive", "deribit")
    ])
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_args: MarketSnapshot(
        chain, "RAW", ("derive", "deribit"), (), DataState.LIVE, "2026-09-20T02:00:00Z",
    ))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())
    monkeypatch.setattr(api, "_derive_trade_volume_cached", lambda _symbol: {
        "as_of": "2026-09-20T02:01:00Z", "call_volume": 6.0, "put_volume": 1.0,
        "call_average_volume": 4.0, "put_average_volume": 2.0,
        "call_previous_volume": 5.0, "put_previous_volume": 1.0,
        "previous_as_of": "2026-09-20T01:46:00Z",
        "methodology": "DERIVE_PUBLIC_SETTLED_TRADES_V1",
    })
    response = api._market_chain_payload(["derive", "deribit"], "RAW", "OI", 100)
    by_venue = {row["venue"]: row for row in response["ticker_summaries"]}
    assert by_venue["derive"]["all"]["volume"] == 7.0
    assert by_venue["derive"]["average_volume_ticker"] == 6.0
    assert by_venue["derive"]["average_volume_state"] == "READY"
    assert by_venue["derive"]["reference_volume_ticker"] == 6.0
    assert by_venue["derive"]["reference_current_volume_ticker"] == 7.0
    assert by_venue["derive"]["reference_state"] == "READY"
    assert by_venue["deribit"]["all"]["volume"] == 2.0
    assert by_venue["deribit"]["average_volume_state"] != "READY"
    assert response["oi_trade_volume_sources"] == ["derive"]


def test_executed_trade_comparison_uses_same_48_hour_trade_basis() -> None:
    end = pd.Timestamp("2026-09-20T02:00:00Z")
    trades = pd.DataFrame([
        {"trade_id": str(hour), "timestamp": end - pd.Timedelta(hours=hour),
         "size": 2.0 if hour < 24 else 1.0, "option_type": "C"}
        for hour in range(48)
    ])
    result = api._executed_trade_volume_summary(trades, end, "TEST")
    assert result["call_volume"] == 48.0
    assert result["call_previous_volume"] == 47.0
    assert result["call_average_volume"] == 33.0
    assert result["put_volume"] == 0.0


def test_legacy_aevo_facts_do_not_reactivate_the_oi_aggregate(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": "deribit", "underlying": "BTC", "instrument": "BTC-C", "timestamp": "2026-09-19T21:00:00Z",
         "expiry": "2026-09-25", "option_type": "C", "strike": 80_000.0,
         "open_interest_underlying": 10.0, "volume_underlying": 2.0},
        {"exchange": "aevo", "underlying": "BTC", "instrument": "BTC-AEVO-C", "timestamp": "2026-09-19T21:00:00Z",
         "expiry": "2026-09-25", "option_type": "C", "strike": 80_000.0,
         "open_interest_underlying": None},
    ])
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_args: MarketSnapshot(
        chain, "RAW", ("deribit", "aevo"), (), DataState.LIVE, "2026-09-19T21:00:00Z",
    ))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())
    assert "aevo" not in api.MARKET_EXCHANGES

    response = api._market_chain_payload(["deribit", "aevo"], "RAW", "OI", 100)

    assert "aevo_oi_aggregates" not in response
    assert response["ticker_summaries"][0]["all"]["oi"] == 10.0
    assert response["ticker_summaries"][0]["all"]["volume"] == 2.0
    assert response["ticker_summaries"][0]["all"]["volume_available_contracts"] == 1
    assert response["ticker_summaries"][0]["all"]["volume_contracts"] == 1
    assert response["ticker_summaries"][0]["venue"] == "deribit"
    assert next(row for row in response["oi_source_coverage"] if row["venue"] == "aevo")["oi_supported"] is False


def test_market_chain_oi_ticker_totals_include_contracts_beyond_browser_limit(monkeypatch) -> None:
    chain = pd.DataFrame([
        {
            "exchange": "deribit", "underlying": "BTC", "instrument": f"BTC-{strike}-C",
            "timestamp": "2026-08-26T08:00:00Z", "expiry": "2026-09-01",
            "option_type": "C", "strike": strike,
            "volume_underlying": volume, "open_interest_underlying": 10.0,
        }
        for strike, volume in ((70_000.0, 2.0), (71_000.0, 3.0))
    ])
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda *_args: MarketSnapshot(
        chain, "RAW", ("deribit",), (), DataState.LIVE, "2026-08-26T08:00:00Z"
    ))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())

    response = api._market_chain_payload(["deribit"], "RAW", "OI", 1)

    assert len(response["records"]) == 1
    assert response["ticker_summaries"][0]["all"]["volume"] == 5.0
    assert response["ticker_summaries"][0]["all"]["oi"] == 20.0
    assert response["oi_source_coverage"][0]["contracts"] == 2
    assert response["oi_source_coverage"][0]["oi_available"] == 2
    json.dumps(response, allow_nan=False)


def test_oi_raw_ticker_rows_keep_venues_separate_and_aggregated_combines(monkeypatch) -> None:
    raw = pd.DataFrame([
        {"exchange": venue, "underlying": "BTC", "instrument": f"BTC-{venue}-C",
         "timestamp": "2026-08-26T08:00:00Z", "expiry": "2026-09-01", "option_type": "C",
         "strike": 70_000.0, "open_interest_underlying": oi, "volume_underlying": volume}
        for venue, oi, volume in (("deribit", 10.0, 2.0), ("okx", 20.0, 3.0))
    ])
    aggregated = raw.iloc[:1].assign(exchange="aggregated", open_interest_underlying=30.0, volume_underlying=5.0)
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda _venues, mode, _scope: MarketSnapshot(
        raw if mode == "RAW" else aggregated, mode, ("deribit", "okx"), (),
        DataState.LIVE, "2026-08-26T08:00:00Z",
    ))
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: pd.DataFrame())
    monkeypatch.setattr(api, "load_option_metric_history", lambda *_args, **_kwargs: pd.DataFrame())

    raw_rows = api._market_chain_payload(["deribit", "okx"], "RAW", "OI", 1)["ticker_summaries"]
    agg_rows = api._market_chain_payload(["deribit", "okx"], "AGGREGATED", "OI", 1)["ticker_summaries"]
    assert {(row["underlying"], row["venue"], row["all"]["oi"]) for row in raw_rows} == {
        ("BTC", "deribit", 10.0), ("BTC", "okx", 20.0),
    }
    assert [(row["underlying"], row["venue"], row["all"]["oi"]) for row in agg_rows] == [
        ("BTC", None, 30.0),
    ]


def test_aggregated_oi_volume_marks_missing_contributor_as_partial() -> None:
    frame = pd.DataFrame([{
        "underlying": "BTC", "option_type": "C", "strike": 80_000.0,
        "timestamp": "2026-09-19T21:00:00Z", "open_interest_underlying": 15.0,
        "volume_underlying": 2.0, "active_venues": "deribit, delta",
        "volume_venues": "deribit",
    }])

    section = api._oi_ticker_summaries(frame)[0]["all"]

    assert section["volume"] == 2.0
    assert section["volume_available_contracts"] == 0
    assert section["volume_contracts"] == 1


def test_oi_source_coverage_excludes_unsupported_venue_and_marks_stale_rows() -> None:
    current = pd.Timestamp.now(tz="UTC")
    frame = pd.DataFrame([
        {"exchange": "deribit", "timestamp": current - pd.Timedelta(minutes=2), "open_interest_underlying": 4.0, "volume_underlying": 1.0},
        {"exchange": "deribit", "timestamp": current - pd.Timedelta(days=2), "open_interest_underlying": 7.0, "volume_underlying": None},
        {"exchange": "aevo", "timestamp": current, "open_interest": None, "volume_24h": None},
        {"exchange": "binance", "timestamp": current,
         "open_interest_observed_at": current - pd.Timedelta(hours=2),
         "open_interest_underlying": 3.0, "volume_underlying": 2.0},
    ])

    coverage = api._oi_source_coverage(frame, ["deribit", "aevo", "binance"])

    assert coverage[0] == {
        "venue": "deribit", "oi_supported": True, "contracts": 2,
        "oi_available": 2, "oi_fresh": 1, "volume_available": 1,
        "oi_fresh_underlying": 4.0, "oi_retained_underlying": 7.0,
    }
    assert coverage[1] == {
        "venue": "aevo", "oi_supported": False, "contracts": 1,
        "oi_available": 0, "oi_fresh": 0, "volume_available": 0,
        "oi_fresh_underlying": None, "oi_retained_underlying": None,
    }
    assert coverage[2]["oi_available"] == 1
    assert coverage[2]["oi_fresh"] == 0
    assert coverage[2]["oi_retained_underlying"] == 3.0


def test_oi_ticker_volume_does_not_disappear_when_contract_oi_is_missing() -> None:
    frame = pd.DataFrame([
        {"underlying": "BTC", "option_type": "C", "strike": 70_000,
         "timestamp": "2026-09-19T10:00:00Z", "open_interest_underlying": 10,
         "volume_underlying": 2},
        {"underlying": "BTC", "option_type": "P", "strike": 60_000,
         "timestamp": "2026-09-19T11:00:00Z", "open_interest_underlying": None,
         "volume_underlying": 3},
    ])

    summary = api._oi_ticker_summaries(frame)[0]

    assert summary["all"]["oi"] == 10
    assert summary["all"]["volume"] == 5
    assert summary["puts"]["oi"] is None
    assert summary["puts"]["volume"] == 3
    assert summary["timestamp"] == "2026-09-19T10:00:00+00:00"


def test_oi_ticker_timestamp_uses_oi_observation_not_newer_quote() -> None:
    summary = api._oi_ticker_summaries(pd.DataFrame([
        {"underlying": "ETH", "option_type": "C", "strike": 3_000,
         "timestamp": "2026-09-19T12:00:00Z",
         "open_interest_observed_at": "2026-09-19T10:00:00Z",
         "open_interest_underlying": 10, "volume_underlying": 2},
        {"underlying": "ETH", "option_type": "P", "strike": 2_000,
         "timestamp": "2026-09-19T11:00:00Z",
         "open_interest_observed_at": None,
         "open_interest_underlying": 5, "volume_underlying": 3},
    ]))[0]

    assert summary["timestamp"] == "2026-09-19T11:00:00+00:00"
    assert summary["volume_as_of"] == "2026-09-19T12:00:00+00:00"


def test_oi_ticker_change_requires_previous_oi_for_every_observed_contract() -> None:
    summary = api._oi_ticker_summaries(pd.DataFrame([
        {"underlying": "BTC", "option_type": "C", "strike": 70_000,
         "open_interest_underlying": 10, "previous_open_interest_underlying": 9,
         "oi_change_underlying": 1, "volume_underlying": 2},
        {"underlying": "BTC", "option_type": "P", "strike": 60_000,
         "open_interest_underlying": 20, "previous_open_interest_underlying": None,
         "oi_change_underlying": None, "volume_underlying": 3},
    ]))[0]

    assert summary["all"]["oi"] == 30
    assert summary["all"]["previous_oi"] is None
    assert summary["all"]["listed_change"] is None
    assert summary["calls"]["previous_oi"] == 9
    assert summary["calls"]["listed_change"] == 1


def test_concat_preserves_unobserved_chain_fields_for_aggregation() -> None:
    from app.services.market import _concat_observations

    observed = enrich_usd_notional(pd.DataFrame([{
        "exchange": "derive", "instrument": "CC-TEST-C", "underlying": "CC",
        "expiry": "2027-09-20", "strike": 1.0, "option_type": "C",
        "bid": 0.1, "ask": 0.2, "mark": 0.15, "last": float("nan"),
        "mark_iv": float("nan"),
        "open_interest": 0.0, "volume_24h": 0.0, "underlying_price": 1.0,
        "timestamp": pd.Timestamp("2026-09-20T00:00:00Z"),
    }]), price_is_underlying=False)
    for chain in (_concat_observations([observed]), _concat_observations([observed, observed])):
        assert "last_usd" in chain
        assert chain["last_usd"].isna().all()
        assert len(aggregate_option_chain(chain)) == 1


@pytest.mark.parametrize("mode", ["RAW", "AGGREGATED"])
@pytest.mark.parametrize("sizes,premium_known", [((2., 3., 7.), True), ((0., 0., 0.), True), ((2., 3., 7.), False)])
def test_oi_counts_each_native_contract_side_total_once(monkeypatch, mode, sizes, premium_known):
    now = pd.Timestamp("2026-11-09T04:00Z")
    common = {"underlying": "BTC", "expiry": "2026-12-25", "strike": 90000., "option_type": "C",
              "timestamp": now, "dte": 46., "contract_multiplier": 1., "underlying_price": 80000.,
              "open_interest": 10., "open_interest_underlying": 10., "volume_24h": 12., "volume_underlying": 12.}
    raw = pd.DataFrame([{**common, "exchange": venue, "instrument": f"BTC-{venue}-C"} for venue in ("deribit", "bybit")])
    aggregate = pd.DataFrame([{**common, "exchange": "AGGREGATED", "instrument": "BTC-AGG-C"}])
    snapshots = {scope: MarketSnapshot(frame, scope, ("deribit", "bybit"), state=DataState.LIVE,
                 updated_at=now.isoformat(), generation_id="same") for scope, frame in (("RAW", raw), ("AGGREGATED", aggregate))}
    trades = pd.DataFrame([{**common, "exchange": venue, "instrument": f"BTC-{venue}-C", "size": size,
                            "trade_id": f"observed-{index}", "price": 10.,
                            "premium_usd": size * 10. if premium_known else None, "side": "BUY"}
                           for index, (venue, size) in enumerate(zip(("deribit", "deribit", "bybit"), sizes))])
    before = trades.copy(deep=True)
    monkeypatch.setattr(api, "load_market_chain_snapshot", lambda _venues, selected, _session: snapshots[selected])
    monkeypatch.setattr(api, "cached_market_trades", lambda *_args: trades)
    monkeypatch.setattr(api, "_oi_source_coverage", lambda *_args: [])
    monkeypatch.setattr(api, "_attach_oi_volume_averages", lambda frame, **_kwargs: frame)
    monkeypatch.setattr(api, "_oi_ticker_summaries", lambda *_args, **_kwargs: [])
    result = api._market_chain_payload(["deribit", "bybit"], mode, "OI", None)
    assert sum(row["ask_volume"] for row in result["records"]) == sum(sizes)
    if premium_known:
        assert sum(row["ask_premium_usd"] for row in result["records"]) == sum(sizes) * 10.
    else:
        assert all(row["ask_premium_usd"] is None for row in result["records"])
    pd.testing.assert_frame_equal(trades, before)
