from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from threading import Event, Thread

import pandas as pd
import pytest

from app.data.local_market_store import LocalMarketStore, _frame_records, _market_ns, _record_json


def test_all_venue_contract_read_uses_dataset_index_and_preserves_market_order(tmp_path):
    store = LocalMarketStore(tmp_path / "profile #1 100%")
    store.upsert_contract_state("bybit", "underlying_quotes", pd.DataFrame([
        {"instrument": "BTC", "timestamp": "2026-10-05T12:00:00Z", "spot": 100.0},
    ]))
    store.upsert_contract_state("deribit", "underlying_quotes", pd.DataFrame([
        {"instrument": "BTC", "timestamp": "2026-10-05T13:00:00Z", "spot": 101.0},
    ]))
    store.upsert_contract_state("deribit", "option_chain", pd.DataFrame([
        {"instrument": "BTC-C", "timestamp": "2026-10-05T14:00:00Z", "spot": 999.0},
    ]))
    with closing(store._read_connect()) as connection:
        plan = " ".join(str(row[3]) for row in connection.execute(
            "EXPLAIN QUERY PLAN SELECT payload_json FROM contract_state "
            "WHERE dataset=? ORDER BY market_timestamp_ns DESC", ("underlying_quotes",),
        ))
    assert "SEARCH contract_state" in plan and "TEMP B-TREE" not in plan, plan
    assert store.contract_state("all", "underlying_quotes")["spot"].tolist() == [101.0, 100.0]


def test_candle_replay_does_not_rewrite_unchanged_facts_but_keeps_revisions(tmp_path, monkeypatch):
    connect = sqlite3.connect
    changes = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            before = self.total_changes
            result = super().execute(sql, parameters)
            if "INTO candles(" in sql:
                changes.append(self.total_changes - before)
            return result

    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **kwargs, factory=Connection))
    store = LocalMarketStore(tmp_path)
    original = _candles("DERIBIT", [100.0, 101.0])
    assert store.upsert_candles(original) == 2
    assert store.upsert_candles(original.copy()) == 2
    assert store.upsert_candles(original.assign(close=[100.0, 102.0])) == 2
    assert changes == [2, 0, 1]
    assert store.candles("BTC", "1m")["close"].tolist() == [100.0, 102.0]


def test_durable_contract_clocks_remain_parquet_compatible_with_live_rows(tmp_path):
    store = LocalMarketStore(tmp_path)
    clock = pd.Timestamp("2026-10-05T17:00:00.123456789Z")
    source = pd.DataFrame([
        {"instrument": "BTC-C", "timestamp": clock, "exchange_timestamp": clock,
         "received_timestamp": clock + pd.Timedelta(seconds=1)},
        {"instrument": "BTC-P", "timestamp": clock, "exchange_timestamp": None,
         "received_timestamp": clock + pd.Timedelta(seconds=2)},
    ])
    for column in ("index_received_timestamp", "index_observed_at", "open_interest_observed_at",
                   "spot_observed_at", "quote_rate_observed_at", "volume_observed_at"):
        source[column] = [clock, pd.NaT]
    source["source_expiry"] = 1791273600000
    store.upsert_contract_state("deribit", "option_chain", source)
    restored = store.contract_state("deribit", "option_chain").set_index("instrument")
    for column in ("timestamp", "exchange_timestamp", "received_timestamp",
                   "index_received_timestamp", "index_observed_at", "open_interest_observed_at",
                   "spot_observed_at", "quote_rate_observed_at", "volume_observed_at"):
        assert str(restored[column].dtype) == "datetime64[ns, UTC]"
    assert restored["source_expiry"].eq(1791273600000).all()
    assert restored.loc["BTC-C", "exchange_timestamp"] == clock
    assert pd.isna(restored.loc["BTC-P", "exchange_timestamp"])
    mixed = pd.concat([restored.reset_index(), source.assign(instrument=["ETH-C", "ETH-P"])])
    path = tmp_path / "mixed-live-durable.parquet"
    mixed.to_parquet(path, index=False)
    pd.testing.assert_frame_equal(pd.read_parquet(path), mixed.reset_index(drop=True))


@pytest.mark.parametrize("journal", [False, True])
@pytest.mark.parametrize("replace", [False, True])
def test_contract_preparation_does_not_block_an_unrelated_fact_write(tmp_path, monkeypatch, journal, replace) -> None:
    from app.data import local_market_store

    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame([{"instrument": "BTC-A", "timestamp": "2026-10-03T12:00:00Z", "mark": 1.0}])
    preparing, release, written = Event(), Event(), Event()
    errors = []
    records = local_market_store._frame_records

    def slow_records(frame):
        if frame is source:
            preparing.set()
            assert release.wait(timeout=5)
        yield from records(frame)

    def contracts():
        try:
            store.upsert_contract_state("deribit", "option_chain", source,
                                        journal_changes=journal, full_replace=replace)
        except Exception as error:
            errors.append(error)

    def candles():
        try:
            store.upsert_candles(_candles("DERIBIT", [100.0]))
            if not replace:
                store.upsert_contract_state("deribit", "option_chain",
                                            source.assign(timestamp="2026-10-03T13:00:00Z", mark=2.0))
            written.set()
        except Exception as error:
            errors.append(error)

    monkeypatch.setattr(local_market_store, "_frame_records", slow_records)
    preparing_thread, writing_thread = Thread(target=contracts), Thread(target=candles)
    preparing_thread.start()
    try:
        assert preparing.wait(timeout=3)
        writing_thread.start()
        assert written.wait(timeout=0.5), "pure contract preparation must not hold the shared write lock"
    finally:
        release.set()
        preparing_thread.join(timeout=5)
        if writing_thread.ident is not None:
            writing_thread.join(timeout=5)
    assert not preparing_thread.is_alive() and not writing_thread.is_alive()
    assert not errors
    assert store.contract_state("deribit", "option_chain")["mark"].tolist() == [1.0 if replace else 2.0]
    assert store.candles("BTC", "1m")["close"].tolist() == [100.0]
    assert store.stats()["contract_changes"] == (1 if journal and replace else 0)


@pytest.mark.parametrize("journal", [False, True])
@pytest.mark.parametrize("replace", [False, True])
def test_contract_upsert_batches_writes_without_redundant_previous_state_reads(tmp_path, monkeypatch, journal, replace) -> None:
    calls = {"previous": 0, "individual": 0, "batch": 0}
    connect = sqlite3.connect

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql.startswith("SELECT json_group_array(json_array(instrument, content_hash, market_timestamp_ns))"):
                calls["previous"] += 1
            if "INSERT INTO contract_state(" in sql:
                calls["batch"] += 1
            return super().execute(sql, parameters)

        def executemany(self, sql, parameters):
            if "INSERT INTO contract_state(" in sql:
                calls["individual"] += len(parameters)
            return super().executemany(sql, parameters)

    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **kwargs, factory=Connection))
    store = LocalMarketStore(tmp_path)
    seed = pd.DataFrame([
        {"instrument": name, "timestamp": "2026-10-03T12:00:00Z", "mark": value}
        for name, value in (("A", 1.0), ("B", 2.0), ("C", 3.0))
    ])
    store.upsert_contract_state("deribit", "option_chain", seed)
    calls.update(previous=0, individual=0, batch=0)
    incoming = pd.DataFrame([
        {"instrument": "A", "timestamp": "2026-10-03T11:00:00Z", "mark": 9.0},
        {"instrument": "B", "timestamp": "2026-10-03T12:00:00Z", "mark": None},
        {"instrument": "D", "timestamp": "2026-10-03T14:00:00Z", "mark": 4.0},
        {"instrument": "D", "timestamp": "2026-10-03T13:00:00Z", "mark": 8.0},
        {"instrument": "D", "timestamp": "2026-10-03T15:00:00Z", "mark": 5.0},
    ])
    assert store.upsert_contract_state("deribit", "option_chain", incoming,
                                      journal_changes=journal, full_replace=replace) == (3, 4 if journal else 0)
    retained = store.contract_state("deribit", "option_chain").set_index("instrument")
    assert set(retained.index) == ({"B", "D"} if replace else {"A", "B", "C", "D"})
    assert pd.isna(retained.loc["B", "mark"]) and retained.loc["D", "mark"] == 5.0
    assert retained.loc["D", "timestamp"] == pd.Timestamp("2026-10-03T15:00:00Z")
    if not replace:
        assert retained.loc["A", "mark"] == 1.0 and retained.loc["C", "mark"] == 3.0
    assert calls == {"previous": 1 if journal or replace else 0,
                     "individual": 0, "batch": 1}


@pytest.mark.parametrize("dataset,columns", [("contract_state", 6), ("candles", 5)])
def test_state_upsert_uses_bounded_multirow_sql_without_per_row_gil_handoffs(tmp_path, monkeypatch, dataset, columns):
    connect = sqlite3.connect
    batches = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if f"INSERT INTO {dataset}(" in sql:
                batches.append(len(parameters))
            return super().execute(sql, parameters)

        def executemany(self, sql, parameters):
            assert f"INSERT INTO {dataset}(" not in sql, "executemany releases the GIL for every fact"
            return super().executemany(sql, parameters)

    def limited_connection(*args, **kwargs):
        connection = connect(*args, **kwargs, factory=Connection)
        connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
        return connection

    monkeypatch.setattr(sqlite3, "connect", limited_connection)
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame({
        "instrument": [f"BTC-{index}" for index in range(257)],
        "timestamp": pd.date_range("2026-10-19", periods=257, freq="min", tz="UTC"),
        "source": "DERIBIT", "symbol": "BTC", "interval": "1m",
        "mark": [None if index % 2 else float(index) for index in range(257)],
    })
    if dataset == "candles":
        assert store.upsert_candles(source) == 257
        restored = store.candles("BTC", "1m").set_index("instrument")
    else:
        assert store.upsert_contract_state("deribit", "option_chain", source) == (257, 0)
        restored = store.contract_state("deribit", "option_chain").set_index("instrument")
    assert batches == [128 * columns, 128 * columns, columns]
    pd.testing.assert_series_equal(restored["mark"].sort_index(), source.set_index("instrument")["mark"].sort_index())


@pytest.mark.parametrize("journal,replace", [(True, False), (False, True)])
def test_contract_previous_state_reads_are_bounded_for_catalog_and_journal(tmp_path, monkeypatch, journal, replace):
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame({
        "instrument": [f"BTC-{index}" for index in range(257)],
        "timestamp": pd.Timestamp("2026-10-18T12:00:00Z"), "mark": 1.0,
    })
    store.upsert_contract_state("deribit", "option_chain", source)
    connect = sqlite3.connect
    reads = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            assert not sql.startswith("SELECT content_hash, market_timestamp_ns"), "catalog must not query every contract individually"
            assert not sql.startswith("SELECT instrument, content_hash"), "cursor must not hand off every contract either"
            if sql.startswith("SELECT json_group_array(json_array(instrument, content_hash, market_timestamp_ns))"):
                reads.append(len(parameters))
            return super().execute(sql, parameters)

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, **k, factory=Connection))
    assert store.upsert_contract_state("deribit", "option_chain", source.assign(
        timestamp=pd.Timestamp("2026-10-19T00:00:00Z"), mark=2.0,
    ), journal_changes=journal, full_replace=replace) == (257, 257 if journal else 0)
    assert reads == [130, 130, 3]
    assert store.contract_state("deribit", "option_chain")["mark"].eq(2.0).all()


def test_contract_lookup_batches_keep_venue_identity_and_revision_order_across_boundaries(tmp_path):
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame({
        "exchange": ["bybit" if index % 2 else "deribit" for index in range(258)],
        "instrument": [f'BTC-π"\\{index // 2}' for index in range(258)],
        "timestamp": pd.Timestamp("2026-10-18T12:00:00Z"), "mark": 1.0,
    })
    store.upsert_contract_state("all", "option_chain", source)
    incoming = source.assign(mark=2.0)
    incoming.loc[incoming.exchange.eq("deribit"), "timestamp"] -= pd.Timedelta(minutes=1)
    incoming.loc[incoming.exchange.eq("bybit"), "timestamp"] += pd.Timedelta(minutes=1)
    # A repeated identity in another SQL batch must still obey its market clock.
    incoming = pd.concat([incoming, incoming.iloc[[1]].assign(
        timestamp=pd.Timestamp("2026-10-18T11:00:00Z"), mark=99.0,
    )], ignore_index=True)
    assert store.upsert_contract_state("all", "option_chain", incoming, journal_changes=True) == (129, 129)
    assert store.contract_state("deribit", "option_chain")["mark"].eq(1.0).all()
    assert store.contract_state("bybit", "option_chain")["mark"].eq(2.0).all()
    assert store.stats()["contract_changes"] == 129


def test_contract_batch_failure_rolls_back_state_and_full_replacement(tmp_path, monkeypatch) -> None:
    connect = sqlite3.connect
    fail = [False]

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)
            if fail[0] and "INSERT INTO contract_state(" in sql:
                raise RuntimeError("controlled contract batch failure")
            return result

    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **kwargs, factory=Connection))
    store = LocalMarketStore(tmp_path)
    first = pd.DataFrame([
        {"instrument": "A", "timestamp": "2026-10-03T12:00:00Z", "mark": 1.0},
        {"instrument": "B", "timestamp": "2026-10-03T12:00:00Z", "mark": 2.0},
    ])
    store.upsert_contract_state("deribit", "option_chain", first, journal_changes=True)
    before = store.contract_state("deribit", "option_chain")
    fail[0] = True
    with pytest.raises(RuntimeError, match="contract batch failure"):
        store.upsert_contract_state("deribit", "option_chain", first.iloc[:1].assign(mark=9.0),
                                    journal_changes=True, full_replace=True)
    pd.testing.assert_frame_equal(store.contract_state("deribit", "option_chain"), before)
    assert store.stats()["contract_changes"] == 2
    assert not store.has_contract_generation("deribit", "option_chain")


@pytest.mark.parametrize("replace", [False, True])
def test_contract_later_sql_batch_failure_rolls_back_every_earlier_batch(tmp_path, monkeypatch, replace):
    store = LocalMarketStore(tmp_path)
    original = pd.DataFrame({
        "instrument": [f"BTC-{index}" for index in range(257)],
        "timestamp": pd.Timestamp("2026-10-18T12:00:00Z"), "mark": 1.0,
    })
    store.upsert_contract_state("deribit", "option_chain", original, journal_changes=True)
    before = store.contract_state("deribit", "option_chain")
    connect = sqlite3.connect
    batches = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)
            if "INSERT INTO contract_state(" in sql:
                batches.append(1)
                if len(batches) == 2:
                    raise RuntimeError("controlled second batch failure")
            return result

    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **kwargs, factory=Connection))
    with pytest.raises(RuntimeError, match="second batch"):
        store.upsert_contract_state("deribit", "option_chain", original.assign(
            timestamp=pd.Timestamp("2026-10-19T00:00:00Z"), mark=9.0,
        ), journal_changes=True, full_replace=replace)
    pd.testing.assert_frame_equal(store.contract_state("deribit", "option_chain"), before)
    assert store.stats()["contract_changes"] == 257
    assert not store.has_contract_generation("deribit", "option_chain")


@pytest.mark.parametrize("fail", [False, True])
def test_store_closes_read_write_connections_without_losing_commit_or_rollback(tmp_path, monkeypatch, fail) -> None:
    opened = []
    connect = sqlite3.connect

    class Connection(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)
            if fail and "INSERT INTO candles" in sql:
                raise RuntimeError("controlled write failure after insert")
            return result

    def tracked_connect(*args, **kwargs):
        connection = connect(*args, **kwargs, factory=Connection)
        # Other tests can leave a background store worker alive; measure only
        # this store, without weakening its exact connection/closure checks.
        database = str(args[0]).replace("\\", "/")
        expected = tmp_path / "market_state.sqlite3"
        if database in {expected.as_posix(), expected.as_uri() + "?mode=ro"}:
            opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", tracked_connect)
    store = LocalMarketStore(tmp_path)
    if fail:
        with pytest.raises(RuntimeError, match="controlled write failure"):
            store.upsert_candles(_candles("DERIBIT", [100.0]))
    else:
        store.upsert_candles(_candles("DERIBIT", [100.0]))
    assert store.stats()["candles"] == (0 if fail else 1)
    assert len(store.candles("BTC", "1m")) == (0 if fail else 1)
    assert len(opened) == 4
    assert all(connection.closed for connection in opened)
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


def test_candle_later_batch_failure_keeps_previous_facts_atomically(tmp_path, monkeypatch):
    store = LocalMarketStore(tmp_path)
    source = _candles("DERIBIT", [100.0] * 257).assign(
        timestamp=pd.date_range("2026-10-18", periods=257, freq="min", tz="UTC"),
    )
    store.upsert_candles(source)
    before = store.candles("BTC", "1m")
    connect = sqlite3.connect
    batches = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)
            if "INSERT INTO candles(" in sql:
                batches.append(1)
                if len(batches) == 2:
                    raise RuntimeError("controlled second candle batch failure")
            return result

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, **k, factory=Connection))
    with pytest.raises(RuntimeError, match="second candle batch"):
        store.upsert_candles(source.assign(close=200.0))
    pd.testing.assert_frame_equal(store.candles("BTC", "1m"), before)


def test_iso_market_timestamp_uses_bounded_stdlib_path(monkeypatch) -> None:
    monkeypatch.setattr(pd, "to_datetime", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("slow fallback")))

    assert _market_ns("2026-09-29T02:30:20.447Z", -1) == 1_790_649_020_447_000_000


def test_contract_reader_does_not_materialize_all_json_strings(tmp_path, monkeypatch) -> None:
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame([
        {"instrument": "BTC-A", "timestamp": "2026-08-12T19:00:00Z", "mark": 1.5},
        {"instrument": "BTC-B", "timestamp": "2026-08-12T19:01:00Z", "mark": None},
    ])
    store.upsert_contract_state("deribit", "option_chain", source)
    expected = store.contract_state("deribit", "option_chain")
    connect = sqlite3.connect

    class Cursor(sqlite3.Cursor):
        def execute(self, sql, parameters=()):
            self.contract_read = sql.startswith("SELECT payload_json FROM contract_state")
            return super().execute(sql, parameters)

        def fetchall(self):
            assert not self.contract_read, "contract payloads must be streamed from the cursor"
            return super().fetchall()

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            return self.cursor(factory=Cursor).execute(sql, parameters)

    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **kwargs, factory=Connection))
    pd.testing.assert_frame_equal(store.contract_state("deribit", "option_chain"), expected)
    assert store.contract_state("missing", "option_chain").empty


def test_contract_reader_fetches_bounded_sqlite_batches_without_changing_facts(tmp_path, monkeypatch):
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame({
        "instrument": [f"BTC-{index}" for index in range(300)],
        "timestamp": pd.date_range("2026-10-18", periods=300, freq="s", tz="UTC"),
        "mark": [None, 1.5, float("inf")] * 100,
    })
    store.upsert_contract_state("deribit", "option_chain", source)
    expected = store.contract_state("deribit", "option_chain")
    connect, fetched = store._read_connect, []
    def tracked_connect():
        connection = connect()
        def row_factory(_cursor, row):
            fetched.append(1)
            return row
        connection.row_factory = row_factory
        return connection
    monkeypatch.setattr(store, "_read_connect", tracked_connect)
    pd.testing.assert_frame_equal(store.contract_state("deribit", "option_chain"), expected)
    assert len(fetched) == 3  # 128 records per SQLite result, not 300 GIL hand-offs.


def test_candle_reader_batches_the_exact_latest_window(tmp_path, monkeypatch):
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame({
        "timestamp": pd.date_range("2026-10-18", periods=400, freq="min", tz="UTC"),
        "source": "DERIBIT", "symbol": "BTC", "interval": "1m", "close": range(400),
    })
    store.upsert_candles(source)
    expected = store.candles("BTC", "1m", 300)
    connect, fetched = store._read_connect, []
    def tracked_connect():
        connection = connect()
        def row_factory(_cursor, row):
            fetched.append(1)
            return row
        connection.row_factory = row_factory
        return connection
    monkeypatch.setattr(store, "_read_connect", tracked_connect)
    pd.testing.assert_frame_equal(store.candles("BTC", "1m", 300), expected)
    assert expected.close.tolist() == list(range(100, 400))
    assert len(fetched) == 4  # Source selection plus three bounded result batches.


@pytest.mark.parametrize("dataset", ["contracts", "candles"])
def test_state_writers_only_materialize_bounded_record_batches(tmp_path, monkeypatch, dataset) -> None:
    store = LocalMarketStore(tmp_path)
    source = pd.DataFrame({
        "instrument": [f"BTC-{index}" for index in range(1200)],
        "timestamp": pd.date_range("2026-08-12", periods=1200, freq="min", tz="UTC"),
        "source": "DERIBIT", "symbol": "BTC", "interval": "1m", "mark": 1.5,
        "nullable": pd.Series([None, 1] * 600, dtype="Int64"),
    })
    to_dict = pd.DataFrame.to_dict

    def bounded_records(frame, *args, **kwargs):
        assert len(frame) <= 512, "writer must not allocate a full list of row dictionaries"
        return to_dict(frame, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_dict", bounded_records)
    if dataset == "contracts":
        assert store.upsert_contract_state("deribit", "option_chain", source) == (1200, 0)
        restored = store.contract_state("deribit", "option_chain").sort_values("timestamp")
    else:
        assert store.upsert_candles(source) == 1200
        restored = store.candles("BTC", "1m")
    assert restored["instrument"].tolist() == source["instrument"].tolist()
    assert restored["mark"].tolist() == source["mark"].tolist()
    assert restored["nullable"].isna().tolist() == source["nullable"].isna().tolist()


def test_record_batches_preserve_pandas_scalar_and_null_conversion() -> None:
    size = 1025
    source = pd.DataFrame({
        "float32": pd.Series([1.23456789] * size, dtype="float32"),
        "nullable_int": pd.Series(([None, 1] * 513)[:size], dtype="Int64"),
        "nullable_bool": pd.Series(([None, True, False] * 342)[:size], dtype="boolean"),
        "text": pd.Series(([None, "BTC"] * 513)[:size], dtype="string"),
        "category": pd.Series(([None, "CALL", "PUT"] * 342)[:size], dtype="category"),
        "timestamp": pd.date_range("2026-10-02", periods=size, freq="min", tz="Europe/Paris"),
        "nested": [[1, None, {"venue": "bybit"}] for _ in range(size)],
    })
    expected = [_record_json(record) for record in source.to_dict("records")]
    assert [_record_json(record) for record in _frame_records(source)] == expected


def _candles(source: str, closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "timestamp": f"2026-08-12T19:0{index}:00Z",
                "open": close - 1,
                "high": close + 1,
                "low": close - 2,
                "close": close,
                "volume": 10 + index,
                "symbol": "BTC",
                "interval": "1m",
                "source": source,
            }
            for index, close in enumerate(closes)
        ]
    )


def test_candles_are_upserted_and_newest_source_wins(tmp_path) -> None:
    store = LocalMarketStore(tmp_path)
    store.upsert_candles(_candles("DERIBIT", [100.0, 101.0]))
    replacement = _candles("DERIBIT", [100.0, 105.0]).iloc[[1]]
    store.upsert_candles(replacement)

    retained = store.candles("btc", "1m")

    assert retained["close"].tolist() == [100.0, 105.0]
    assert store.stats()["candles"] == 2

    newer = _candles("OKX", [200.0, 201.0]).copy()
    newer["timestamp"] = pd.to_datetime(newer["timestamp"], utc=True) + pd.to_timedelta(10, unit="min")
    store.upsert_candles(newer)
    assert store.candles("BTC", "1m")["source"].unique().tolist() == ["OKX"]


@pytest.mark.parametrize("order", [("BINANCE", "OKX", "BYBIT"), ("BYBIT", "OKX", "BINANCE")])
def test_candle_source_selection_reads_index_head_not_whole_history(tmp_path, monkeypatch, order) -> None:
    store = LocalMarketStore(tmp_path)
    for source in order:
        frame = pd.DataFrame({
            "timestamp": pd.date_range("2026-08-01", periods=1000, freq="min", tz="UTC"),
            "close": range(1000), "source": source, "symbol": "BTC", "interval": "1m",
        })
        store.upsert_candles(frame)
    # Preserve the existing tie choice as well as all rows from that source.
    with closing(store._read_connect()) as connection:
        expected_source = connection.execute(
            "SELECT source FROM candles WHERE symbol=? AND interval_name=? "
            "GROUP BY source ORDER BY MAX(timestamp_ns) DESC LIMIT 1", ("BTC", "1m"),
        ).fetchone()[0]
    read_connect = store._read_connect
    instructions = [0]

    def bounded_read():
        connection = read_connect()
        def progress():
            instructions[0] += 100
            return int(instructions[0] > 2000)
        connection.set_progress_handler(progress, 100)
        return connection

    monkeypatch.setattr(store, "_read_connect", bounded_read)
    retained = store.candles("btc", "1M", limit=10)
    assert retained["source"].unique().tolist() == [expected_source]
    assert retained["close"].tolist() == list(range(990, 1000))
    assert instructions[0] <= 2000


def test_contract_state_only_journals_material_changes(tmp_path) -> None:
    store = LocalMarketStore(tmp_path)
    first = pd.DataFrame([{
        "exchange": "deribit", "instrument": "BTC-TEST", "timestamp": "2026-08-12T19:00:00Z", "mark": 1.0,
    }])

    assert store.upsert_contract_state("all", "option_chain", first, journal_changes=True) == (1, 1)
    assert store.upsert_contract_state(
        "all", "option_chain", first.assign(timestamp="2026-08-12T19:01:00Z"), journal_changes=True
    ) == (1, 0)
    assert store.upsert_contract_state("all", "option_chain", first.assign(mark=2.0), journal_changes=True) == (0, 0)
    assert store.upsert_contract_state(
        "all", "option_chain", first.assign(timestamp="2026-08-12T19:02:00Z", mark=2.0), journal_changes=True
    ) == (1, 1)
    assert store.stats() == {"candles": 0, "contract_state": 1, "contract_changes": 2, "bytes": store.path.stat().st_size}


def test_full_replace_contract_generation_removes_absent_rows_and_accepts_empty_snapshot(tmp_path) -> None:
    store = LocalMarketStore(tmp_path)
    first = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-A", "timestamp": "2026-08-12T19:00:00Z"},
        {"exchange": "deribit", "instrument": "BTC-B", "timestamp": "2026-08-12T19:00:00Z"},
    ])
    second = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-B", "timestamp": "2026-08-12T19:01:00Z"},
    ])

    store.upsert_contract_state("deribit", "instrument_catalog", first, full_replace=True)
    store.upsert_contract_state("deribit", "instrument_catalog", second, full_replace=True)

    retained = store.contract_state("deribit", "instrument_catalog")
    assert retained["instrument"].tolist() == ["BTC-B"]

    store.upsert_contract_state("deribit", "instrument_catalog", second.iloc[0:0], full_replace=True)
    assert store.contract_state("deribit", "instrument_catalog").empty


def test_full_replace_all_removes_an_entire_absent_venue(tmp_path) -> None:
    store = LocalMarketStore(tmp_path)
    first = pd.DataFrame([
        {"exchange": "deribit", "instrument": "BTC-A", "timestamp": "2026-08-10T12:00:00Z"},
        {"exchange": "okx", "instrument": "BTC-B", "timestamp": "2026-08-10T12:00:00Z"},
    ])
    second = first.loc[first["exchange"].eq("okx")].copy()

    store.upsert_contract_state("all", "instrument_catalog", first, full_replace=True)
    store.upsert_contract_state("all", "instrument_catalog", second, full_replace=True)

    retained = store.contract_state("all", "instrument_catalog")
    assert retained[["exchange", "instrument"]].to_dict("records") == [
        {"exchange": "okx", "instrument": "BTC-B"}
    ]


def test_contract_state_identity_includes_settlement_currency(tmp_path) -> None:
    store = LocalMarketStore(tmp_path)
    frame = pd.DataFrame([
        {
            "exchange": "deribit",
            "instrument": "BTC-TEST",
            "settlement_currency": "BTC",
            "timestamp": "2026-08-12T19:00:00Z",
        },
        {
            "exchange": "deribit",
            "instrument": "BTC-TEST",
            "settlement_currency": "USDC",
            "timestamp": "2026-08-12T19:00:00Z",
        },
    ])

    store.upsert_contract_state("deribit", "instrument_catalog", frame, full_replace=True)

    retained = store.contract_state("deribit", "instrument_catalog")
    assert sorted(retained["settlement_currency"].tolist()) == ["BTC", "USDC"]


def test_prune_removes_old_facts_but_keeps_current_contract_state(tmp_path) -> None:
    store = LocalMarketStore(tmp_path)
    old = _candles("DERIBIT", [100.0])
    old["timestamp"] = "2026-01-01T00:00:00Z"
    store.upsert_candles(old)
    chain = pd.DataFrame([{
        "instrument": "BTC-TEST", "timestamp": "2026-01-01T00:00:00Z", "mark": 1.0,
    }])
    store.upsert_contract_state("deribit", "option_chain", chain, journal_changes=True)

    removed = store.prune(
        candle_days=30,
        change_days=7,
        now=datetime(2026, 8, 13, tzinfo=timezone.utc),
    )

    assert removed == {"candles": 1, "contract_changes": 1}
    assert store.stats()["contract_state"] == 1
def test_full_replace_rejects_an_entirely_stale_generation_without_erasing_rows(tmp_path):
    store = LocalMarketStore(tmp_path)
    fresh = pd.DataFrame([{"exchange":"bybit","instrument":name,"timestamp":"2026-10-28T20:00Z","open_interest":7}
                          for name in ("BTC-A","BTC-B")])
    store.upsert_contract_state("bybit","instrument_catalog",fresh,full_replace=True)
    stale = fresh.iloc[:1].assign(timestamp="2026-10-28T19:00Z",open_interest=1)
    assert store.upsert_contract_state("bybit","instrument_catalog",stale,full_replace=True) == (0,0)
    assert set(store.contract_state("bybit","instrument_catalog").instrument) == {"BTC-A","BTC-B"}

