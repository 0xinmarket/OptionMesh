import numpy as np
import pandas as pd
import pytest

from app.services.volatility import market_risk_summary
from app.services.volatility_history import daily_rv_history, rebuild_metric_history, rolling_statistics, history_payload, _write_confirmed, StorageLimit
from app.services.volatility_history import reconcile_observations, input_fingerprint


def test_stopping_history_does_not_schedule_replay_or_recording(monkeypatch):
    import app.services.volatility_history as module
    from types import SimpleNamespace
    monkeypatch.setattr(module, "CONNECTORS", SimpleNamespace(stopping=True), raising=False)
    monkeypatch.setattr(module, "MarketRepository", lambda: pytest.fail("New history read after stop"))
    monkeypatch.setattr(module, "_executor", SimpleNamespace(submit=lambda *_: pytest.fail("New history job after stop")))
    monkeypatch.setattr(module, "_running", set())
    monkeypatch.setattr(module, "_active_scopes", {})
    module.schedule_history({"symbol": "BTC", "history_scope_id": "scope", "updated_at": "2026-09-30T01:00Z"})
    module.record_collected_history(pd.DataFrame({"underlying": ["BTC"]}), "g", [], lambda: None)
    assert not module._running and not module._active_scopes


def test_history_scheduler_never_reads_disk_on_the_request_thread(monkeypatch):
    import app.services.volatility_history as module
    from types import SimpleNamespace
    jobs = []
    monkeypatch.setattr(module, "CONNECTORS", SimpleNamespace(stopping=False))
    monkeypatch.setattr(module, "_running", set())
    monkeypatch.setattr(module, "_last_started", {})
    monkeypatch.setattr(module, "_active_scopes", {})
    monkeypatch.setattr(module, "MarketRepository", lambda: pytest.fail("History progress read in HTTP thread"))
    monkeypatch.setattr(module, "_submit", lambda *args: jobs.append(args) or True)
    payload = {"symbol": "BTC", "history_scope_id": "scope", "updated_at": "2026-10-19T12:00Z"}
    module.schedule_history(payload)
    module.schedule_history(payload)
    assert len(jobs) == 1


def test_history_recording_finishes_current_write_but_does_not_start_next_scope(monkeypatch):
    import app.services.volatility_history as module
    from types import SimpleNamespace
    registry, writes = SimpleNamespace(stopping=False), []
    monkeypatch.setattr(module, "CONNECTORS", registry)
    monkeypatch.setattr(module, "_active_scopes", {})
    monkeypatch.setattr(module, "_record_pending", False)
    jobs = []
    monkeypatch.setattr(module, "_submit", lambda function: jobs.append(function) or True)
    monkeypatch.setattr(module, "MarketRepository", lambda: SimpleNamespace(latest_frame=lambda *_: pd.DataFrame()))
    monkeypatch.setattr(module, "volatility_maturity_frame", lambda frame, _: frame)
    monkeypatch.setattr(module, "calculate_exposures", lambda frame: frame)
    monkeypatch.setattr(module, "atm_iv", lambda _: 40.)
    monkeypatch.setattr(module, "put_call_skew_details", lambda _: (2., "25DELTA"))
    monkeypatch.setattr(module, "option_metric_row", lambda *_a, **_k: pd.DataFrame([{"iv_atm": 40.}]))
    monkeypatch.setattr(module, "input_fingerprint", lambda _: "verified")
    monkeypatch.setattr(module, "schedule_history", lambda *_: None)
    def persist(*args):
        writes.append(args)
        registry.stopping = True
    monkeypatch.setattr(module, "persist_option_metric_snapshot", persist)
    frame = pd.DataFrame([{"underlying": "BTC", "exchange": "okx", "timestamp": "2026-10-19T08:00:00Z"}])
    module.record_collected_history(frame, "g", ["okx"], lambda: None)
    jobs[0]()
    assert len(writes) == 1 and not module._record_pending


def test_history_stop_checkpoints_complete_file_and_resumes_without_replacing_valid_history(monkeypatch):
    import app.services.volatility_history as module
    from types import SimpleNamespace
    registry = SimpleNamespace(stopping=False)
    monkeypatch.setattr(module, "CONNECTORS", registry, raising=False)
    monkeypatch.setattr(module, "_published", lambda: pytest.fail("No history publication while stopping"))
    dataset = module._dataset("BTC", "stop_resume")
    original = pd.DataFrame([{"timestamp": pd.Timestamp("2026-09-30T00:01Z"), "scope_id": "stop_resume",
                              "iv_method": "MARK_IV", "iv_atm": 40., "input_fingerprint": "old"}])
    saved, reads = {dataset: original.copy()}, []

    class Archive:
        def __init__(self, name): self.name = name
        def stat(self): return SimpleNamespace(st_size=1, st_mtime_ns=2)
        def __str__(self): return self.name
        def __lt__(self, other): return self.name < other.name

    first, second = Archive("a.parquet"), Archive("b.parquet")
    class Manifest:
        def files(self, _layer, _venue, name):
            return [first, second] if name.startswith("option_metrics_") else []
    class Repo:
        manifest = Manifest()
        def _cache_size_bytes(self): return 0
        def latest_frame(self, _layer, _venue, name): return saved.get(name, pd.DataFrame()).copy()
        def write_frame(self, _layer, _venue, name, frame): saved[name] = frame.copy()

    interrupt = True
    def read(path):
        reads.append(str(path))
        if interrupt and path is first: registry.stopping = True
        return pd.DataFrame([{"timestamp": pd.Timestamp("2026-09-30T00:16Z" if path is first else "2026-09-30T00:31Z"),
                              "scope_id": "stop_resume", "iv_method": "MARK_IV",
                              "metric_schema_version": module.METRIC_SCHEMA_VERSION,
                              "iv_atm": 41. if path is first else 42., "input_fingerprint": str(path)}])
    monkeypatch.setattr(module, "MarketRepository", Repo)
    monkeypatch.setattr(module.pd, "read_parquet", read)
    payload = {"symbol": "BTC", "scope": "RAW", "history_scope_id": "stop_resume",
               "updated_at": "2026-09-30T01:00Z", "metric_history": []}
    module._replay(payload, "isolated")
    pd.testing.assert_frame_equal(saved[dataset], original)
    assert reads == ["a.parquet"]
    assert saved[dataset + "_candidate"].iv_atm.tolist() == [40., 41.]
    assert saved[dataset + "_journal"].file.tolist() == ["a.parquet"]
    assert saved[dataset + "_progress"].iloc[-1].state == "PAUSED"
    interrupt, registry.stopping = False, False
    published = []
    monkeypatch.setattr(module, "_published", lambda: published.append(True))
    module._replay(payload, "isolated")
    assert reads == ["a.parquet", "b.parquet"]
    assert saved[dataset].iv_atm.tolist() == [40., 41., 42.]
    assert saved[dataset + "_progress"].iloc[-1].state == "READY"
    assert published == [True]


def test_history_wait_tracks_actual_jobs_without_shutting_down_executor(monkeypatch):
    import app.services.volatility_history as module
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    entered, release, persisted = Event(), Event(), Event()
    monkeypatch.setattr(module, "_pending", set(), raising=False)
    def record():
        entered.set()
        assert release.wait(2)
        persisted.set()
    with ThreadPoolExecutor(max_workers=1) as executor:
        monkeypatch.setattr(module, "_executor", executor)
        try:
            module._submit(record)
            assert entered.wait(2)
            with pytest.raises(TimeoutError, match="Volatility history"):
                module.wait_for_history_replays(.001)
        finally:
            release.set()
        module.wait_for_history_replays(2)
        assert persisted.is_set()
        assert executor.submit(lambda: "still usable").result() == "still usable"
    assert not module._pending


def test_history_stop_inside_quote_archive_never_journals_unprocessed_groups(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from types import SimpleNamespace
    registry = SimpleNamespace(stopping=False)
    monkeypatch.setattr(module, "CONNECTORS", registry)
    monkeypatch.setattr(module, "_published", None)
    dataset = module._dataset("BTC", "quote_stop")
    original = pd.DataFrame([{"timestamp": pd.Timestamp("2026-09-30T00:01Z"), "scope_id": "quote_stop",
                              "iv_method": "MARK_IV", "iv_atm": 40., "input_fingerprint": "old"}])
    saved = {dataset: original.copy()}
    archive = tmp_path / "quote.parquet"
    pd.DataFrame([{"timestamp": pd.Timestamp(stamp), "underlying": "BTC", "exchange": "okx",
                   "normalization_revision": 2, "mark_iv": iv, "expiry": "2026-10-30",
                   "instrument": "BTC-100-C", "strike": 100., "option_type": "C", "underlying_price": 100.}
                  for stamp, iv in (("2026-09-30T00:16Z", 41.), ("2026-09-30T00:31Z", 42.))]).to_parquet(archive)
    class Manifest:
        def files(self, _layer, _venue, name): return [archive] if name == "market_option_chain_raw" else []
    class Repo:
        manifest = Manifest()
        def _cache_size_bytes(self): return 0
        def latest_frame(self, _layer, _venue, name): return saved.get(name, pd.DataFrame()).copy()
        def write_frame(self, _layer, _venue, name, frame): saved[name] = frame.copy()
    def interrupted(group):
        registry.stopping = True
        return group
    monkeypatch.setattr(module, "MarketRepository", Repo)
    monkeypatch.setattr(module, "calculate_exposures", interrupted)
    monkeypatch.setattr(module, "atm_iv", lambda group: float(group.mark_iv.iloc[0]))
    monkeypatch.setattr(module, "put_call_skew_details", lambda _group: (2., "MATCHED_25_DELTA"))
    payload = {"symbol": "BTC", "scope": "RAW", "history_scope_id": "quote_stop", "venues": ["okx"],
               "updated_at": "2026-09-30T01:00Z", "metric_history": []}
    module._replay(payload, "isolated")
    pd.testing.assert_frame_equal(saved[dataset], original)
    assert saved[dataset + "_candidate"].iv_atm.tolist() == [40., 41.]
    assert saved.get(dataset + "_journal", pd.DataFrame()).empty
    registry.stopping = False
    monkeypatch.setattr(module, "calculate_exposures", lambda group: group)
    module._replay(payload, "isolated")
    assert saved[dataset].iv_atm.tolist() == [40., 41., 42.]
    assert saved[dataset + "_journal"].file.tolist() == [str(archive)]
    assert saved[dataset + "_progress"].iloc[-1].state == "READY"


def test_proven_copies_distinct_events_and_ambiguous_ms_us_observations():
    rows = [
        {"timestamp": "2026-09-30T12:01:00.123Z", "scope_id": "s", "iv_atm": 40., "input_fingerprint": "same"},
        {"timestamp": "2026-09-30T12:01:00.123456Z", "scope_id": "s", "iv_atm": 40., "input_fingerprint": "same"},
        {"timestamp": "2026-09-30T12:16:00.123Z", "scope_id": "s", "iv_atm": 41., "generation_id": "a"},
        {"timestamp": "2026-09-30T12:16:00.123456Z", "scope_id": "s", "iv_atm": 42., "generation_id": "b"},
        {"timestamp": "2026-09-30T12:31:00.123Z", "scope_id": "s", "iv_atm": 43.},
        {"timestamp": "2026-09-30T12:31:00.123456Z", "scope_id": "s", "iv_atm": 43.}]
    result, excluded, counts = reconcile_observations(pd.DataFrame(rows), "2026-09-30T13:00Z")
    assert result.iv_atm.tolist() == [40., 42.]
    assert result.timestamp.iloc[0].microsecond == 123456
    assert counts == {"rows": 6, "unique_observations": 3, "covered_slots": 2, "excluded_rows": 2}
    assert excluded.exclusion_reason.eq("AMBIGUOUS_OBSERVATION_IDENTITY").all()


def test_provisional_slot_does_not_promote_a_rolling_window():
    stamps = pd.date_range("2026-09-30", periods=20, freq="15min", tz="UTC")
    facts = pd.DataFrame({"timestamp": stamps, "iv_atm": np.arange(20) + 30., "generation_id": [f"g{i}" for i in range(20)]})
    provisional, _, _ = reconcile_observations(facts, stamps[-1] + pd.Timedelta(minutes=1))
    result, windows = rolling_statistics(provisional)
    assert pd.isna(result.vol_of_vol.iloc[-1]) and windows["vol_of_vol"]["observations"] == 19
    closed, _, _ = reconcile_observations(facts, stamps[-1] + pd.Timedelta(minutes=15))
    assert rolling_statistics(closed)[1]["vol_of_vol"]["state"] == "AVAILABLE"


def test_unidentified_copy_cannot_discard_a_proven_observation():
    facts = pd.DataFrame([
        {"timestamp": "2026-09-30T12:01:00.123Z", "scope_id": "s", "iv_atm": 40., "input_fingerprint": "verified"},
        {"timestamp": "2026-09-30T12:01:00.123456Z", "scope_id": "s", "iv_atm": 99.},
    ])
    result, excluded, counts = reconcile_observations(facts, "2026-09-30T13:00Z")
    assert result.iv_atm.tolist() == [40.]
    assert result.input_fingerprint.tolist() == ["verified"]
    assert excluded.iv_atm.tolist() == [99.]
    assert counts["excluded_rows"] == 1


def test_input_identity_is_order_invariant_and_changes_with_quotes():
    facts = pd.DataFrame({"exchange": ["bybit", "delta"], "instrument": ["a", "b"], "mark_iv": [40., 41.], "timestamp": pd.to_datetime(["2026-09-30T12:00Z"] * 2, utc=True)})
    assert input_fingerprint(facts) == input_fingerprint(facts.iloc[::-1])
    assert input_fingerprint(facts) != input_fingerprint(facts.assign(mark_iv=42.))


def test_conflicting_proven_input_is_excluded_not_silently_overwritten():
    facts = pd.DataFrame({"timestamp": pd.date_range("2026-09-30", periods=2, freq="1min", tz="UTC"), "iv_atm": [40., 42.], "input_fingerprint": "same"})
    result, excluded, counts = reconcile_observations(facts, "2026-09-30T01:00Z")
    assert result.empty and len(excluded) == 2 and counts["excluded_rows"] == 2


def test_later_copy_cannot_rehabilitate_conflicting_input_identity():
    facts = pd.DataFrame({
        "timestamp": pd.date_range("2026-09-30", periods=3, freq="1min", tz="UTC"),
        "iv_atm": [40., 42., 40.], "input_fingerprint": "same", "exclusion_reason": None,
    })
    result, excluded, counts = reconcile_observations(facts, "2026-09-30T01:00Z")
    assert result.empty
    assert counts["excluded_rows"] == 3
    assert excluded.exclusion_reason.eq("CONFLICTING_INPUT_IDENTITY").all()


@pytest.mark.parametrize("suffix", ["", "_v3", "_v4"])
def test_failed_migration_keeps_legacy_and_retry_publishes_a_separate_version(monkeypatch, suffix):
    import app.services.volatility_history as module
    from types import SimpleNamespace
    legacy = "volatility_history_module_btc_migration" + suffix
    # This scenario migrates a documented observation; unknown methods have
    # their own quarantine test and must not be invented during restoration.
    original = pd.DataFrame({"timestamp": pd.to_datetime(["2026-09-30T00:01Z"], utc=True), "scope_id": "migration", "iv_method": "MARK_IV", "iv_atm": [40.], "skew": [2.], "skew_method": "MATCHED_25_DELTA"})
    saved = {legacy: original.copy()}
    if suffix in {"_v3", "_v4"}:
        rejected = pd.DataFrame([
            {"timestamp": "2026-09-30T00:16:00Z", "scope_id": "migration", "iv_method": "MARK_IV", "iv_atm": 41., "input_fingerprint": "documented", "exclusion_reason": "AMBIGUOUS_OBSERVATION_IDENTITY"},
            {"timestamp": "2026-09-30T00:16:00.000001Z", "scope_id": "migration", "iv_method": "MARK_IV", "iv_atm": 99., "exclusion_reason": "AMBIGUOUS_OBSERVATION_IDENTITY"},
        ])
        saved[legacy + "_excluded"] = rejected.copy()
        saved[legacy + "_journal"] = pd.DataFrame([{"file": "verified.parquet", "fingerprint": f"VOLATILITY_HISTORY_UTC_SLOTS_{suffix[1:].upper()}:1:2"}])
    fail = True
    class Archive:
        def stat(self): return SimpleNamespace(st_size=1, st_mtime_ns=2)
        def __str__(self): return "verified.parquet"
    class Manifest:
        def files(self, *args): return [Archive()] if suffix in {"_v3", "_v4"} and args[-1] == "market_option_chain_raw" else []
    class Repo:
        manifest = Manifest()
        def _cache_size_bytes(self): return 0
        def latest_frame(self, layer, exchange, dataset): return saved.get(dataset, pd.DataFrame()).copy()
        def write_frame(self, layer, exchange, dataset, frame):
            if fail and dataset == module._dataset("BTC", "migration"):
                raise OSError("interrupted publication")
            saved[dataset] = frame.copy()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    monkeypatch.setattr(module, "_published", None)
    payload = {"symbol": "BTC", "scope": "RAW", "history_scope_id": "migration", "updated_at": "2026-09-30T01:00Z", "metric_history": []}
    module._replay(payload, "test")
    pd.testing.assert_frame_equal(saved[legacy], original)
    assert saved[module._dataset("BTC", "migration") + "_progress"].iloc[-1].state == "FAILED"
    fail = False
    module._replay(payload, "test")
    assert saved[module._dataset("BTC", "migration")].iv_atm.tolist() == ([40., 41.] if suffix in {"_v3", "_v4"} else [40.])
    pd.testing.assert_frame_equal(saved[legacy], original)
    if suffix in {"_v3", "_v4"}:
        pd.testing.assert_frame_equal(saved[legacy + "_excluded"], rejected)
        journal = saved[module._dataset("BTC", "migration") + "_journal"]
        assert journal.iloc[0].fingerprint == module.METHOD + ":1:2"


def prices(days=398):
    index = np.arange(days)
    return pd.DataFrame({"timestamp": pd.date_range("2025-08-30", periods=days, tz="UTC"),
                         "spot": 100 * np.exp(.0001 * index + .02 * np.sin(index))})


def test_daily_rv_is_independent_and_identical_to_snapshot_formula():
    candles = prices()
    as_of = candles.timestamp.max() + pd.Timedelta(days=1, hours=7)
    history = daily_rv_history(candles, as_of)
    assert history.realized_vol_30d.notna().sum() == 368
    assert history.iloc[-1].realized_vol_30d == pytest.approx(market_risk_summary(candles, as_of=as_of)["realized_vol_30d"])
    prefix = daily_rv_history(candles, as_of - pd.Timedelta(days=90))
    assert history.loc[history.timestamp.le(prefix.timestamp.max()), "realized_vol_30d"].tolist() == pytest.approx(prefix.realized_vol_30d.tolist(), nan_ok=True)


def test_missing_day_invalidates_thirty_returns_without_interpolation():
    candles = prices(90).drop(index=45)
    history = daily_rv_history(candles, candles.timestamp.max() + pd.Timedelta(days=1))
    assert history.loc[history.timestamp.between("2025-10-15", "2025-11-13"), "realized_vol_30d"].isna().all()


def test_vrp_uses_closed_prices_at_iv_checkpoint_and_never_old_vrp():
    candles = prices(100)
    stamp = candles.timestamp.max() + pd.Timedelta(hours=10)
    metrics = pd.DataFrame([{"timestamp": stamp, "iv_atm": 40, "skew": 2, "skew_method": "MATCHED_25_DELTA", "variance_risk_premium": 999}])
    rebuilt = rebuild_metric_history(metrics, candles, stamp)
    rv = market_risk_summary(candles, as_of=stamp)["realized_vol_30d"]
    assert rebuilt.iloc[0].realized_vol_30d == pytest.approx(rv)
    assert rebuilt.iloc[0].variance_risk_premium == pytest.approx(.4 ** 2 - (rv / 100) ** 2)
    assert pd.isna(rebuilt.iloc[0].iv_rank)


def test_rank_never_uses_future_daily_representative_and_needs_252_days():
    stamps = pd.date_range("2025-11-01", periods=252, tz="UTC")
    metrics = pd.DataFrame({"timestamp": stamps, "iv_atm": np.arange(252) + 1., "skew": 2, "skew_method": "MATCHED_25_DELTA"})
    final = stamps[-1] + pd.Timedelta(hours=10)
    future = pd.DataFrame([{"timestamp": final, "iv_atm": 10., "skew": 3, "skew_method": "MATCHED_25_DELTA"}])
    rebuilt = rebuild_metric_history(pd.concat([metrics, future]), prices(), final + pd.Timedelta(minutes=15))
    assert rebuilt.iv_rank.iloc[:251].isna().all()
    assert rebuilt.iloc[251].iv_rank == 100
    assert rebuilt.iloc[-1].iv_rank < 10


def test_rank_and_percentile_do_not_combine_different_iv_methods():
    metrics = pd.DataFrame({
        "timestamp": pd.date_range("2025-11-01", periods=252, tz="UTC"),
        "iv_atm": np.arange(252) + 1., "skew": 2., "skew_method": "MATCHED_25_DELTA",
        "scope_id": "same-scope", "iv_method": "MARK_IV",
    })
    metrics.loc[metrics.index[-1], "iv_method"] = "BID_ASK_MIDPOINT_IV"
    rebuilt = rebuild_metric_history(metrics, prices(), metrics.timestamp.max())
    assert pd.isna(rebuilt.iloc[-1].iv_rank)
    assert pd.isna(rebuilt.iloc[-1].iv_percentile)


def test_replay_key_keeps_method_distinct_before_reconciliation():
    from app.services.volatility_history import _row_key
    row = {"timestamp": "2026-09-30T12:00:00Z", "scope_id": "s", "iv_atm": 40.,
           "input_fingerprint": "same-input", "iv_method": "MARK_IV"}
    assert _row_key(row) != _row_key({**row, "iv_method": "BID_ASK_MIDPOINT_IV"})


def test_replay_key_survives_storage_nulls_and_exact_timestamp_roundtrip():
    from app.services.volatility_history import _row_key
    row = {"timestamp": "2026-09-30T12:00:00.123456789Z", "scope_id": "s",
           "iv_atm": 40., "iv_method": "MARK_IV", "input_fingerprint": None}
    restored = {**row, "timestamp": pd.Timestamp(row["timestamp"]),
                "input_fingerprint": np.nan, "history_source": np.nan}
    assert _row_key(row) == _row_key(restored)
    assert _row_key(row) != _row_key({**restored, "timestamp": restored["timestamp"] + pd.Timedelta(nanoseconds=1)})


def test_iv_method_migration_rebuilds_statistics_without_replacing_v4(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(module, "_published", None)
    repo = repository.MarketRepository()
    legacy = "volatility_history_module_btc_method_migration_v4"
    stamps = pd.date_range("2026-09-29", periods=72, freq="15min", tz="UTC")
    original = pd.DataFrame({"timestamp": stamps, "scope_id": "method_migration",
                             "iv_atm": np.arange(72) / 10 + 40., "skew": 2., "skew_method": "MATCHED_25_DELTA",
                             "iv_method": ["MARK_IV"] * 9 + ["BID_ASK_MIDPOINT_IV"] * 63,
                             "input_fingerprint": [f"known-{index}" for index in range(72)],
                             "vol_of_vol": 999., "regime": 999., "iv_rank": 999., "iv_percentile": 999.})
    _write_confirmed(repo, legacy, original)
    restored_before = repo.latest_frame("derived", "all", legacy)
    repo.write_frame("normalized", "all", "spot_candles_btc_1d", prices().rename(columns={"spot": "close"}))
    payload = {"symbol": "BTC", "scope": "RAW", "history_scope_id": "method_migration",
               "updated_at": (stamps[-1] + pd.Timedelta(minutes=15)).isoformat(), "metric_history": []}
    module._replay(payload, "test")
    dataset = module._dataset("BTC", "method_migration")
    assert dataset != legacy
    corrected = repo.latest_frame("derived", "all", dataset)
    assert len(corrected) == 72
    assert corrected.vol_of_vol.iloc[:28].isna().all()  # Nine MARK samples cannot seed the new method.
    assert corrected.regime.iloc[:68].isna().all()
    assert corrected.iv_rank.isna().all() and corrected.iv_percentile.isna().all()
    assert np.isfinite(corrected.vol_of_vol.iloc[-1]) and np.isfinite(corrected.regime.iloc[-1])
    assert not corrected.vol_of_vol.eq(999).any() and not corrected.regime.eq(999).any()
    pd.testing.assert_frame_equal(repo.latest_frame("derived", "all", legacy), restored_before)
    module._replay(payload, "test")
    # Parquet column order is not observation identity; values must be exact.
    pd.testing.assert_frame_equal(repo.latest_frame("derived", "all", dataset), corrected, check_like=True, check_exact=True)


def test_legacy_iv_rank_is_not_served_as_verified_before_method_migration(monkeypatch):
    import app.services.volatility_history as module
    stamps = pd.date_range("2025-11-01", periods=253, tz="UTC")
    original = pd.DataFrame({"timestamp": stamps, "scope_id": "fallback",
                             "iv_atm": np.arange(253) / 10 + 40., "iv_method": "MARK_IV",
                             "iv_rank": 99., "iv_percentile": 99.})
    original.loc[original.index[-1], "iv_method"] = "BID_ASK_MIDPOINT_IV"
    class Repo:
        def latest_frame(self, layer, exchange, dataset):
            return original.copy() if dataset == "volatility_history_module_btc_fallback_v4" else pd.DataFrame()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    result = history_payload({"symbol": "BTC", "history_scope_id": "fallback", "updated_at": stamps[-1].isoformat()}, stamps[0], stamps[-1])
    assert len(result["series"]["iv_atm"]) == 253
    assert all(point["value"] is None for point in result["series"]["iv_rank"])
    assert all(point["value"] is None for point in result["series"]["iv_percentile"])
    assert result["windows"]["iv_rank"]["observations"] == 1
    assert result["reconstruction"]["state"] != "READY"


def test_legacy_unknown_method_stays_visible_but_cannot_seed_statistics(monkeypatch):
    import app.services.volatility_history as module
    stamps = pd.date_range("2026-09-29", periods=60, freq="15min", tz="UTC")
    original = pd.DataFrame({"timestamp": stamps, "scope_id": "unverified",
                             "iv_atm": np.arange(60) + 30., "variance_risk_premium": np.arange(60) / 100,
                             "vol_of_vol": 999., "regime": 999., "iv_method": None})
    class Repo:
        def latest_frame(self, layer, venue, dataset):
            return original.copy() if dataset == "volatility_history_module_btc_unverified_v4" else pd.DataFrame()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    result = history_payload({"symbol": "BTC", "history_scope_id": "unverified",
                              "updated_at": (stamps[-1] + pd.Timedelta(minutes=15)).isoformat()}, stamps[0], stamps[-1])
    assert len(result["series"]["iv_atm"]) == 60
    assert all(point["value"] is not None for point in result["series"]["iv_atm"])
    for field in ("vol_of_vol", "regime", "iv_rank"):
        assert result["windows"][field]["observations"] == 0
        assert all(point["value"] is None for point in result["series"][field])
    pd.testing.assert_series_equal(original["regime"], pd.Series(999., index=original.index, name="regime"))


def test_method_migration_keeps_unverifiable_iv_in_diagnostics(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(module, "_published", None)
    repo = repository.MarketRepository()
    legacy = "volatility_history_module_btc_unknown_method_v4"
    original = pd.DataFrame({"timestamp": pd.date_range("2026-09-30", periods=2, freq="15min", tz="UTC"),
                             "scope_id": "unknown_method", "iv_method": ["MARK_IV", None], "iv_atm": [40., 41.], "skew": 2.})
    _write_confirmed(repo, legacy, original)
    module._replay({"symbol": "BTC", "scope": "RAW", "history_scope_id": "unknown_method",
                    "updated_at": "2026-09-30T01:00Z", "metric_history": []}, "test")
    dataset = module._dataset("BTC", "unknown_method")
    assert repo.latest_frame("derived", "all", dataset).iv_atm.tolist() == [40.]
    excluded = repo.latest_frame("derived", "all", dataset + "_excluded")
    assert excluded.iv_atm.tolist() == [41.]
    assert excluded.exclusion_reason.tolist() == ["UNVERIFIED_IV_METHOD"]
    assert repo.latest_frame("derived", "all", legacy).iv_atm.tolist() == [40., 41.]


def test_journal_failure_preserves_published_history_and_retry_recovers_candidate(monkeypatch):
    import app.services.volatility_history as module
    dataset = module._dataset("BTC", "publication")
    original = pd.DataFrame([{"timestamp": pd.Timestamp("2026-09-30T00:01Z"), "scope_id": "publication",
                              "iv_method": "MARK_IV", "iv_atm": 40., "skew": 2., "input_fingerprint": "old"}])
    saved = {dataset: original.copy(), dataset + "_journal": pd.DataFrame([
        {"file": "verified.parquet", "fingerprint": module.METHOD + ":1:2"}])}
    fail = True
    class Manifest:
        def files(self, *_args): return []
    class Repo:
        manifest = Manifest()
        def _cache_size_bytes(self): return 0
        def latest_frame(self, layer, venue, name): return saved.get(name, pd.DataFrame()).copy()
        def write_frame(self, layer, venue, name, frame):
            if fail and name == dataset + "_journal":
                raise OSError("journal persistence interrupted")
            saved[name] = frame.copy()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    monkeypatch.setattr(module, "_published", None)
    payload = {"symbol": "BTC", "history_scope_id": "publication", "scope": "RAW",
               "updated_at": "2026-09-30T01:00Z", "metric_history": [
                   {"timestamp": "2026-09-30T00:16Z", "scope_id": "publication", "iv_method": "MARK_IV",
                    "iv_atm": 41., "skew": 2., "input_fingerprint": "new"}]}
    module._replay(payload, "test")
    pd.testing.assert_frame_equal(saved[dataset], original)
    assert saved[dataset + "_candidate"].iv_atm.tolist() == [40., 41.]
    assert saved[dataset + "_candidate"]["skew"].tolist() == [2., 2.]  # Preserve inputs even when unknown skew method masks the output.
    assert saved[dataset + "_progress"].iloc[0].state == "FAILED"
    fail = False
    module._replay({**payload, "metric_history": []}, "test")
    assert saved[dataset].iv_atm.tolist() == [40., 41.]
    assert saved[dataset + "_progress"].iloc[0].state == "READY"


def test_rank_coverage_counts_only_the_current_compatible_method(monkeypatch):
    import app.services.volatility_history as module
    stamps = pd.date_range("2025-11-01", periods=252, tz="UTC")
    frame = pd.DataFrame({"timestamp": stamps, "iv_atm": np.arange(252) + 1.,
                          "scope_id": "scope", "iv_method": "MARK_IV", "provisional": False})
    frame.loc[frame.index[-1], "iv_method"] = "BID_ASK_MIDPOINT_IV"
    class Repo:
        def latest_frame(self, layer, exchange, dataset):
            return frame.copy() if dataset == module._dataset("BTC", "scope") else pd.DataFrame()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    result = history_payload({"symbol": "BTC", "history_scope_id": "scope", "updated_at": stamps[-1].isoformat()}, stamps[0], stamps[-1])
    assert result["windows"]["iv_rank"] == {"observations": 1, "required": 252, "state": "BUILDING"}


def test_unknown_skew_method_and_missing_rv_remain_missing():
    metrics = pd.DataFrame([{"timestamp": "2026-09-30T12:00:00Z", "iv_atm": 40, "skew": 3}])
    rebuilt = rebuild_metric_history(metrics, pd.DataFrame(), "2026-09-30T13:00:00Z")
    assert rebuilt[["skew", "realized_vol_30d", "variance_risk_premium"]].isna().all().all()


def test_full_windows_and_gap_reset():
    frame = pd.DataFrame({"timestamp": pd.date_range("2026-09-29", periods=60, freq="15min", tz="UTC"),
                          "iv_atm": np.arange(60) + 30., "variance_risk_premium": np.arange(60) / 100,
                          "scope_id": "scope", "history_method": "M", "realized_vol_method": "DAILY"})
    result, windows = rolling_statistics(frame)
    assert result.vol_of_vol.iloc[:19].isna().all()
    assert np.isfinite(result.vol_of_vol.iloc[19])
    assert result.regime.iloc[:59].isna().all()
    assert np.isfinite(result.regime.iloc[59])
    assert windows["regime"]["observations"] == 60
    frame.loc[59, "timestamp"] += pd.Timedelta(hours=2)
    reset, windows = rolling_statistics(frame)
    assert pd.isna(reset.regime.iloc[-1])
    assert windows["regime"]["observations"] == 1


def test_range_read_preserves_full_window_and_daily_rv(monkeypatch):
    import app.services.volatility_history as module
    stamps = pd.date_range("2026-09-29", periods=70, freq="15min", tz="UTC")
    frame, _ = rolling_statistics(pd.DataFrame({"timestamp": stamps, "iv_atm": np.arange(70) + 30.,
        "variance_risk_premium": np.arange(70) / 100, "scope_id": "scope", "iv_method": "MARK_IV", "history_method": module.METHOD}))
    class Repo:
        def latest_frame(self, layer, exchange, dataset):
            if dataset.endswith("_rv"):
                return pd.DataFrame({"timestamp": pd.date_range("2026-09-01", periods=30, tz="UTC"), "realized_vol_30d": 40.})
            return pd.DataFrame() if dataset.endswith("_progress") else frame.copy()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    result = history_payload({"symbol": "BTC", "history_scope_id": "scope", "metric_history": [{"timestamp": (stamps[-1] + pd.Timedelta(minutes=15)).isoformat(), "iv_atm": 100., "variance_risk_premium": .7, "scope_id": "scope", "iv_method": "MARK_IV", "history_method": "M"}]}, stamps[65], stamps[-1])
    assert len(result["series"]["iv_atm"]) == 5
    assert all(point["value"] is not None for point in result["series"]["regime"])
    assert result["windows"]["regime"]["observations"] == 60
    assert result["coverage"]["realized_vol_30d"]["cadence_seconds"] == 86400
    assert result["coverage"]["realized_vol_30d"]["expected_points"] == 0
    assert result["windows"]["iv_rank"] == {"observations": 1, "required": 252, "state": "BUILDING"}


def test_history_series_reuse_temporal_preparation_without_mutating_stored_frames(monkeypatch):
    import app.services.volatility_history as module
    stamps = pd.date_range("2026-09-29", periods=80, freq="15min", tz="UTC")
    frame = pd.DataFrame({"timestamp": stamps, "scope_id": "scope", "iv_method": "MARK_IV",
                          "history_method": module.METHOD, "provisional": False,
                          **{field: np.arange(80) / 100 + 40 for field in module.FIELDS}})
    rv = pd.DataFrame({"timestamp": ["2026-09-29T00:00:00Z"], "realized_vol_30d": [35.]})
    original_frame, original_rv = frame.copy(deep=True), rv.copy(deep=True)
    class Repo:
        def latest_frame(self, layer, exchange, dataset):
            return rv if dataset.endswith("_rv") else pd.DataFrame() if dataset.endswith("_progress") else frame
    monkeypatch.setattr(module, "MarketRepository", Repo)
    convert = pd.to_datetime
    full_series_conversions = []
    def counted(value, *args, **kwargs):
        if isinstance(value, pd.Series) and value.name == "timestamp" and len(value) == 80:
            full_series_conversions.append(1)
        return convert(value, *args, **kwargs)
    monkeypatch.setattr(module.pd, "to_datetime", counted)
    result = history_payload({"symbol": "BTC", "history_scope_id": "scope",
                              "updated_at": stamps[-1].isoformat()}, stamps[0], stamps[-1])
    assert len(full_series_conversions) == 2  # Session coverage, then one shared chart preparation.
    pd.testing.assert_frame_equal(frame, original_frame)
    pd.testing.assert_frame_equal(rv, original_rv)
    assert result["series"]["realized_vol_30d"][0]["value"] == 35.
    assert len(result["series"]["iv_atm"]) == 80


def test_disk_roundtrip_confirms_nullable_history(tmp_path, monkeypatch):
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    frame = pd.DataFrame({"timestamp": pd.date_range("2026-09-30", periods=2, tz="UTC"),
                          "iv_atm": [None, 40.], "generation_id": [None, "g1"], "history_method": [None, "M"]})
    _write_confirmed(repository.MarketRepository(), "volatility_history_module_test", frame)


def test_history_write_confirms_json_and_parquet_timestamp_representations(tmp_path, monkeypatch):
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    repo = repository.MarketRepository()
    frame = pd.DataFrame({"timestamp": [pd.Timestamp("2026-09-30T00:01:00.123456789Z"),
                                      "2026-09-30T00:31:00.987654321Z"], "iv_atm": [40., 41.]})
    original = frame.copy(deep=True)
    _write_confirmed(repo, "volatility_history_module_mixed_timestamps", frame)
    restored = repo.latest_frame("derived", "all", "volatility_history_module_mixed_timestamps")
    assert pd.to_datetime(restored.timestamp, utc=True).tolist() == pd.to_datetime(frame.timestamp, utc=True).tolist()
    assert restored.iv_atm.tolist() == [40., 41.]
    pd.testing.assert_frame_equal(frame, original)


def test_windows_sharing_failure_keeps_history_and_retry_publishes_candidate(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    repo = repository.MarketRepository()
    monkeypatch.setattr(module, "MarketRepository", lambda: repo)
    published = []
    monkeypatch.setattr(module, "_published", lambda: published.append(True))
    dataset = module._dataset("BTC", "sharing")
    original = pd.DataFrame([{"timestamp": pd.Timestamp("2026-09-30T00:01Z"), "scope_id": "sharing",
                              "iv_method": "MARK_IV", "iv_atm": 40., "input_fingerprint": "old"}])
    _write_confirmed(repo, dataset, original)
    native_replace = repository.Path.replace
    blocked = True
    attempts = []
    target = tmp_path / "latest" / "derived" / "all" / dataset / "latest.parquet"
    def replace(source, destination):
        if blocked and destination == target:
            attempts.append(source)
            raise PermissionError("Windows reader holds the published alias")
        return native_replace(source, destination)
    monkeypatch.setattr(repository.Path, "replace", replace)
    payload = {"symbol": "BTC", "scope": "RAW", "history_scope_id": "sharing",
               "updated_at": "2026-09-30T01:00Z", "generation_id": "g1", "metric_history": [{
                   "timestamp": "2026-09-30T00:31Z", "scope_id": "sharing", "iv_method": "MARK_IV",
                   "iv_atm": 41., "input_fingerprint": "new"}]}
    module._replay(payload, "sharing")
    pd.testing.assert_frame_equal(repo.latest_frame("derived", "all", dataset), original)
    assert len(attempts) == 5
    assert not any(path.exists() for path in attempts)
    assert not published
    assert repo.latest_frame("derived", "all", dataset + "_progress").iloc[-1].state == "FAILED"
    assert repo.latest_frame("derived", "all", dataset + "_candidate").iv_atm.tolist() == [40., 41.]
    blocked = False
    module._replay({**payload, "metric_history": []}, "sharing")
    assert repo.latest_frame("derived", "all", dataset).iv_atm.tolist() == [40., 41.]
    assert repo.latest_frame("derived", "all", dataset + "_progress").iloc[-1].state == "READY"
    assert published == [True]


def test_older_exclusions_do_not_block_valid_history_publication(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(module, "_published", None)
    repo = repository.MarketRepository()
    dataset = module._dataset("BTC", "diagnostics")
    _write_confirmed(repo, dataset, pd.DataFrame([{
        "timestamp": pd.Timestamp("2026-09-30T00:40Z"), "scope_id": "diagnostics",
        "iv_atm": 44., "iv_method": "MARK_IV", "input_fingerprint": "valid",
    }]))
    _write_confirmed(repo, dataset + "_excluded", pd.DataFrame([{
        "timestamp": pd.Timestamp("2026-09-30T00:50Z"), "iv_atm": 99.,
        "exclusion_reason": "AMBIGUOUS_OBSERVATION_IDENTITY",
    }]))
    _write_confirmed(repo, dataset + "_candidate", pd.DataFrame({
        "timestamp": pd.to_datetime(["2026-09-30T00:01Z", "2026-09-30T00:02Z"]),
        "scope_id": "diagnostics", "history_method": module.METHOD, "iv_method": "MARK_IV",
        "input_fingerprint": "conflict", "iv_atm": [40., 42.],
    }))
    module._replay({"symbol": "BTC", "scope": "RAW", "history_scope_id": "diagnostics",
                    "updated_at": "2026-09-30T01:00Z", "metric_history": []}, "diagnostics")
    assert repo.latest_frame("derived", "all", dataset + "_progress").iloc[0].state == "READY"
    assert repo.latest_frame("derived", "all", dataset).iv_atm.tolist() == [44.]
    excluded = repo.latest_frame("derived", "all", dataset + "_excluded")
    assert sorted(excluded.iv_atm.tolist()) == [40., 42., 99.]


def test_replay_of_queued_snapshot_preserves_newer_exact_timestamps(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from app.data import repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(module, "_published", None)
    repo = repository.MarketRepository()
    stamp = pd.Timestamp("2026-09-30T21:03:27.185214Z")
    dataset = "volatility_history_module_btc_exact"
    frame = pd.DataFrame({"timestamp": [stamp - pd.Timedelta(minutes=15), stamp],
                          "iv_atm": [39., 40.], "scope_id": "exact", "iv_method": "MARK_IV", "skew": [None, None]})
    _write_confirmed(repo, dataset, frame)
    module._replay({"symbol": "BTC", "history_scope_id": "exact", "scope": "RAW", "requested_venues": ["okx"],
                    "updated_at": stamp.floor("ms").isoformat(), "generation_id": "g1", "metric_history": []}, "test")
    restored = repo.latest_frame("derived", "all", dataset)
    assert restored.timestamp.max() == stamp
    assert restored.iloc[-1].iv_atm == 40.
    assert repo.latest_frame("derived", "all", module._dataset("BTC", "exact") + "_progress").iloc[0].state == "READY"
    assert repo.latest_frame("derived", "all", module._dataset("BTC", "exact")).timestamp.max() == stamp


def test_pending_reconstruction_keeps_retained_series(monkeypatch):
    import app.services.volatility_history as module
    class Repo:
        def latest_frame(self, *args): return pd.DataFrame()
    monkeypatch.setattr(module, "MarketRepository", Repo)
    stamps = pd.date_range("2026-09-29", periods=70, freq="15min", tz="UTC")
    rows = [{"timestamp": stamp.isoformat(), "iv_atm": 40. + i, "realized_vol_30d": 30.,
             "variance_risk_premium": i / 100, "scope_id": "scope", "iv_method": "MARK_IV"} for i, stamp in enumerate(stamps)]
    result = history_payload({"symbol": "BTC", "history_scope_id": "scope", "metric_history": rows}, stamps[0], stamps[-1])
    assert len(result["series"]["iv_atm"]) == 70
    assert len(result["series"]["realized_vol_30d"]) == 70
    assert result["series"]["regime"][-1]["value"] is not None
    assert result["coverage"]["realized_vol_30d"]["cadence_seconds"] == 900


def test_dedicated_history_reads_atomic_alias_without_scanning_contracts(tmp_path, monkeypatch):
    import app.data.repository as repository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    repo = repository.MarketRepository()
    dataset = "volatility_history_module_btc_scope"
    frame = pd.DataFrame({"timestamp": [pd.Timestamp("2026-09-30", tz="UTC")], "iv_atm": [40.]})
    repo.write_frame("derived", "all", dataset, frame)
    monkeypatch.setattr(repo.state_store, "contract_state", lambda *args: (_ for _ in ()).throw(AssertionError("history is not stored in the contract table")))
    assert repo.latest_frame("derived", "all", dataset).iv_atm.tolist() == [40.]


def test_ready_history_does_not_replay_for_every_live_generation(monkeypatch):
    import app.services.volatility_history as module
    progress = pd.DataFrame([{"method": module.METHOD, "state": "READY", "cutoff": "2026-09-30T12:01:00Z", "generation_id": "old"}])
    class Repo:
        def latest_frame(self, *args): return progress.copy()
    submitted = []
    class Executor:
        def submit(self, *args):
            from concurrent.futures import Future
            submitted.append(args)
            future = Future()
            future.set_result(None)
            return future
    monkeypatch.setattr(module, "MarketRepository", Repo)
    monkeypatch.setattr(module, "_executor", Executor())
    monkeypatch.setattr(module, "_running", set())
    monkeypatch.setattr(module, "_last_started", {})
    monkeypatch.setattr(module, "_active_scopes", {})
    payload = {"symbol": "BTC", "history_scope_id": "scope", "updated_at": "2026-09-30T12:14:59Z", "generation_id": "new"}
    module.schedule_history(payload)
    assert len(submitted) == 1
    submitted[0][0](*submitted[0][1:])  # Progress check runs in the worker, not HTTP.
    assert not module._running
    monkeypatch.setattr(module, "_last_started", {})
    module.schedule_history({**payload, "updated_at": "2026-09-30T12:15:00Z"})
    assert len(submitted) == 2


def test_quota_and_failed_publication_do_not_advance_checkpoint(monkeypatch):
    import app.services.volatility_history as module
    frame = pd.DataFrame({"timestamp": [pd.Timestamp("2026-09-30", tz="UTC")], "iv_atm": [40.]})
    class Repo:
        _frame_digest = staticmethod(lambda value: str(value.iv_atm.tolist()))
        def _cache_size_bytes(self): return module.APP_CONFIG.local_cache_max_bytes
        def write_frame(self, *args): raise AssertionError("quota must stop before writing")
    with pytest.raises(StorageLimit):
        _write_confirmed(Repo(), "test", frame)
    class Failed(Repo):
        def _cache_size_bytes(self): return 0
        def write_frame(self, *args): pass
        def latest_frame(self, *args): return frame.assign(iv_atm=30)
    with pytest.raises(OSError, match="not confirmed"):
        _write_confirmed(Failed(), "test", frame)


def test_replay_restarts_without_rereading_verified_quotes_and_rejects_future(tmp_path, monkeypatch):
    import app.services.volatility_history as module
    from app.data.repository import MarketRepository
    quote = tmp_path / "quotes.parquet"
    deferred = tmp_path / "deferred.parquet"
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not a parquet archive")
    stamps = pd.date_range("2026-09-28", periods=5, freq="15min", tz="UTC")
    rows = [{"timestamp": stamp, "underlying": "BTC", "exchange": "okx", "normalization_revision": 2,
             "expiry": "2026-10-30", "instrument": f"BTC-{strike}-{side}", "strike": strike,
             "option_type": side, "underlying_price": 100., "mark_iv": 40., "bid_usd": 3., "ask_usd": 4.}
            for stamp in [*stamps, stamps[-1] + pd.Timedelta(days=1)] for strike in (80., 90., 100., 110., 120.) for side in ("C", "P")]
    quotes = pd.DataFrame(rows)
    quotes["timestamp"] = quotes.timestamp.dt.as_unit("us")
    quotes.loc[quotes.timestamp.le(stamps[-1])].to_parquet(quote)
    quotes.loc[quotes.timestamp.gt(stamps[-1])].to_parquet(deferred)
    saved = {}
    publications = []
    ticks = iter(range(0, 1000, 3))
    monkeypatch.setattr(module, "monotonic", lambda: next(ticks))
    class Manifest:
        def files(self, layer, venue, dataset): return [quote, deferred, broken] if dataset == "market_option_chain_raw" else []
    class Repo:
        manifest = Manifest()
        _frame_digest = staticmethod(MarketRepository._frame_digest)
        def _cache_size_bytes(self): return 0
        def latest_frame(self, layer, venue, dataset): return saved.get(dataset, pd.DataFrame()).copy()
        def write_frame(self, layer, venue, dataset, frame):
            saved[dataset] = frame.copy()
            publications.append((dataset, set(frame.columns)))
    monkeypatch.setattr(module, "MarketRepository", Repo)
    monkeypatch.setattr(module, "_published", None)
    payload = {"symbol": "BTC", "scope": "RAW", "history_scope_id": "verified", "requested_venues": ["okx"],
               "updated_at": stamps[-1].isoformat(), "generation_id": "g1", "metric_history": []}
    module._replay(payload, "test")
    dataset = module._dataset("BTC", "verified")
    data = saved[dataset]
    assert len(data) == 5
    assert data.timestamp.max() == stamps[-1]
    assert data.iv_atm.eq(40).all()
    assert saved[dataset + "_progress"].iloc[0].state == "READY"
    active_writes = [columns for name, columns in publications if name == dataset]
    assert len(active_writes) == 1 and {"vol_of_vol", "regime"}.issubset(active_writes[0])
    assert dataset + "_candidate" in saved
    # An immutable verified file is skipped; a corrupt archive remains diagnosed.
    original = module.parquet.ParquetFile
    monkeypatch.setattr(module.parquet, "ParquetFile", lambda path: (_ for _ in ()).throw(AssertionError("verified quotes reread")) if path == quote else original(path))
    module._replay(payload, "test")
    assert len(saved[dataset]) == 5
    assert saved[dataset + "_progress"].iloc[0].state == "READY"
    assert str(deferred) not in saved[dataset + "_journal"].file.tolist()
    # The deferred immutable file must be revisited once its quotes are known.
    module._replay({**payload, "updated_at": (stamps[-1] + pd.Timedelta(days=1)).isoformat()}, "test")
    assert len(saved[dataset]) == 6
    assert str(deferred) in saved[dataset + "_journal"].file.tolist()
