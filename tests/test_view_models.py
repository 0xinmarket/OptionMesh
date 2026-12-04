from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import json

import numpy as np
import pandas as pd
import pytest

import app.services.view_models as view_models
from app.core.capabilities import DataState
from app.services.market_models import MarketSnapshot
from app.services.view_models import (
    attach_trade_price_statistics,
    canonical_meta,
    chain_response,
    merge_contract_fields,
    market_chain_response,
    records,
    screener_delta_enrichment,
    snapshot_metadata,
)


def test_closing_chain_persists_metrics_and_surface_before_skipping_presentation(monkeypatch):
    chain = pd.DataFrame([{"exchange": "okx", "instrument": "BTC-C", "underlying": "BTC",
                           "expiry": "2026-12-04T08:00:00Z", "strike": 100., "underlying_price": 100.,
                           "mark_iv": 50., "option_type": "C", "open_interest_underlying": 2., "volume_underlying": 3.}])
    snapshot = MarketSnapshot(chain, "RAW", ("okx",), updated_at="2026-11-04T12:00:00Z", generation_id="g")
    durable = []
    monkeypatch.setattr(view_models, "load_option_metric_history", lambda *_a, **_k: pd.DataFrame())
    monkeypatch.setattr(view_models, "persist_option_metric_snapshot", lambda _s, rows, **_k: durable.append(("metric", rows.copy())))
    monkeypatch.setattr(view_models, "persist_option_surface_snapshot", lambda _s, rows, **_k: durable.append(("surface", rows.copy())))
    monkeypatch.setattr(view_models, "volatility_quant_payload", lambda *_a: pytest.fail("Closing panel calculations after durable facts"))
    monkeypatch.setattr(view_models, "records", lambda *_a: pytest.fail("Closing JSON serialization"))
    monkeypatch.setattr(view_models, "load_option_surface_history", lambda *_a, **_k: pytest.fail("Closing read-only history scan"))

    def render_if():
        assert [name for name, _ in durable] == ["metric", "surface"]
        assert durable[0][1].generation_id.tolist() == ["g"]
        assert durable[1][1][["strike", "mark_iv"]].to_dict("records") == [{"strike": 100., "mark_iv": 50.}]
        assert durable[1][1].generation_id.tolist() == ["g"]
        return False

    assert chain_response("BTC", snapshot, pd.DataFrame(), render_if=render_if) is None


def test_records_produces_strict_json_values() -> None:
    frame = pd.DataFrame([{"value": float("nan"), "timestamp": pd.Timestamp("2026-08-10T12:00:00Z")}])

    result = records(frame)

    assert result == [{"value": None, "timestamp": "2026-08-10T12:00:00.000Z"}]


def test_records_preserves_small_non_zero_floats() -> None:
    frame = pd.DataFrame([{"gamma": 1.23456789012345e-12}])

    result = records(frame)

    assert result == [{"gamma": 1.23456789012345e-12}]


@pytest.mark.parametrize("size", [0, 1, 10, 1000])
def test_records_preserves_unique_datetime_columns(size):
    clocks = pd.date_range("2026-10-25T00:00:00.123456Z", periods=size, freq="ms")
    frame = pd.DataFrame({"clock": clocks, "id": [2**53 + n for n in range(size)]})
    before = frame.copy(deep=True)
    assert records(frame) == [
        {"clock": clock.isoformat(timespec="milliseconds").replace("+00:00", "Z"), "id": 2**53 + n}
        for n, clock in enumerate(clocks)
    ]
    pd.testing.assert_frame_equal(frame, before)


def test_records_formats_repeated_datetime_columns_without_mutating_source():
    frame = pd.DataFrame({
        "clock": pd.to_datetime(["2026-10-25T02:30:00.123456+02:00", "2026-10-25T02:30:00.123456+01:00",
                                  "2026-10-25T02:30:00.123456+02:00", None], utc=True),
        "naive": pd.to_datetime(["2026-01-01T00:00:00.999999", None, "2026-01-01T00:00:00.999999", None]),
        "missing": pd.Series([pd.NaT] * 4, dtype="datetime64[ns]"),
        "id": [2**53 + n for n in range(4)],
        "tiny": [1.23456789012345e-12] * 4,
    })
    frame.index = [1, 1, 2, 2]
    before = frame.copy(deep=True)
    result = records(frame)
    assert [row["clock"] for row in result] == ["2026-10-25T00:30:00.123Z", "2026-10-25T01:30:00.123Z", "2026-10-25T00:30:00.123Z", None]
    assert [row["naive"] for row in result] == ["2026-01-01T00:00:00.999Z", None, "2026-01-01T00:00:00.999Z", None]
    assert all(row["missing"] is None and row["tiny"] == 1.23456789012345e-12 for row in result)
    assert [row["id"] for row in result] == [2**53 + n for n in range(4)]
    pd.testing.assert_frame_equal(frame, before)


def test_records_does_not_json_roundtrip_already_safe_scalars(monkeypatch):
    monkeypatch.setattr(view_models.json, "dumps", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("redundant scalar roundtrip")))
    frame = pd.DataFrame([{"id": 2**53 + 1, "label": "Échéance", "valid": True, "value": 1.234e-12, "missing": float("nan")}])
    assert records(frame) == [{"id": 2**53 + 1, "label": "Échéance", "valid": True, "value": 1.234e-12, "missing": None}]


def test_records_bounds_json_conversion_to_one_row(monkeypatch) -> None:
    encode = json.dumps
    encoded = []

    def bounded(value, **kwargs):
        assert isinstance(value, dict), "Do not encode and decode the whole record list"
        encoded.append(value)
        return encode(value, **kwargs)

    monkeypatch.setattr(view_models.json, "dumps", bounded)
    frame = pd.DataFrame([
        {"id": 2**53 + 1, "gamma": 1.23456789012345e-12, "missing": pd.NA,
         "clock": pd.Timestamp("2026-10-02T08:00:00.123456+02:00"),
         "nested": {1: ("Échéance", Decimal("0.01"), None), "native": np.int64(7)}},
        {"id": 2**53 + 2, "gamma": None, "missing": pd.NaT,
         "clock": pd.Timestamp("2026-10-02T06:01:00"), "nested": []},
    ], dtype=object)
    before = frame.copy(deep=True)

    assert records(frame) == [
        {"id": 2**53 + 1, "gamma": 1.23456789012345e-12, "missing": None,
         "clock": "2026-10-02T06:00:00.123Z",
         "nested": {"1": ["Échéance", "0.01", None], "native": "7"}},
        {"id": 2**53 + 2, "gamma": None, "missing": None,
         "clock": "2026-10-02T06:01:00.000Z", "nested": []},
    ]
    assert len(encoded) == 2  # Both rows contain nested values; scalar-only rows skip this pass.
    pd.testing.assert_frame_equal(frame, before)
    for invalid in (float("inf"), -float("inf"), {"nested": float("nan")}):
        with pytest.raises(ValueError):
            records(pd.DataFrame([{"value": invalid}]))


def test_contract_merge_fills_missing_values_without_overwriting_trade_fields() -> None:
    trades = pd.DataFrame(
        [{"exchange": "deribit", "instrument": "BTC-C", "mark": 12.0, "expiry": None}]
    )
    chain = pd.DataFrame(
        [{
            "exchange": "deribit", "instrument": "BTC-C", "mark": 11.0,
            "mark_usd": 715.0, "bid_usd": 700.0, "ask_usd": 730.0,
            "price_currency": "BTC", "expiry": "2026-08-30", "strike": 65_000,
        }]
    )

    result = merge_contract_fields(trades, chain).iloc[0]

    assert result["mark"] == 12.0
    assert result["expiry"] == "2026-08-30"
    assert result["strike"] == 65_000
    assert result["mark_usd"] == 715.0
    assert result["bid_usd"] == 700.0
    assert result["ask_usd"] == 730.0
    assert result["price_currency"] == "BTC"
    assert not any(column.endswith("_chain") for column in result.index)


@pytest.mark.parametrize("matched", [False, True])
def test_contract_merge_limits_wide_lookup_to_exact_trade_pairs(monkeypatch, matched) -> None:
    chain = pd.DataFrame([
        {"exchange": "other", "instrument": f"OTHER-{index}", "mark": 99., "expiry": "2026-12-01"}
        for index in range(2_000)
    ] + [
        {"exchange": " DERIBIT ", "instrument": " btc-c ", "mark": 11., "expiry": "2026-08-30"},
        {"exchange": "deribit", "instrument": "BTC-C", "mark": None, "expiry": "2026-09-30"},
        {"exchange": "okx", "instrument": "BTC-C", "mark": 7., "expiry": "2026-10-30"},
    ])
    trades = pd.DataFrame([
        {"exchange": "Deribit", "instrument": "BTC-C" if matched else "MISSING", "mark": 12., "expiry": None},
        {"exchange": "OKX", "instrument": " btc-c " if matched else "MISSING", "mark": None, "expiry": None},
        {"exchange": "missing", "instrument": "BTC-C", "mark": None, "expiry": None},
    ], index=[7, 4, 7])
    chain_before, trades_before = chain.copy(deep=True), trades.copy(deep=True)
    lookup_sizes = []
    deduplicate = pd.DataFrame.drop_duplicates

    def checked_lookup(frame, subset=None, *args, **kwargs):
        if subset == ["_contract_exchange_key", "_contract_instrument_key"]:
            lookup_sizes.append(len(frame))
        return deduplicate(frame, subset, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "drop_duplicates", checked_lookup)
    result = merge_contract_fields(trades, chain)
    assert result["exchange"].tolist() == trades["exchange"].tolist()
    assert result.iloc[0]["mark"] == 12.
    assert result.iloc[0]["expiry"] == "2026-09-30" if matched else pd.isna(result.iloc[0]["expiry"])
    assert result.iloc[1]["mark"] == 7. if matched else pd.isna(result.iloc[1]["mark"])
    assert pd.isna(result.iloc[2]["mark"]) and pd.isna(result.iloc[2]["expiry"])
    assert not any(column.startswith("_contract_") or column.endswith("_chain") for column in result)
    pd.testing.assert_frame_equal(chain, chain_before)
    pd.testing.assert_frame_equal(trades, trades_before)
    assert lookup_sizes == ([3] if matched else [0]), "Do not copy/deduplicate unrelated contract metadata"


def test_attach_trade_price_statistics_uses_factual_usd_prints() -> None:
    chain = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-15AUG26-65000-C"},
    ])
    trades = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-15AUG26-65000-C", "price": 0.01, "price_usd": 650.0, "timestamp": "2026-08-15T01:00:00Z"},
        {"exchange": "deribit", "instrument": "BTC-15AUG26-65000-C", "price": 0.02, "price_usd": 1300.0, "timestamp": "2026-08-15T01:01:00Z"},
    ])

    result = attach_trade_price_statistics(chain, trades).iloc[0]

    assert result["avg"] == 975.0
    assert result["high"] == 1300.0
    assert result["low"] == 650.0
    assert result["last_price"] == 1300.0
    assert result["print_count"] == 2


def test_canonical_meta_ready_shape_sources_and_completeness() -> None:
    meta = canonical_meta(
        state=DataState.LIVE,
        scope="RAW",
        observed_at="2026-08-10T12:00:00Z",
        generated_at="2026-08-10T12:00:01Z",
        sources=("deribit", "okx"),
        requested_sources=("deribit", "okx", "bybit"),
        source_failures=("bybit",),
        record_count=2,
        expected_count=4,
        complete=True,
    )

    assert meta["schema_version"] == 2
    assert meta["data_state"] == "READY"
    assert meta["freshness_ms"] == 1000
    assert meta["completeness"] == {
        "complete": True,
        "received": 2,
        "expected": 4,
        "ratio": 0.5,
        "scope": "RAW",
    }
    assert meta["sources"] == {
        "requested": ["deribit", "okx", "bybit"],
        "succeeded": ["deribit", "okx"],
        "failed": ["bybit"],
    }
    assert meta["missing_reasons"] == []


def test_canonical_meta_no_data_partial_synchronizing_and_explicit_stale() -> None:
    no_data = canonical_meta(
        state=DataState.LIVE,
        scope="RAW",
        observed_at="2026-08-10T12:00:00Z",
        generated_at="2026-08-10T12:00:01Z",
        sources=("deribit",),
        record_count=0,
        complete=True,
    )
    partial = canonical_meta(
        state=DataState.PARTIAL_HISTORY,
        scope="RAW",
        observed_at="2026-08-10T12:00:00Z",
        generated_at="2026-08-10T12:00:01Z",
        sources=("deribit",),
        record_count=0,
        complete=False,
        missing_reasons=("complete_flow_snapshot_pending",),
    )
    synchronizing = canonical_meta(
        state=DataState.SYNCHRONIZING,
        scope="RAW",
        observed_at=None,
        sources=(),
        record_count=0,
        complete=False,
    )
    stale = canonical_meta(
        state=DataState.STALE,
        scope="RAW",
        observed_at="2026-08-10T12:00:00Z",
        generated_at="2026-08-10T12:00:01Z",
        sources=("deribit",),
        record_count=1,
        complete=True,
    )

    assert no_data["data_state"] == "NO_DATA"
    assert no_data["completeness"]["expected"] is None
    assert no_data["completeness"]["ratio"] is None
    assert partial["data_state"] == "PARTIAL"
    assert partial["data_state"] != "READY"
    assert synchronizing["data_state"] == "SYNCHRONIZING"
    assert synchronizing["data_state"] != "READY"
    assert stale["data_state"] == "STALE"


def test_canonical_meta_freshness_does_not_imply_stale() -> None:
    meta = canonical_meta(
        state=DataState.LIVE,
        scope="RAW · LIVE FEED · LAST PRINT 3600s AGO",
        observed_at="2026-08-10T12:00:00Z",
        generated_at="2026-08-10T13:00:00Z",
        sources=("deribit",),
        record_count=1,
        complete=True,
    )

    assert meta["freshness_ms"] == 3_600_000
    assert meta["data_state"] == "READY"


def test_snapshot_metadata_keeps_legacy_fields_and_v2_sources() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([{"instrument": "BTC-C"}]),
        "RAW",
        ("deribit",),
        ("okx_timeout",),
        DataState.PARTIAL_HISTORY,
        "2026-08-10T12:00:00Z",
    )

    payload = snapshot_metadata(snapshot)

    assert payload["scope"] == "RAW"
    assert payload["venues"] == ["deribit"]
    assert payload["failures"] == ["okx_timeout"]
    assert payload["state"] == "PARTIAL_HISTORY"
    assert payload["updated_at"] == "2026-08-10T12:00:00Z"
    assert payload["meta"]["data_state"] == "STALE"
    assert payload["freshness"] == "STALE"
    assert payload["meta"]["sources"] == {
        "requested": None,
        "succeeded": ["deribit"],
        "failed": [],
    }


def test_snapshot_metadata_exposes_chain_completion_contract_without_false_completion() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([
            {
                "instrument": "BTC-C",
                "delta": None,
                "mark_iv": 42.5,
                "volume_underlying": None,
                "open_interest_underlying": 12.0,
                "oi_notional_usd": 780_000.0,
            },
        ]),
        "RAW",
        ("deribit",),
        ("okx_timeout",),
        DataState.PARTIAL_HISTORY,
        "2026-08-10T12:00:00Z",
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit", "okx"))

    assert payload["sync_state"] == "STALE"
    assert payload["observed_at"] == "2026-08-10T12:00:00.000Z"
    assert payload["source_count"] == 1
    assert payload["expected_source_count"] == 2
    assert payload["missing_reasons"] == ["okx_timeout", "stale_snapshot_retained"]
    assert payload["completeness"] == {
        "complete": False,
        "received": 1,
        "expected": None,
        "ratio": None,
        "scope": "RAW",
        "source_count": 1,
        "expected_source_count": 2,
        "sources_complete": False,
        "source_ratio": 0.5,
    }
    assert payload["field_units"]["volume_underlying"]["unit"] == "underlying"
    assert payload["field_units"]["premium_notional_usd"]["unit"] == "USD"
    assert payload["field_quality"]["delta"]["missing"] == 1
    assert payload["field_quality"]["iv"]["available"] == 1
    assert payload["field_quality"]["volume"]["missing_reasons"] == {"missing_volume": 1}
    assert payload["field_quality"]["open_interest"]["available"] == 1
    assert payload["field_quality"]["premium_notional"]["missing"] == 1
    assert payload["field_quality"]["oi_notional"]["available"] == 1
    assert payload["meta"]["sources"] == {
        "requested": ["deribit", "okx"],
        "succeeded": ["deribit"],
        "failed": ["okx"],
    }
    assert payload["meta"]["missing_reasons"] == ["okx_timeout", "stale_snapshot_retained"]


def test_snapshot_metadata_exposure_coverage_keeps_missing_inputs_null() -> None:
    observed_at = pd.Timestamp.now(tz="UTC").isoformat()
    snapshot = MarketSnapshot(
        pd.DataFrame([
            {
                "exchange": "deribit", "instrument": "BTC-C", "option_type": "C",
                "open_interest": 1.0, "contract_multiplier": 1.0,
                "mark_iv": 50.0, "underlying_price": 100.0, "strike": 100.0, "dte": 30.0,
            },
            {
                "exchange": "aevo", "instrument": "BTC-AEVO-C", "option_type": "C",
                "open_interest": None, "contract_multiplier": 1.0,
                "mark_iv": 50.0, "underlying_price": 100.0, "strike": 100.0, "dte": 30.0,
            },
            {
                "exchange": "okx", "instrument": "BTC-OKX-P", "option_type": "P",
                "open_interest": 1.0, "contract_multiplier": 0.1,
                "mark_iv": None, "underlying_price": 100.0, "strike": 100.0, "dte": 30.0,
            },
        ]),
        "RAW", ("deribit", "aevo", "okx"), (), DataState.LIVE, observed_at,
    )

    payload = market_chain_response(snapshot, requested_sources=("deribit", "aevo", "okx"))

    assert payload["records"][1]["open_interest"] is None
    assert payload["records"][2]["mark_iv"] is None
    assert payload["meta"]["exposure_coverage"] == {
        "total_rows": 3,
        "eligible_rows": 1,
        "contributor_venues": ["deribit"],
        "connected_venues": ["deribit", "aevo", "okx"],
        "excluded_by_venue": {"aevo": 1, "okx": 1},
        "missing_oi": 1,
        "missing_iv": 1,
        "missing_spot": 0,
        "missing_multiplier": 0,
    }


def test_snapshot_metadata_aggregate_coverage_requires_per_venue_input_provenance() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([{
            "exchange": "aggregated", "active_venues": "aevo,deribit", "instrument": "BTC-C",
            "option_type": "C", "oi_notional_usd": 100.0, "contract_multiplier": None,
            "mark_iv": 50.0, "underlying_price": 100.0, "strike": 100.0, "dte": 30.0,
            "oi_venues": "", "oi_notional_venues": "deribit", "mark_iv_venues": "aevo,deribit", "spot_venues": "aevo,deribit",
        }]),
        "AGGREGATED", ("aevo", "deribit"), (), DataState.LIVE, pd.Timestamp.now(tz="UTC").isoformat(),
    )

    coverage = market_chain_response(snapshot, requested_sources=("aevo", "deribit"))["meta"]["exposure_coverage"]

    assert coverage["eligible_rows"] == 1
    assert coverage["contributor_venues"] == ["deribit"]
    assert coverage["excluded_by_venue"] == {"aevo": 1}
    assert coverage["missing_multiplier"] == 1


def test_snapshot_metadata_live_sources_ready_with_unknown_record_completeness() -> None:
    observed_at = pd.Timestamp.now(tz="UTC").isoformat()
    snapshot = MarketSnapshot(
        pd.DataFrame([{
            "instrument": "BTC-C",
            "delta": 0.3,
            "mark_iv": 40.0,
            "volume_24h": 0.0,
            "open_interest": 12.0,
            "premium_notional_usd": 100.0,
            "oi_notional_usd": 780_000.0,
        }]),
        "RAW",
        ("deribit", "okx"),
        (),
        DataState.LIVE,
        observed_at,
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit", "okx"))

    assert payload["sync_state"] == "READY"
    assert payload["sources_complete"] is True
    assert payload["completeness"]["sources_complete"] is True
    assert payload["completeness"]["complete"] is None
    assert payload["meta"]["completeness"]["complete"] is None
    assert payload["meta"]["sources"]["failed"] == []


def test_snapshot_metadata_live_retained_snapshot_becomes_contract_stale() -> None:
    observed_at = (pd.Timestamp.now(tz="UTC") - timedelta(seconds=121)).isoformat()
    snapshot = MarketSnapshot(
        pd.DataFrame([{"instrument": "BTC-C", "delta": 0.3, "mark_iv": 40.0}]),
        "RAW",
        ("deribit",),
        (),
        DataState.LIVE,
        observed_at,
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit",))

    assert payload["state"] == "LIVE"
    assert payload["freshness"] == "DELAYED"
    assert payload["sync_state"] == "STALE"
    assert payload["meta"]["data_state"] == "STALE"
    assert payload["meta"]["completeness"]["received"] == 1
    assert payload["meta"]["data_state"] != "NO_DATA"
    assert payload["missing_reasons"] == ["stale_snapshot_retained"]
    assert payload["meta"]["missing_reasons"] == ["stale_snapshot_retained"]


def test_snapshot_metadata_invalid_live_timestamp_is_contract_stale() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([{"instrument": "BTC-C"}]),
        "RAW",
        ("deribit",),
        (),
        DataState.LIVE,
        "not-a-timestamp",
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit",))

    assert payload["state"] == "LIVE"
    assert payload["freshness"] == "CACHE_FALLBACK"
    assert payload["data_age_seconds"] is None
    assert payload["observed_at"] is None
    assert payload["sync_state"] == "STALE"
    assert payload["missing_reasons"] == ["stale_snapshot_retained"]


def test_snapshot_metadata_old_partial_history_becomes_stale() -> None:
    old_observed_at = (pd.Timestamp.now(tz="UTC") - timedelta(hours=1)).isoformat()
    cases = [(DataState.PARTIAL_HISTORY, "STALE"), (DataState.SYNCHRONIZING, "SYNCHRONIZING"), (DataState.FAILED, "ERROR")]

    for state, expected in cases:
        snapshot = MarketSnapshot(
            pd.DataFrame([{"instrument": "BTC-C"}]),
            "RAW",
            ("deribit",),
            ("source_refresh_pending",) if state is not DataState.FAILED else ("source_failed",),
            state,
            old_observed_at,
        )

        payload = snapshot_metadata(snapshot, requested_sources=("deribit",))

        assert payload["sync_state"] == expected
        assert ("stale_snapshot_retained" in payload["missing_reasons"]) is (state is DataState.PARTIAL_HISTORY)


def test_snapshot_metadata_ignores_unrequested_success_for_source_completeness() -> None:
    observed_at = pd.Timestamp.now(tz="UTC").isoformat()
    snapshot = MarketSnapshot(
        pd.DataFrame([{"instrument": "BTC-C"}]),
        "RAW",
        ("deribit", "bybit"),
        (),
        DataState.LIVE,
        observed_at,
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit", "okx"))

    assert payload["source_count"] == 1
    assert payload["expected_source_count"] == 2
    assert payload["sources_complete"] is False
    assert payload["sync_state"] == "PARTIAL"
    assert payload["completeness"]["source_ratio"] == 0.5
    assert payload["meta"]["sources"] == {
        "requested": ["deribit", "okx"],
        "succeeded": ["deribit", "bybit"],
        "failed": [],
    }


def test_snapshot_metadata_marks_refresh_failed_source_in_stale_fallback() -> None:
    observed_at = (pd.Timestamp.now(tz="UTC") - timedelta(seconds=121)).isoformat()
    snapshot = MarketSnapshot(
        pd.DataFrame([{"instrument": "BTC-C"}]),
        "RAW",
        ("deribit", "okx"),
        ("Okx: timeout",),
        DataState.LIVE,
        observed_at,
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit", "okx"))

    assert payload["source_count"] == 2
    assert payload["expected_source_count"] == 2
    assert payload["completeness"]["source_ratio"] == 1.0
    assert payload["sources_complete"] is False
    assert payload["sync_state"] == "STALE"
    assert payload["missing_reasons"] == ["Okx: timeout", "stale_snapshot_retained"]
    assert payload["meta"]["sources"] == {
        "requested": ["deribit", "okx"],
        "succeeded": ["deribit", "okx"],
        "failed": ["okx"],
    }


def test_field_quality_uses_domain_validity_and_separate_notional_classes() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([
            {
                "instrument": "BTC-C",
                "delta": 1.25,
                "mark_iv": 0.0,
                "volume_notional_usd": 10_000.0,
                "open_interest": -1.0,
                "premium_notional_usd": 10_000.0,
                "oi_notional_usd": -5.0,
            },
        ]),
        "RAW",
        ("deribit",),
        (),
        DataState.LIVE,
        "2026-08-10T12:00:00Z",
    )

    payload = snapshot_metadata(snapshot, requested_sources=("deribit",))

    assert payload["field_units"]["volume_24h"]["unit"] == "venue_native_quantity"
    assert "not comparable" in payload["field_units"]["volume_24h"]["basis"]
    assert payload["field_quality"]["delta"]["missing_reasons"] == {"missing_delta": 1}
    assert payload["field_quality"]["iv"]["missing_reasons"] == {"missing_iv": 1}
    assert payload["field_quality"]["volume"]["missing_reasons"] == {"missing_volume": 1}
    assert payload["field_quality"]["open_interest"]["missing_reasons"] == {"missing_open_interest": 1}
    assert payload["field_quality"]["premium_notional"]["available"] == 1
    assert payload["field_quality"]["oi_notional"]["missing_reasons"] == {"missing_oi_notional": 1}


def test_field_quality_does_not_report_unsupported_aevo_contract_fields_as_missing() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame([
            {
                "exchange": "aevo", "instrument": "BTC-AEVO-C",
                "delta": 0.5, "mark_iv": 50.0,
                "volume_24h": None, "open_interest": None,
            },
            {
                "exchange": "delta", "instrument": "BTC-DELTA-C",
                "delta": 0.5, "mark_iv": 50.0,
                "volume_24h": None, "open_interest": 1.0,
            },
        ]),
        "RAW", ("aevo", "delta"), (), DataState.LIVE,
        pd.Timestamp.now(tz="UTC").isoformat(),
    )

    quality = snapshot_metadata(snapshot, requested_sources=("aevo", "delta"))["field_quality"]

    assert quality["volume"]["missing"] == 1
    assert quality["volume"]["unsupported"] == 1
    assert quality["volume"]["unsupported_sources"] == ["aevo"]
    assert quality["open_interest"]["missing"] == 0
    assert quality["open_interest"]["unsupported"] == 1


def test_chain_empty_synchronizing_fallback_is_not_legacy_live() -> None:
    snapshot = MarketSnapshot(
        pd.DataFrame(),
        "RAW · SOURCE REFRESH PENDING",
        ("deribit",),
        ("source_refresh_pending",),
        DataState.SYNCHRONIZING,
        pd.Timestamp.now(tz="UTC").isoformat(),
    )

    payload = market_chain_response(snapshot)

    assert payload["freshness"] == "SYNCHRONIZING"
    assert payload["state"] == "SYNCHRONIZING"
    assert payload["meta"]["data_state"] == "SYNCHRONIZING"
    assert payload["records"] == []


def test_market_chain_response_uses_returned_frame_for_completion_quality() -> None:
    observed_at = pd.Timestamp.now(tz="UTC").isoformat()
    snapshot = MarketSnapshot(
        pd.DataFrame([
            {"instrument": "BTC-C", "delta": 0.25, "mark_iv": 41.0, "open_interest": 10.0},
            {"instrument": "BTC-P", "delta": 0.1, "mark_iv": 43.0, "open_interest": 11.0},
        ]),
        "AGGREGATED",
        ("deribit", "okx"),
        (),
        DataState.LIVE,
        observed_at,
    )
    returned = pd.DataFrame([
        {"instrument": "BTC-C", "delta": 0.25, "mark_iv": 41.0, "volume_notional_usd": 1_000.0},
    ])

    payload = market_chain_response(snapshot, returned, requested_sources=("deribit", "okx"))

    assert payload["sync_state"] == "READY"
    assert payload["source_count"] == 2
    assert payload["expected_source_count"] == 2
    assert payload["sources_complete"] is True
    assert payload["completeness"]["sources_complete"] is True
    assert payload["completeness"]["complete"] is None
    assert payload["completeness"]["received"] == 1
    assert payload["records"] == [{"instrument": "BTC-C", "delta": 0.25, "mark_iv": 41.0, "volume_notional_usd": 1000.0}]
    assert payload["field_quality"]["delta"]["total"] == 1
    assert payload["field_quality"]["volume"]["missing"] == 1
    assert payload["field_quality"]["premium_notional"]["available"] == 1


def test_chain_response_persists_backend_volatility_quant_and_vrp(monkeypatch) -> None:
    observed_at = "2026-09-08T12:00:00Z"
    chain = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-90-C", "underlying": "BTC", "expiry": "2026-08-30", "dte": 30.0, "strike": 90.0, "underlying_price": 100.0, "mark_iv": 50.0, "option_type": "C", "open_interest": 1.0, "volume_24h": 1.0},
        {"exchange": "deribit", "instrument": "BTC-100-C", "underlying": "BTC", "expiry": "2026-08-30", "dte": 30.0, "strike": 100.0, "underlying_price": 100.0, "mark_iv": 60.0, "option_type": "C", "open_interest": 1.0, "volume_24h": 1.0},
        {"exchange": "deribit", "instrument": "BTC-100-P", "underlying": "BTC", "expiry": "2026-08-30", "dte": 30.0, "strike": 100.0, "underlying_price": 100.0, "mark_iv": 62.0, "option_type": "P", "open_interest": 1.0, "volume_24h": 1.0},
        {"exchange": "deribit", "instrument": "BTC-110-P", "underlying": "BTC", "expiry": "2026-08-30", "dte": 30.0, "strike": 110.0, "underlying_price": 100.0, "mark_iv": 70.0, "option_type": "P", "open_interest": 1.0, "volume_24h": 1.0},
    ])
    chain["expiry"] = "2026-10-08"
    spot_history = pd.DataFrame({
        "timestamp": pd.date_range("2026-08-08T23:00:00Z", periods=31, freq="D"),
        "spot": [100.0 + index + (-1) ** index for index in range(31)],
    })
    snapshot = MarketSnapshot(chain, "RAW", ("deribit",), (), DataState.LIVE, observed_at)
    persisted: list[pd.DataFrame] = []

    daily_history = pd.DataFrame({
        "session_date": pd.date_range("2026-01-01", periods=251, freq="D").strftime("%Y-%m-%d"),
        "iv_atm": range(1, 252),
    })
    monkeypatch.setattr(view_models, "load_option_metric_history", lambda *_args, **kwargs: daily_history if kwargs.get("resolution") == "daily" else pd.DataFrame())
    monkeypatch.setattr(view_models, "persist_option_metric_snapshot", lambda *_args, **_kwargs: persisted.append(_args[1]))
    monkeypatch.setattr(view_models, "persist_option_surface_snapshot", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(view_models, "load_option_surface_history", lambda *_args, **_kwargs: [])

    payload = chain_response("BTC", snapshot, spot_history, pd.DataFrame(), requested_sources=("deribit",))

    expected_vrp = (payload["analytics"]["iv_atm"] / 100.0) ** 2 - (payload["analytics"]["realized_vol_30d"] / 100.0) ** 2
    assert payload["exposure_model"] == {
        "version": "BLACK_SCHOLES_SPOT_EXPOSURES_V1",
        "assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
        "gamma_flip_inputs": "RAW_COMPONENTS",
        "units": {
            "gex": "USD_DELTA_PER_1PCT_SPOT",
            "dex": "USD_DELTA",
            "vex": "USD_DELTA_PER_IV_POINT",
            "cex": "USD_DELTA_PER_CALENDAR_DAY",
        },
    }
    assert payload["volatility_quant"]["schema_version"] == 1
    assert payload["volatility_quant"]["methodology"]["variance_risk_premium"] == "(iv_atm/100)^2 - (realized_vol_30d/100)^2"
    assert payload["volatility_quant"]["methodology"]["variance_risk_premium_unit"] == "decimal_variance"
    assert payload["volatility_quant"]["variance_risk_premium_unit"] == "decimal_variance"
    assert payload["volatility_quant"]["term_structure"] == [{"expiry": "2026-10-08T08:00:00+00:00", "dte": 30 - 4 / 24, "iv": 61.0, "call_iv": 60.0, "put_iv": 62.0}]
    assert payload["volatility_quant"]["iv_distribution_moments"][0]["observation_count"] == 4
    assert payload["analytics"]["variance_risk_premium"] == expected_vrp
    assert payload["analytics"]["iv_rank"] is None
    assert payload["analytics"]["iv_rank_status"] == "WARMING"
    assert payload["analytics"]["iv_rank_sessions"] == 251.0
    assert payload["analytics"]["iv_rank_required_sessions"] == 252.0
    assert payload["metric_history"][-1]["variance_risk_premium"] == expected_vrp
    assert persisted[0].iloc[0]["variance_risk_premium"] == expected_vrp


def test_screener_delta_enrichment_labels_aggregated_observed_delta() -> None:
    frame = pd.DataFrame([{
        "exchange": "aggregated",
        "instrument": "BTC-AGG-C",
        "delta": 0.25,
    }])

    result, coverage = screener_delta_enrichment(frame, mode="AGGREGATED")

    assert result.iloc[0]["delta"] == 0.25
    assert result.iloc[0]["delta_source"] == "AGGREGATED_OBSERVED"
    assert coverage == {
        "scope": "returned_records",
        "total": 1,
        "observed": 1,
        "modeled": 0,
        "unavailable": 0,
        "ratio": 1.0,
        "missing_reasons": {},
    }


def test_screener_delta_enrichment_rejects_non_finite_and_out_of_range_source_delta() -> None:
    frame = pd.DataFrame([
        {"instrument": "BTC-INF-C", "delta": float("inf"), "option_type": "C"},
        {"instrument": "BTC-RANGE-P", "delta": -1.25, "option_type": "P"},
    ])

    result, coverage = screener_delta_enrichment(frame, mode="RAW")

    assert result["delta"].isna().all()
    assert result["delta_source"].tolist() == ["UNAVAILABLE", "UNAVAILABLE"]
    assert coverage["observed"] == 0
    assert coverage["modeled"] == 0
    assert coverage["unavailable"] == 2
    assert coverage["missing_reasons"] == {
        "missing_or_invalid_underlying_price": 2,
        "missing_or_invalid_strike": 2,
        "missing_or_invalid_dte": 2,
        "missing_or_invalid_mark_iv": 2,
    }
