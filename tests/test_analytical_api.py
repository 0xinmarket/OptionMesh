from __future__ import annotations

import pandas as pd
import pytest
from fastapi import HTTPException

from app import api
from app.core.capabilities import DataState
from app.services.gex import exposure_matrix
from app.services.market_models import MarketSnapshot


def _snapshot() -> MarketSnapshot:
    frame = pd.DataFrame([
        {
            "exchange": "deribit", "instrument": "BTC-TEST-C", "underlying": "BTC",
            "expiry": "2026-09-01", "dte": 20.0, "strike": 70_000.0, "option_type": "CALL",
            "underlying_price": 68_000.0, "open_interest": 10.0, "oi_notional_usd": 680_000.0,
            "volume_notional_usd": 50_000.0, "mark_iv": 52.0, "delta": 0.55, "gamma": 0.0001,
            "vanna": 1.2, "charm": -0.2, "gex": 3_000.0, "dex": 2_000.0, "vex": 1_000.0,
            "cex": -500.0, "exposure_assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
            "timestamp": "2026-08-12T12:00:00Z",
        },
        {
            "exchange": "okx", "instrument": "BTC-TEST-P", "underlying": "BTC",
            "expiry": "2026-09-01", "dte": 20.0, "strike": 66_000.0, "option_type": "PUT",
            "underlying_price": 68_000.0, "open_interest": 5.0, "oi_notional_usd": 340_000.0,
            "volume_notional_usd": 20_000.0, "mark_iv": 54.0, "delta": -0.4, "gamma": 0.0001,
            "vanna": 0.8, "charm": 0.1, "gex": -2_000.0, "dex": -1_500.0, "vex": -600.0,
            "cex": 250.0, "exposure_assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
            "timestamp": "2026-08-12T12:00:00Z",
        },
    ])
    return MarketSnapshot(
        frame, "RAW · DERIBIT + OKX", ("deribit", "okx"), (), DataState.LIVE,
        "2026-08-12T12:00:00Z", generation_id="generation-1", published_at="2026-08-12T12:00:01Z",
    )


def _prepare(monkeypatch) -> None:
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "okx"]))
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: _snapshot())
    monkeypatch.setattr(
        api, "refresh_chain_snapshot",
        lambda symbol, venues, mode, session, **_kwargs: api.load_chain(symbol, venues, mode, session),
    )
    monkeypatch.setattr(api, "derive_aggregated_chain_snapshot", lambda snapshot: snapshot)
    monkeypatch.setattr(api, "calculate_exposures", lambda frame: frame.copy())


def test_venue_exposure_is_grouped_from_real_calculated_rows(monkeypatch) -> None:
    _prepare(monkeypatch)
    response = api.venue_exposure_view("BTC", None, ["deribit", "okx"])

    assert response["state"] == "LIVE"
    assert response["assumption"] == "CALL_POSITIVE_PUT_NEGATIVE_PROXY"
    assert response["generation_id"] == "generation-1"
    assert response["published_at"] == "2026-08-12T12:00:01Z"
    assert "exposure_coverage" in response["meta"]
    assert {row["exchange"] for row in response["rows"]} == {"deribit", "okx"}
    assert sum(row["contracts"] for row in response["rows"]) == 2


def test_venue_exposure_source_summary_preserves_all_null_metrics(monkeypatch) -> None:
    calculated = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C", "gex": 2.0, "dex": 3.0, "vex": 4.0, "cex": 5.0, "oi_notional_usd": 6.0, "volume_notional_usd": 7.0},
        {"exchange": "deribit", "instrument": "BTC-P", "gex": -1.0, "dex": -2.0, "vex": -3.0, "cex": -4.0, "oi_notional_usd": 8.0, "volume_notional_usd": 9.0},
        {"exchange": "aevo", "instrument": "BTC-NULL", "gex": None, "dex": None, "vex": None, "cex": None, "oi_notional_usd": None, "volume_notional_usd": None},
    ])
    snapshot = MarketSnapshot(calculated, "RAW", ("aevo", "deribit"), (), DataState.LIVE, "2026-08-12T12:00:00Z")
    monkeypatch.setattr(api, "calculate_exposures", lambda frame: frame.copy())

    summary = api._venue_exposure_source_summary(snapshot, "RAW").set_index("exchange")

    assert summary.loc["deribit", ["contracts", "gex", "dex", "vanna", "charm", "oi_notional_usd", "volume_notional_usd"]].tolist() == [2, 1.0, 1.0, 1.0, 1.0, 14.0, 16.0]
    assert summary.loc["aevo", "contracts"] == 1
    assert summary.loc["aevo", ["gex", "dex", "vanna", "charm", "oi_notional_usd", "volume_notional_usd"]].isna().all()


def test_exposure_matrix_counts_only_factual_metric_contributors_in_raw_and_aggregate() -> None:
    common = {
        "underlying": "BTC", "expiry": "2026-09-01", "dte": 20.0,
        "strike": 70_000.0, "option_type": "C",
    }
    factual = {"gex": 4.0, "dex": 3.0, "vex": 2.0, "cex": 1.0}
    raw = pd.DataFrame([
        {**common, **factual, "exchange": "deribit", "instrument": "BTC-DERIBIT-C"},
        {**common, "exchange": "aevo", "instrument": "BTC-AEVO-C", "gex": None, "dex": None, "vex": None, "cex": None},
    ])
    aggregated = pd.DataFrame([{
        **common, **factual, "exchange": "aggregated", "instrument": "BTC-AGG-C",
        "active_venues": "aevo,deribit", "oi_notional_venues": "aevo,deribit",
        "gex_venues": "deribit", "dex_venues": "deribit",
        "vex_venues": "deribit", "cex_venues": "deribit",
    }])

    for greek, metric in {"gamma": "gex", "delta": "dex", "vanna": "vex", "charm": "cex"}.items():
        raw_cell = exposure_matrix(raw, greek=greek).iloc[0]
        aggregate_cell = exposure_matrix(aggregated, greek=greek).iloc[0]

        assert raw_cell[["value", "call"]].tolist() == aggregate_cell[["value", "call"]].tolist() == [factual[metric], factual[metric]]
        assert pd.isna(raw_cell["put"]) and pd.isna(aggregate_cell["put"])
        assert raw_cell[["contracts", "venues"]].tolist() == aggregate_cell[["contracts", "venues"]].tolist() == [1, "deribit"]


def test_venue_exposure_modes_use_the_requested_chain_scope(monkeypatch) -> None:
    calls: list[tuple[str, list[str], str, str]] = []
    _prepare(monkeypatch)
    monkeypatch.setattr(api, "load_chain", lambda symbol, venues, mode, session: calls.append((symbol, venues, mode, session)) or _snapshot())

    raw = api.venue_exposure_view("BTC", None, ["okx"], "RAW")
    aggregated = api.venue_exposure_view("BTC", None, ["okx"], "AGGREGATED")

    assert raw["mode"] == "RAW"
    assert aggregated["mode"] == "AGGREGATED"
    assert calls == [
        ("BTC", ["okx"], "RAW", "system"),
        ("BTC", ["deribit", "okx"], "RAW", "system"),
    ]


def test_aggregate_exposure_views_exclude_stale_source_rows(monkeypatch) -> None:
    now = pd.Timestamp.now(tz="UTC")
    common = {
        "underlying": "BTC", "expiry": "2027-09-01", "dte": 30.0, "strike": 70_000.0,
        "option_type": "C", "bid_usd": 1.0, "ask_usd": 2.0, "mark_usd": 1.5, "last_usd": 1.5,
        "oi_notional_usd": 100_000.0, "volume_notional_usd": 10_000.0, "mark_iv": 50.0,
        "open_interest": 1.0, "volume_24h": 1.0, "contract_multiplier": 1.0, "underlying_price": 70_000.0,
    }
    raw = MarketSnapshot(
        pd.DataFrame([
            {**common, "exchange": "deribit", "instrument": "BTC-DERIBIT-C", "timestamp": now.isoformat()},
            {**common, "exchange": "okx", "instrument": "BTC-OKX-C", "timestamp": (now - pd.Timedelta(11, unit="min")).isoformat()},
        ]),
        "RAW · LIVE", ("deribit", "okx"), (), DataState.LIVE, now.isoformat(),
        generation_id="generation-mixed", published_at=now.isoformat(),
    )
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "okx"]))
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: raw)

    response = api.venue_exposure_view("BTC", None, None, "AGGREGATED")

    assert response["generation_id"] == "generation-mixed"
    assert [row["exchange"] for row in response["rows"]] == ["deribit"]

    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_view_cache_get", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api, "_view_cache_put", lambda _key, payload: payload)
    monkeypatch.setattr(api, "persist_exposure_profile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api, "load_exposure_profiles", lambda *_args, **_kwargs: [])
    profile = api.venue_exposure_profile_view("BTC", "gamma", None, 3650, "absolute", 0, None, None, "AGGREGATED")

    assert profile["generation_id"] == response["generation_id"]
    assert [row["exchange"] for row in profile["source_rows"]] == ["deribit"]
    assert profile["rows"][0]["venues"] == "deribit"
    assert profile["meta"]["exposure_coverage"]["contributor_venues"] == ["deribit"]


def test_venue_exposure_profile_preserves_strikes_and_gamma_flip(monkeypatch) -> None:
    _prepare(monkeypatch)
    writes: list[pd.DataFrame] = []
    scope_ids: list[str | None] = []
    repriced: list[pd.DataFrame] = []
    monkeypatch.setattr(api, "persist_exposure_profile", lambda _symbol, _greek, frame, _timestamp, scope_id=None: (writes.append(frame), scope_ids.append(scope_id)))
    monkeypatch.setattr(api, "load_exposure_profiles", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(api, "gamma_flip_spot", lambda frame: repriced.append(frame.copy()) or 67_550.0)

    response = api.venue_exposure_profile_view(
        "BTC", "gamma", None, 3650, "absolute", 0, None, ["deribit", "okx"]
    )

    assert response["assumption"] == "ESTIMATED_MM_EXPOSURE_CALL_POSITIVE_PUT_NEGATIVE_PROXY"
    assert response["available_expiries"] == ["2026-09-01"]
    assert response["spot"] == 68_000.0
    assert response["gamma_flip"] == 67_550.0
    assert response["gamma_flip_method"] == "REPRICED_BLACK_SCHOLES_PORTFOLIO_ZERO"
    assert response["gamma_flip_status"] == "AVAILABLE"
    assert response["generation_id"] == "generation-1"
    assert response["published_at"] == "2026-08-12T12:00:01Z"
    assert "exposure_coverage" in response["meta"]
    assert response["history_scope_id"] == scope_ids[0]
    assert {row["strike"] for row in response["rows"]} == {66_000.0, 70_000.0}
    assert writes and writes[0]["spot"].eq(68_000.0).all()
    assert repriced and set(repriced[0]["instrument"]) == {"BTC-TEST-C", "BTC-TEST-P"}


def test_venue_exposure_profile_modes_are_forwarded_and_isolate_history(monkeypatch) -> None:
    calls: list[tuple[str, list[str], str, str]] = []
    _prepare(monkeypatch)
    monkeypatch.setattr(api, "load_chain", lambda symbol, venues, mode, session: calls.append((symbol, venues, mode, session)) or _snapshot())
    monkeypatch.setattr(api, "persist_exposure_profile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api, "load_exposure_profiles", lambda *_args, **_kwargs: [])

    raw = api.venue_exposure_profile_view("BTC", "gamma", None, 3650, "absolute", 0, None, ["okx"], "RAW")
    aggregated = api.venue_exposure_profile_view("BTC", "gamma", None, 3650, "absolute", 0, None, ["okx"], "AGGREGATED")

    assert raw["mode"] == "RAW"
    assert aggregated["mode"] == "AGGREGATED"
    assert raw["history_scope_id"] != aggregated["history_scope_id"]
    assert calls == [
        ("BTC", ["okx"], "RAW", "system"),
        ("BTC", ["deribit", "okx"], "RAW", "system"),
    ]


def test_exposure_table_builds_complete_strike_expiry_matrix_with_provenance(monkeypatch) -> None:
    _prepare(monkeypatch)
    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["okx"])

    assert response["scope"].startswith("RAW")
    assert response["greek"] == "gamma"
    assert response["spot"] == 68000.0
    assert len(response["cells"]) == 2


def test_exposure_table_does_not_block_on_a_synchronous_market_refresh(monkeypatch) -> None:
    _prepare(monkeypatch)
    snapshot = _snapshot()
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: snapshot)
    monkeypatch.setattr(api, "refresh_chain_snapshot", lambda *_args, **_kwargs: pytest.fail("refresh must remain asynchronous"))

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["okx"])

    assert response["updated_at"] == snapshot.updated_at
    assert {row["venues"] for row in response["cells"]} == {"deribit", "okx"}
    assert {row["strike"] for row in response["cells"]} == {66000.0, 70000.0}


def test_exposure_table_reports_discovered_cell_coverage_without_cartesian_denominator(monkeypatch) -> None:
    _prepare(monkeypatch)
    snapshot = _snapshot()
    extra = snapshot.chain.iloc[0].to_dict()
    extra.update({
        "instrument": "BTC-TEST-C-NEXT",
        "expiry": "2026-10-01",
        "dte": 50.0,
        "strike": 70_000.0,
        "gex": None,
    })
    snapshot.chain.loc[len(snapshot.chain)] = extra
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: snapshot)

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit", "okx"])

    assert response["coverage"] == {
        "source_contracts": 3,
        "usable_contracts": 2,
        "strikes": 2,
        "expiries": 2,
        "discovered_cells": 3,
        "usable_cells": 2,
        "missing_value_cells": 1,
        "expected_cells": 3,
        "observed_cells": 2,
        "missing_cells": 1,
        "coverage_ratio": 0.666667,
    }
    assert len(response["cells"]) == 3
    assert next(row for row in response["cells"] if row["strike"] == 70_000.0 and row["expiry"] == "2026-10-01")["value"] is None


def test_exposure_table_counts_only_finite_selected_exposure_and_active_dte_expiries(monkeypatch) -> None:
    _prepare(monkeypatch)
    snapshot = _snapshot()
    snapshot.chain.loc[len(snapshot.chain)] = {
        **snapshot.chain.iloc[0].to_dict(),
        "instrument": "BTC-NULL-GEX",
        "expiry": "2026-10-01",
        "dte": 50.0,
        "strike": 72_000.0,
        "gex": None,
    }
    snapshot.chain.loc[len(snapshot.chain)] = {
        **snapshot.chain.iloc[0].to_dict(),
        "instrument": "BTC-OUTSIDE-DTE",
        "expiry": "2026-11-01",
        "dte": 80.0,
        "strike": 74_000.0,
    }
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: snapshot)

    response = api.exposure_table_view("BTC", "RAW", "gamma", "2026-09-01", 0, 60, None, ["deribit"])

    assert response["available_expiries"] == ["2026-09-01", "2026-10-01"]
    assert response["coverage"]["usable_contracts"] == 2
    assert response["cells"] == [
        {"strike": 66000.0, "expiry": "2026-09-01", "dte": 20.0, "value": -2000.0, "contracts": 1, "venues": "okx", "call": None, "put": -2000.0},
        {"strike": 70000.0, "expiry": "2026-09-01", "dte": 20.0, "value": 3000.0, "contracts": 1, "venues": "deribit", "call": 3000.0, "put": None},
    ]


def test_exposure_table_keeps_raw_aggregate_generation_and_totals_aligned(monkeypatch) -> None:
    _prepare(monkeypatch)
    raw = _snapshot()
    aggregated = MarketSnapshot(
        raw.chain.assign(exchange="aggregated", gex_venues="deribit,okx"),
        "AGGREGATED · DERIBIT + OKX", raw.exchanges, raw.failures, raw.state, raw.updated_at,
        raw.requested_venues, raw.fresh_venues, raw.retained_venues, raw.failed_venues,
        raw.generation_id, raw.published_at,
    )
    monkeypatch.setattr(api, "load_chain", lambda _symbol, _venues, mode, _session: raw if mode == "RAW" else aggregated)

    raw_response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit", "okx"])
    aggregated_response = api.exposure_table_view("BTC", "AGGREGATED", "gamma", None, 0, 3650, None, ["deribit", "okx"])

    assert aggregated_response["generation_id"] == raw_response["generation_id"] == "generation-1"
    assert [row["value"] for row in aggregated_response["cells"]] == [row["value"] for row in raw_response["cells"]]


def test_exposure_table_excludes_missing_expiries_instead_of_stringifying_them(monkeypatch) -> None:
    _prepare(monkeypatch)
    snapshot = _snapshot()
    snapshot.chain.loc[len(snapshot.chain)] = {
        **snapshot.chain.iloc[0].to_dict(),
        "instrument": "BTC-MISSING-EXPIRY-C",
        "expiry": None,
        "strike": 72_000.0,
    }
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: snapshot)

    response = api.exposure_table_view("BTC", "RAW", "gamma", None, 0, 3650, None, ["deribit"])

    assert response["available_expiries"] == ["2026-09-01"]
    assert {row["strike"] for row in response["cells"]} == {66_000.0, 70_000.0}


def test_exposure_table_uses_requested_aggregate_mode_without_raw_venue_filter(monkeypatch) -> None:
    calls: list[tuple[str, list[str], str, str]] = []
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "okx"]))
    monkeypatch.setattr(api, "load_chain", lambda symbol, venues, mode, session: calls.append((symbol, venues, mode, session)) or _snapshot())
    monkeypatch.setattr(api, "calculate_exposures", lambda frame: frame.copy())

    response = api.exposure_table_view("eth", "AGGREGATED", "delta", None, 0, 3650, None, ["okx"])

    assert response["symbol"] == "ETH"
    assert response["greek"] == "delta"
    assert calls == [("ETH", ["deribit", "okx"], "AGGREGATED", "system")]


def test_exposure_table_rejects_invalid_dte_range_before_loading_chain(monkeypatch) -> None:
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit", "okx"]))
    monkeypatch.setattr(api, "load_chain", lambda *_args, **_kwargs: pytest.fail("load_chain should not run"))

    with pytest.raises(HTTPException) as error:
        api.exposure_table_view("BTC", "RAW", "gamma", None, 10, 1, None, ["deribit"])

    assert error.value.status_code == 422


def test_delta_flow_uses_observed_prints_and_requested_bucket(monkeypatch) -> None:
    _prepare(monkeypatch)
    trades = pd.DataFrame([{"timestamp": "2026-08-12T12:01:00Z", "instrument": "BTC-TEST-C"}])
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (_snapshot(), trades))
    def observed_delta_flow(observed, interval_minutes, *, group_by_venue=False):
        frame = pd.DataFrame([
            {"bucket": "2026-08-12T12:00:00Z", "venue": "deribit", "option_type": "CALL", "signed_delta_usd": 42.0,
             "premium_usd": 8.0, "spot_price": 68_000.0, "eligible_prints": 1},
        ])
        frame.attrs["delta_flow_coverage"] = {"received_trades": len(observed), "eligible_trades": 1, "excluded_trades": 0, "contributor_venues": ["deribit"]}
        return frame
    monkeypatch.setattr(api, "delta_flow", observed_delta_flow)

    response = api.delta_flow_view("BTC", 7, 15, None, ["deribit"])

    assert response["interval_minutes"] == 15
    assert response["updated_at"].startswith("2026-08-12T12:01:00")
    assert response["rows"][0]["signed_delta_usd"] == 42.0
    assert response["coverage"]["received_trades"] == 1
    assert response["coverage"]["contributor_venues"] == ["deribit"]
    assert response["rows"][0]["venue"] == "deribit"


def test_delta_flow_history_is_independent_of_current_chain(monkeypatch) -> None:
    _prepare(monkeypatch)
    trades = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-TEST-C", "underlying": "BTC",
        "timestamp": "2026-08-12T12:01:00Z", "expiry": "2026-09-12",
        "strike": 68_000.0, "option_type": "C", "mark_iv": 50.0,
        "underlying_price": 68_000.0, "contract_multiplier": 1.0,
        "size": 1.0, "side": "ASK", "premium_usd": 500.0,
    }])
    first = _snapshot()
    second_chain = first.chain.copy()
    second_chain["underlying_price"] = 1.0
    second_chain["mark_iv"] = 999.0
    second_chain["contract_multiplier"] = 100.0
    second = MarketSnapshot(second_chain, first.scope, first.exchanges, first.failures, first.state, first.updated_at)
    snapshots = iter([first, second])
    monkeypatch.setattr(api, "_read_model_payload", lambda _name, _key, _ttl, factory, _validator: factory())
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (next(snapshots), trades.copy()))

    left = api.delta_flow_view("BTC", 7, 15, None, ["deribit"])
    right = api.delta_flow_view("BTC", 7, 15, None, ["deribit"])

    assert left["rows"] == right["rows"]
    assert left["coverage"] == right["coverage"]
    assert left["coverage"]["eligible_trades"] == 1


def test_delta_flow_raw_and_aggregated_share_generation_and_reconcile(monkeypatch) -> None:
    _prepare(monkeypatch)
    trades = pd.DataFrame([
        {
            "exchange": venue, "instrument": f"BTC-{venue}-C", "underlying": "BTC",
            "timestamp": "2026-08-12T12:01:00Z", "expiry": "2026-09-12",
            "strike": 68_000.0, "option_type": "C", "mark_iv": 50.0,
            "underlying_price": 68_000.0, "contract_multiplier": 1.0,
            "size": 1.0, "side": "ASK", "premium_usd": premium,
        }
        for venue, premium in (("deribit", 500.0), ("okx", 250.0))
    ])
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (_snapshot(), trades.copy()))

    raw = api.delta_flow_view("BTC", 7, 5, None, ["deribit", "okx"], "RAW")
    aggregated = api.delta_flow_view("BTC", 7, 5, None, ["deribit", "okx"], "AGGREGATED")

    assert raw["generation_id"] == aggregated["generation_id"]
    assert {row["venue"] for row in raw["rows"]} == {"deribit", "okx"}
    assert len(aggregated["rows"]) == 1
    assert aggregated["rows"][0]["signed_delta_usd"] == sum(row["signed_delta_usd"] for row in raw["rows"])
    assert aggregated["rows"][0]["premium_usd"] == 750.0


def test_contract_print_history_enriches_trade_terms_before_filtering(monkeypatch) -> None:
    chain = pd.DataFrame([{
        "exchange": "okx",
        "instrument": "BTC-USD_UM-260826-68000-C",
        "underlying": "BTC",
        "expiry": "2026-08-26",
        "dte": 0.25,
        "strike": 68_000.0,
        "option_type": "C",
        "contract_multiplier": 0.01,
        "price_currency": "USD",
        "underlying_price": 67_900.0,
    }])
    trades = pd.DataFrame([{
        "exchange": "okx",
        "instrument": "BTC-USD_UM-260826-68000-C",
        "underlying": "BTC",
        "timestamp": "2026-08-26T08:01:00Z",
        "price": 120.0,
        "size": 2.0,
        "side": "BUY",
    }])
    snapshot = MarketSnapshot(chain, "RAW OKX", ("okx",), (), DataState.LIVE, "2026-08-26T08:01:00Z")
    monkeypatch.setattr(api, "time", lambda: pd.Timestamp("2026-08-26T08:02:00Z").timestamp())
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["okx"]))
    monkeypatch.setattr(api, "_view_cache_get", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api, "_view_cache_put", lambda _key, payload: payload)
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (snapshot, trades))

    response = api.contract_print_history_view("BTC", "2026-08-26", 68_000.0, "C", 90, None, ["okx"])

    assert response["economic_contract"] == {
        "expiry": "2026-08-26",
        "strike": 68_000.0,
        "option_type": "C",
    }
    assert [row["instrument"] for row in response["trades"]] == ["BTC-USD_UM-260826-68000-C"]
    assert response["trades"][0]["contract_multiplier"] == 0.01


def test_odte_flow_filters_short_dte_before_limit(monkeypatch) -> None:
    chain = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-LONG-C", "underlying": "BTC", "expiry": "2026-09-25", "dte": 31.0, "strike": 76000.0, "option_type": "CALL", "underlying_price": 70000.0},
        {"exchange": "deribit", "instrument": "BTC-ZERO-C", "underlying": "BTC", "expiry": "2026-08-25", "dte": 0.2, "strike": 70500.0, "option_type": "CALL", "underlying_price": 70000.0},
        {"exchange": "deribit", "instrument": "BTC-WEEKLY-P", "underlying": "BTC", "expiry": "2026-08-28", "dte": 3.2, "strike": 69000.0, "option_type": "PUT", "underlying_price": 70000.0},
    ])
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-LONG-C", "underlying": "BTC", "timestamp": "2026-08-25T10:03:00Z", "side": "ASK", "size": 1.0, "premium_usd": 100.0},
        {"exchange": "deribit", "instrument": "BTC-ZERO-C", "underlying": "BTC", "timestamp": "2026-08-25T10:02:00Z", "side": "ASK", "size": 1.0, "premium_usd": 90.0},
        {"exchange": "deribit", "instrument": "BTC-WEEKLY-P", "underlying": "BTC", "timestamp": "2026-08-25T10:01:00Z", "side": "BID", "size": 1.0, "premium_usd": 80.0},
    ])
    snapshot = MarketSnapshot(chain, "RAW · DERIBIT", ("deribit",), (), DataState.LIVE, "2026-08-25T10:03:00Z")
    monkeypatch.setattr(api, "_require_session", lambda _: ("test", ["deribit"]))
    monkeypatch.setattr(api, "_view_cache_get", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api, "_view_cache_put", lambda _key, payload: payload)
    trades.attrs.update({"window_complete": True, "completeness_scope": "retained_event_journal_plus_hot_tape"})
    monkeypatch.setattr(api, "_load_live_flow_window", lambda *_args, **_kwargs: (snapshot, trades))

    response = api.odte_flow_view("BTC", 7, 1, None, ["deribit"])

    assert [row["instrument"] for row in response["trades"]] == ["BTC-ZERO-C"]
    assert response["trades"][0]["dte"] == 0.2
    assert response["meta"]["completeness"]["scope"] == "retained_event_journal_plus_hot_tape"
