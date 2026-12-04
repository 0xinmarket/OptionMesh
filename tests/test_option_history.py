from __future__ import annotations

import math

import pandas as pd
import pytest

from app.data import repository as repository_module
from app.services import option_history


def _chain() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "option_type": "C",
            "volume_underlying": 12.0,
            "mark_usd": 2_500.0,
            "open_interest_underlying": 100.0,
            "previous_open_interest_underlying": 80.0,
            "volume_notional_usd": 30_000.0,
        },
        {
            "option_type": "P",
            "volume_underlying": 8.0,
            "mark_usd": 3_000.0,
            "open_interest_underlying": 60.0,
            "previous_open_interest_underlying": 50.0,
            "volume_notional_usd": 24_000.0,
        },
    ])


def test_option_metric_row_keeps_units_and_direction_explicit() -> None:
    row = option_history.option_metric_row(
        "btc",
        _chain(),
        {"iv_atm": 52.5, "iv_rank": 75.0, "realized_vol_30d": 44.0},
        "2026-08-10T12:00:00Z",
    ).iloc[0]

    assert row["symbol"] == "BTC"
    assert row["call_volume"] == 12.0
    assert row["put_volume"] == 8.0
    assert row["total_open_interest"] == 160.0
    assert math.isclose(row["oi_change_pct"], (160.0 / 130.0 - 1.0) * 100.0)
    assert row["net_premium_proxy"] == 6_000.0
    assert row["total_premium_proxy"] == 54_000.0


def test_history_reductions_copy_only_consumed_fields(monkeypatch) -> None:
    chain = _chain().assign(
        exchange="aggregated", instrument=["BTC-C", "BTC-P"],
        active_venues="okx", volume_venues="okx", oi_underlying_venues="okx",
        unused_connector_payload="not needed by the metric or its provenance",
    )
    original = chain.copy(deep=True)
    reduce_sum = option_history._sum
    iterrows = pd.DataFrame.iterrows

    def measured_sum(frame, *names):
        assert "unused_connector_payload" not in frame
        assert "volume_notional_usd" not in frame
        return reduce_sum(frame, *names)

    def measured_rows(frame):
        assert "unused_connector_payload" not in frame
        assert "mark_usd" not in frame
        return iterrows(frame)

    monkeypatch.setattr(option_history, "_sum", measured_sum)
    monkeypatch.setattr(pd.DataFrame, "iterrows", measured_rows)
    row = option_history.option_metric_row("BTC", chain, {}, "2026-10-02T08:00:00Z").iloc[0]
    assert row.total_open_interest == 160.
    assert row.total_premium_proxy == 54_000.
    assert row.oi_observed_cells == row.oi_expected_cells == 2
    assert option_history.oi_volume_contributors(chain) == "C:okx|P:okx"
    pd.testing.assert_frame_equal(chain, original)


def test_history_scope_is_stable_and_separates_modes_and_venues() -> None:
    raw_a = option_history.history_scope_id("btc", "RAW", ["okx", "deribit"])
    raw_b = option_history.history_scope_id("BTC", "raw", ["deribit", "okx"])
    aggregated = option_history.history_scope_id("BTC", "AGGREGATED", ["deribit", "okx"])
    deribit_only = option_history.history_scope_id("BTC", "RAW", ["deribit"])
    assert raw_a == raw_b
    assert len({raw_a, aggregated, deribit_only}) == 3


def test_scoped_metric_row_carries_scope_identity() -> None:
    row = option_history.option_metric_row(
        "BTC", _chain(), {"iv_atm": 52.5}, "2026-08-10T12:00:00Z", scope_id="scope-a"
    ).iloc[0]
    assert row["scope_id"] == "scope-a"


def test_option_metric_row_persists_vi30_without_breaking_legacy_alias() -> None:
    row = option_history.option_metric_row(
        "BTC",
        _chain(),
        {"vi30": 61.25, "rv30": 48.5, "quality_state": "LIVE", "methodology_version": "VI30_MODEL_FREE_V1"},
        "2026-08-10T12:00:00Z",
    ).iloc[0]
    assert row["vi30"] == 61.25
    assert row["vix_style_30d"] == 61.25
    assert row["rv30"] == 48.5
    assert row["quality_state"] == "LIVE"


def test_option_metric_row_keeps_non_30d_index_out_of_legacy_aliases() -> None:
    row = option_history.option_metric_row(
        "BTC",
        _chain(),
        {
            "vi_target_days": 14,
            "vi_value": 57.25,
            "rv_target_days": 14,
            "rv_value": 42.0,
            "vi30": None,
            "rv30": None,
        },
        "2026-08-10T12:00:00Z",
    ).iloc[0]

    assert row["vi_target_days"] == 14
    assert row["vi_value"] == 57.25
    assert row["rv_value"] == 42.0
    assert pd.isna(row["vi30"])
    assert pd.isna(row["rv30"])


def test_option_metric_history_is_persisted_and_reduced_to_latest_utc_session(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    option_history._last_write.clear()
    option_history._last_persisted_timestamp.clear()
    first = option_history.option_metric_row("BTC", _chain(), {"iv_atm": 40.0}, "2026-08-09T08:00:00Z")
    second = option_history.option_metric_row("BTC", _chain(), {"iv_atm": 45.0}, "2026-08-09T20:00:00Z")
    third = option_history.option_metric_row("BTC", _chain(), {"iv_atm": 50.0}, "2026-08-10T08:00:00Z")

    repository = repository_module.MarketRepository()
    repository.write_frame("derived", "all", "option_metrics_btc", first)
    repository.write_frame("derived", "all", "option_metrics_btc", second)
    repository.write_frame("derived", "all", "option_metrics_btc", third)

    history = option_history.load_option_metric_history("BTC")

    assert history["session_date"].tolist() == ["2026-08-09", "2026-08-10"]
    assert history["iv_atm"].tolist() == [45.0, 50.0]

    snapshots = option_history.load_option_metric_history("BTC", resolution="snapshot")
    assert snapshots["iv_atm"].tolist() == [40.0, 45.0, 50.0]


def test_missing_open_interest_remains_missing_instead_of_zero() -> None:
    chain = pd.DataFrame([{"option_type": "C", "volume_underlying": 2.0}])

    row = option_history.option_metric_row("ETH", chain, {}, "2026-08-10T12:00:00Z").iloc[0]

    assert math.isnan(row["total_open_interest"])
    assert math.isnan(row["oi_change_pct"])


def test_history_never_substitutes_native_quantity_or_premium_units():
    chain = pd.DataFrame([
        {"exchange": "deribit", "instrument": f"BTC-{side}", "option_type": side,
         "open_interest": 10., "volume_24h": 3., "mark": .1,
         "open_interest_underlying": None, "volume_underlying": None, "mark_usd": None}
        for side in ("C", "P")
    ])
    for candidate in (chain, chain.drop(columns=["open_interest_underlying", "volume_underlying", "mark_usd"])):
        row = option_history.option_metric_row("BTC", candidate, {}, "2026-10-02T08:00:00Z").iloc[0]
        assert pd.isna(row.call_volume) and pd.isna(row.put_volume)
        assert pd.isna(row.total_open_interest) and pd.isna(row.total_premium_proxy)
        assert row.oi_observed_cells == row.volume_observed_cells == 0
        assert row.oi_expected_cells == row.volume_expected_cells == 2


@pytest.mark.parametrize("aggregated", [False, True])
def test_metric_coverage_does_not_materialize_full_rows(monkeypatch, aggregated):
    frame = pd.DataFrame({
        "instrument": ["C", "P", None],
        "exchange": ["aggregated"] * 3 if aggregated else ["okx", "delta", None],
        "active_venues": ["okx, delta", "okx", None],
        "oi_underlying_venues": ["okx", "okx", None],
        "volume_venues": ["okx, delta", None, None],
        "open_interest_underlying": [1., 0., float("inf")],
        "volume_underlying": [2., None, -1.],
        "unrelated_large_column": ["unused"] * 3,
    })
    def no_full_rows(*_args, **_kwargs):
        raise AssertionError("coverage needs only its own fields, not every chain column")
    monkeypatch.setattr(pd.DataFrame, "iterrows", no_full_rows)
    coverage = option_history.metric_coverage(frame)
    assert coverage["oi_observed_cells"] == 2
    assert coverage["oi_expected_cells"] == (4 if aggregated else 3)
    assert coverage["volume_observed_cells"] == (2 if aggregated else 1)
    assert coverage["contributing_venues"] == "delta,okx"


def test_history_rejects_nonfinite_or_negative_quantities():
    chain = _chain()
    chain.loc[0, ["open_interest_underlying", "volume_underlying"]] = float("inf")
    chain.loc[1, ["open_interest_underlying", "volume_underlying"]] = -1.
    row = option_history.option_metric_row("BTC", chain, {}, "2026-10-02T08:00:00Z").iloc[0]
    assert pd.isna(row.call_volume) and pd.isna(row.put_volume)
    assert pd.isna(row.total_open_interest) and pd.isna(row.total_premium_proxy)


def test_legacy_quantity_history_is_retained_but_not_verified(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    legacy = pd.DataFrame([{"timestamp": "2026-10-01T08:00:00Z", "metric_schema_version": 6,
                            "iv_atm": 40., "call_volume": 3., "total_open_interest": 20.}])
    repository.write_frame("derived", "all", "option_metrics_btc", legacy)
    history = option_history.load_option_metric_history("BTC", resolution="snapshot")
    assert history.iloc[0].iv_atm == 40.
    assert pd.isna(history.iloc[0].call_volume)
    assert pd.isna(history.iloc[0].total_open_interest)
    assert history.iloc[0].legacy_call_volume == 3.
    assert history.iloc[0].legacy_total_open_interest == 20.
    assert history.iloc[0].quantity_state == "UNVERIFIED"
    stored = repository.latest_frame("derived", "all", "option_metrics_btc")
    assert stored.iloc[0].call_volume == 3.
    assert "legacy_call_volume" not in stored
    monkeypatch.setattr(repository_module.MarketRepository, "read_recent_frames", lambda *_args, **_kwargs: [history.copy()])
    reloaded = option_history.load_option_metric_history("BTC", resolution="snapshot")
    assert reloaded.iloc[0].legacy_call_volume == 3.
    assert reloaded.iloc[0].legacy_total_open_interest == 20.
    assert pd.isna(reloaded.iloc[0].call_volume)


@pytest.mark.parametrize("version,state", [(7, "UNVERIFIED"), (float("inf"), "VERIFIED")])
def test_metric_reader_cannot_promote_unverified_quantity_provenance(monkeypatch, version, state):
    frame = pd.DataFrame([{"timestamp": "2026-10-01T08:00:00Z", "metric_schema_version": version,
                           "quantity_state": state, "iv_atm": 40., "call_volume": 3.}])
    monkeypatch.setattr(repository_module.MarketRepository, "read_recent_frames", lambda *_args, **_kwargs: [frame])
    result = option_history.load_option_metric_history("BTC", resolution="snapshot").iloc[0]
    assert result.quantity_state == "UNVERIFIED"
    assert pd.isna(result.call_volume) and result.legacy_call_volume == 3.
    assert result.iv_atm == 40.


def test_skipped_vi_observation_does_not_postpone_next_write(monkeypatch) -> None:
    clock = [0.0]
    stored = [pd.DataFrame({"timestamp": ["2026-09-27T00:00:00Z"], "vi_target_days": [30]})]
    class Repository:
        def latest_frame(self, *_args):
            return stored[-1]
        def write_frame(self, *_args):
            stored.append(_args[-1])
    monkeypatch.setattr(option_history, "MarketRepository", Repository)
    monkeypatch.setattr(option_history, "monotonic", lambda: clock[0])
    monkeypatch.setattr(option_history, "_last_write", {})
    monkeypatch.setattr(option_history, "_last_persisted_timestamp", {})
    for wall, timestamp in [(0, "00:04:59"), (1, "00:05:00"), (302, "00:05:00"), (303, "00:10:00")]:
        clock[0] = wall
        row = pd.DataFrame({"timestamp": [f"2026-09-27T{timestamp}Z"], "vi_target_days": [30]})
        option_history.persist_option_metric_snapshot("BTC", row, "vi", interval_seconds=300)
    assert len(stored) == 3
    assert stored[-1].iloc[0]["timestamp"] == "2026-09-27T00:10:00Z"


def test_failed_metric_write_can_retry_immediately(monkeypatch) -> None:
    writes = []
    class Repository:
        def latest_frame(self, *_args):
            return pd.DataFrame()
        def write_frame(self, *_args):
            writes.append(True)
            if len(writes) == 1:
                raise PermissionError("locked")
    monkeypatch.setattr(option_history, "MarketRepository", Repository)
    monkeypatch.setattr(option_history, "_last_write", {})
    monkeypatch.setattr(option_history, "_last_persisted_timestamp", {})
    row = pd.DataFrame({"timestamp": ["2026-09-27T00:05:00Z"]})
    import pytest
    with pytest.raises(PermissionError):
        option_history.persist_option_metric_snapshot("BTC", row)
    option_history.persist_option_metric_snapshot("BTC", row)
    assert len(writes) == 2


def test_surface_snapshots_are_persisted_server_side(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    option_history._last_surface_write.clear()
    option_history._last_surface_timestamp.clear()
    chain = pd.DataFrame([
        {"strike": 95.0, "dte": 7.0, "mark_iv": 51.0},
        {"strike": 100.0, "dte": 7.0, "mark_iv": 49.0},
        {"strike": 100.0, "dte": 30.0, "mark_iv": 47.0},
    ])
    snapshot = option_history.option_surface_snapshot("BTC", chain, "2026-08-10T12:00:00Z")
    option_history.persist_option_surface_snapshot("BTC", snapshot)

    history = option_history.load_option_surface_history("BTC")

    assert history[0]["timestamp"] == "2026-08-10T12:00:00Z"
    assert history[0]["observations"] == [[95.0, 7.0, 51.0], [100.0, 7.0, 49.0], [100.0, 30.0, 47.0]]


def test_surface_history_releases_each_consumed_frame_in_original_order(monkeypatch):
    import weakref
    references = []
    live_counts = []
    class Repository:
        def read_recent_frames(self, *_args, **_kwargs):
            frames = [pd.DataFrame({"timestamp": [f"2026-10-02T0{hour}:00:00Z"],
                "strike": [100.], "dte": [30.], "mark_iv": [40. + hour],
                "expiry": ["2026-11-01T08:00:00Z"], "underlying_price": [100.],
                "method": ["MARK_IV"], "generation_id": [f"g{hour}"]}) for hour in (2, 1, 0)]
            references.extend(weakref.ref(frame) for frame in frames)
            return frames
    iterrows = pd.DataFrame.itertuples
    def measured_rows(frame, *args, **kwargs):
        live_counts.append(sum(reference() is not None for reference in references))
        return iterrows(frame, *args, **kwargs)
    monkeypatch.setattr(option_history, "MarketRepository", Repository)
    monkeypatch.setattr(pd.DataFrame, "itertuples", measured_rows)
    history = option_history.load_option_surface_history("BTC")
    assert live_counts == [3, 2, 1]
    assert all(reference() is None for reference in references)
    assert [snapshot["generation_id"] for snapshot in history] == ["g0", "g1", "g2"]
    assert [snapshot["observations"] for snapshot in history] == [[[100., 30., 40. + hour]] for hour in (0, 1, 2)]


def test_oi_volume_snapshots_use_each_ticker_timestamp_and_skip_missing(monkeypatch) -> None:
    persisted: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        option_history,
        "persist_option_metric_snapshot",
        lambda symbol, row, scope_id=None: persisted.append((symbol, str(row.iloc[0]["timestamp"]), str(scope_id))),
    )
    frame = pd.DataFrame([
        {"underlying": "BTC", "timestamp": "2026-08-10T08:00:00Z", "option_type": "C", "volume_underlying": 1.0},
        {"underlying": "BTC", "timestamp": "2026-08-10T09:00:00Z", "option_type": "P", "volume_underlying": 2.0},
        {"underlying": "ETH", "timestamp": "2026-08-10T10:00:00Z", "option_type": "C", "volume_underlying": 3.0},
        {"underlying": "SOL", "timestamp": "invalid", "option_type": "C", "volume_underlying": 4.0},
    ])

    option_history.persist_oi_volume_snapshots(frame, mode="RAW", venues=["deribit"])

    assert [(symbol, timestamp) for symbol, timestamp, _scope in persisted] == [
        ("BTC", "2026-08-10 09:00:00+00:00"),
        ("ETH", "2026-08-10 10:00:00+00:00"),
    ]


def test_oi_volume_snapshots_mask_retained_volumes_without_losing_fresh_facts(monkeypatch) -> None:
    persisted: list[str] = []
    monkeypatch.setattr(option_history, "persist_option_metric_snapshot", lambda symbol, *_args, **_kwargs: persisted.append(symbol))
    frame = pd.DataFrame([
        {"underlying": "BTC", "timestamp": "2026-08-10T09:00:00Z", "option_type": "C", "volume_underlying": 1.0, "is_stale": False},
        {"underlying": "BTC", "timestamp": "2026-08-10T08:00:00Z", "option_type": "P", "volume_underlying": 2.0, "is_stale": True},
        {"underlying": "ETH", "timestamp": "2026-08-10T09:00:00Z", "option_type": "C", "volume_underlying": 3.0, "is_stale": False},
    ])

    option_history.persist_oi_volume_snapshots(frame, mode="RAW", venues=["deribit"])
    option_history.persist_oi_volume_snapshots(
        pd.DataFrame([{"underlying": "BTC", "timestamp": "2026-08-10T09:00:00Z", "option_type": "C", "volume_underlying": 1.0, "stale_row_count": 1}]),
        mode="AGGREGATED", venues=["deribit"],
    )

    assert persisted == ["BTC", "ETH"]


def test_oi_volume_cooldown_precedes_reduction_without_postponing_retry(monkeypatch) -> None:
    frame = _chain().assign(exchange="okx", instrument=["BTC-C", "BTC-P"],
                            underlying="BTC", timestamp="2026-10-02T08:00:00Z")
    scope = option_history.history_scope_id("BTC", "RAW", ["okx"],
                                           methodology=option_history.OI_VOLUME_METHODOLOGY_VERSION)
    key = f"BTC:{scope}:30.000000"
    writes = []
    reduced = []
    reduce_row = option_history.option_metric_row

    def measured_row(*args, **kwargs):
        assert option_history.monotonic() == 2_000.
        reduced.append(args[0])
        return reduce_row(*args, **kwargs)

    monkeypatch.setattr(option_history, "_last_write", {key: 999.})
    monkeypatch.setattr(option_history, "monotonic", lambda: 1_000.)
    monkeypatch.setattr(option_history, "option_metric_row", measured_row)
    monkeypatch.setattr(option_history, "persist_option_metric_snapshot", lambda symbol, *_args, **_kwargs: writes.append(symbol))
    option_history.persist_oi_volume_snapshots(frame, mode="RAW", venues=["okx"])
    assert not reduced and not writes
    monkeypatch.setattr(option_history, "monotonic", lambda: 2_000.)
    option_history.persist_oi_volume_snapshots(frame, mode="RAW", venues=["okx"])
    option_history.persist_oi_volume_snapshots(frame, mode="RAW", venues=["okx"])
    assert writes == reduced == ["BTC", "BTC"]
    assert option_history._last_write == {key: 999.}


def test_oi_volume_contributors_follow_actual_volume_sources() -> None:
    raw = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-C1", "option_type": "C", "volume_underlying": 2.0},
        {"exchange": "okx", "instrument": "BTC-C2", "option_type": "C", "volume_underlying": None},
        {"exchange": "okx", "instrument": "BTC-P1", "option_type": "P", "volume_underlying": 1.0},
    ])
    aggregated = pd.DataFrame([
        {"exchange": "aggregated", "instrument": "BTC-C1", "option_type": "C", "active_venues": "okx,deribit", "volume_venues": "okx,deribit", "volume_underlying": 2.0},
        {"exchange": "aggregated", "instrument": "BTC-P1", "option_type": "P", "active_venues": "deribit", "volume_venues": "deribit", "volume_underlying": 1.0},
    ])

    raw_scope = option_history.oi_volume_contributors(raw)
    assert raw_scope is not None and raw_scope.startswith("C:deribit|P:okx|M:")
    assert raw_scope == option_history.oi_volume_contributors(raw.iloc[::-1])
    changed = raw.copy()
    changed.loc[1, "instrument"] = "BTC-C3"
    assert option_history.oi_volume_contributors(changed) != raw_scope
    assert option_history.oi_volume_contributors(aggregated) == "C:deribit,okx|P:deribit"
    partial = aggregated.copy()
    partial.loc[0, "active_venues"] = "aevo,deribit,okx"
    partial_scope = option_history.oi_volume_contributors(partial)
    assert partial_scope is not None and partial_scope.startswith("C:deribit,okx|P:deribit|M:")
    partial.loc[0, "instrument"] = "BTC-C2"
    assert option_history.oi_volume_contributors(partial) != partial_scope


def test_historical_oi_change_requires_identical_raw_or_aggregated_coverage() -> None:
    venues = ["deribit", "okx", "bybit", "binance", "gate", "delta", "derive", "aevo", "paradex"]
    raw = pd.DataFrame([
        {"exchange": venue, "instrument": f"BTC-{venue}-{side}", "option_type": side, "open_interest": 10.0, "volume_24h": 1.0,
         "open_interest_underlying": 10.0, "volume_underlying": 1.0}
        for venue in venues for side in ("C", "P")
    ])
    first = option_history.option_metric_row("BTC", raw, {}, "2026-09-24T10:00:00Z", scope_id="raw")
    second = option_history.option_metric_row("BTC", raw.assign(open_interest=11.0, open_interest_underlying=11.0), {}, "2026-09-24T10:15:00Z", scope_id="raw")
    changed = option_history.option_metric_row("BTC", raw.iloc[:-1], {}, "2026-09-24T10:30:00Z", scope_id="raw")
    result = option_history.attach_comparable_oi_changes(pd.concat([first, second, changed], ignore_index=True))

    assert first.iloc[0]["contributing_venue_count"] == 9
    assert result["oi_comparison_state"].tolist() == ["BASELINE", "COMPARABLE", "COVERAGE_CHANGED"]
    assert math.isclose(result.iloc[1]["historical_oi_change_pct"], 10.0)
    assert math.isnan(result.iloc[2]["historical_oi_change_pct"])

    joined = ",".join(venues)
    aggregated = pd.DataFrame([
        {"exchange": "aggregated", "instrument": "BTC-C", "option_type": "C", "active_venues": joined, "oi_venues": joined, "volume_venues": joined, "open_interest": 90.0, "volume_24h": 9.0,
         "open_interest_underlying": 90.0, "oi_underlying_venues": joined, "volume_underlying": 9.0},
        {"exchange": "aggregated", "instrument": "BTC-P", "option_type": "P", "active_venues": joined, "oi_venues": joined, "volume_venues": joined, "open_interest": 90.0, "volume_24h": 9.0,
         "open_interest_underlying": 90.0, "oi_underlying_venues": joined, "volume_underlying": 9.0},
    ])
    aggregate_row = option_history.option_metric_row("BTC", aggregated, {}, "2026-09-24T10:00:00Z", scope_id="aggregated").iloc[0]
    assert aggregate_row["contributing_venue_count"] == 9
    assert aggregate_row["oi_observed_cells"] == aggregate_row["oi_expected_cells"] == 18
    assert aggregate_row["oi_signature"] != first.iloc[0]["oi_signature"]


def test_historical_oi_change_starts_baseline_after_unsigned_history() -> None:
    history = pd.DataFrame([
        {"timestamp": "2026-09-24T09:45:00Z", "total_open_interest": 9.0},
        {"timestamp": "2026-09-24T10:00:00Z", "total_open_interest": 10.0, "oi_signature": "signed"},
        {"timestamp": "2026-09-24T10:15:00Z", "total_open_interest": 11.0, "oi_signature": "signed"},
    ])

    result = option_history.attach_comparable_oi_changes(history)

    assert result["oi_comparison_state"].tolist() == ["UNVERIFIED", "BASELINE", "COMPARABLE"]
    assert math.isclose(result.loc[2, "historical_oi_change_pct"], 10.0)


def test_oi_change_does_not_compare_verified_units_to_legacy_same_signature():
    history = pd.DataFrame([
        {"timestamp": "2026-10-01T08:00:00Z", "quantity_state": "UNVERIFIED", "total_open_interest": 100., "oi_signature": "cohort"},
        {"timestamp": "2026-10-01T08:15:00Z", "quantity_state": "VERIFIED", "total_open_interest": 10., "oi_signature": "cohort"},
        {"timestamp": "2026-10-01T08:30:00Z", "quantity_state": "VERIFIED", "total_open_interest": 11., "oi_signature": "cohort"},
    ])
    result = option_history.attach_comparable_oi_changes(history)
    assert result.oi_comparison_state.tolist() == ["UNVERIFIED", "BASELINE", "COMPARABLE"]
    assert pd.isna(result.iloc[1].historical_oi_change_pct)
    assert result.iloc[2].historical_oi_change_pct == pytest.approx(10.)
