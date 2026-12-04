from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

import pytest

from app.data.cache_manifest import CacheManifest


def test_batch_registration_rolls_back_all_entries_on_failure(tmp_path, monkeypatch):
    manifest = CacheManifest(tmp_path)
    snapshots = [_snapshot(tmp_path, f"{i}.parquet", i) for i in range(2)]
    connect = sqlite3.connect

    class Connection(sqlite3.Connection):
        inserts = 0

        def execute(self, sql, *args):
            result = super().execute(sql, *args)
            if sql.startswith("INSERT OR REPLACE INTO snapshots"):
                self.inserts += 1
                if self.inserts == 2:
                    raise RuntimeError("second entry failure")
            return result

    monkeypatch.setattr(manifest, "_connect", lambda: connect(manifest.path, factory=Connection))
    with pytest.raises(RuntimeError, match="second entry failure"):
        manifest.register_many(snapshots)
    assert manifest.size_bytes() == 0
    assert manifest.files("normalized", "deribit", "option_chain") == []


def test_unchanged_registration_is_read_only_but_repairs_missing_or_changed_entries(tmp_path, monkeypatch):
    manifest = CacheManifest(tmp_path)
    path = tmp_path / "normalized/bybit/trades/date=2026-10-03/hour=18/events.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"observed")
    connect = manifest._connect
    statements = []

    def traced():
        connection = connect()
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(manifest, "_connect", traced)
    manifest.register(path)
    statements.clear()
    manifest.register(path)
    manifest.register(path)
    assert not any(statement.startswith("INSERT") for statement in statements), "Unchanged file registration must not acquire a write transaction"
    assert manifest.size_bytes() == 8
    path.write_bytes(b"observed revision")
    manifest.register(path)
    assert manifest.size_bytes() == 17
    assert any(statement.startswith("INSERT") for statement in statements)
    manifest.unregister([path])
    statements.clear()
    manifest.register(path)
    assert manifest.files("normalized", "bybit", "trades") == [path]
    assert any(statement.startswith("INSERT") for statement in statements)


@pytest.mark.parametrize("fail", [False, True])
def test_manifest_closes_connections_after_reads_writes_and_rollback(tmp_path, monkeypatch, fail) -> None:
    opened = []
    connect = sqlite3.connect

    class Connection(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

        def execute(self, sql, *args):
            result = super().execute(sql, *args)
            if fail and sql.startswith("INSERT OR REPLACE INTO snapshots"):
                raise RuntimeError("controlled manifest failure after insert")
            return result

    def tracked_connect(*args, **kwargs):
        if Path(args[0]).resolve() != (tmp_path / "manifest.sqlite3").resolve():
            return connect(*args, **kwargs)
        connection = connect(*args, **kwargs, factory=Connection)
        opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", tracked_connect)
    # An unrelated writer may run concurrently in the full suite. It must not
    # change the target manifest's connection count or injected rollback.
    with sqlite3.connect(tmp_path / "unrelated.sqlite3") as unrelated:
        unrelated.execute("SELECT 1")
    unrelated.close()
    manifest = CacheManifest(tmp_path)
    snapshot = _snapshot(tmp_path, "observed.parquet", 100)
    if fail:
        with pytest.raises(RuntimeError, match="controlled manifest failure"):
            manifest.register(snapshot)
    else:
        manifest.register(snapshot)
    assert manifest.files("normalized", "deribit", "option_chain") == ([] if fail else [snapshot])
    assert manifest.size_bytes() == (0 if fail else snapshot.stat().st_size)
    assert len(opened) == 4
    assert all(connection.closed for connection in opened)
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


def _snapshot(root, name: str, timestamp: int):
    path = root / "normalized" / "deribit" / "option_chain" / "date=2026-08-12" / "hour=12" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"parquet-fixture")
    os.utime(path, ns=(timestamp, timestamp))
    return path


def test_manifest_returns_newest_registered_snapshot_without_tree_scan(tmp_path) -> None:
    manifest = CacheManifest(tmp_path)
    older = _snapshot(tmp_path, "older.parquet", 100)
    newer = _snapshot(tmp_path, "newer.parquet", 200)
    manifest.register(older)
    manifest.register(newer)

    assert manifest.files("normalized", "deribit", "option_chain", limit=1) == [newer]


def test_rebuild_atomically_removes_deleted_entries_and_indexes_existing_files(tmp_path) -> None:
    manifest = CacheManifest(tmp_path)
    removed = _snapshot(tmp_path, "removed.parquet", 100)
    manifest.register(removed)
    removed.unlink()
    current = _snapshot(tmp_path, "current.parquet", 300)

    assert manifest.rebuild() == 1
    assert manifest.files("normalized", "deribit", "option_chain") == [current]
    assert manifest.needs_rebuild(datetime.now(timezone.utc)) is False
