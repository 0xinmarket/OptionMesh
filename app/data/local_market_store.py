"""Bounded SQLite state/event store for the desktop terminal.

The filesystem lake remains useful for immutable Parquet events and sparse
checkpoints. Mutable contract state and repeatedly requested candle windows do
not belong there: writing them as UUID snapshots creates thousands of mostly
identical small files. This store gives those datasets deterministic UPSERT
semantics while keeping the repository's public DataFrame contracts intact.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock

import pandas as pd


_VOLATILE_FIELDS = {"timestamp", "exchange_timestamp", "received_timestamp", "updated_at"}


def _json_value(value: object) -> object:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value


def _record_json(record: dict[str, object]) -> str:
    return json.dumps({str(key): _json_value(value) for key, value in record.items()}, sort_keys=True, separators=(",", ":"), default=str)


def _frame_records(frame: pd.DataFrame):
    """Keep pandas scalar conversion without retaining every row dictionary."""
    for start in range(0, len(frame), 512):
        yield from frame.iloc[start:start + 512].to_dict("records")


def _text_or_default(value: object, default: str) -> str:
    normalized = _json_value(value)
    if normalized is None:
        return default.upper()
    text = str(normalized).strip()
    return text.upper() if text and text.lower() not in {"nan", "none", "null"} else default.upper()


def _market_ns(value: object, fallback: int) -> int:
    if isinstance(value, pd.Timestamp):
        return int(value.value) if pd.notna(value) else fallback
    parsed: datetime | None = None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            pass
    if parsed is not None:
        observed = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        delta = observed.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
        return ((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1_000
    observed = pd.to_datetime(value, errors="coerce", utc=True)
    return int(observed.value) if pd.notna(observed) else fallback


class LocalMarketStore:
    """Single-file WAL store for current state, candle facts and chain deltas."""

    def __init__(self, cache_root: Path) -> None:
        self.path = cache_root / "market_state.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._guard = RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=15000")
        connection.execute("PRAGMA temp_store=MEMORY")
        return connection

    def _read_connect(self) -> sqlite3.Connection:
        """Open an immutable-intent reader that never waits on a writer.

        SQLite WAL permits concurrent readers. The previous generic
        connection nevertheless carried a 15-second busy timeout intended for
        writes, so a chart could wait behind maintenance from another launcher.
        Read-only URI mode prevents accidental write locks and fails quickly;
        callers can then use their already rendered browser response.
        """
        connection = sqlite3.connect(self.path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.25)
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA busy_timeout=250")
        connection.execute("PRAGMA temp_store=MEMORY")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection, connection:
            # Changing journal mode takes an exclusive database lock. Doing it
            # on every short-lived read connection made harmless concurrent
            # API requests wait for the full 15-second busy timeout. Set it
            # once when the process-level store is created instead.
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS candles (
                    source TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    interval_name TEXT NOT NULL,
                    timestamp_ns INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY(source, symbol, interval_name, timestamp_ns)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS candles_lookup
                    ON candles(symbol, interval_name, timestamp_ns DESC);

                CREATE TABLE IF NOT EXISTS contract_state (
                    exchange_name TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    market_timestamp_ns INTEGER NOT NULL,
                    content_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY(exchange_name, dataset, instrument)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS contract_state_lookup
                    ON contract_state(exchange_name, dataset, market_timestamp_ns DESC);
                CREATE INDEX IF NOT EXISTS contract_state_dataset_lookup
                    ON contract_state(dataset, market_timestamp_ns DESC);

                CREATE TABLE IF NOT EXISTS contract_generations (
                    exchange_name TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    replaced_at_ns INTEGER NOT NULL,
                    row_count INTEGER NOT NULL,
                    PRIMARY KEY(exchange_name, dataset)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS contract_changes (
                    exchange_name TEXT NOT NULL,
                    dataset TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    observed_at_ns INTEGER NOT NULL,
                    content_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY(exchange_name, dataset, instrument, content_hash)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS contract_changes_time
                    ON contract_changes(observed_at_ns);
                """
            )

    @staticmethod
    def _candle_identity(frame: pd.DataFrame) -> tuple[str, str, str]:
        source = str(frame.get("source", pd.Series(["UNKNOWN"])).iloc[-1]).upper()
        symbol = str(frame.get("symbol", pd.Series(["UNKNOWN"])).iloc[-1]).upper()
        interval = str(frame.get("interval", pd.Series(["UNKNOWN"])).iloc[-1]).lower()
        return source, symbol, interval

    def upsert_candles(self, frame: pd.DataFrame) -> int:
        if frame.empty or "timestamp" not in frame:
            return 0
        source, symbol, interval = self._candle_identity(frame)
        records: list[tuple[str, str, str, int, str]] = []
        for record in _frame_records(frame):
            timestamp_ns = _market_ns(record.get("timestamp"), -1)
            if timestamp_ns < 0:
                continue
            record["timestamp"] = pd.Timestamp(timestamp_ns, tz="UTC").isoformat()
            record.setdefault("source", source)
            record.setdefault("symbol", symbol)
            record.setdefault("interval", interval)
            records.append((source, symbol, interval, timestamp_ns, _record_json(record)))
        if not records:
            return 0
        with self._guard, closing(self._connect()) as connection, connection:
            for start in range(0, len(records), 128):
                batch = records[start:start + 128]
                connection.execute(
                    "INSERT INTO candles(source,symbol,interval_name,timestamp_ns,payload_json) VALUES "
                    + ",".join("(?,?,?,?,?)" for _ in batch) + " "
                    "ON CONFLICT(source,symbol,interval_name,timestamp_ns) DO UPDATE SET "
                    "payload_json=excluded.payload_json WHERE candles.payload_json != excluded.payload_json",
                    tuple(value for row in batch for value in row),
                )
        return len(records)

    def candles(self, symbol: str, interval: str, limit: int = 20_000) -> pd.DataFrame:
        with closing(self._read_connect()) as connection, connection:
            source_row = connection.execute(
                "SELECT source FROM candles WHERE symbol=? AND interval_name=? "
                "ORDER BY timestamp_ns DESC, source DESC LIMIT 1",
                (symbol.upper(), interval.lower()),
            ).fetchone()
            if source_row is None:
                return pd.DataFrame()
            batches = connection.execute(
                "SELECT json_group_array(payload_json) FROM ("
                "SELECT payload_json, (ROW_NUMBER() OVER (ORDER BY timestamp_ns)-1)/128 AS batch FROM ("
                "SELECT timestamp_ns,payload_json FROM candles WHERE source=? AND symbol=? AND interval_name=? "
                "ORDER BY timestamp_ns DESC LIMIT ?)) GROUP BY batch ORDER BY batch",
                (str(source_row[0]), symbol.upper(), interval.lower(), max(1, int(limit))),
            )
            frame = pd.DataFrame(json.loads(payload) for row in batches for payload in json.loads(row[0]))
        if "timestamp" in frame:
            frame["timestamp"] = pd.to_datetime(
                frame["timestamp"], format="mixed", errors="coerce", utc=True
            )
        return frame

    @staticmethod
    def _instrument(record: dict[str, object], index: int) -> str:
        direct = record.get("instrument") or record.get("instrument_name")
        if direct is not None and str(direct).strip():
            identity = str(direct)
            settlement = _text_or_default(record.get("settlement_currency"), "")
            if settlement:
                return f"{identity}|settlement:{settlement}"
            return identity
        underlying = record.get("underlying") or record.get("symbol")
        if underlying is not None and not any(record.get(key) is not None for key in ("expiry", "strike", "option_type")):
            return str(underlying)
        composite = [record.get(key) for key in ("underlying", "expiry", "strike", "option_type")]
        rendered = "|".join("" if value is None else str(value) for value in composite)
        return rendered if rendered.strip("|") else f"ROW-{index}"

    def upsert_contract_state(
        self,
        exchange: str,
        dataset: str,
        frame: pd.DataFrame,
        *,
        journal_changes: bool = False,
        full_replace: bool = False,
    ) -> tuple[int, int]:
        exchange_key = str(exchange).strip().lower()
        if frame.empty and not full_replace:
            return 0, 0
        now_ns = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
        state_rows: list[tuple[str, str, str, int, str, str]] = []
        change_rows: list[tuple[str, str, str, int, str, str]] = []
        # Preparing immutable payloads needs no SQLite lock. Keep the shared
        # writer available to candles/quotes while a large chain is converted.
        for index, record in enumerate(_frame_records(frame)):
            row_exchange = str(record.get("exchange") or exchange).strip().lower() or exchange
            instrument = self._instrument(record, index)
            canonical = {key: _json_value(value) for key, value in record.items() if key not in _VOLATILE_FIELDS}
            payload = _record_json(record)
            content_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
            observed_ns = _market_ns(record.get("timestamp"), now_ns)
            state_rows.append((row_exchange, dataset, instrument, observed_ns, content_hash, payload))
        with self._guard, closing(self._connect()) as connection, connection:
            if journal_changes or full_replace:
                kept = 0
                for start in range(0, len(state_rows), 128):
                    batch = state_rows[start:start + 128]
                    identities: dict[str, set[str]] = {}
                    for row_exchange, _dataset, instrument, *_rest in batch:
                        identities.setdefault(row_exchange, set()).add(instrument)
                    previous_rows = {}
                    # Return one bounded SQL row too: iterating a cursor still
                    # hands the GIL back to CPU workers for every contract.
                    for row_exchange, instruments in identities.items():
                        placeholders = ",".join("?" for _ in instruments)
                        previous_rows.update({
                            (row_exchange, instrument): (content_hash, observed_ns)
                            for instrument, content_hash, observed_ns in json.loads(connection.execute(
                                "SELECT json_group_array(json_array(instrument, content_hash, market_timestamp_ns)) FROM contract_state "
                                f"WHERE exchange_name=? AND dataset=? AND instrument IN ({placeholders})",
                                (row_exchange, dataset, *sorted(instruments)),
                            ).fetchone()[0])
                        })
                    for row in batch:
                        row_exchange, _dataset, instrument, observed_ns, content_hash, _payload = row
                        previous = previous_rows.get((row_exchange, instrument))
                        if previous is not None and observed_ns < int(previous[1]):
                            continue
                        state_rows[kept] = row
                        kept += 1
                        if journal_changes and (previous is None or str(previous[0]) != content_hash):
                            change_rows.append(row)
                del state_rows[kept:]
            replace = full_replace and (frame.empty or bool(state_rows))
            if replace:
                if state_rows:
                    incoming_by_exchange: dict[str, set[str]] = {}
                    for row_exchange, _dataset, instrument, *_rest in state_rows:
                        incoming_by_exchange.setdefault(row_exchange, set()).add(instrument)
                    for row_exchange, instruments in incoming_by_exchange.items():
                        placeholders = ",".join("?" for _ in instruments)
                        connection.execute(
                            f"DELETE FROM contract_state WHERE exchange_name=? AND dataset=? AND instrument NOT IN ({placeholders})",
                            (row_exchange, dataset, *sorted(instruments)),
                        )
                    if exchange_key == "all":
                        venue_placeholders = ",".join("?" for _ in incoming_by_exchange)
                        connection.execute(
                            f"DELETE FROM contract_state WHERE dataset=? AND exchange_name NOT IN ({venue_placeholders})",
                            (dataset, *sorted(incoming_by_exchange)),
                        )
                elif exchange_key == "all":
                    connection.execute("DELETE FROM contract_state WHERE dataset=?", (dataset,))
                else:
                    connection.execute(
                        "DELETE FROM contract_state WHERE exchange_name=? AND dataset=?",
                        (exchange_key, dataset),
                    )
            accepted = 0
            # One SQLite step per bounded batch avoids yielding the GIL for
            # every contract while other market workers are CPU-bound.
            for start in range(0, len(state_rows), 128):
                batch = state_rows[start:start + 128]
                accepted += connection.execute(
                    """INSERT INTO contract_state(exchange_name,dataset,instrument,market_timestamp_ns,content_hash,payload_json)
                   VALUES """ + ",".join("(?,?,?,?,?,?)" for _ in batch) + """
                   ON CONFLICT(exchange_name,dataset,instrument) DO UPDATE SET
                     market_timestamp_ns=excluded.market_timestamp_ns,
                     content_hash=excluded.content_hash,
                     payload_json=excluded.payload_json
                   WHERE excluded.market_timestamp_ns >= contract_state.market_timestamp_ns""",
                    tuple(value for row in batch for value in row),
                ).rowcount
            connection.executemany(
                "INSERT OR IGNORE INTO contract_changes(exchange_name,dataset,instrument,observed_at_ns,content_hash,payload_json) VALUES(?,?,?,?,?,?)",
                change_rows,
            )
            if replace:
                row_count = int(connection.execute(
                    "SELECT COUNT(*) FROM contract_state WHERE exchange_name=? AND dataset=?",
                    (exchange_key, dataset),
                ).fetchone()[0])
                connection.execute(
                    "INSERT INTO contract_generations(exchange_name,dataset,replaced_at_ns,row_count) VALUES(?,?,?,?) "
                    "ON CONFLICT(exchange_name,dataset) DO UPDATE SET replaced_at_ns=excluded.replaced_at_ns,row_count=excluded.row_count",
                    (exchange_key, dataset, now_ns, row_count),
                )
        return accepted, len(change_rows)

    def has_contract_generation(self, exchange: str, dataset: str) -> bool:
        with closing(self._read_connect()) as connection, connection:
            row = connection.execute(
                "SELECT 1 FROM contract_generations WHERE exchange_name=? AND dataset=?",
                (exchange.strip().lower(), dataset),
            ).fetchone()
        return row is not None

    def clear_contract_changes(self) -> int:
        with self._guard, closing(self._connect()) as connection, connection:
            removed = connection.execute("DELETE FROM contract_changes").rowcount
        return max(0, removed)

    def compact(self) -> None:
        """Return free pages to disk after an explicit maintenance migration."""
        with self._guard, closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            connection.execute("VACUUM")

    def contract_state(self, exchange: str, dataset: str) -> pd.DataFrame:
        query = ("SELECT payload_json, (ROW_NUMBER() OVER (ORDER BY market_timestamp_ns DESC)-1)/128 AS batch "
                 "FROM contract_state WHERE dataset=?")
        parameters: tuple[object, ...] = (dataset,)
        if exchange.lower() != "all":
            query += " AND exchange_name=?"
            parameters = (dataset, exchange.lower())
        with closing(self._read_connect()) as connection, connection:
            # Batch the SQLite/Python hand-offs without retaining all serialized payloads.
            batches = connection.execute(
                f"SELECT json_group_array(payload_json) FROM ({query}) GROUP BY batch ORDER BY batch", parameters,
            )
            frame = pd.DataFrame(json.loads(payload) for row in batches for payload in json.loads(row[0]))
        # JSON stringifies normalized clocks; native expiry/epoch fields are not
        # part of this list and keep their original units and identity.
        for column in ("timestamp", "exchange_timestamp", "received_timestamp",
                       "index_received_timestamp", "index_observed_at", "open_interest_observed_at",
                       "spot_observed_at", "quote_rate_observed_at", "volume_observed_at"):
            if column in frame:
                frame[column] = pd.to_datetime(
                    frame[column], format="mixed", errors="coerce", utc=True
                )
        return frame

    def prune(
        self,
        candle_days: int = 90,
        change_days: int = 7,
        long_candle_days: int = 3650,
        now: datetime | None = None,
    ) -> dict[str, int]:
        observed = now or datetime.now(timezone.utc)
        candle_cutoff = int((observed - timedelta(days=max(1, candle_days))).timestamp() * 1_000_000_000)
        vi_candle_cutoff = int((observed - timedelta(days=max(150, candle_days))).timestamp() * 1_000_000_000)
        long_candle_cutoff = int((observed - timedelta(days=max(1, long_candle_days))).timestamp() * 1_000_000_000)
        change_cutoff = int((observed - timedelta(days=max(1, change_days))).timestamp() * 1_000_000_000)
        with self._guard, closing(self._connect()) as connection, connection:
            candles = connection.execute(
                "DELETE FROM candles WHERE "
                "(interval_name IN ('1d','1w') AND timestamp_ns < ?) OR "
                "(interval_name = '5m' AND timestamp_ns < ?) OR "
                "(interval_name NOT IN ('1d','1w','5m') AND timestamp_ns < ?)",
                (long_candle_cutoff, vi_candle_cutoff, candle_cutoff),
            ).rowcount
            changes = connection.execute("DELETE FROM contract_changes WHERE observed_at_ns < ?", (change_cutoff,)).rowcount
            # A checkpoint cannot run while the connection still owns the
            # DELETE transaction. Commit first; PASSIVE then remains safe when
            # a collector or API reader is concurrently using the WAL.
            connection.commit()
            connection.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return {"candles": max(0, candles), "contract_changes": max(0, changes)}

    def stats(self) -> dict[str, int]:
        with closing(self._read_connect()) as connection, connection:
            return {
                "candles": int(connection.execute("SELECT COUNT(*) FROM candles").fetchone()[0]),
                "contract_state": int(connection.execute("SELECT COUNT(*) FROM contract_state").fetchone()[0]),
                "contract_changes": int(connection.execute("SELECT COUNT(*) FROM contract_changes").fetchone()[0]),
                "bytes": self.path.stat().st_size if self.path.exists() else 0,
            }


_instances: dict[Path, LocalMarketStore] = {}
_instances_guard = RLock()


def local_market_store(cache_root: Path) -> LocalMarketStore:
    """Return one process-wide store so every writer shares the same lock."""
    resolved = cache_root.resolve()
    with _instances_guard:
        store = _instances.get(resolved)
        if store is None:
            store = LocalMarketStore(resolved)
            _instances[resolved] = store
        return store
