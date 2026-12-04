from __future__ import annotations

import pandas as pd
import os
import weakref
import pytest

from app.data import repository as repository_module


@pytest.mark.parametrize("stop_after", [0, 1, 2])
def test_cancelled_trade_read_stops_between_hours_without_returning_complete_window(tmp_path, monkeypatch, stop_after):
    from threading import Event
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    stopped = Event()
    reads = []
    for hour in (12, 13):
        f = tmp_path / f"normalized/bullish/trades/date=2026-11-04/hour={hour}/events.parquet"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"isolated read fixture")
    def read(path):
        reads.append(path)
        if len(reads) == stop_after: stopped.set()
        return pd.DataFrame({"trade_id": [str(path)], "timestamp": ["2026-11-04T12:00Z"]})
    monkeypatch.setattr(repository, "_trade_event_frame", read)
    if stop_after == 0: stopped.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        repository.read_trade_events("bullish", 1793793600000, 1793797200000, cancelled=stopped.is_set)
    assert len(reads) == stop_after


def test_journal_only_keeps_verified_hour_checkpoints_without_refreshing_alias_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({"exchange": ["bullish"] * 2, "instrument": ["BTC-C"] * 2,
                          "trade_id": ["first", "second"], "price": [10., 20.],
                          "timestamp": ["2026-10-20T12:00Z", "2026-10-20T13:00Z"]})
    repository.write_frame("normalized", "bullish", "trades", facts)
    metadata = tmp_path / "latest/normalized/bullish/trades/metadata.json"
    import json
    old = json.loads(metadata.read_text())
    revised = facts.assign(received_timestamp="2026-10-20T13:05Z")
    repository.write_frame("normalized", "bullish", "trades", revised, event_journal_only=True)
    current = json.loads(metadata.read_text())
    assert current["latest_written_at"] == old["latest_written_at"]
    assert current["latest_digest"] == old["latest_digest"]
    with monkeypatch.context() as patch:
        patch.setattr(repository, "_trade_event_frame", lambda *_: pytest.fail("Verified unchanged hour reopened"))
        repository.write_frame("normalized", "bullish", "trades", revised, event_journal_only=True)
    # A concurrent writer's file revision must invalidate the saved proof.
    changed = revised.iloc[:1].assign(price=99., received_timestamp="2026-10-20T13:06Z")
    repository._write_trade_events("normalized", "bullish", changed)
    reads = []
    read = repository._trade_event_frame
    monkeypatch.setattr(repository, "_trade_event_frame", lambda path: reads.append(path) or read(path))
    repository.write_frame("normalized", "bullish", "trades", revised, event_journal_only=True)
    assert len(reads) == 1
    assert pd.read_parquet(reads[0]).price.tolist() == [99.]


@pytest.mark.parametrize("error", [PermissionError("read refused"), ValueError("invalid parquet")])
def test_existing_hour_read_failure_preserves_facts_and_successful_hour_checkpoint(tmp_path, monkeypatch, error):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    old = pd.DataFrame({"exchange": ["bybit"] * 2, "instrument": ["BTC-TEST"] * 2,
                        "trade_id": ["old-12", "old-13"], "price": [10., 20.],
                        "timestamp": ["2026-10-20T12:00Z", "2026-10-20T13:00Z"]})
    last = repository._write_trade_events("normalized", "bybit", old)
    original = last.read_bytes()
    incoming = old.assign(trade_id=["new-12", "new-13"], price=[11., 21.])
    read = repository._trade_event_frame
    def blocked(path):
        if path == last:
            raise error
        return read(path)
    checkpoints = {}
    with monkeypatch.context() as patch:
        patch.setattr(repository, "_trade_event_frame", blocked)
        with pytest.raises(type(error), match=str(error)):
            repository._write_trade_events("normalized", "bybit", incoming, hour_checkpoints=checkpoints)
    assert last.read_bytes() == original
    assert set(checkpoints) == {"2026-10-20T12:00:00+00:00"}
    repository._write_trade_events("normalized", "bybit", incoming, hour_checkpoints=checkpoints)
    paths = list(last.parents[3].rglob("events.parquet"))
    assert set(pd.concat([pd.read_parquet(path) for path in paths]).trade_id) == {"old-12", "old-13", "new-12", "new-13"}


def test_lookup_grouping_preserves_exact_legacy_rows_and_order(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame({"underlying": ["btc", "ETH", "BTC", None, "", " SOL ", "SOL"],
                          "price": range(7)}, index=[9, 9, 1, 4, 3, 2, 8])
    before = frame.copy(deep=True)
    expected = []
    values = frame.underlying.dropna().astype(str).str.strip()
    for value in values.loc[values.ne("")].unique():
        selected = frame.loc[frame.underlying.astype(str).str.upper().eq(value.upper())]
        if not selected.empty:
            expected.append((value, selected))
    writes = []
    monkeypatch.setattr(repository, "_write_index", lambda _l, _e, _d, _c, value, selected: writes.append((value, selected)))
    repository._update_lookup_indexes("normalized", "bybit", "trades", frame)
    assert [value for value, _ in writes] == [value for value, _ in expected]
    for (_, actual), (_, reference) in zip(writes, expected):
        pd.testing.assert_frame_equal(actual, reference, check_exact=True)
    pd.testing.assert_frame_equal(frame, before, check_exact=True)


def test_serial_parquet_reader_preserves_pandas_schema_index_attrs_and_projection(tmp_path):
    path = tmp_path / "date=2026-10-19" / "hour=18" / "sample.parquet"
    path.parent.mkdir(parents=True)
    frame = pd.DataFrame({"timestamp": pd.to_datetime(["2026-10-19T18:00Z", None]),
        "size": pd.Series([1, None], dtype="Int64"),
        "label": pd.Series(["BTC", None], dtype="string"), "price": [1., float("nan")]})
    frame.index = pd.Index([7, 8], name="native_index")
    frame.attrs = {"method": "OBSERVED", "scope": ["BTC"]}
    frame.to_parquet(path)
    for columns in (None, ["timestamp", "label"]):
        expected = pd.read_parquet(path, columns=columns)
        actual = repository_module.MarketRepository._read_parquet_frame(path, columns=columns)
        pd.testing.assert_frame_equal(actual, expected, check_exact=True)
        assert actual.attrs == expected.attrs


@pytest.mark.parametrize("dataset", ["market_option_chain_raw", "market_option_chain_aggregated"])
def test_global_chain_uses_its_complete_alias_without_redundant_underlying_indexes(tmp_path, monkeypatch, dataset):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({"underlying": ["BTC", "ETH"], "instrument": ["BTC-C", "ETH-C"],
                          "timestamp": pd.to_datetime(["2026-10-06T00:00Z"] * 2), "mark": [10., 20.]})
    monkeypatch.setattr(repository, "_write_index", lambda *_: pytest.fail("global alias duplicated into unused indexes"))
    for value in (10., 11.):
        facts.loc[0, "mark"] = value
        repository.write_frame("derived", "all", dataset, facts)
        matched = repository.latest_matching_frame("derived", "all", dataset, "underlying", "btc")
        assert matched["instrument"].tolist() == ["BTC-C"]
        assert matched["mark"].tolist() == [value]
        pd.testing.assert_frame_equal(repository.latest_frame("derived", "all", dataset), facts)


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("reordered_nullable", [False, True])
def test_replayed_subset_skips_unchanged_partition_but_preserves_revisions(tmp_path, monkeypatch, changed, reordered_nullable):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({
        "exchange": ["bybit"] * 4, "instrument": ["BTC-TEST"] * 4,
        "trade_id": [str(index) for index in range(4)],
        "timestamp": pd.date_range("2026-10-03T19:00Z", periods=4, freq="min"),
        "price": [10.0, 11.0, 12.0, 13.0],
    })
    facts["open_interest_observed_at"] = pd.Series(pd.NaT, index=facts.index, dtype="datetime64[ns, UTC]")
    path = repository._write_trade_events("normalized", "bybit", facts)
    stored = pd.read_parquet(path)
    replay = stored.iloc[[3, 1]].reset_index(drop=True)
    if reordered_nullable:
        replay = replay.loc[:, list(reversed(replay.columns))]
        replay["open_interest_observed_at"] = pd.Series([None] * len(replay), dtype="object")
    if changed:
        replay.loc[0, "price"] = 14.0
        replay.loc[0, "timestamp"] += pd.Timedelta(seconds=1)
    before = replay.copy(deep=True)
    writes = []
    write = pd.DataFrame.to_parquet

    def tracked(frame, *args, **kwargs):
        writes.append(len(frame))
        return write(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", tracked)
    repository._write_trade_events("normalized", "bybit", replay)
    assert writes == ([4] if changed else []), "An identical subset must not rewrite the whole journal"
    result = pd.read_parquet(path).set_index("trade_id")
    assert len(result) == 4
    assert result.loc["3", "price"] == (14.0 if changed else 13.0)
    pd.testing.assert_frame_equal(replay, before, check_exact=True)


@pytest.mark.parametrize("identity", ["absent", "partial"])
@pytest.mark.parametrize("revision", [False, True])
def test_native_rest_replay_compares_canonical_ids_before_rewriting_hour(tmp_path, monkeypatch, identity, revision):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({"exchange": ["bullish"] * 4, "instrument": ["BTC-TEST"] * 4,
                          "trade_id": [str(i) for i in range(4)], "price": [10., 11., 12., 13.],
                          "timestamp": [f"2026-10-20T12:0{i}:00Z" for i in range(4)],
                          "received_timestamp": "2026-10-20T12:05:00Z"})
    path = repository._write_trade_events("normalized", "bullish", facts)
    stored = pd.read_parquet(path)
    replay = facts.iloc[[1, 3]].reset_index(drop=True)
    if identity == "partial":
        replay["event_id"] = [stored.event_id.iloc[1], None]
    if revision:
        replay.loc[1, "price"] = 99.
        replay.loc[1, "received_timestamp"] = "2026-10-20T12:06:00Z"
    before = replay.copy(deep=True)
    oracle = repository_module.deduplicate_trade_events(pd.concat([stored, replay], ignore_index=True))
    writes = []
    write = pd.DataFrame.to_parquet
    def track(frame, target, *args, **kwargs):
        writes.append(target)
        return write(frame, target, *args, **kwargs)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", track)
    repository._write_trade_events("normalized", "bullish", replay)
    assert len(writes) == int(revision), "Native REST replays must not rewrite an unchanged hour"
    actual = pd.read_parquet(path)
    pd.testing.assert_frame_equal(actual.sort_values("event_id").reset_index(drop=True),
                                  oracle.sort_values("event_id").reset_index(drop=True))
    pd.testing.assert_frame_equal(replay, before, check_exact=True)


@pytest.mark.parametrize("clock", ["older_market", "older_receipt", "missing_receipt",
                                   "newer_market", "newer_receipt", "equal", "unknown", "new_column"])
@pytest.mark.parametrize("late", [False, True])
def test_journal_skips_obsolete_revisions_without_losing_new_facts(tmp_path, monkeypatch, clock, late):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({"exchange": ["bullish"] * 2, "instrument": ["BTC-TEST"] * 2,
                          "trade_id": ["one", "two"], "price": [10., 20.],
                          "timestamp": ["2026-10-20T12:05:00Z"] * 2,
                          "received_timestamp": ["2026-10-20T12:06:00Z"] * 2})
    if clock == "unknown":
        facts["received_timestamp"] = None
    path = repository._write_trade_events("normalized", "bullish", facts)
    stored = pd.read_parquet(path)
    incoming = facts.iloc[[0]].assign(price=99.)
    if clock == "older_market":
        incoming["timestamp"] = "2026-10-20T12:04:00Z"
        incoming["received_timestamp"] = "2026-10-20T12:09:00Z"
    elif clock == "older_receipt":
        incoming["received_timestamp"] = "2026-10-20T12:05:30Z"
    elif clock == "missing_receipt":
        incoming = incoming.drop(columns="received_timestamp")
    elif clock == "newer_market":
        incoming["timestamp"] = "2026-10-20T12:07:00Z"
    elif clock == "newer_receipt":
        incoming["received_timestamp"] = "2026-10-20T12:07:00Z"
    elif clock == "new_column":
        incoming["received_timestamp"] = "2026-10-20T12:05:30Z"
        incoming["native_new_field"] = "preserve schema evolution"
    if late:
        incoming = pd.concat([incoming, incoming.assign(trade_id="late", price=30.)], ignore_index=True)
    original = incoming.copy(deep=True)
    oracle = repository_module.deduplicate_trade_events(pd.concat([stored, incoming], ignore_index=True))
    writes = []
    write = pd.DataFrame.to_parquet
    def track(frame, target, *args, **kwargs):
        writes.append(target)
        return write(frame, target, *args, **kwargs)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", track)
    repository._write_trade_events("normalized", "bullish", incoming)
    obsolete = clock in {"older_market", "older_receipt", "missing_receipt"}
    assert bool(writes) == (late or not obsolete)
    actual = pd.read_parquet(path)
    pd.testing.assert_frame_equal(actual.sort_values("event_id").reset_index(drop=True),
                                  oracle.sort_values("event_id").reset_index(drop=True), check_exact=True)
    pd.testing.assert_frame_equal(incoming, original, check_exact=True)


def test_unchanged_trade_alias_does_not_rebuild_lookup_indexes(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    facts = pd.DataFrame({"exchange": ["bybit"], "instrument": ["BTC-TEST"],
                          "trade_id": ["1"], "underlying": ["BTC"], "price": [10.],
                          "timestamp": ["2026-10-03T21:00:00Z"]})
    repository.write_frame("normalized", "bybit", "trades", facts)
    monkeypatch.setattr(repository, "_update_lookup_indexes", lambda *_: pytest.fail("identical lookup index rebuilt"))
    repository.write_frame("normalized", "bybit", "trades", facts, full_trade_event_window=True)
    pd.testing.assert_frame_equal(repository.latest_frame("normalized", "bybit", "trades"), facts)


@pytest.mark.parametrize("interval", ["1m", "5m", "1d"])
def test_candle_window_limits_sql_payloads_without_changing_source_or_values(tmp_path, monkeypatch, interval):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    timestamps = pd.date_range("2026-08-01", periods=1200, freq="min", tz="UTC")
    facts = pd.DataFrame({"timestamp": timestamps, "source": "BYBIT", "symbol": "BTC",
                          "interval": interval, "close": range(1200)})
    repository.state_store.upsert_candles(facts)
    repository.state_store.upsert_candles(facts.assign(source="OKX", close=2000))
    dataset = f"spot_candles_btc_{interval}"
    full = repository.latest_frame("normalized", "all", dataset)
    calls = []
    candles = repository.state_store.candles

    def bounded(*args, **kwargs):
        calls.append(kwargs["limit"])
        return candles(*args, **kwargs)

    monkeypatch.setattr(repository.state_store, "candles", bounded)
    narrow = repository.latest_frame("normalized", "all", dataset, candle_limit=400)
    assert calls == [400], "Limit must apply before decoding discarded SQL payloads"
    pd.testing.assert_frame_equal(narrow, full.tail(400).reset_index(drop=True), check_exact=True)
    assert narrow.source.eq("OKX").all()
    assert len(repository.latest_frame("normalized", "all", dataset)) == 1200
    assert calls[-1] == (50_000 if interval == "5m" else 20_000)


@pytest.mark.parametrize("same", [False, True])
def test_event_writer_releases_consumed_partition_before_deduplication_or_next_hour(tmp_path, monkeypatch, same):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first = pd.DataFrame({
        "exchange": ["bybit"], "instrument": ["BTC-TEST"], "trade_id": ["first"],
        "event_id": ["bybit|BTC-TEST|trade_id:first"],
        "timestamp": pd.to_datetime(["2026-10-02T14:01Z"]), "price": [10.0],
    })
    repository._write_trade_events("normalized", "bybit", first)
    incoming = pd.concat([first.assign(price=10.0 if same else 11.0), first.assign(
        trade_id="next", event_id="bybit|BTC-TEST|trade_id:next", timestamp=pd.Timestamp("2026-10-02T15:01Z"),
    )], ignore_index=True)
    original = incoming.copy(deep=True)
    refs = []
    dedup_sizes = []
    read = pd.read_parquet
    deduplicate = repository_module.deduplicate_trade_events

    def read_tracked(path, *args, **kwargs):
        frame = read(path, *args, **kwargs)
        refs.append(weakref.ref(frame))
        return frame

    def deduplicate_checked(frame, **kwargs):
        assert all(ref() is None for ref in refs), "Consumed old partition remains retained by writer"
        dedup_sizes.append(len(frame))
        return deduplicate(frame, **kwargs)

    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(read_tracked))
    monkeypatch.setattr(repository_module, "deduplicate_trade_events", deduplicate_checked)
    path = repository._write_trade_events("normalized", "bybit", incoming)
    assert path is not None and "hour=15" in str(path)
    assert all(ref() is None for ref in refs)
    assert dedup_sizes == ([1] if same else [2, 1])
    pd.testing.assert_frame_equal(incoming, original)


def test_event_writer_deduplicates_only_the_owned_partition_without_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    incoming = pd.DataFrame({
        "exchange": ["bybit", "bybit"], "instrument": ["BTC-TEST", "BTC-TEST"],
        "trade_id": ["id", "id"], "timestamp": pd.to_datetime(["2026-10-02T14:01Z", "2026-10-02T14:02Z"]),
        "cross_sequence": [None, "9007199254740993"], "price": [10.0, 11.0],
    })
    original = incoming.copy(deep=True)
    deduplicate = repository_module.deduplicate_trade_events
    calls = []

    def owned(frame, *, copy=True):
        assert frame is not incoming
        assert copy is False, "The writer must not copy its already owned partition"
        calls.append(len(frame))
        return deduplicate(frame, copy=copy)

    monkeypatch.setattr(repository_module, "deduplicate_trade_events", owned)
    path = repository._write_trade_events("normalized", "bybit", incoming)
    assert calls == [2]
    stored = pd.read_parquet(path)
    assert stored["price"].tolist() == [11.0]
    assert stored["cross_sequence"].tolist() == ["9007199254740993"]
    pd.testing.assert_frame_equal(incoming, original)


@pytest.mark.parametrize("layer,exchange,dataset", [("normalized", "bybit", "trades"), ("derived", "all", "market_trades")])
def test_mixed_cross_sequences_persist_in_fact_journal_and_shared_alias(tmp_path, monkeypatch, layer, exchange, dataset) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    frame = pd.DataFrame({
        "exchange": ["bybit"] * 3, "instrument": ["BTC-TEST"] * 3,
        "trade_id": ["legacy", "observed", "missing"],
        "timestamp": pd.to_datetime(["2026-10-02T16:01Z", "2026-10-02T16:02Z", "2026-10-02T16:03Z"]),
        "cross_sequence": [24823687420.0, "9007199254740993", None],
        "price": [10.0, 11.0, 12.0], "size": [1.0, 2.0, 3.0],
    })
    original = frame.copy(deep=True)

    repository.write_frame(layer, exchange, dataset, frame)

    alias = pd.read_parquet(tmp_path / "latest" / layer / exchange / dataset / "latest.parquet")
    assert alias.cross_sequence.iloc[:2].tolist() == ["24823687420.0", "9007199254740993"]
    assert pd.isna(alias.cross_sequence.iloc[2])
    pd.testing.assert_frame_equal(alias.drop(columns="cross_sequence"), original.drop(columns="cross_sequence"))
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("sequence", ["16682216711", 16682216711, None, "9007199254740993"])
def test_trade_persistence_retains_mixed_legacy_cross_sequences(tmp_path, monkeypatch, sequence) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    partition = tmp_path / "normalized" / "bybit" / "trades" / "date=2026-10-02" / "hour=14"
    partition.mkdir(parents=True)
    old = pd.DataFrame({
        "exchange": ["bybit", "bybit"], "instrument": ["BTC-TEST", "BTC-TEST"],
        "trade_id": ["old", "old-missing"], "timestamp": pd.to_datetime(["2026-10-02T14:01Z", "2026-10-02T14:02Z"]),
        "cross_sequence": [16682216710.0, float("nan")], "price": [10.0, 11.0],
    })
    old.to_parquet(partition / "events.parquet", index=False)
    incoming = pd.DataFrame({
        "exchange": ["bybit"], "instrument": ["BTC-TEST"], "trade_id": ["new"],
        "timestamp": pd.to_datetime(["2026-10-02T14:03Z"]), "cross_sequence": [sequence], "price": [12.0],
    })
    original = incoming.copy(deep=True)

    repository.write_frame("normalized", "bybit", "trades", incoming)

    events = pd.read_parquet(partition / "events.parquet").set_index("trade_id")
    assert set(events.index) == {"old", "old-missing", "new"}
    assert events.loc["old", "cross_sequence"] == "16682216710.0"  # Preserve legacy representation, not inferred continuity.
    assert pd.isna(events.loc["old-missing", "cross_sequence"])
    if sequence is None:
        assert pd.isna(events.loc["new", "cross_sequence"])
    else:
        assert events.loc["new", "cross_sequence"] == str(sequence)
    assert events.price.to_dict() == {"old": 10.0, "old-missing": 11.0, "new": 12.0}
    latest = repository.latest_frame("normalized", "bybit", "trades")
    assert latest.trade_id.tolist() == ["new"]
    pd.testing.assert_frame_equal(incoming, original)


def test_latest_matching_frame_builds_and_reuses_underlying_index(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    source = pd.DataFrame([
        {"underlying": "BTC", "instrument": "BTC-TEST", "price": 10.0},
        {"underlying": "ETH", "instrument": "ETH-TEST", "price": 20.0},
    ])

    repository.write_frame("normalized", "venue", "option_chain", source)
    index_path = tmp_path / "indexes" / "normalized" / "venue" / "option_chain" / "underlying" / "BTC.parquet"

    assert index_path.exists()
    matched = repository.latest_matching_frame("normalized", "venue", "option_chain", "underlying", "btc")
    assert matched["instrument"].tolist() == ["BTC-TEST"]

    # The replaceable index must be sufficient even if immutable history is
    # temporarily unavailable or mounted on slower storage.
    history = tmp_path / "normalized" / "venue" / "option_chain"
    for file in history.glob("**/*.parquet"):
        file.unlink()
    cached = repository.latest_matching_frame("normalized", "venue", "option_chain", "underlying", "BTC")
    assert cached["price"].tolist() == [10.0]


def test_lookup_index_is_replaced_by_newest_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()

    repository.write_frame("normalized", "venue", "trades", pd.DataFrame([{"underlying": "BTC", "price": 1.0}]))
    repository.write_frame("normalized", "venue", "trades", pd.DataFrame([{"underlying": "BTC", "price": 2.0}]))

    matched = repository.latest_matching_frame("normalized", "venue", "trades", "underlying", "BTC")
    assert matched["price"].tolist() == [2.0]


def test_recent_frames_keeps_factual_order_and_stable_ties(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    files = []
    for name, timestamp, modified in [
        ("stale", "2026-10-01T00:00:00Z", 40),
        ("tie-first", "2026-10-02T00:00:00Z", 20),
        ("tie-second", "2026-10-02T00:00:00Z", 20),
        ("newest", "2026-10-02T00:00:00Z", 30),
        ("undated", None, 50),
    ]:
        path = tmp_path / f"{name}.parquet"
        pd.DataFrame({"timestamp": [timestamp], "identity": [name]}).to_parquet(path)
        modified_ns = 1_790_899_200_000_000_000 + modified * 1_000_000_000
        os.utime(path, ns=(modified_ns, modified_ns))
        files.append(path)
    corrupt = tmp_path / "corrupt.parquet"
    corrupt.touch()
    files.insert(0, corrupt)
    monkeypatch.setattr(repository.manifest, "files", lambda *_args, **_kwargs: files)
    result = repository.read_recent_frames("derived", "all", "option_surface", limit=3)
    assert [frame.identity.iloc[0] for frame in result] == ["newest", "tie-first", "tie-second"]
    assert repository.latest_frame("derived", "all", "option_surface").identity.iloc[0] == "newest"


def test_recent_frames_retains_only_requested_tail_while_scanning(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    files = [tmp_path / f"{index}.parquet" for index in range(8)]
    for path in files:
        path.touch()
    monkeypatch.setattr(repository.manifest, "files", lambda *_args, **_kwargs: files)
    monkeypatch.setattr(repository, "_snapshot_market_timestamp", lambda file, *_: repository._frame_market_timestamp(
        pd.DataFrame({"timestamp": [f"2026-10-02T00:00:0{repository_module.Path(file).stem}Z"]})
    ))
    references = []
    def read_frame(path, **kwargs):
        path = repository_module.Path(path)
        frame = pd.DataFrame({"timestamp": [f"2026-10-02T00:00:0{path.stem}Z"]})
        if not kwargs:
            references.append(weakref.ref(frame))
        assert sum(reference() is not None for reference in references) <= 4
        return frame
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(read_frame))
    result = repository.read_recent_frames("derived", "all", "option_surface", limit=2)
    assert [frame.timestamp.iloc[0] for frame in result] == ["2026-10-02T00:00:07Z", "2026-10-02T00:00:06Z"]
    assert sum(reference() is not None for reference in references) == 2


def test_market_order_caches_only_clocks_and_invalidates_replaced_files(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    old, new = tmp_path / "old.parquet", tmp_path / "new.parquet"
    pd.DataFrame({"timestamp": ["2026-10-01T00:00:00Z"], "identity": ["old"]}).to_parquet(old)
    pd.DataFrame({"timestamp": ["2026-10-02T00:00:00Z"], "identity": ["new"]}).to_parquet(new)
    read = pd.read_parquet
    calls = []
    def tracked(path, **kwargs):
        calls.append((str(path), kwargs.get("columns")))
        return read(path, **kwargs)
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(tracked))
    assert repository._read_market_ordered([old, new], 1)[0].identity.iloc[0] == "new"
    assert calls == [(str(new), None)]  # Constant text clocks are safe footer statistics.
    calls.clear()
    result = repository._read_market_ordered([old, new], 1)
    result[0].loc[0, "identity"] = "consumer edit"
    assert calls == [(str(new), None)]
    assert repository._read_market_ordered([old, new], 1)[0].identity.iloc[0] == "new"
    prior_mtime = old.stat().st_mtime_ns
    pd.DataFrame({"timestamp": ["2026-10-03T00:00:00Z"], "identity": ["replaced"]}).to_parquet(old)
    os.utime(old, ns=(prior_mtime + 1_000_000_000, prior_mtime + 1_000_000_000))
    assert repository._read_market_ordered([old, new], 1)[0].identity.iloc[0] == "replaced"
    assert repository._snapshot_market_timestamp.cache_info().maxsize == 8192


def test_market_order_footer_preserves_nanoseconds_and_falls_back_for_mixed_text(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    first, second, mixed = (tmp_path / name for name in ("first.parquet", "second.parquet", "mixed.parquet"))
    for path, instant in ((first, "2026-10-02T00:00:00.123456789Z"), (second, "2026-10-02T00:00:00.123456790Z")):
        pd.DataFrame({"timestamp": pd.to_datetime([instant], utc=True)}).to_parquet(path)
    assert repository._read_market_ordered([first, second], 1)[0].timestamp.iloc[0].value == pd.Timestamp("2026-10-02T00:00:00.123456790Z").value
    # Lexical max is not chronological max for text with different UTC offsets.
    pd.DataFrame({"timestamp": ["2026-10-02T05:00:00+09:00", "2026-10-02T00:00:01Z"]}).to_parquet(mixed)
    stat = mixed.stat()
    assert repository._snapshot_market_timestamp(str(mixed), stat.st_mtime_ns, stat.st_size) == pd.Timestamp("2026-10-02T00:00:01Z").value


def test_market_order_skips_payload_corruption_after_valid_footer(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    paths = [tmp_path / f"{index}.parquet" for index in range(3)]
    for index, path in enumerate(paths):
        pd.DataFrame({"timestamp": [f"2026-10-02T00:00:0{index}Z"]}).to_parquet(path)
    read = pd.read_parquet
    def tracked(path, **kwargs):
        if str(path) == str(paths[-1]) and not kwargs:
            raise ValueError("Corrupted payload despite readable footer")
        return read(path, **kwargs)
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(tracked))
    assert [frame.timestamp.iloc[0] for frame in repository._read_market_ordered(paths, 2)] == [
        "2026-10-02T00:00:01Z", "2026-10-02T00:00:00Z",
    ]


@pytest.mark.parametrize("limit", [96, 365 * 288])
def test_metric_tail_cache_is_invalidated_by_append_and_cannot_be_mutated_by_reader(tmp_path, monkeypatch, limit):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    files = [tmp_path / "first.parquet"]
    pd.DataFrame({"timestamp": ["2026-10-02T00:00:00Z"], "value": [1]}).to_parquet(files[0])
    monkeypatch.setattr(repository.manifest, "files", lambda *_args, **_kwargs: files)
    first = repository.read_recent_frames("derived", "all", "option_metrics_btc_scope", limit)
    first[0].loc[0, "value"] = 999
    read = repository._read_market_ordered
    monkeypatch.setattr(repository, "_read_market_ordered", lambda *_args, **_kwargs: pytest.fail("Unchanged metric files must not be reloaded"))
    second = repository.read_recent_frames("derived", "all", "option_metrics_btc_scope", limit)
    assert second[0].value.iloc[0] == 1
    second[0].loc[0, "value"] = 888
    assert repository.read_recent_frames("derived", "all", "option_metrics_btc_scope", limit)[0].value.iloc[0] == 1
    monkeypatch.setattr(repository, "_read_market_ordered", read)
    files.append(tmp_path / "second.parquet")
    pd.DataFrame({"timestamp": ["2026-10-02T00:15:00Z"], "value": [2]}).to_parquet(files[-1])
    payload_reads = []
    parquet_read = pd.read_parquet
    def tracked(path, **kwargs):
        payload_reads.append(str(path))
        return parquet_read(path, **kwargs)
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(tracked))
    assert repository.read_recent_frames("derived", "all", "option_metrics_btc_scope", limit)[0].value.iloc[0] == 2
    assert payload_reads == [str(files[-1])]


def test_metric_tail_cache_reuses_only_unchanged_files_and_preserves_market_order(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    repository = repository_module.MarketRepository()
    files = [tmp_path / f"{index}.parquet" for index in range(3)]
    for index, path in enumerate(files):
        pd.DataFrame({"timestamp": [f"2026-10-02T00:{index * 15:02}:00Z"], "value": [index]}).to_parquet(path)
    monkeypatch.setattr(repository.manifest, "files", lambda *_args, **_kwargs: files)
    read = lambda: repository.read_recent_frames("derived", "all", "option_metrics_btc_scope", 2)
    assert [frame.value.iloc[0] for frame in read()] == [2, 1]
    # A rewritten older file becomes the latest factual observation.
    previous = files[1].stat().st_mtime_ns
    pd.DataFrame({"timestamp": ["2026-10-02T01:00:00Z"], "value": [10]}).to_parquet(files[1])
    os.utime(files[1], ns=(previous + 1_000_000_000, previous + 1_000_000_000))
    parquet_read, calls = pd.read_parquet, []
    def tracked(path, **kwargs):
        calls.append(str(path))
        return parquet_read(path, **kwargs)
    monkeypatch.setattr(repository_module.MarketRepository, "_read_parquet_frame", staticmethod(tracked))
    assert [frame.value.iloc[0] for frame in read()] == [10, 2]
    assert calls == [str(files[1])]
    calls.clear()
    # Removing it must not resurrect the cached frame; only the uncached tail is read.
    files.pop(1).unlink()
    result = read()
    assert [frame.value.iloc[0] for frame in result] == [2, 0]
    assert calls == [str(files[0])]
    result[0].loc[0, "value"] = 999
    assert read()[0].value.iloc[0] == 2


@pytest.mark.parametrize("budget", ["entries", "bytes"])
def test_metric_tail_cache_evicts_at_first_limit(tmp_path, monkeypatch, budget):
    from collections import OrderedDict
    monkeypatch.setattr(repository_module, "CACHE_ROOT", tmp_path)
    cls = repository_module.MarketRepository
    monkeypatch.setattr(cls, "_metric_tail_cache", OrderedDict())
    monkeypatch.setattr(cls, "_metric_tail_cache_bytes", 0)
    monkeypatch.setattr(cls, "_METRIC_TAIL_CACHE_LIMIT", 1 if budget == "entries" else 64)
    frame = pd.DataFrame({"timestamp": ["2026-10-02T00:00:00Z"], "value": [1]})
    monkeypatch.setattr(cls, "_METRIC_TAIL_CACHE_MAX_BYTES", int(frame.memory_usage(deep=True).sum()) if budget == "bytes" else 32 * 1024**2)
    repository = cls()
    path = tmp_path / "metric.parquet"
    frame.to_parquet(path)
    monkeypatch.setattr(repository.manifest, "files", lambda *_args, **_kwargs: [path])
    for symbol in ("btc", "eth"):
        repository.read_recent_frames("derived", "all", f"option_metrics_{symbol}_scope", 96)
    assert len(cls._metric_tail_cache) == 1
    assert next(iter(cls._metric_tail_cache))[0].endswith("option_metrics_eth_scope")
    assert cls._metric_tail_cache_bytes <= cls._METRIC_TAIL_CACHE_MAX_BYTES
def test_canonical_fingerprints_preserve_wide_fields_clocks_and_hour_identity(tmp_path, monkeypatch):
    from app.data import repository
    from app.data.repository import MarketRepository
    monkeypatch.setattr(repository, "CACHE_ROOT", tmp_path)
    repo = MarketRepository()
    frame = pd.DataFrame([
        {"exchange": "bybit", "instrument": "BTC-C", "trade_id": "b", "price": 3., "size": 1.,
         "timestamp": pd.Timestamp("2026-10-28T13:00Z"), "native": {"b": 2, "a": [1]}, "extra": None},
        {"exchange": "bybit", "instrument": "BTC-C", "trade_id": "a", "price": 2., "size": 1.,
         "timestamp": pd.Timestamp("2026-10-28T12:00Z"), "native": {"a": [1], "b": 2}, "extra": "x"},
    ])
    digest = repo._frame_digest(frame, include_clocks=True)
    assert digest == repo._frame_digest(frame.iloc[::-1, ::-1], include_clocks=True)
    assert digest != repo._frame_digest(frame.assign(extra="changed"), include_clocks=True)
    assert digest != repo._frame_digest(frame.assign(timestamp=frame.timestamp + pd.Timedelta(seconds=1)), include_clocks=True)
    checkpoints = {}
    repo._write_trade_events("normalized", "bybit", frame, checkpoints)
    for hour, trade in [(12, "a"), (13, "b")]:
        stored = pd.read_parquet(tmp_path / f"normalized/bybit/trades/date=2026-10-28/hour={hour}/events.parquet")
        assert stored.trade_id.tolist() == [trade]
        assert pd.Timestamp(f"2026-10-28T{hour}:00Z").isoformat() in checkpoints


def test_canonical_digest_retains_duplicate_multiplicity_and_missing_native_fields():
    repo = repository_module.MarketRepository()
    frame = pd.DataFrame({"event_id": ["a", "b", "b"], "price": [0., None, None],
                          "native": [{"b": 2, "a": [1]}, None, None]})
    digest = repo._frame_digest(frame, include_clocks=True)
    assert digest == repo._frame_digest(frame.iloc[[2, 0, 1], ::-1], include_clocks=True)
    assert digest != repo._frame_digest(frame.iloc[:2], include_clocks=True)
    assert digest != repo._frame_digest(frame.assign(price=[None, None, None]), include_clocks=True)

