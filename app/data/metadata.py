"""SQLite operational metadata; market observations remain in Parquet."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.capabilities import DataState
from app.core.config import METADATA_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MetadataStore:
    def __init__(self, path: Path = METADATA_PATH) -> None:
        self.path = path
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Opening a read connection must never request SQLite's global writer
        # lock.  Re-applying journal_mode=WAL here made even /health wait behind
        # a collector write (and could turn a browser reload into a 15 s blank
        # page).  Database-wide pragmas belong to one-time initialization.
        connection = sqlite3.connect(self.path, timeout=0.25)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=250")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def initialize(self) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS venue_status (
                    exchange TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    last_success_at TEXT,
                    last_error_at TEXT,
                    last_error TEXT,
                    latency_ms REAL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS coverage (
                    exchange TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    underlying TEXT NOT NULL DEFAULT '',
                    first_ts TEXT,
                    last_ts TEXT,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (exchange, dataset, underlying)
                );
                CREATE TABLE IF NOT EXISTS gaps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    exchange TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    underlying TEXT NOT NULL DEFAULT '',
                    start_ts TEXT,
                    end_ts TEXT,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS schema_versions (
                    dataset TEXT PRIMARY KEY,
                    version INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def set_venue_status(self, exchange: str, state: DataState, *, error: str | None = None, latency_ms: float | None = None) -> None:
        timestamp = _now()
        success = timestamp if state in {DataState.LIVE, DataState.PARTIAL_HISTORY} else None
        failure = timestamp if state == DataState.FAILED else None
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO venue_status(exchange,state,last_success_at,last_error_at,last_error,latency_ms,updated_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(exchange) DO UPDATE SET
                     state=excluded.state,
                     last_success_at=COALESCE(excluded.last_success_at,venue_status.last_success_at),
                     last_error_at=COALESCE(excluded.last_error_at,venue_status.last_error_at),
                     last_error=excluded.last_error,
                     latency_ms=excluded.latency_ms,
                     updated_at=excluded.updated_at""",
                (exchange, state.value, success, failure, error, latency_ms, timestamp),
            )

    def record_coverage(self, exchange: str, dataset: str, underlying: str, *, first_ts: str | None, last_ts: str | None, row_count: int, state: DataState) -> None:
        effective_state = DataState.FAILED if row_count <= 0 and state == DataState.LIVE else state
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO coverage(exchange,dataset,underlying,first_ts,last_ts,row_count,state,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(exchange,dataset,underlying) DO UPDATE SET
                     first_ts=COALESCE(coverage.first_ts,excluded.first_ts),
                     last_ts=excluded.last_ts,
                     row_count=excluded.row_count,
                     state=excluded.state,
                     updated_at=excluded.updated_at""",
                (exchange, dataset, underlying.upper(), first_ts, last_ts, max(0, int(row_count)), effective_state.value, _now()),
            )

    def venue_statuses(self) -> list[dict[str, object]]:
        with closing(self._connect()) as connection:
            return [dict(row) for row in connection.execute("SELECT * FROM venue_status ORDER BY exchange")]

    def coverage(self) -> list[dict[str, object]]:
        with closing(self._connect()) as connection:
            # One result avoids releasing the GIL for every row during collector load.
            return json.loads(connection.execute(
                "SELECT json_group_array(json_object("
                "'exchange',exchange,'dataset',dataset,'underlying',underlying,"
                "'first_ts',first_ts,'last_ts',last_ts,'row_count',row_count,"
                "'state',state,'updated_at',updated_at)) "
                "FROM (SELECT * FROM coverage ORDER BY exchange,dataset,underlying)"
            ).fetchone()[0])

    def coverage_diagnostics(self, now: datetime | None = None) -> list[dict[str, object]]:
        """Annotate coverage rows with an explicit, machine-readable age."""
        observed_now = now or datetime.now(timezone.utc)
        annotated: list[dict[str, object]] = []
        for source in self.coverage():
            row = dict(source)
            try:
                last = datetime.fromisoformat(str(row.get("last_ts") or "").replace("Z", "+00:00"))
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                age_seconds = max(0.0, (observed_now - last.astimezone(timezone.utc)).total_seconds())
            except (TypeError, ValueError):
                age_seconds = None
            row["age_seconds"] = round(age_seconds, 3) if age_seconds is not None else None
            if int(row.get("row_count") or 0) <= 0 or age_seconds is None:
                freshness = "EMPTY"
            elif age_seconds <= 120:
                freshness = "FRESH"
            elif age_seconds <= 600:
                freshness = "DELAYED"
            else:
                freshness = "STALE"
            row["freshness"] = freshness
            annotated.append(row)
        return annotated

    def gaps(self) -> list[dict[str, object]]:
        with closing(self._connect()) as connection:
            explicit = [dict(row) for row in connection.execute("SELECT * FROM gaps WHERE status='OPEN' ORDER BY created_at DESC")]
            coverage = [dict(row) for row in connection.execute("SELECT * FROM coverage")]
        inferred: list[dict[str, object]] = []
        stale_before = datetime.now(timezone.utc) - timedelta(minutes=10)
        for row in coverage:
            last_ts = row.get("last_ts")
            try:
                observed = datetime.fromisoformat(str(last_ts).replace("Z", "+00:00")) if last_ts else None
            except ValueError:
                observed = None
            reason = None
            if int(row.get("row_count") or 0) <= 0 or observed is None:
                reason = "No factual observations recorded"
            elif observed < stale_before:
                reason = "Latest factual observation is older than 10 minutes"
            if reason:
                inferred.append({
                    "id": None, "exchange": row["exchange"], "dataset": row["dataset"],
                    "underlying": row["underlying"], "start_ts": last_ts,
                    "end_ts": None, "reason": reason, "status": "INFERRED",
                    "created_at": _now(), "resolved_at": None,
                })
        return explicit + inferred


METADATA = MetadataStore()
