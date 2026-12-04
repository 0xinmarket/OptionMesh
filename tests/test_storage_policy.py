from __future__ import annotations

import json
import hashlib
import weakref
from datetime import datetime, timezone
from dataclasses import replace
from pathlib import Path
from threading import Timer, Event, Thread

import pandas as pd
import pytest

from app.data import repository as repository_module
from app.data.cache_maintenance import plan_legacy_cleanup
from app.data.file_lock import InterProcessFileLock
from app.services import market as market_service


@pytest.fixture(autouse=True)
def isolated_retention_stop(monkeypatch):
    monkeypatch.setattr(repository_module.MarketRepository, "_retention_stop", Event(), raising=False)


def test_shutdown_cancels_retention_before_deleting_another_partition(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, "_last_retention_run", None)
    repository = cls()
    path = tmp_path / "normalized/bullish/trades/date=2026-09-01/hour=00/events.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame({"trade_id": ["durable"]}).to_parquet(path)
    resolve = Path.resolve
    def cancel_at_partition(candidate, *args, **kwargs):
        if candidate == path.parent.parent:
            cls._retention_stop.set()
        return resolve(candidate, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", cancel_at_partition)
    monkeypatch.setattr(repository, "_enforce_quota", lambda: pytest.fail("Quota scan after shutdown"))
    monkeypatch.setattr(repository.state_store, "prune", lambda **_: pytest.fail("SQLite pruning after shutdown"))
    assert repository.enforce_retention(datetime(2026, 10, 20, tzinfo=timezone.utc)) == 0
    assert path.is_file() and pd.read_parquet(path).trade_id.tolist() == ["durable"]


def test_retention_stays_stopped_until_next_lifespan_and_then_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, "_last_retention_run", None)
    monkeypatch.setattr(cls, "_retention_thread", None)
    repository = cls()
    monkeypatch.setattr(repository, "_enforce_quota", lambda: 0)
    path = tmp_path / "normalized/bullish/trades/date=2026-09-01/hour=00/events.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame({"trade_id": ["expired"]}).to_parquet(path)
    cls.request_retention_stop()
    stopped_event = cls._retention_stop
    repository._partition("derived", "all", "test")
    assert cls._retention_thread is None, "No maintenance restart during the final flush"
    assert repository.enforce_retention(datetime(2026, 10, 20, tzinfo=timezone.utc)) == 0
    assert path.exists()
    cls.resume_retention()
    assert not cls._retention_stop.is_set() and stopped_event.is_set()
    assert repository.enforce_retention(datetime(2026, 10, 20, tzinfo=timezone.utc)) == 1
    assert not path.exists(), "The configured retention policy remains active after restart"


@pytest.mark.parametrize("unavailable", ["missing", "denied"])
def test_hour_checkpoints_prune_removed_files_and_invalid_keys(tmp_path, monkeypatch, unavailable):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame([{"exchange": "bullish", "instrument": "BTC-C", "trade_id": str(hour),
                           "timestamp": f"2026-10-20T0{hour}:00:00Z", "price": 2.} for hour in range(2)])
    repository.write_frame("normalized", "bullish", "trades", facts, full_trade_event_window=True)
    metadata = tmp_path / "latest/normalized/bullish/trades/metadata.json"
    before = json.loads(metadata.read_text())
    before["event_hour_checkpoints"]["../not-an-hour"] = ["invalid", 0, 0]
    metadata.write_text(json.dumps(before))
    old_hour = tmp_path / "normalized/bullish/trades/date=2026-10-20/hour=00/events.parquet"
    if unavailable == "missing":
        old_hour.unlink()
    else:
        is_file = Path.is_file
        def denied(candidate):
            if candidate == old_hour:
                raise PermissionError("Isolated unavailable checkpoint")
            return is_file(candidate)
        monkeypatch.setattr(Path, "is_file", denied)
    repository.write_frame("normalized", "bullish", "trades", facts.iloc[[-1]])
    after = json.loads(metadata.read_text())
    assert set(after["event_hour_checkpoints"]) == {"2026-10-20T01:00:00+00:00"}


@pytest.mark.parametrize("external", ["none", "revision", "missing"])
def test_narrow_rest_page_preserves_other_hours_durable_checkpoints(tmp_path, monkeypatch, external):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    repository = cls()
    facts = pd.DataFrame([{"exchange": "bullish", "instrument": "BTC-C", "trade_id": str(hour),
                           "timestamp": f"2026-10-20T{hour:02d}:00:00Z", "price": 2.,
                           "received_timestamp": f"2026-10-20T{hour:02d}:01:00Z"} for hour in range(4)])
    repository.write_frame("normalized", "bullish", "trades", facts, full_trade_event_window=True)
    repository.write_frame("normalized", "bullish", "trades", facts.iloc[[-1]])
    old_hour = tmp_path / "normalized/bullish/trades/date=2026-10-20/hour=00/events.parquet"
    if external == "revision":
        changed = pd.read_parquet(old_hour).assign(price=99., received_timestamp="2026-10-20T05:00:00Z")
        changed.to_parquet(old_hour, index=False)
    elif external == "missing":
        old_hour.unlink()
    monkeypatch.setattr(cls, "_trade_event_cache", type(cls._trade_event_cache)())
    monkeypatch.setattr(cls, "_trade_event_cache_bytes", 0)
    restarted = cls()
    reads = []
    read = restarted._trade_event_frame
    monkeypatch.setattr(restarted, "_trade_event_frame", lambda path: reads.append(path) or read(path))
    # Force a real merge in the last hour; the other three are unchanged inputs.
    incoming = facts.copy()
    incoming.loc[3, "price"] = 3.
    incoming.loc[3, "received_timestamp"] = "2026-10-20T04:01:00Z"
    restarted.write_frame("normalized", "bullish", "trades", incoming, full_trade_event_window=True)
    expected = {old_hour} if external == "revision" else set()
    assert {path for path in reads if path.parent.name != "hour=03"} == expected
    assert pd.read_parquet(old_hour).price.tolist() == ([99.] if external == "revision" else [2.])
    last = old_hour.parent.parent / "hour=03/events.parquet"
    assert pd.read_parquet(last).price.tolist() == [3.]


@pytest.mark.parametrize('layer,exchange,dataset', [
    ('normalized', 'bybit', 'trades'), ('derived', 'all', 'market_trades')])
def test_durable_tape_replay_does_not_rewrite_alias_or_indexes(tmp_path, monkeypatch, layer, exchange, dataset):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame([{'exchange': 'bybit', 'instrument': 'BTC-C', 'trade_id': 'one',
        'timestamp': '2026-10-20T12:00:00Z', 'received_timestamp': '2026-10-20T12:00:01Z',
        'price': 2., 'size': 1.}])
    repository.write_frame(layer, exchange, dataset, facts, full_trade_event_window=True)
    files = {path: path.stat().st_mtime_ns for path in tmp_path.rglob('*') if path.is_file()}
    with monkeypatch.context() as replay:
        replay.setattr(pd.DataFrame, 'to_parquet', lambda *_args, **_kwargs: pytest.fail('Durable replay rewritten'))
        repository.write_frame(layer, exchange, dataset, facts, full_trade_event_window=True)
    assert all(path.stat().st_mtime_ns == stamp for path, stamp in files.items())
    revision = facts.assign(received_timestamp='2026-10-20T12:00:02Z', price=3.)
    repository.write_frame(layer, exchange, dataset, revision, full_trade_event_window=True)
    restored = repository.latest_frame(layer, exchange, dataset)
    assert restored.received_timestamp.tolist() == revision.received_timestamp.tolist()
    assert restored.price.tolist() == [3.]


def test_constant_sort_fields_keep_the_exact_legacy_digest():
    facts = pd.DataFrame({'a': [None, None, None], 'b': ['constant'] * 3,
                          'c': [2., 1., 3.], 'd': ['also constant'] * 3})
    canonical = facts.copy()
    for column in canonical.select_dtypes('object'):
        canonical[column] = canonical[column].map(str)
    expected = hashlib.sha256(b'a\x1fb\x1fc\x1fd' + pd.util.hash_pandas_object(
        canonical.sort_values(list(canonical), kind='stable', na_position='first'), index=False
    ).to_numpy().tobytes()).hexdigest()
    assert repository_module.MarketRepository._frame_digest(facts) == expected
    assert repository_module.MarketRepository._frame_digest(facts.iloc[::-1]) == expected
    revised = facts.copy()
    revised.loc[0, 'b'] = 'changed'
    assert repository_module.MarketRepository._frame_digest(revised) != expected


@pytest.mark.parametrize('same_hour', [False, True])
def test_trade_checkpoint_merge_keeps_a_later_writer_revision(tmp_path, monkeypatch, same_hour):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({'exchange': ['bybit', 'bybit'], 'instrument': ['BTC-C', 'BTC-C'],
        'trade_id': ['one', 'two'], 'timestamp': ['2026-10-20T10:01:00Z', '2026-10-20T11:01:00Z'],
        'received_timestamp': ['2026-10-20T12:00:00Z'] * 2, 'price': [1., 2.], 'size': [1., 1.]})
    repository.write_frame('normalized', 'bybit', 'trades', facts, full_trade_event_window=True)
    metadata_path = repository._latest_root('normalized', 'bybit', 'trades') / 'metadata.json'
    first = facts.iloc[[0]].assign(price=3., received_timestamp='2026-10-20T12:01:00Z')
    later = facts.iloc[[0 if same_hour else 1]].assign(price=4., received_timestamp='2026-10-20T12:02:00Z')
    hour = '2026-10-20T10:00:00+00:00' if same_hour else '2026-10-20T11:00:00+00:00'
    original = repository._write_trade_events
    expected = None

    def interleaved(*args, **kwargs):
        nonlocal expected
        result = original(*args, **kwargs)
        monkeypatch.setattr(repository, '_write_trade_events', original)
        repository.write_frame('normalized', 'bybit', 'trades', later, full_trade_event_window=True)
        expected = repository._read_metadata(metadata_path)['event_hour_checkpoints'][hour]
        return result

    monkeypatch.setattr(repository, '_write_trade_events', interleaved)
    repository.write_frame('normalized', 'bybit', 'trades', first, full_trade_event_window=True)
    assert repository._read_metadata(metadata_path)['event_hour_checkpoints'][hour] == expected
    restored = pd.concat([pd.read_parquet(path) for path in (tmp_path / 'normalized/bybit/trades').glob('date=*/hour=*/events.parquet')])
    assert restored.set_index('trade_id')['price'].to_dict() == {'one': 4. if same_hour else 3., 'two': 2. if same_hour else 4.}


@pytest.mark.parametrize("reversed_input", [False, True])
def test_hourly_hashes_normalize_once_and_keep_exact_legacy_fingerprints(tmp_path, monkeypatch, reversed_input):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame({"exchange": "bullish", "instrument": "BTC-C",
                          "trade_id": ["a", "b", "c", "d"],
                          "timestamp": ["2026-10-20T12:04:00Z", "2026-10-20T13:03:00Z",
                                        "2026-10-20T12:01:00Z", "2026-10-20T13:02:00Z"],
                          "received_timestamp": pd.date_range("2026-10-20T15:00", periods=4, freq="min", tz="Europe/Paris").as_unit("us"),
                          "price": [2., None, 1., 3.], "native": [{"z": i, "a": None} for i in range(4)]})
    if reversed_input:
        frame = frame.iloc[::-1, ::-1]
    frame.index = [7, 7, 2, 2]  # Caller indices must not determine or duplicate hourly hashes.
    original = frame.copy(deep=True)
    prepared = repository_module.with_trade_event_ids(frame)
    expected = {}
    for hour, rows in prepared.groupby(pd.to_datetime(prepared.timestamp, utc=True).dt.floor("h")):
        columns = sorted(rows.columns)
        work = rows.reindex(columns=columns)
        for column in columns:
            if pd.api.types.is_datetime64_any_dtype(work[column]):
                work[column] = pd.to_datetime(work[column], utc=True).astype(str)
            elif work[column].dtype == object:
                work[column] = work[column].map(lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
                                              if isinstance(value, (dict, list, tuple, set)) else str(value))
        hashes = pd.util.hash_pandas_object(work.sort_values(columns, kind="stable", na_position="first"), index=False)
        expected[hour.isoformat()] = hashlib.sha256("\x1f".join(columns).encode()+hashes.to_numpy().tobytes()).hexdigest()
    hashes = []
    digest = repository._frame_digest
    monkeypatch.setattr(repository, "_frame_digest", lambda candidate, **kwargs: hashes.append(len(candidate)) or digest(candidate, **kwargs))
    checkpoints = {}
    repository._write_trade_events("normalized", "bullish", frame, checkpoints)
    assert {hour: value[0] for hour, value in checkpoints.items()} == expected
    assert hashes == [], "Canonicalize the complete input once, not once per hour"
    pd.testing.assert_frame_equal(frame, original, check_exact=True)


def test_retention_never_removes_an_active_trade_partition(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, '_last_retention_run', None)
    repository = cls()
    monkeypatch.setattr(repository, '_enforce_quota', lambda: 0)
    partition = tmp_path / 'normalized/bullish/trades/date=2026-09-10'
    hour = partition / 'hour=15'
    hour.mkdir(parents=True)
    lock = InterProcessFileLock(partition.parent / '.events.lock')
    assert lock.acquire(timeout=0)
    try:
        assert repository.enforce_retention(datetime(2026, 10, 20, tzinfo=timezone.utc)) == 0
        assert hour.is_dir(), 'The accepted writer must retain its destination until its atomic commit'
        pd.DataFrame({'trade_id': ['accepted']}).to_parquet(hour / 'events.parquet')
        assert pd.read_parquet(hour / 'events.parquet').trade_id.tolist() == ['accepted']
    finally:
        lock.release()
    cls._last_retention_run = None
    assert repository.enforce_retention(datetime(2026, 10, 20, tzinfo=timezone.utc)) == 1
    assert not partition.exists(), 'Existing retention policy still applies once the writer releases'


def test_hourly_replay_only_arbitrates_new_and_revised_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame({"exchange": ["bybit"] * 100, "instrument": ["BTC-C"] * 100,
        "event_id": [f"bybit|BTC-C|trade_id:{i}" for i in range(100)],
        "timestamp": ["2026-10-19T18:01:00Z"] * 100, "price": [2.] * 100,
        "quote": pd.Series(["ready"] * 100, dtype="string")})
    first.loc[4, "quote"] = pd.NA
    path = repository._write_trade_events("normalized", "bybit", first)
    incoming = first.copy()
    incoming.loc[3, "price"] = 3.
    incoming.loc[4, "quote"] = "observed"
    incoming.loc[5, "quote"] = pd.NA
    incoming = pd.concat([incoming, first.iloc[[0]].assign(event_id="bybit|BTC-C|trade_id:late")], ignore_index=True)
    oracle = repository_module.deduplicate_trade_events(pd.concat([first, incoming], ignore_index=True))
    sizes = []
    dedup = repository_module.deduplicate_trade_events
    monkeypatch.setattr(repository_module, "deduplicate_trade_events",
        lambda frame, **kwargs: sizes.append(len(frame)) or dedup(frame, **kwargs))
    repository._write_trade_events("normalized", "bybit", incoming)
    assert sizes == [104], "Keep new ids and revisions, including nullable fields"
    actual = pd.read_parquet(path)
    pd.testing.assert_frame_equal(actual.sort_values("event_id").reset_index(drop=True),
        oracle.sort_values("event_id").reset_index(drop=True))


def test_retention_scans_partition_headers_not_retained_observation_trees(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(repository_module, "APP_CONFIG", replace(
        repository_module.APP_CONFIG, automatic_retention_enabled=True,
        raw_retention_days=1, normalized_retention_days=7,
        snapshot_retention_days=7, analytical_retention_days=30,
    ))
    monkeypatch.setattr(repository_module.MarketRepository, "_last_retention_run", None)
    repository = repository_module.MarketRepository()
    now = datetime(2026, 10, 3, tzinfo=timezone.utc)
    recent = []
    expired = []
    for layer, boundary in (("raw", "2026-10-02"), ("normalized", "2026-09-26"),
                            ("aggregated", "2026-09-26"), ("derived", "2026-09-03")):
        for date, destination in ((boundary, recent), ("2026-08-01", expired)):
            path = tmp_path / layer / "deribit" / "observations" / f"date={date}" / "hour=00" / "snapshot.json"
            path.parent.mkdir(parents=True)
            path.write_text("{}", encoding="utf-8")
            repository.manifest.register(path)
            destination.append(path)
    latest = tmp_path / "latest" / "derived" / "all" / "observations" / "latest.json"
    latest.parent.mkdir(parents=True)
    latest.write_text("{}", encoding="utf-8")
    scans = []
    scandir = repository_module.os.scandir

    def record_scan(path):
        scans.append(repository_module.Path(path))
        return scandir(path)

    monkeypatch.setattr(repository_module.os, "scandir", record_scan)
    monkeypatch.setattr(repository, "_enforce_quota", lambda: 0)  # Quota traversal is a separate policy.
    assert repository.enforce_retention(now) == 4
    assert all(path.exists() for path in recent) and latest.exists()
    assert not any(path.exists() for path in expired)
    assert repository.manifest.size_bytes() == sum(path.stat().st_size for path in recent)
    assert not any(path in (item.parent.parent, item.parent) for path in scans for item in recent), \
        "Retained dates/hours must not be traversed while holding the history writer"
    scans.clear()
    assert repository.enforce_retention(now) == 0 and scans == []


def test_partition_does_not_wait_for_daily_retention_and_schedules_only_one_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, "_last_retention_run", None)
    monkeypatch.setattr(cls, "_retention_thread", None)
    repository = cls()
    entered, release = Event(), Event()
    calls = []
    def maintenance():
        calls.append(True)
        entered.set()
        assert release.wait(5)
    monkeypatch.setattr(repository, "enforce_retention", maintenance)
    try:
        first = repository._partition("derived", "all", "option_metrics_btc")
        assert first.is_dir() and entered.wait(1)
        worker = cls._retention_thread
        assert worker is not None and worker.is_alive()
        assert repository._partition("derived", "all", "option_metrics_eth").is_dir()
        assert cls._retention_thread is worker and calls == [True]
    finally:
        release.set()
        if cls._retention_thread is not None:
            cls._retention_thread.join(2)
    monkeypatch.setattr(cls, "_last_retention_run", datetime.now(timezone.utc))
    repository._partition("derived", "all", "option_metrics_sol")
    assert calls == [True]


@pytest.mark.parametrize("dataset", ["instrument_catalog", "option_chain"])
def test_raw_writer_releases_digest_buffer_before_serializing_snapshot(tmp_path, monkeypatch, dataset) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    payload = [{"instrument": "BTC-TEST", "note": "cotation vérifiée", "value": None, "trade_id": 9007199254740993}]
    expected = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    references = []

    def canonical(value):
        assert value is payload
        buffer = memoryview(expected)  # Weak-referenceable buffer accepted by hashlib.
        references.append(weakref.ref(buffer))
        return buffer

    latest_root = repository._latest_root

    def checked_root(*args):
        assert references and references[-1]() is None
        return latest_root(*args)

    monkeypatch.setattr(repository, "_canonical_json", canonical)
    monkeypatch.setattr(repository, "_latest_root", checked_root)
    repository.write_raw("deribit", dataset, payload)
    root = tmp_path / "latest" / "raw" / "deribit" / dataset
    assert json.loads((root / "latest.json").read_text(encoding="utf-8"))["payload"] == payload
    assert json.loads((root / "metadata.json").read_text(encoding="utf-8"))["latest_digest"] == hashlib.sha256(expected).hexdigest()


def test_identical_option_chain_keeps_latest_but_does_not_duplicate_history(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-TEST", "underlying": "BTC",
        "timestamp": "2026-08-12T19:29:00Z", "mark": 1.0,
    }])

    first = repository.write_frame("normalized", "deribit", "option_chain", frame)
    second = repository.write_frame("normalized", "deribit", "option_chain", frame.assign(timestamp="2026-08-12T19:30:00Z"))

    assert first.name != "latest.parquet"
    assert second.name == "latest.parquet"
    assert len(list((tmp_path / "normalized" / "deribit" / "option_chain").glob("**/*.parquet"))) == 1
    latest = repository.latest_frame("normalized", "deribit", "option_chain")
    assert latest.iloc[0]["timestamp"] == "2026-08-12T19:30:00Z"


@pytest.mark.parametrize("duplicate_index", [False, True])
def test_frame_digest_keeps_one_owned_projection_and_ignores_its_index(monkeypatch, duplicate_index):
    frame = pd.DataFrame({"instrument": ["ETH-P", "BTC-C", "BTC-C"],
        "quantity": [2., None, 1.], "timestamp": pd.date_range("2026-10-01", periods=3, tz="UTC"),
        "details": [{"y": 2, "x": 1}, None, {"x": [0, None]}]})
    if duplicate_index:
        frame.index = [5, 5, 2]
    before = frame.copy(deep=True)
    canonical = pd.DataFrame({"details": ["None", '{"x":1,"y":2}', '{"x":[0,null]}'],
        "instrument": ["BTC-C", "ETH-P", "BTC-C"], "quantity": [None, 2., 1.]})
    expected = hashlib.sha256(b"details\x1finstrument\x1fquantity" +
        pd.util.hash_pandas_object(canonical, index=False).to_numpy().tobytes()).hexdigest()
    reindex, copy_frame, sort, reset = (pd.DataFrame.reindex, pd.DataFrame.copy,
                                      pd.DataFrame.sort_values, pd.DataFrame.reset_index)
    projection = sorted_frame = None
    copies, resets = [], []

    def projected(value, *args, **kwargs):
        nonlocal projection
        projection = reindex(value, *args, **kwargs)
        return projection

    def copied(value, *args, **kwargs):
        if value is projection and kwargs.get("deep", True) is True:
            copies.append(value)
        return copy_frame(value, *args, **kwargs)

    def ordered(value, *args, **kwargs):
        nonlocal sorted_frame
        sorted_frame = sort(value, *args, **kwargs)
        return sorted_frame

    def reindexed(value, *args, **kwargs):
        if value is sorted_frame:
            resets.append(value)
        return reset(value, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "reindex", projected)
    monkeypatch.setattr(pd.DataFrame, "copy", copied)
    monkeypatch.setattr(pd.DataFrame, "sort_values", ordered)
    monkeypatch.setattr(pd.DataFrame, "reset_index", reindexed)
    assert repository_module.MarketRepository._frame_digest(frame) == expected
    assert copies == [] and resets == [], "Hashing must not recopy owned projections or an ignored index"
    pd.testing.assert_frame_equal(frame, before, check_exact=True)


def test_catalog_raw_payload_keeps_only_replaceable_latest_state(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    payload = [{"instrument": "BTC-TEST", "state": "open"}]

    first = repository.write_raw("deribit", "instrument_catalog", payload)
    second = repository.write_raw("deribit", "instrument_catalog", payload)

    assert first.name == "latest.json"
    assert second.name == "latest.json"
    assert not list((tmp_path / "raw" / "deribit" / "instrument_catalog").glob("**/*.json"))
    latest = json.loads((tmp_path / "latest" / "raw" / "deribit" / "instrument_catalog" / "latest.json").read_text())
    assert latest["payload"] == payload


def test_normalized_trade_events_merge_and_deduplicate(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([
        {"exchange": "deribit", "trade_id": "1", "instrument": "BTC-A", "timestamp": "2026-08-12T19:01:00Z", "price": 1.0, "size": 1.0, "side": "BUY"},
    ])
    second = pd.DataFrame([
        {"exchange": "deribit", "trade_id": "1", "instrument": "BTC-A", "timestamp": "2026-08-12T19:01:00Z", "price": 1.0, "size": 1.0, "side": "BUY"},
        {"exchange": "deribit", "trade_id": "2", "instrument": "BTC-B", "timestamp": "2026-08-12T19:02:00Z", "price": 2.0, "size": 2.0, "side": "SELL"},
    ])

    repository.write_frame("normalized", "deribit", "trades", first)
    repository.write_frame("normalized", "deribit", "trades", second)

    event_file = tmp_path / "normalized" / "deribit" / "trades" / "date=2026-08-12" / "hour=19" / "events.parquet"
    retained = pd.read_parquet(event_file)
    assert retained["trade_id"].tolist() == ["1", "2"]


def test_read_trade_events_returns_complete_window_beyond_hot_tape_limit(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    start = pd.Timestamp("2026-08-12T19:00:00Z")
    rows = 12_050
    frame = pd.DataFrame({
        "exchange": "deribit",
        "underlying": "BTC",
        "trade_id": [str(index) for index in range(rows)],
        "instrument": "BTC-TEST",
        "timestamp": start + pd.to_timedelta(range(rows), unit="ms"),
        "price": 1.0,
        "size": 1.0,
        "side": "BUY",
    })
    repository.write_frame("normalized", "deribit", "trades", frame)
    registrations: list[object] = []
    monkeypatch.setattr(repository.manifest, "register", registrations.append)

    retained = repository.read_trade_events(
        "deribit",
        int(start.timestamp() * 1000),
        int((start + pd.Timedelta(1, unit="h")).timestamp() * 1000),
    )

    assert len(retained) == rows
    assert retained["trade_id"].nunique() == rows
    assert retained.attrs["window_complete"] is True
    assert retained.attrs["partitions_read"] == 1
    assert registrations == []


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("corrupt", [False, True])
def test_trade_window_releases_partitions_and_deduplicates_owned_result(tmp_path, monkeypatch, partial, corrupt):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    monkeypatch.setattr(repository, "_cache_trade_event_frame", lambda *_: None)
    references = []
    for hour in (19, 20, 21) if corrupt else (19, 20):
        target = tmp_path / "normalized" / "bybit" / "trades" / "date=2026-08-12" / f"hour={hour}" / "events.parquet"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"isolated-reader-fixture")

    def read(path):
        hour = int(path.parent.name.removeprefix("hour="))
        if hour == 21:
            raise OSError("corrupt isolated partition")
        ids = ["a", "b"] if hour == 19 else ["c", "d", "a"]
        times = ["19:10", "19:40"] if hour == 19 else ["20:05", "20:50", "19:10"]
        frame = pd.DataFrame({
            "exchange": ["bybit"] * len(ids), "instrument": ["BTC-C"] * len(ids),
            "trade_id": ids, "timestamp": [f"2026-08-12T{value}:00Z" for value in times],
            "received_timestamp": [f"2026-08-12T{hour}:59:00Z"] * len(ids),
            "price": [float(hour)] * len(ids), "size": [1.] * len(ids),
            "native_detail": ["unchanged"] * len(ids),
        })
        references.append(weakref.ref(frame))
        return frame

    deduplicate = repository_module.deduplicate_trade_events

    def check_owned(frame, *, copy=True):
        assert copy is False, "The newly concatenated journal was copied again"
        assert all(ref() is None for ref in references), "Consumed uncached partitions are retained during deduplication"
        return deduplicate(frame, copy=copy)

    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(read))
    monkeypatch.setattr(repository_module, "deduplicate_trade_events", check_owned)
    since = pd.Timestamp("2026-08-12T19:30:00Z" if partial else "2026-08-12T19:00:00Z")
    until = pd.Timestamp("2026-08-12T20:10:00Z" if partial else "2026-08-12T21:00:00Z")
    result = repository.read_trade_events("bybit", int(since.timestamp() * 1000), int(until.timestamp() * 1000))
    assert result.trade_id.tolist() == (["b", "c"] if partial else ["a", "b", "c", "d"])
    if not partial:
        assert result.iloc[0].price == 20.  # Later revision wins, not source order.
    assert result.native_detail.eq("unchanged").all()
    assert result.attrs["partitions_read"] == 2
    assert result.attrs["window_complete"] is not (corrupt and not partial)
    assert len(result.attrs["read_errors"]) == int(corrupt and not partial)


@pytest.mark.parametrize("partial", [False, True])
def test_trade_window_never_mutates_a_cached_partition(tmp_path, monkeypatch, partial):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, "_trade_event_cache", type(cls._trade_event_cache)())
    monkeypatch.setattr(cls, "_trade_event_cache_bytes", 0)
    repository = cls()
    target = tmp_path / "normalized" / "bybit" / "trades" / "date=2026-08-12" / "hour=19" / "events.parquet"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"isolated-reader-fixture")
    original = pd.DataFrame({
        "exchange": ["bybit"] * 3, "instrument": ["BTC-C"] * 3,
        "trade_id": ["a", "b", "a"],
        "timestamp": ["2026-08-12T19:10:00Z", "2026-08-12T19:40:00Z", "2026-08-12T19:10:00Z"],
        "received_timestamp": ["2026-08-12T19:11:00Z", "2026-08-12T19:41:00Z", "2026-08-12T19:50:00Z"],
        "price": [1., 2., 3.], "size": [1., 1., 1.],
    }, index=[7, 9, 11])
    original.attrs["native"] = "unchanged"
    expected = original.copy(deep=True)
    reads = []
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(lambda path: reads.append(path) or original))
    since = pd.Timestamp("2026-08-12T19:30:00Z" if partial else "2026-08-12T19:00:00Z")
    until = pd.Timestamp("2026-08-12T19:59:00Z")
    arguments = ("bybit", int(since.timestamp() * 1000), int(until.timestamp() * 1000))
    result = repository.read_trade_events(*arguments)
    assert result.trade_id.tolist() == (["b"] if partial else ["a", "b"])
    assert result.price.tolist() == ([2.] if partial else [3., 2.])
    first = result.copy(deep=True)
    result.loc[:, "price"] = -99.
    result.loc[:, "instrument"] = "mutated-response"
    result.attrs["native"] = "mutated-response"
    again = repository.read_trade_events(*arguments)
    pd.testing.assert_frame_equal(again, first)
    pd.testing.assert_frame_equal(original, expected)
    assert original.attrs == expected.attrs
    assert len(reads) == 1


def test_trade_window_filters_symbol_before_concatenating_cached_partitions(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    store = repository_module.MarketRepository()
    hour = pd.Timestamp("2026-08-12T19:00:00Z")
    target = tmp_path / "normalized/bybit/trades/date=2026-08-12/hour=19/events.parquet"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"isolated-reader-fixture")
    frame = pd.DataFrame({"exchange": ["bybit"] * 3, "underlying": ["BTC", "ETH", "btc"],
                          "instrument": ["BTC-C", "ETH-C", "BTC-P"], "trade_id": ["a", "b", "c"],
                          "timestamp": [hour] * 3, "price": [1., 2., 3.], "size": [1.] * 3})
    before = frame.copy(deep=True)
    monkeypatch.setattr(store, "_trade_event_frame", lambda _: frame)
    concatenate = pd.concat

    def scoped_concat(frames, *args, **kwargs):
        assert sum(len(partition) for partition in frames) == 2
        return concatenate(frames, *args, **kwargs)

    monkeypatch.setattr(pd, "concat", scoped_concat)
    result = store.read_trade_events("bybit", int(hour.timestamp() * 1000),
                                    int((hour + pd.Timedelta(hours=1)).timestamp() * 1000), symbol="BTC")
    assert result.trade_id.tolist() == ["a", "c"]
    assert result.attrs["window_complete"] is True
    assert result.attrs["partitions_read"] == 1
    pd.testing.assert_frame_equal(frame, before)


def test_trade_event_lru_is_bounded_by_entries_and_memory(monkeypatch) -> None:
    repository = repository_module.MarketRepository
    first = pd.DataFrame({"value": ["a" * 128] * 100})
    second = pd.DataFrame({"value": ["b" * 128] * 100})
    first_bytes = int(first.memory_usage(index=True, deep=True).sum())
    second_bytes = int(second.memory_usage(index=True, deep=True).sum())
    with repository._trade_event_cache_guard:
        repository._trade_event_cache.clear()
        repository._trade_event_cache_bytes = 0
    monkeypatch.setattr(repository, "_TRADE_EVENT_CACHE_LIMIT", 32)
    monkeypatch.setattr(repository, "_TRADE_EVENT_CACHE_MAX_BYTES", first_bytes + second_bytes - 1)
    try:
        repository._cache_trade_event_frame("first", 1, 1, first)
        repository._cache_trade_event_frame("second", 2, 2, second)
        assert list(repository._trade_event_cache) == ["second"]
        assert repository._trade_event_cache_bytes == second_bytes

        monkeypatch.setattr(repository, "_TRADE_EVENT_CACHE_LIMIT", 1)
        monkeypatch.setattr(repository, "_TRADE_EVENT_CACHE_MAX_BYTES", 1024**3)
        repository._cache_trade_event_frame("third", 3, 3, first)
        assert list(repository._trade_event_cache) == ["third"]
    finally:
        with repository._trade_event_cache_guard:
            repository._trade_event_cache.clear()
            repository._trade_event_cache_bytes = 0


def test_trade_event_lru_measures_each_publication_only_once(monkeypatch):
    repository = repository_module.MarketRepository
    monkeypatch.setattr(repository, "_trade_event_cache", type(repository._trade_event_cache)())
    monkeypatch.setattr(repository, "_trade_event_cache_bytes", 0)
    monkeypatch.setattr(repository, "_TRADE_EVENT_CACHE_LIMIT", 1)
    publications = [pd.DataFrame({"value": ["a" * 128]}), pd.DataFrame({"value": ["b" * 128]})]
    measure = pd.DataFrame.memory_usage
    calls = []

    def counted(frame, *args, **kwargs):
        calls.append(id(frame))
        return measure(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "memory_usage", counted)
    repository._cache_trade_event_frame("first", 1, 1, publications[0])
    repository._cache_trade_event_frame("first", 2, 1, publications[1])
    repository._cache_trade_event_frame("second", 3, 1, publications[0])
    assert calls == [id(publications[0]), id(publications[1]), id(publications[0])]
    assert repository._trade_event_cache_bytes == int(measure(publications[0], index=True, deep=True).sum())


def test_realtime_tape_journals_each_venue_before_shared_alias(monkeypatch) -> None:
    writes: list[tuple[str, str, str, list[str]]] = []

    class Repository:
        def write_frame(
            self,
            layer: str,
            exchange: str,
            dataset: str,
            frame: pd.DataFrame,
            **_options: object,
        ):
            writes.append((layer, exchange, dataset, frame["trade_id"].astype(str).tolist()))

    snapshot = pd.DataFrame([
        {"exchange": "deribit", "trade_id": "d-1"},
        {"exchange": "okx", "trade_id": "o-1"},
    ])
    monkeypatch.setattr(market_service, "MarketRepository", Repository)
    with market_service._market_flow_guard:
        previous = dict(market_service._market_flow_cache)
        market_service._market_flow_cache.clear()
        market_service._market_flow_cache[("deribit", "okx")] = (0.0, snapshot)
    try:
        rows = market_service.persist_realtime_market_flow_snapshot()
    finally:
        with market_service._market_flow_guard:
            market_service._market_flow_cache.clear()
            market_service._market_flow_cache.update(previous)

    assert rows == 2
    assert writes == [
        ("normalized", "deribit", "trades", ["d-1"]),
        ("normalized", "okx", "trades", ["o-1"]),
        ("derived", "all", "market_trades", ["d-1", "o-1"]),
    ]


def test_trade_event_journal_is_written_even_when_latest_alias_is_locked(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([
        {
            "exchange": "deribit",
            "trade_id": "1",
            "instrument": "BTC-A",
            "timestamp": "2026-08-12T19:01:00Z",
            "price": 1.0,
            "size": 1.0,
            "side": "BUY",
        },
    ])
    latest_root = tmp_path / "latest" / "normalized" / "deribit" / "trades"
    alias_lock = InterProcessFileLock(latest_root / ".write.lock")
    assert alias_lock.acquire(timeout=0.1)
    try:
        with pytest.raises(TimeoutError, match="Trade events were persisted"):
            repository.write_frame("normalized", "deribit", "trades", frame)
    finally:
        alias_lock.release()

    event_file = tmp_path / "normalized" / "deribit" / "trades" / "date=2026-08-12" / "hour=19" / "events.parquet"
    retained = pd.read_parquet(event_file)
    assert retained["trade_id"].tolist() == ["1"]


def test_trade_event_journal_waits_through_transient_event_lock(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([
        {
            "exchange": "deribit",
            "trade_id": "1",
            "instrument": "BTC-A",
            "timestamp": "2026-08-12T19:01:00Z",
            "price": 1.0,
            "size": 1.0,
            "side": "BUY",
        },
    ])
    event_lock = InterProcessFileLock(tmp_path / "normalized" / "deribit" / "trades" / ".events.lock")
    assert event_lock.acquire(timeout=0.1)
    release = Timer(0.2, event_lock.release)
    release.start()
    try:
        path = repository.write_frame("normalized", "deribit", "trades", frame)
    finally:
        release.cancel()

    assert path.name == "events.parquet"
    retained = pd.read_parquet(path)
    assert retained["trade_id"].tolist() == ["1"]


def test_full_replace_updates_sqlite_state_before_reporting_locked_alias(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-A", "timestamp": "2026-08-12T19:00:00Z"},
        {"exchange": "deribit", "instrument": "BTC-B", "timestamp": "2026-08-12T19:00:00Z"},
    ])
    second = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-B", "timestamp": "2026-08-12T19:01:00Z"},
    ])
    repository.write_frame("normalized", "deribit", "instrument_catalog", first, full_replace=True)
    alias_lock = InterProcessFileLock(tmp_path / "latest" / "normalized" / "deribit" / "instrument_catalog" / ".write.lock")
    assert alias_lock.acquire(timeout=0.1)
    try:
        with pytest.raises(TimeoutError, match="Contract state was replaced"):
            repository.write_frame("normalized", "deribit", "instrument_catalog", second, full_replace=True)
    finally:
        alias_lock.release()

    retained = repository.state_store.contract_state("deribit", "instrument_catalog")
    assert retained["instrument"].tolist() == ["BTC-B"]


def test_repository_full_replace_never_resurrects_empty_catalog_generation(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-A", "timestamp": "2026-08-12T19:00:00Z"},
        {"exchange": "deribit", "instrument": "BTC-B", "timestamp": "2026-08-12T19:00:00Z"},
    ])
    second = first.loc[first["instrument"].eq("BTC-B")].copy()

    repository.write_frame("normalized", "deribit", "instrument_catalog", first, full_replace=True)
    repository.write_frame("normalized", "deribit", "instrument_catalog", second, full_replace=True)
    assert repository.latest_frame("normalized", "deribit", "instrument_catalog")["instrument"].tolist() == ["BTC-B"]
    assert repository.latest_matching_frame(
        "normalized", "deribit", "instrument_catalog", "instrument", "BTC-A"
    ).empty

    repository.write_frame(
        "normalized", "deribit", "instrument_catalog", second.iloc[0:0], full_replace=True
    )

    assert repository.state_store.has_contract_generation("deribit", "instrument_catalog")
    assert repository.latest_frame("normalized", "deribit", "instrument_catalog").empty
    assert repository.latest_matching_frame(
        "normalized", "deribit", "instrument_catalog", "instrument", "BTC-B"
    ).empty
    assert pd.read_parquet(
        tmp_path / "latest" / "normalized" / "deribit" / "instrument_catalog" / "latest.parquet"
    ).empty


def test_trade_pages_only_rewrite_the_incremental_event_tail(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([
        {"exchange": "okx", "underlying": "BTC", "trade_id": "1", "instrument": "BTC-A", "timestamp": "2026-08-12T18:01:00Z", "price": 1.0, "size": 1.0, "side": "BUY"},
        {"exchange": "okx", "underlying": "BTC", "trade_id": "2", "instrument": "BTC-B", "timestamp": "2026-08-12T19:55:00Z", "price": 2.0, "size": 1.0, "side": "BUY"},
    ])
    repository.write_frame("normalized", "okx", "trades", first)
    old_partition = tmp_path / "normalized" / "okx" / "trades" / "date=2026-08-12" / "hour=18" / "events.parquet"
    old_mtime = old_partition.stat().st_mtime_ns

    rolling_page = pd.concat([
        first,
        pd.DataFrame([{
            "exchange": "okx", "underlying": "BTC", "trade_id": "3", "instrument": "BTC-C",
            "timestamp": "2026-08-12T20:01:00Z", "price": 3.0, "size": 1.0, "side": "SELL",
        }]),
    ], ignore_index=True)
    repository.write_frame("normalized", "okx", "trades", rolling_page)

    assert old_partition.stat().st_mtime_ns == old_mtime
    newest = pd.read_parquet(tmp_path / "normalized" / "okx" / "trades" / "date=2026-08-12" / "hour=20" / "events.parquet")
    assert newest["trade_id"].tolist() == ["3"]


def test_identical_trade_event_window_keeps_hourly_files_unchanged(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([{
        "exchange": "bybit", "underlying": "BTC", "trade_id": "first", "instrument": "BTC-C",
        "timestamp": pd.Timestamp("2026-08-12T19:01:00Z"), "price": 2.0, "size": 1.0, "side": "BUY",
    }])
    repository.write_frame("normalized", "bybit", "trades", frame, full_trade_event_window=True)
    path = tmp_path / "normalized" / "bybit" / "trades" / "date=2026-08-12" / "hour=19" / "events.parquet"
    persisted = pd.read_parquet(path)
    original = path.read_bytes()
    modified = path.stat().st_mtime_ns
    repository.manifest.unregister([path])  # Interrupted publication may leave a file without its catalogue entry.
    write = pd.DataFrame.to_parquet
    event_writes = []

    def observe(value, target, *args, **kwargs):
        if "events." in target.name:
            event_writes.append(target)
        return write(value, target, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", observe)
    repository.write_frame("normalized", "bybit", "trades", persisted, full_trade_event_window=True)
    assert event_writes == []
    assert path.read_bytes() == original and path.stat().st_mtime_ns == modified
    assert repository.manifest.files("normalized", "bybit", "trades") == [path]


def test_trade_event_cache_does_not_hold_global_guard_during_parquet_read(tmp_path, monkeypatch):
    cls = repository_module.MarketRepository
    repository = cls()
    path = tmp_path / "isolated-events.parquet"
    path.write_bytes(b"isolated fixture")
    reading, release = Event(), Event()
    errors = []

    def slow_read(_path):
        reading.set()
        assert release.wait(3)
        return pd.DataFrame({"price": [2.]})

    def read():
        try:
            repository._trade_event_frame(path)
        except Exception as error:
            errors.append(error)

    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(slow_read))
    worker = Thread(target=read)
    worker.start()
    try:
        assert reading.wait(2)
        acquired = cls._trade_event_cache_guard.acquire(blocking=False)
        if acquired:
            cls._trade_event_cache_guard.release()
        assert acquired, "A slow partition must not block cached readers from other venues"
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors


def test_trade_event_writer_reuses_bounded_reader_cache_and_detects_external_revision(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, "_trade_event_cache", type(cls._trade_event_cache)())
    monkeypatch.setattr(cls, "_trade_event_cache_bytes", 0)
    repository = cls()
    frame = pd.DataFrame([{
        "exchange": "bybit", "underlying": "BTC", "trade_id": "first", "instrument": "BTC-C",
        "timestamp": "2026-08-12T19:01:00Z", "received_timestamp": "2026-08-12T19:01:01Z",
        "price": 2., "size": 1.,
    }])
    repository._write_trade_events("normalized", "bybit", frame)
    path = tmp_path / "normalized" / "bybit" / "trades" / "date=2026-08-12" / "hour=19" / "events.parquet"
    read = pd.read_parquet
    reads = []
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(lambda file, *args, **kwargs: reads.append(file) or read(file, *args, **kwargs)))
    repository._write_trade_events("normalized", "bybit", frame)
    assert reads == [], "A repeated stop/periodic flush must not reread a published hourly journal"
    changed = frame.assign(received_timestamp="2026-08-12T19:02:00Z", price=3.)
    changed.to_parquet(path, index=False)
    repository._write_trade_events("normalized", "bybit", frame)
    assert reads == [path]
    retained = repository.read_trade_events("bybit", int(pd.Timestamp("2026-08-12T19:00:00Z").timestamp() * 1000),
                                           int(pd.Timestamp("2026-08-12T19:59:00Z").timestamp() * 1000))
    assert retained.price.tolist() == [3.]


def test_trade_event_writer_registers_hourly_publications_in_one_transaction(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([
        {"exchange": "bybit", "underlying": "BTC", "trade_id": str(hour), "instrument": "BTC-C",
         "timestamp": f"2026-10-05T{hour}:01:00Z", "price": 2., "size": 1.}
        for hour in ("18", "19")
    ])
    opened = []
    connect = repository.manifest._connect
    monkeypatch.setattr(repository.manifest, "_connect", lambda: opened.append(True) or connect())
    repository._write_trade_events("normalized", "bybit", frame)
    assert len(opened) == 1, "Hourly publications must not open/checkpoint the manifest per file"
    assert len(repository.manifest.files("normalized", "bybit", "trades")) == 2


def test_trade_event_writer_keeps_completed_hour_indexed_when_next_hour_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([
        {"exchange": "bybit", "trade_id": str(hour), "instrument": "BTC-C",
         "timestamp": f"2026-10-05T{hour}:01:00Z", "price": 2., "size": 1.}
        for hour in ("18", "19")
    ])
    write = pd.DataFrame.to_parquet

    def failing_write(frame, path, *args, **kwargs):
        if path.parent.name == "hour=19":
            raise OSError("controlled second hour failure")
        return write(frame, path, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", failing_write)
    with pytest.raises(OSError, match="second hour failure"):
        repository._write_trade_events("normalized", "bybit", frame)
    paths = repository.manifest.files("normalized", "bybit", "trades")
    assert len(paths) == 1 and paths[0].parent.name == "hour=18"
    lock = InterProcessFileLock(tmp_path / "normalized/bybit/trades/.events.lock")
    assert lock.acquire(timeout=0), "A failed later publication must still release the writer lock"
    lock.release()


def test_identical_durable_trade_window_skips_replay_but_checks_clocks_and_files(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([{
        "exchange": "bybit", "underlying": "BTC", "trade_id": "first", "instrument": "BTC-C",
        "timestamp": "2026-08-12T19:01:00Z", "received_timestamp": "2026-08-12T19:01:01Z",
        "price": 2., "size": 1.,
    }])
    write = repository._write_trade_events
    replays = []
    monkeypatch.setattr(repository, "_write_trade_events", lambda *args: replays.append(args) or write(*args))
    repository.write_frame("normalized", "bybit", "trades", frame, full_trade_event_window=True)
    repository.write_frame("normalized", "bybit", "trades", frame, full_trade_event_window=True)
    assert len(replays) == 1
    revised = frame.assign(received_timestamp="2026-08-12T19:02:00Z")
    repository.write_frame("normalized", "bybit", "trades", revised, full_trade_event_window=True)
    assert len(replays) == 2, "Receipt clocks participate in the durable checkpoint"
    path = tmp_path / "normalized" / "bybit" / "trades" / "date=2026-08-12" / "hour=19" / "events.parquet"
    external = revised.assign(received_timestamp="2026-08-12T19:03:00Z", price=3.)
    external.to_parquet(path, index=False)
    repository.write_frame("normalized", "bybit", "trades", revised, full_trade_event_window=True)
    assert len(replays) == 3, "An external revision invalidates the durable checkpoint"
    assert pd.read_parquet(path).price.tolist() == [3.]
    path.unlink()
    repository.write_frame("normalized", "bybit", "trades", revised, full_trade_event_window=True)
    assert len(replays) == 4 and path.is_file()


@pytest.mark.parametrize("change", ["replay", "price", "receipt", "new_field", "clear", "large_integer"])
def test_trade_replay_compares_values_across_partial_schemas_and_parquet_dtypes(tmp_path, monkeypatch, change):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([{"exchange": "bullish", "underlying": "BTC", "trade_id": "one",
                           "instrument": "BTC-C", "timestamp": "2026-10-12T00:01:00Z",
                           "received_timestamp": "2026-10-12T00:01:01Z", "price": 2.,
                           "native_is_taker": True, "schema_version": 1., "native_extra": "keep",
                           "exact_quantity": 9007199254740992.}])
    repository.write_frame("normalized", "bullish", "trades", frame, full_trade_event_window=True)
    path = tmp_path / "normalized/bullish/trades/date=2026-10-12/hour=00/events.parquet"
    replay = pd.read_parquet(path).drop(columns="native_extra")
    replay["native_is_taker"] = replay["native_is_taker"].astype(object)
    replay["schema_version"] = replay["schema_version"].astype("int64")
    replay["new_empty_field"] = None
    if change == "price":
        replay["price"] = 3.
    elif change == "receipt":
        replay["received_timestamp"] = "2026-10-12T00:02:00Z"
    elif change == "new_field":
        replay["new_empty_field"] = "new fact"
    elif change == "clear":
        replay["price"] = float("nan")
    elif change == "large_integer":
        replay["exact_quantity"] = pd.Series([9007199254740993], dtype="int64")
    writes = []
    write = pd.DataFrame.to_parquet
    def record(frame, target, *args, **kwargs):
        if Path(target).parent == path.parent:
            writes.append(target)
        return write(frame, target, *args, **kwargs)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", record)
    repository.write_frame("normalized", "bullish", "trades", replay, full_trade_event_window=True)
    assert bool(writes) == (change != "replay"), "Only actual value revisions may rewrite the journal"
    if change == "replay":
        assert pd.read_parquet(path).native_extra.tolist() == ["keep"]
    elif change == "receipt":
        assert pd.read_parquet(path).received_timestamp.tolist() == replay.received_timestamp.tolist()


def test_trade_alias_reuses_native_digest_and_retains_receipt_revision(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([{"exchange": "bybit", "underlying": "BTC", "trade_id": "one",
                           "instrument": "BTC-C", "timestamp": "2026-10-19T12:00:00Z",
                           "received_timestamp": "2026-10-19T12:00:01Z", "price": 2.}])
    original = repository._frame_digest
    full_hashes = []
    def digest(candidate, **kwargs):
        if candidate is frame:
            full_hashes.append(kwargs)
        return original(candidate, **kwargs)
    monkeypatch.setattr(repository, "_frame_digest", digest)
    repository.write_frame("normalized", "bybit", "trades", frame, full_trade_event_window=True)
    assert full_hashes == [{"include_clocks": True}], "Do not canonicalize the same native window twice"
    revised = frame.assign(received_timestamp="2026-10-19T12:00:02Z")
    repository.write_frame("normalized", "bybit", "trades", revised, full_trade_event_window=True)
    restored = repository_module.MarketRepository().latest_frame("normalized", "bybit", "trades")
    assert restored.received_timestamp.tolist() == revised.received_timestamp.tolist()


@pytest.mark.parametrize("external", ["none", "revision", "missing"])
def test_changed_trade_window_reuses_durable_unchanged_hours_after_restart(tmp_path, monkeypatch, external):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    repository = cls()
    frame = pd.DataFrame([
        {"exchange": "bybit", "underlying": "BTC", "trade_id": str(hour), "instrument": "BTC-C",
         "timestamp": f"2026-10-05T{hour}:01:00Z", "received_timestamp": f"2026-10-05T{hour}:01:01Z",
         "price": 2., "size": 1.}
        for hour in ("19", "20")
    ])
    repository.write_frame("normalized", "bybit", "trades", frame, full_trade_event_window=True)
    old_hour = tmp_path / "normalized/bybit/trades/date=2026-10-05/hour=19/events.parquet"
    if external == "revision":
        revised = pd.read_parquet(old_hour).assign(price=99., received_timestamp="2026-10-05T21:00:00Z")
        revised.to_parquet(old_hour, index=False)
    elif external == "missing":
        old_hour.unlink()
    monkeypatch.setattr(cls, "_trade_event_cache", type(cls._trade_event_cache)())
    monkeypatch.setattr(cls, "_trade_event_cache_bytes", 0)
    restarted = cls()
    reads = []
    read = restarted._trade_event_frame
    monkeypatch.setattr(restarted, "_trade_event_frame", lambda path: reads.append(path) or read(path))
    incoming = frame.copy()
    incoming.loc[1, "received_timestamp"] = "2026-10-05T20:02:00Z"
    incoming.loc[1, "price"] = 3.
    restarted.write_frame("normalized", "bybit", "trades", incoming, full_trade_event_window=True)
    assert (old_hour in reads) is (external == "revision"), "An unchanged durable hour must not be reread"
    assert len(reads) == (2 if external == "revision" else 1)
    assert pd.read_parquet(old_hour).price.tolist() == ([99.] if external == "revision" else [2.])
    latest_hour = old_hour.parent.parent / "hour=20/events.parquet"
    assert pd.read_parquet(latest_hour).price.tolist() == [3.]


@pytest.mark.parametrize("field,value", [("timestamp", "2026-08-12T19:02:00Z"), ("price", 3.0), ("price", None)])
def test_trade_event_window_persists_changed_facts_even_with_same_identity(tmp_path, monkeypatch, field, value):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame([{
        "exchange": "bybit", "underlying": "BTC", "trade_id": "first", "instrument": "BTC-C",
        "timestamp": "2026-08-12T19:01:00Z", "received_timestamp": "2026-08-12T19:01:01Z",
        "price": 2.0, "size": 1.0, "side": "BUY",
    }])
    repository.write_frame("normalized", "bybit", "trades", frame, full_trade_event_window=True)
    revision = frame.assign(**{field: value, "received_timestamp": "2026-08-12T19:03:00Z"})
    repository.write_frame("normalized", "bybit", "trades", revision, full_trade_event_window=True)
    stored = repository.read_trade_events("bybit", int(pd.Timestamp("2026-08-12T19:00:00Z").timestamp() * 1000),
                                          int(pd.Timestamp("2026-08-12T20:00:00Z").timestamp() * 1000))
    assert len(stored) == 1 and stored.iloc[0]["trade_id"] == "first"
    if field == "timestamp":
        assert pd.Timestamp(stored.iloc[0][field]) == pd.Timestamp(value)
    elif value is None:
        assert pd.isna(stored.iloc[0][field])
    else:
        assert stored.iloc[0][field] == value


@pytest.mark.parametrize("full_window", [False, True])
@pytest.mark.parametrize("with_schema", [False, True])
def test_empty_trade_page_preserves_durable_window_checkpoints(tmp_path, monkeypatch, full_window, with_schema):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame([
        {"exchange": "bullish", "underlying": "BTC", "instrument": "BTC-C", "trade_id": hour,
         "timestamp": f"2026-10-19T{hour}:01:00Z", "price": 2., "size": 1.}
        for hour in ("18", "19")
    ])
    repository.write_frame("normalized", "bullish", "trades", facts, full_trade_event_window=True)
    root = tmp_path / "latest/normalized/bullish/trades"
    metadata = (root / "metadata.json").read_bytes()
    alias = (root / "latest.parquet").read_bytes()
    empty = facts.iloc[:0] if with_schema else pd.DataFrame()
    repository.write_frame("normalized", "bullish", "trades", empty, full_trade_event_window=full_window)
    assert (root / "metadata.json").read_bytes() == metadata
    assert (root / "latest.parquet").read_bytes() == alias
    restarted = repository_module.MarketRepository()
    reads = []
    read = restarted._trade_event_frame
    monkeypatch.setattr(restarted, "_trade_event_frame", lambda path: reads.append(path) or read(path))
    restarted.write_frame("normalized", "bullish", "trades", facts, full_trade_event_window=True)
    assert reads == [], "An empty venue/root must not invalidate other durable trade hours"
    pd.testing.assert_frame_equal(pd.read_parquet(root / "latest.parquet"), facts)


def test_rolling_side_totals_do_not_revise_old_trade_facts(tmp_path, monkeypatch):
    from app.services.flow import attach_observed_side_volumes

    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame([
        {"exchange": "bybit", "underlying": "BTC", "instrument": "BTC-C", "trade_id": str(hour),
         "timestamp": f"2026-10-05T{hour}:01:00Z", "price": 2., "size": 10., "premium_usd": 20., "side": "BUY"}
        for hour in ("19", "20", "21")
    ])
    first = attach_observed_side_volumes(facts.iloc[:2])
    repository.write_frame("normalized", "bybit", "trades", first, full_trade_event_window=True)
    old_hour = tmp_path / "normalized/bybit/trades/date=2026-10-05/hour=19/events.parquet"
    old_stat = old_hour.stat()
    reads = []
    read = repository._trade_event_frame
    monkeypatch.setattr(repository, "_trade_event_frame", lambda path: reads.append(path) or read(path))
    updated = attach_observed_side_volumes(facts)
    repository.write_frame("normalized", "bybit", "trades", updated, full_trade_event_window=True)
    assert reads == [], "New rolling totals do not change any previously observed trade"
    assert old_hour.stat().st_mtime_ns == old_stat.st_mtime_ns
    stored = pd.read_parquet(old_hour)
    assert "ask_volume" not in stored and "ask_premium_usd" not in stored
    assert stored["size"].tolist() == [10.] and stored["premium_usd"].tolist() == [20.]
    alias = repository.latest_frame("normalized", "bybit", "trades")
    assert alias["ask_volume"].tolist() == [30., 30., 30.]
    assert alias["ask_premium_usd"].tolist() == [60., 60., 60.]


@pytest.mark.parametrize("basis", [None, "NATIVE_BOOK", "UNVERIFIED"])
def test_native_or_ambiguous_side_fields_are_preserved_in_trade_journal(tmp_path, monkeypatch, basis):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame([{"exchange": "bybit", "instrument": "BTC-C", "trade_id": "1",
                           "timestamp": "2026-10-05T19:01:00Z", "size": 2., "price": 10.,
                           "bid_volume": 11., "ask_premium_usd": 23.}])
    if basis is not None:
        facts["quote_volume_basis"] = facts["side_premium_basis"] = basis
    path = repository.write_frame("normalized", "bybit", "trades", facts)
    stored = pd.read_parquet(path)
    assert stored.bid_volume.tolist() == [11.] and stored.ask_premium_usd.tolist() == [23.]


def test_full_trade_event_window_writes_late_rest_overlay_before_watermark(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([
        {
            "exchange": "deribit",
            "underlying": "BTC",
            "trade_id": "newer",
            "instrument": "BTC_USDC-11SEP26-79000-C",
            "timestamp": "2026-08-12T20:01:00Z",
            "price": 830.0,
            "size": 0.01,
            "side": "SELL",
        },
    ])
    repository.write_frame("normalized", "deribit", "trades", first)

    overlay = pd.DataFrame([
        {
            "exchange": "deribit",
            "underlying": "BTC",
            "trade_id": "late-rest-overlay",
            "instrument": "BTC_USDC-11SEP26-79000-C",
            "timestamp": "2026-08-12T19:41:00Z",
            "price": 820.0,
            "size": 0.01,
            "side": "SELL",
        },
        first.iloc[0].to_dict(),
    ])
    repository.write_frame(
        "normalized",
        "deribit",
        "trades",
        overlay,
        full_trade_event_window=True,
    )

    retained = repository.read_trade_events(
        "deribit",
        since_ms=int(pd.Timestamp("2026-08-12T19:40:00Z").timestamp() * 1000),
        until_ms=int(pd.Timestamp("2026-08-12T20:02:00Z").timestamp() * 1000),
    )

    assert set(retained["trade_id"]) == {"late-rest-overlay", "newer"}


def test_public_candles_use_single_upsert_store_without_snapshot_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([{
        "timestamp": "2026-08-12T19:00:00Z", "open": 99.0, "high": 101.0,
        "low": 98.0, "close": 100.0, "volume": 10.0,
        "symbol": "BTC", "interval": "1m", "source": "DERIBIT",
    }])

    repository.write_frame("normalized", "all", "spot_candles_btc_1m", first)
    repository.write_frame("normalized", "all", "spot_candles_btc_1m", first.assign(close=102.0))

    assert not list((tmp_path / "normalized" / "all" / "spot_candles_btc_1m").glob("**/*.parquet"))
    assert repository.state_store.stats()["candles"] == 1
    assert repository.latest_frame("normalized", "all", "spot_candles_btc_1m").iloc[0]["close"] == 102.0


def test_public_candle_raw_pages_keep_only_replaceable_latest_alias(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()

    result = repository.write_raw("deribit", "spot_candles_btc_1m", [{"close": 100.0}])

    assert result.name == "latest.json"
    assert not list((tmp_path / "raw" / "deribit" / "spot_candles_btc_1m").glob("**/*.json"))


def test_quotes_are_current_state_not_repeated_history(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([{"timestamp": "2026-08-12T19:00:00Z", "underlying": "BTC", "price": 60_000.0}])
    second = first.assign(timestamp="2026-08-12T19:00:05Z", price=60_100.0)

    repository.write_frame("normalized", "all", "underlying_quotes", first)
    repository.write_frame("normalized", "all", "underlying_quotes", second)

    assert not list((tmp_path / "normalized" / "all" / "underlying_quotes").glob("**/*.parquet"))
    retained = repository.latest_frame("normalized", "all", "underlying_quotes")
    assert retained[["underlying", "price"]].to_dict("records") == [{"underlying": "BTC", "price": 60_100.0}]


def test_older_contract_snapshot_does_not_replace_latest_or_sqlite_state(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    newer = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-TEST", "underlying": "BTC",
        "timestamp": "2026-08-12T19:05:00Z", "mark": 2.0,
    }])
    older = newer.assign(timestamp="2026-08-12T19:00:00Z", mark=1.0)

    repository.write_frame("normalized", "deribit", "option_chain", newer)
    repository.write_frame("normalized", "deribit", "option_chain", older)

    latest = repository.latest_frame("normalized", "deribit", "option_chain")
    retained = repository.state_store.contract_state("deribit", "option_chain")
    assert latest.iloc[0]["timestamp"] == "2026-08-12T19:05:00Z"
    assert latest.iloc[0]["mark"] == 2.0
    assert retained.iloc[0]["timestamp"] == pd.Timestamp("2026-08-12T19:05:00Z")
    assert retained.iloc[0]["mark"] == 2.0
    metadata_path = tmp_path / "latest" / "normalized" / "deribit" / "option_chain" / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["latest_market_timestamp_ns"] == pd.Timestamp("2026-08-12T19:05:00Z").value


def test_cache_alias_reader_contention_does_not_cancel_snapshot_publication(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame([{"timestamp": "2026-08-12T19:00:00Z", "underlying": "BTC", "mark": 1.0}])
    second = first.assign(timestamp="2026-08-12T19:01:00Z", mark=2.0)
    repository.write_frame("derived", "all", "market_option_chain_raw", first)
    latest = tmp_path / "latest" / "derived" / "all" / "market_option_chain_raw" / "latest.parquet"
    original_replace = repository_module.Path.replace
    attempts = 0

    def locked_alias(source, target):
        nonlocal attempts
        if repository_module.Path(target) == latest:
            attempts += 1
            raise PermissionError("reader holds latest alias")
        return original_replace(source, target)

    monkeypatch.setattr(repository_module.Path, "replace", locked_alias)
    repository.write_frame("derived", "all", "market_option_chain_raw", second)

    assert attempts == 5
    assert pd.read_parquet(latest).iloc[0]["mark"] == 1.0


def test_cleanup_is_a_dry_run_and_selects_expired_raw(tmp_path, monkeypatch) -> None:
    from app.data import cache_maintenance as maintenance

    monkeypatch.setattr(maintenance, "CACHE_ROOT", tmp_path)
    expired = tmp_path / "raw" / "deribit" / "option_chain" / "date=2026-08-01" / "hour=00" / "old.json"
    expired.parent.mkdir(parents=True)
    expired.write_text("{}")

    summary, selected = plan_legacy_cleanup(datetime(2026, 8, 12, tzinfo=timezone.utc))

    assert selected == [expired]
    assert summary.files_selected == 1
    assert expired.exists()


def test_cache_size_ignores_files_removed_during_scan(monkeypatch) -> None:
    class StableFile:
        def is_file(self, *, follow_symlinks: bool) -> bool:
            return True

        def stat(self, *, follow_symlinks: bool):
            return type("Stat", (), {"st_size": 7})()

    class VanishedFile:
        def is_file(self, *, follow_symlinks: bool) -> bool:
            return True

        def stat(self, *, follow_symlinks: bool):
            raise FileNotFoundError("rotated SQLite sidecar")

    class Entries:
        def __enter__(self):
            return iter([StableFile(), VanishedFile()])

        def __exit__(self, *_args):
            return None

    class CacheRoot:
        def exists(self) -> bool:
            return True

        def rglob(self, _pattern: str):
            return [StableFile(), VanishedFile()]

    monkeypatch.setattr(repository_module, "CACHE_ROOT", CacheRoot())
    monkeypatch.setattr(repository_module, "cache_manifest", lambda _root: type("Manifest", (), {"size_bytes": lambda self: 0})())
    monkeypatch.setattr(repository_module.os, "scandir", lambda _path: Entries())

    assert repository_module.MarketRepository._cache_size_bytes() == 7
