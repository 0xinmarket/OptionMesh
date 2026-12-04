"""Global SQLite index for immutable market-cache snapshots."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock, Thread


_REBUILD_AFTER = timedelta(hours=24)
_LAYERS = ("raw", "normalized", "aggregated", "derived")


class CacheManifest:
    """Incremental file catalogue avoiding repeated traversal of a large cache."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.path = self.root / "manifest.sqlite3"
        self._guard = RLock()
        self._rebuilding = False
        self.root.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=15000")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection, connection:
            # Journal mode is persistent. Re-negotiating it on every manifest
            # registration creates needless lock traffic during collection.
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    path TEXT PRIMARY KEY,
                    layer TEXT NOT NULL,
                    exchange_name TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    suffix TEXT NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    size_bytes INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS snapshots_lookup
                    ON snapshots(layer, exchange_name, dataset, suffix, mtime_ns DESC);
                CREATE TABLE IF NOT EXISTS rebuild_entries (
                    path TEXT PRIMARY KEY,
                    layer TEXT NOT NULL,
                    exchange_name TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    suffix TEXT NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    size_bytes INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS manifest_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def _record(self, path: Path) -> tuple[str, str, str, str, str, int, int] | None:
        try:
            resolved = path.resolve()
            relative = resolved.relative_to(self.root)
            stat = resolved.stat()
        except (OSError, ValueError):
            return None
        if len(relative.parts) < 4 or relative.parts[0] not in _LAYERS:
            return None
        layer, exchange, dataset = relative.parts[:3]
        return (relative.as_posix(), layer, exchange, dataset, resolved.suffix.lower(), stat.st_mtime_ns, stat.st_size)

    def register(self, path: Path) -> None:
        self.register_many([path])

    def register_many(self, paths: list[Path]) -> None:
        records = [record for path in paths if (record := self._record(path)) is not None]
        if not records:
            return
        with closing(self._connect()) as connection, connection:
            for record in records:
                previous = connection.execute(
                    "SELECT path, layer, exchange_name, dataset, suffix, mtime_ns, size_bytes FROM snapshots WHERE path=?",
                    (record[0],),
                ).fetchone()
                if previous != record:
                    connection.execute(
                        "INSERT OR REPLACE INTO snapshots(path, layer, exchange_name, dataset, suffix, mtime_ns, size_bytes) VALUES(?,?,?,?,?,?,?)",
                        record,
                    )

    def unregister(self, paths: list[Path]) -> None:
        relative: list[tuple[str]] = []
        for path in paths:
            try:
                relative.append((path.resolve().relative_to(self.root).as_posix(),))
            except (OSError, ValueError):
                continue
        if relative:
            with closing(self._connect()) as connection, connection:
                connection.executemany("DELETE FROM snapshots WHERE path=?", relative)

    def files(self, layer: str, exchange: str, dataset: str, suffix: str = ".parquet", limit: int | None = None) -> list[Path]:
        query = "SELECT path FROM snapshots WHERE layer=? AND exchange_name=? AND dataset=? AND suffix=? ORDER BY mtime_ns DESC"
        parameters: list[object] = [layer, exchange, dataset, suffix]
        if limit is not None:
            query += " LIMIT ?"
            parameters.append(max(0, int(limit)))
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(query, parameters).fetchall()
        paths = [self.root / str(row[0]) for row in rows]
        available = [path for path in paths if path.is_file()]
        if len(available) != len(paths):
            missing = [(path.relative_to(self.root).as_posix(),) for path in paths if not path.is_file()]
            with closing(self._connect()) as connection, connection:
                connection.executemany("DELETE FROM snapshots WHERE path=?", missing)
        return available

    def size_bytes(self) -> int:
        with closing(self._connect()) as connection, connection:
            row = connection.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM snapshots").fetchone()
        return int(row[0] if row else 0)

    def needs_rebuild(self, now: datetime | None = None) -> bool:
        with closing(self._connect()) as connection, connection:
            row = connection.execute("SELECT value FROM manifest_metadata WHERE key='last_rebuild_at'").fetchone()
        if row is None:
            return True
        observed = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
        return (now or datetime.now(timezone.utc)) - observed > _REBUILD_AFTER

    def rebuild(self) -> int:
        """Scan once into a staging table, then merge without blocking normal reads."""
        with self._guard:
            if self._rebuilding:
                return 0
            self._rebuilding = True
        try:
            with closing(self._connect()) as connection, connection:
                connection.execute("DELETE FROM rebuild_entries")
            count = 0
            batch: list[tuple[str, str, str, str, str, int, int]] = []
            for layer in _LAYERS:
                layer_root = self.root / layer
                if not layer_root.exists():
                    continue
                for directory, _, names in os.walk(layer_root):
                    for name in names:
                        if not name.endswith((".parquet", ".json")):
                            continue
                        record = self._record(Path(directory) / name)
                        if record is not None:
                            batch.append(record)
                        if len(batch) >= 2_000:
                            self._write_rebuild_batch(batch)
                            count += len(batch)
                            batch.clear()
            if batch:
                self._write_rebuild_batch(batch)
                count += len(batch)
            rebuilt_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            with closing(self._connect()) as connection, connection:
                connection.execute("DELETE FROM snapshots")
                connection.execute(
                    "INSERT OR REPLACE INTO snapshots SELECT path, layer, exchange_name, dataset, suffix, mtime_ns, size_bytes FROM rebuild_entries"
                )
                connection.execute("DELETE FROM rebuild_entries")
                connection.execute("INSERT OR REPLACE INTO manifest_metadata(key, value) VALUES('last_rebuild_at', ?)", (rebuilt_at,))
            return count
        finally:
            with self._guard:
                self._rebuilding = False

    def _write_rebuild_batch(self, batch: list[tuple[str, str, str, str, str, int, int]]) -> None:
        with closing(self._connect()) as connection, connection:
            connection.executemany(
                "INSERT OR REPLACE INTO rebuild_entries(path, layer, exchange_name, dataset, suffix, mtime_ns, size_bytes) VALUES(?,?,?,?,?,?,?)",
                batch,
            )

    def rebuild_in_background(self) -> bool:
        if not self.needs_rebuild() or self._rebuilding:
            return False
        Thread(target=self.rebuild, name="cache-manifest-rebuild", daemon=True).start()
        return True

    def compact(self) -> None:
        """Reclaim free SQLite pages during explicit cache maintenance."""
        with self._guard, closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            connection.execute("VACUUM")


_instances: dict[Path, CacheManifest] = {}
_instances_guard = RLock()


def cache_manifest(root: Path) -> CacheManifest:
    resolved = root.resolve()
    with _instances_guard:
        instance = _instances.get(resolved)
        if instance is None:
            instance = CacheManifest(resolved)
            _instances[resolved] = instance
        return instance
