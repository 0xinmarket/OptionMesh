from __future__ import annotations

from app.core.capabilities import DataState
from app.data.metadata import MetadataStore
from datetime import datetime, timezone


def test_sqlite_wal_status_and_coverage_are_persistent(tmp_path) -> None:
    store = MetadataStore(tmp_path / "metadata.sqlite3")
    store.set_venue_status("deribit", DataState.LIVE, latency_ms=12.5)
    store.record_coverage("deribit", "option_chain", "BTC", first_ts="2026-08-08T00:00:00Z", last_ts="2026-08-08T00:01:00Z", row_count=3, state=DataState.LIVE)
    reopened = MetadataStore(tmp_path / "metadata.sqlite3")
    assert reopened.venue_statuses()[0]["state"] == "LIVE"
    assert reopened.coverage()[0]["row_count"] == 3


def test_coverage_diagnostics_exposes_age_and_freshness(tmp_path) -> None:
    store = MetadataStore(tmp_path / "metadata.sqlite3")
    store.record_coverage("deribit", "trades", "BTC", first_ts="2026-08-08T00:00:00Z", last_ts="2026-08-08T00:09:00Z", row_count=4, state=DataState.LIVE)
    rows = store.coverage_diagnostics(datetime(2026, 8, 8, 0, 10, tzinfo=timezone.utc))
    assert rows[0]["age_seconds"] == 60.0
    assert rows[0]["freshness"] == "FRESH"


def test_coverage_reads_one_sqlite_result_without_losing_rows_or_nulls(tmp_path, monkeypatch) -> None:
    from contextlib import closing
    import sqlite3

    store = MetadataStore(tmp_path / "metadata.sqlite3")
    with closing(store._connect()) as connection, connection:
        connection.executemany(
            "INSERT INTO coverage VALUES(?,?,?,?,?,?,?,?)",
            [("venue", "chain", f"ASSET{index:03}", None, "2026-08-08T00:09:00Z", index, "LIVE", "now") for index in range(300)],
        )
        expected = [dict(row) for row in connection.execute("SELECT * FROM coverage ORDER BY exchange,dataset,underlying")]
    connect, fetched = store._connect, []
    def tracked_connect():
        connection = connect()
        def row_factory(cursor, row):
            fetched.append(1)
            return sqlite3.Row(cursor, row)
        connection.row_factory = row_factory
        return connection
    monkeypatch.setattr(store, "_connect", tracked_connect)
    assert store.coverage() == expected
    # Per-row SQLite fetches release the GIL and stall the API under collector load.
    assert len(fetched) == 1
