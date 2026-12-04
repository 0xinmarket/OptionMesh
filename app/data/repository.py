"""Append-only local Parquet repository for source and analytical datasets."""
from __future__ import annotations

from functools import lru_cache
from collections.abc import Callable, Iterator

import json
import logging
import hashlib
import os
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from heapq import nlargest
from pathlib import Path
from threading import Event, RLock, Thread
from uuid import uuid4

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import APP_CONFIG, CACHE_ROOT
from app.data.cache_manifest import cache_manifest
from app.data.file_lock import InterProcessFileLock
from app.data.local_market_store import local_market_store
from app.data.schemas import deduplicate_trade_events, timestamp_ns_series, with_trade_event_ids
from app.data.storage_policy import snapshot_policy


class MarketRepository:
    @staticmethod
    def _read_parquet_frame(path: Path, columns: list[str] | None = None) -> pd.DataFrame:
        # Small local snapshots must not fan out native workers behind the GIL.
        with pq.ParquetFile(path) as parquet:
            table = parquet.read(columns=columns, use_threads=False, use_pandas_metadata=True)
        frame = table.to_pandas(use_threads=False)
        metadata = table.schema.metadata or {}
        if b"PANDAS_ATTRS" in metadata:
            frame.attrs = json.loads(metadata[b"PANDAS_ATTRS"])
        return frame

    _last_retention_run: datetime | None = None
    _TRADE_EVENT_OVERLAP_NS = int(timedelta(minutes=5).total_seconds() * 1_000_000_000)
    _TRADE_EVENT_CACHE_LIMIT = 32
    _TRADE_EVENT_CACHE_MAX_BYTES = 96 * 1024**2
    _trade_event_cache_guard = RLock()
    _trade_event_cache: OrderedDict[str, tuple[int, int, pd.DataFrame, int]] = OrderedDict()
    _trade_event_cache_bytes = 0
    _metric_tail_cache_guard = RLock()
    _metric_tail_cache: OrderedDict = OrderedDict()
    _metric_tail_cache_bytes = 0
    _METRIC_TAIL_CACHE_LIMIT = 64
    _METRIC_TAIL_CACHE_MAX_BYTES = 32 * 1024**2
    _retention_guard = RLock()
    _retention_thread: Thread | None = None
    _retention_stop = Event()

    @classmethod
    def _cache_trade_event_frame(
        cls,
        key: str,
        modified_ns: int,
        file_size: int,
        frame: pd.DataFrame,
    ) -> None:
        retained_bytes = int(frame.memory_usage(index=True, deep=True).sum())
        with cls._trade_event_cache_guard:
            previous = cls._trade_event_cache.pop(key, None)
            if previous is not None:
                cls._trade_event_cache_bytes -= previous[3]
            cls._trade_event_cache[key] = (modified_ns, file_size, frame, retained_bytes)
            cls._trade_event_cache_bytes += retained_bytes
            while (
                len(cls._trade_event_cache) > cls._TRADE_EVENT_CACHE_LIMIT
                or cls._trade_event_cache_bytes > cls._TRADE_EVENT_CACHE_MAX_BYTES
            ):
                _, (_, _, _, evicted_bytes) = cls._trade_event_cache.popitem(last=False)
                cls._trade_event_cache_bytes -= evicted_bytes

    def _trade_event_frame(self, path: Path) -> pd.DataFrame:
        """Borrow an immutable hourly publication; never hold the LRU during I/O."""
        stat = path.stat()
        key = str(path.resolve())
        with self._trade_event_cache_guard:
            cached = self._trade_event_cache.get(key)
            if cached is not None and cached[:2] == (stat.st_mtime_ns, stat.st_size):
                self._trade_event_cache.move_to_end(key)
                return cached[2]
        frame = self._read_parquet_frame(path)
        current = path.stat()
        if (current.st_mtime_ns, current.st_size) == (stat.st_mtime_ns, stat.st_size):
            self._cache_trade_event_frame(key, stat.st_mtime_ns, stat.st_size, frame)
        return frame

    def __init__(self) -> None:
        self.manifest = cache_manifest(CACHE_ROOT)
        # Repository objects are intentionally cheap. Reusing the underlying
        # WAL store also makes its write lock effective across all services.
        self.state_store = local_market_store(CACHE_ROOT)

    @staticmethod
    def _candle_dataset(dataset: str) -> tuple[str, str] | None:
        match = re.fullmatch(r"spot_candles_(.+)_([^_]+)", dataset.lower())
        return (match.group(1).upper(), match.group(2).lower()) if match else None

    @staticmethod
    def _is_contract_state_dataset(dataset: str) -> bool:
        name = dataset.lower()
        return name in {"option_chain", "underlying_quotes", "instrument_catalog"} or name.startswith("market_option_chain_")

    @staticmethod
    def _is_current_only_dataset(dataset: str) -> bool:
        return dataset.lower() in {"underlying_quotes", "instrument_catalog", "market_trades"} or dataset.lower().startswith("volatility_history_")

    @staticmethod
    def _cache_size_bytes() -> int:
        if not CACHE_ROOT.exists():
            return 0
        total = cache_manifest(CACHE_ROOT).size_bytes()
        pending = [str(CACHE_ROOT)]
        while pending:
            try:
                with os.scandir(pending.pop()) as entries:
                    for entry in entries:
                        try:
                            if entry.is_file(follow_symlinks=False):
                                total += entry.stat(follow_symlinks=False).st_size
                            elif entry.is_dir(follow_symlinks=False):
                                if entry.path == str(CACHE_ROOT / entry.name) and entry.name in {"raw", "normalized", "aggregated", "derived"}:
                                    continue
                                pending.append(entry.path)
                        except OSError:
                            continue
            except OSError:
                # SQLite WAL/SHM files and atomic cache snapshots can disappear
                # between discovery and stat while the collector is running.
                continue
        return total

    def _enforce_quota(self) -> int:
        """Trim only reviewed reconstructible snapshots above the hard cap."""
        if self._cache_size_bytes() <= APP_CONFIG.local_cache_max_bytes:
            return 0
        from app.data.cache_maintenance import execute_legacy_cleanup, plan_legacy_cleanup

        _, candidates = plan_legacy_cleanup()
        selected: list[Path] = []
        current = self._cache_size_bytes()
        for path in sorted(candidates, key=lambda item: item.stat().st_mtime):
            selected.append(path)
            current -= path.stat().st_size
            if current <= APP_CONFIG.local_cache_target_bytes:
                break
        return execute_legacy_cleanup(selected)

    def ensure_manifest(self, background: bool = True) -> bool | int:
        return self.manifest.rebuild_in_background() if background else self.manifest.rebuild()

    @classmethod
    def request_retention_stop(cls) -> None:
        cls._retention_stop.set()

    @classmethod
    def resume_retention(cls) -> None:
        with cls._retention_guard:
            if cls._retention_stop.is_set():
                cls._last_retention_run = None
                cls._retention_stop = Event()

    def enforce_retention(self, now: datetime | None = None) -> int:
        """Remove expired immutable observations on a bounded daily cadence.

        Only dated partitions older than the configured retention window are
        removed. Current data, configuration and metadata are never targets.
        """
        stop = type(self)._retention_stop
        if not APP_CONFIG.automatic_retention_enabled or stop.is_set():
            return 0
        observed_now = now or datetime.now(timezone.utc)
        with type(self)._retention_guard:
            previous = type(self)._last_retention_run
            if previous is not None and observed_now - previous < timedelta(hours=24):
                return 0
            type(self)._last_retention_run = observed_now
        cutoffs = {
            "raw": (observed_now - timedelta(days=APP_CONFIG.raw_retention_days)).date(),
            "normalized": (observed_now - timedelta(days=APP_CONFIG.normalized_retention_days)).date(),
            "aggregated": (observed_now - timedelta(days=APP_CONFIG.snapshot_retention_days)).date(),
            "derived": (observed_now - timedelta(days=APP_CONFIG.analytical_retention_days)).date(),
        }
        removed = 0
        removed_files: list[Path] = []
        for layer, cutoff in cutoffs.items():
            if stop.is_set():
                break
            root = (CACHE_ROOT / layer).resolve()
            if not root.exists():
                continue
            # All writers use layer/venue/dataset/date/hour. Discover the date
            # headers without walking every retained hour and observation.
            for partition in root.glob("*/*/date=????-??-??"):
                try:
                    partition_date = datetime.strptime(partition.name[5:], "%Y-%m-%d").date()
                    resolved = partition.resolve()
                except (ValueError, OSError):
                    continue
                if stop.is_set():
                    break
                if partition_date >= cutoff or root not in resolved.parents:
                    continue
                journal_lock = (InterProcessFileLock(partition.parent / '.events.lock')
                                if layer == 'normalized' and partition.parent.name == 'trades' else None)
                # A replay may legitimately write an old hour; never remove its parent mid-write.
                if journal_lock is not None and not journal_lock.acquire(timeout=0.0):
                    continue
                try:
                    # Only the validated dated partition is eligible for removal.
                    for item in sorted(resolved.rglob("*"), key=lambda value: len(value.parts), reverse=True):
                        if stop.is_set():
                            break
                        if item.is_file():
                            try:
                                item.unlink(missing_ok=True)
                                removed_files.append(item)
                            except PermissionError:
                                continue
                        elif item.is_dir():
                            try:
                                item.rmdir()
                            except OSError:
                                continue
                    try:
                        resolved.rmdir()
                        removed += 1
                    except OSError:
                        pass
                finally:
                    if journal_lock is not None:
                        journal_lock.release()
        if removed_files:
            self.manifest.unregister(removed_files)
        if stop.is_set():
            return removed
        self.state_store.prune(
            candle_days=APP_CONFIG.analytical_retention_days,
            change_days=APP_CONFIG.snapshot_retention_days,
            long_candle_days=APP_CONFIG.long_candle_retention_days,
            now=observed_now,
        )
        self._enforce_quota()
        return removed

    def _schedule_retention(self) -> None:
        if not APP_CONFIG.automatic_retention_enabled or type(self)._retention_stop.is_set():
            return
        cls = type(self)
        with cls._retention_guard:
            if cls._retention_thread is not None and cls._retention_thread.is_alive():
                return
            if cls._last_retention_run is not None and datetime.now(timezone.utc) - cls._last_retention_run < timedelta(hours=24):
                return
            # ponytail: one existing daily maintenance, never under a history
            # writer's lock; no second policy or unbounded task queue.
            def maintain() -> None:
                try:
                    self.enforce_retention()
                except Exception:
                    logging.getLogger(__name__).warning("Daily cache retention failed; current observations remain writable", exc_info=True)
            cls._retention_thread = Thread(target=maintain, name="market-cache-retention", daemon=True)
            cls._retention_thread.start()

    def _partition(self, layer: str, exchange: str, dataset: str) -> Path:
        self._schedule_retention()
        now = datetime.now(timezone.utc)
        path = CACHE_ROOT / layer / exchange / dataset / f"date={now:%Y-%m-%d}" / f"hour={now:%H}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _latest_root(self, layer: str, exchange: str, dataset: str) -> Path:
        path = CACHE_ROOT / "latest" / layer / exchange / dataset
        path.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _canonical_json(payload: object) -> bytes:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")

    @staticmethod
    def _frame_digest(frame: pd.DataFrame, *, include_clocks: bool = False) -> str:
        """Hash canonical values while ignoring row and column ordering."""
        if frame.empty:
            return hashlib.sha256(b"empty-frame").hexdigest()
        prefix, hashes = MarketRepository._canonical_frame_hashes(frame, include_clocks=include_clocks)
        return hashlib.sha256(prefix + hashes.to_numpy().tobytes()).hexdigest()

    @staticmethod
    def _canonical_frame_hashes(frame: pd.DataFrame, *, include_clocks: bool = False) -> tuple[bytes, pd.Series]:
        """Normalize and sort once so hourly subsets retain the exact existing digests."""
        volatile_columns = set() if include_clocks else {"timestamp", "exchange_timestamp", "received_timestamp"}
        ordered_columns = sorted(str(column) for column in frame.columns if str(column) not in volatile_columns)
        work = frame.reindex(columns=ordered_columns)
        for column in ordered_columns:
            if pd.api.types.is_datetime64_any_dtype(work[column]):
                work[column] = pd.to_datetime(work[column], errors="coerce", utc=True).astype(str)
            elif work[column].dtype == "object":
                try:
                    values = work[column].unique()
                except TypeError:
                    values = ()  # Nested native fields retain canonical JSON conversion.
                if len(values) and all(isinstance(value, str) for value in values):
                    continue
                work[column] = work[column].map(
                    lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
                    if isinstance(value, (dict, list, tuple, set)) else str(value)
                )
        # Constant fields cannot change lexical order; still hash every field.
        sort_columns = []
        for column in ordered_columns:
            distinct = work[column].nunique(dropna=False)
            if distinct > 1:
                sort_columns.append(column)
            # A unique prefix already fixes the exact legacy lexical order.
            if distinct == len(work):
                break
        if sort_columns:
            work = work.sort_values(sort_columns, kind="stable", na_position="first")
        return "\x1f".join(ordered_columns).encode("utf-8"), pd.util.hash_pandas_object(work, index=False)

    @staticmethod
    def _trade_event_checkpoint(layer: str, exchange: str, frame: pd.DataFrame) -> dict | None:
        """Validate the exact files covering a durable input, without loading them."""
        if frame.empty or "timestamp" not in frame:
            return None
        hours = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dropna().dt.floor("h").unique()
        if not len(hours):
            return None
        files = {}
        try:
            for hour in hours:
                path = CACHE_ROOT / layer / exchange / "trades" / f"date={hour:%Y-%m-%d}" / f"hour={hour:%H}" / "events.parquet"
                stat = path.stat()
                files[hour.isoformat()] = [stat.st_mtime_ns, stat.st_size]
        except OSError:
            return None
        return files

    @classmethod
    def _incremental_trade_events(
        cls,
        frame: pd.DataFrame,
        previous: dict[str, object],
        *,
        force_full_window: bool = False,
    ) -> tuple[pd.DataFrame, dict[str, int]]:
        """Keep only unseen event tails while retaining a late-arrival overlap.

        Public REST trade pages commonly return a rolling 24-hour window.  A
        single exchange watermark is unsafe because a quiet underlying can be
        hours behind BTC.  Watermarks are therefore tracked per underlying and
        a five-minute overlap is merged idempotently into the affected hourly
        partition.
        """
        if frame.empty or "timestamp" not in frame:
            return frame.iloc[0:0].copy(), {}
        raw_watermarks = previous.get("event_watermarks_ns", {})
        if not isinstance(raw_watermarks, dict):
            raw_watermarks = {}
        watermarks = {
            str(key).upper(): int(value)
            for key, value in raw_watermarks.items()
            if isinstance(key, str)
            and isinstance(value, (int, float))
        }
        timestamps = pd.to_datetime(
            frame["timestamp"], format="mixed", errors="coerce", utc=True
        )
        valid = timestamps.notna()
        if not valid.any():
            return frame.iloc[0:0].copy(), watermarks
        if "underlying" in frame:
            roots = frame["underlying"].fillna("__ALL__").astype(str).str.strip().str.upper().replace("", "__ALL__")
        else:
            roots = pd.Series("__ALL__", index=frame.index)
        timestamp_ns = timestamp_ns_series(timestamps, index=frame.index)
        selected = pd.Series(False, index=frame.index)
        for root in roots.loc[valid].drop_duplicates():
            group = valid & roots.eq(root)
            newest = int(timestamp_ns.loc[group].max())
            previous_ns = watermarks.get(root)
            if force_full_window or previous_ns is None:
                selected.loc[group] = True
            else:
                selected.loc[group] = timestamp_ns.loc[group].ge(previous_ns - cls._TRADE_EVENT_OVERLAP_NS)
            watermarks[root] = max(previous_ns or newest, newest)
        return frame.loc[selected].copy(), watermarks

    def _write_trade_events(
        self, layer: str, exchange: str, frame: pd.DataFrame,
        hour_checkpoints: dict | None = None,
    ) -> Path | None:
        """Merge unique normalized trade facts into fixed hourly Parquet files."""
        if frame.empty or "timestamp" not in frame:
            return None
        timestamps = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True)
        valid = frame.loc[timestamps.notna()].copy()
        if valid.empty:
            return None
        # REST can supply only trade_id; compare the same identity already stored in the journal.
        valid = with_trade_event_ids(valid, copy=False)
        valid["_event_hour"] = timestamps.loc[timestamps.notna()].dt.floor("h")
        valid.reset_index(drop=True, inplace=True)
        hour_digests = {}
        if hour_checkpoints is not None:
            prefix, hashes = self._canonical_frame_hashes(valid.drop(columns="_event_hour"), include_clocks=True)
            for hour, values in hashes.groupby(valid["_event_hour"], sort=False):
                hour_digests[hour] = hashlib.sha256(prefix + values.to_numpy().tobytes()).hexdigest()
        written: Path | None = None
        publications: list[Path] = []
        event_root = CACHE_ROOT / layer / exchange / "trades"
        lock = InterProcessFileLock(event_root / ".events.lock")
        if not self._acquire_lock_with_retries(lock, attempts=10, timeout=2.0, backoff_seconds=0.10):
            raise TimeoutError(f"Could not acquire trade event lock: {lock.path}")
        try:
            for event_hour, rows in valid.groupby("_event_hour", sort=True):
                clean = rows.drop(columns="_event_hour").reset_index(drop=True)
                partition = event_root / f"date={event_hour:%Y-%m-%d}" / f"hour={event_hour:%H}"
                partition.mkdir(parents=True, exist_ok=True)
                path = partition / "events.parquet"
                hour_key = event_hour.isoformat()
                digest = hour_digests[event_hour] if hour_checkpoints is not None else None
                if path.is_file():
                    stat = path.stat()
                    checkpoint = [digest, stat.st_mtime_ns, stat.st_size]
                    # Validate under the existing event lock: a changed input,
                    # missing file or another writer's revision must still merge.
                    if hour_checkpoints is not None and hour_checkpoints.get(hour_key) == checkpoint:
                        publications.append(path)
                        written = path
                        continue
                    try:
                        previous = self._trade_event_frame(path)
                        if clean.equals(previous):
                            if hour_checkpoints is not None:
                                hour_checkpoints[hour_key] = checkpoint
                            publications.append(path)
                            written = path
                            continue
                        # REST/live overlap is usually an unchanged subset of
                        # a much larger hour. Compare exact stored values before
                        # merging/hashing and rewriting that entire partition.
                        if ("event_id" in clean and "event_id" in previous
                                and clean["event_id"].notna().all() and clean["event_id"].is_unique
                                and previous["event_id"].is_unique):
                            retained = previous.set_index("event_id", drop=False).reindex(clean["event_id"])
                            replay = retained.reindex(columns=clean.columns).reset_index(drop=True)
                            # Compare values, not round-trip dtypes or extra stored
                            # fields. Objects keep large integer/float comparisons exact.
                            try:
                                same = (clean.astype(object).eq(replay.astype(object))
                                        | (clean.isna() & replay.isna())).fillna(False).all(axis=1)
                            except (TypeError, ValueError):
                                same = pd.Series(False, index=clean.index)  # Nested native fields take the full merge path.
                            if not same.all() and clean.columns.isin(previous.columns).all():
                                # The shared arbiter always rejects a strictly older clock, before hashing ties.
                                tied = pd.Series(True, index=clean.index)
                                older = pd.Series(False, index=clean.index)
                                for column in ("timestamp", "received_timestamp"):
                                    if column not in clean and column not in retained:
                                        continue
                                    incoming_clock = timestamp_ns_series(clean.get(column, pd.Series(pd.NaT, index=clean.index)))
                                    stored_clock = timestamp_ns_series(retained.get(
                                        column, pd.Series(pd.NaT, index=retained.index)).reset_index(drop=True))
                                    older |= tied & incoming_clock.lt(stored_clock)
                                    tied &= incoming_clock.eq(stored_clock)
                                same |= older & retained["event_id"].reset_index(drop=True).notna()
                            del retained, replay
                            if same.all():
                                if hour_checkpoints is not None:
                                    hour_checkpoints[hour_key] = checkpoint
                                publications.append(path)
                                written = path
                                continue
                            # Keep new ids and potentially winning revisions, including equal-clock ties.
                            clean = clean.loc[~same].copy()
                        clean = pd.concat([previous, clean], ignore_index=True, sort=False)
                    finally:
                        previous = None  # The merged partition owns the remaining values.
                clean = deduplicate_trade_events(clean, copy=False)
                if "cross_sequence" in clean:
                    clean["cross_sequence"] = clean["cross_sequence"].astype("string")
                temporary = path.with_suffix(f".{uuid4().hex}.tmp")
                clean.to_parquet(temporary, index=False, compression="zstd")
                replaced = False
                last_error: OSError | None = None
                for attempt in range(12):
                    try:
                        temporary.replace(path)
                        replaced = True
                        break
                    except PermissionError as exc:
                        last_error = exc
                        time.sleep(min(0.05 * (attempt + 1), 0.50))
                if not replaced:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
                    if last_error is not None:
                        raise last_error
                stat = path.stat()
                if hour_checkpoints is not None:
                    hour_checkpoints[hour_key] = [digest, stat.st_mtime_ns, stat.st_size]
                self._cache_trade_event_frame(str(path.resolve()), stat.st_mtime_ns, stat.st_size, clean)
                publications.append(path)
                written = path
        finally:
            try:
                # Register successful publications even if a later hour fails.
                # One transaction avoids a WAL checkpoint/connection per hour.
                self.manifest.register_many(publications)
            finally:
                lock.release()
        return written

    @staticmethod
    def _read_metadata(metadata_path: Path) -> dict[str, object]:
        try:
            previous = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            previous = {}
        return previous if isinstance(previous, dict) else {}

    @staticmethod
    def _merge_trade_hour_checkpoints(layer: str, exchange: str, previous: object, updated: dict) -> dict:
        retained = dict(previous) if isinstance(previous, dict) else {}
        # A different writer may have replaced a partition before our alias lock.
        for hour, value in updated.items():
            try:
                observed = datetime.fromisoformat(hour)
                path = (CACHE_ROOT / layer / exchange / "trades"
                        / f"date={observed:%Y-%m-%d}" / f"hour={observed:%H}" / "events.parquet")
                stat = path.stat()
                if isinstance(value, (list, tuple)) and len(value) == 3 and list(value[1:]) == [stat.st_mtime_ns, stat.st_size]:
                    retained[hour] = value
            except (TypeError, ValueError, OSError):
                continue
        result = {}
        for hour, value in retained.items():
            try:
                observed = datetime.fromisoformat(hour)
                path = (CACHE_ROOT / layer / exchange / "trades"
                        / f"date={observed:%Y-%m-%d}" / f"hour={observed:%H}" / "events.parquet")
                if path.is_file():
                    result[hour] = value
            except (TypeError, ValueError, OSError):
                continue
        return result

    @staticmethod
    def _acquire_lock_with_retries(
        lock: InterProcessFileLock,
        *,
        attempts: int = 4,
        timeout: float = 0.75,
        backoff_seconds: float = 0.05,
    ) -> bool:
        for attempt in range(max(1, attempts)):
            if lock.acquire(timeout=timeout):
                return True
            if attempt < attempts - 1:
                time.sleep(backoff_seconds * (attempt + 1))
        return False

    def _history_due(self, metadata_path: Path, digest: str, interval_seconds: int, changed_only: bool) -> bool:
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return True
        if changed_only and metadata.get("history_digest") == digest:
            return False
        if interval_seconds <= 0:
            return True
        previous = float(metadata.get("history_written_at", 0.0) or 0.0)
        return time.time() - previous >= interval_seconds

    @staticmethod
    def _write_metadata(path: Path, digest: str, history_written: bool, previous: dict[str, object] | None = None) -> None:
        now = time.time()
        metadata = dict(previous or {})
        metadata.update({"latest_digest": digest, "latest_written_at": now})
        if history_written:
            metadata.update({"history_digest": digest, "history_written_at": now})
        temporary = path.with_suffix(f".{uuid4().hex}.tmp")
        temporary.write_text(json.dumps(metadata, separators=(",", ":")), encoding="utf-8")
        temporary.replace(path)

    @staticmethod
    def _frame_market_timestamp(frame: pd.DataFrame) -> int:
        """Return the newest factual market timestamp in a snapshot.

        More than one launcher can briefly coexist on Windows when an old
        process is protected by the OS.  File modification time is therefore
        not a safe definition of "latest": an obsolete process can write an
        older cached frame after the active collector has persisted fresh
        observations.  Ordering by the payload timestamp prevents a late
        writer from making the terminal move backwards in time.
        """
        if frame.empty or "timestamp" not in frame:
            return -1
        timestamps = pd.to_datetime(
            frame["timestamp"], format="mixed", errors="coerce", utc=True
        ).dropna()
        return int(timestamps.max().value) if not timestamps.empty else -1

    def _latest_alias_market_timestamp(self, latest_path: Path) -> int:
        if not latest_path.is_file():
            return -1
        try:
            return self._frame_market_timestamp(self._read_parquet_frame(latest_path))
        except (OSError, ValueError):
            return -1

    @staticmethod
    @lru_cache(maxsize=8192)
    def _snapshot_market_timestamp(file: str, modified_ns: int, size_bytes: int) -> int:
        # ponytail: bounded scalar metadata, not another DataFrame cache.
        # Stat identity invalidates replacements; rank by market time, not mtime.
        with pq.ParquetFile(file) as parquet:
            if "timestamp" not in parquet.schema_arrow.names:
                return -1
            column = parquet.metadata.schema.names.index("timestamp")
            typed_clock = pa.types.is_timestamp(parquet.schema_arrow.field("timestamp").type)
            maxima = []
            for index in range(parquet.metadata.num_row_groups):
                stats = parquet.metadata.row_group(index).column(column).statistics
                if stats is not None and stats.has_min_max and (typed_clock or stats.min == stats.max):
                    maxima.append(stats.max)
                elif stats is not None and stats.num_values == 0:
                    continue
                else:
                    break  # Mixed text dates or absent statistics need real clock values.
            else:
                return MarketRepository._frame_market_timestamp(pd.DataFrame({"timestamp": maxima}))
        try:
            clocks = MarketRepository._read_parquet_frame(file, columns=["timestamp"])
        except ValueError:
            clocks = MarketRepository._read_parquet_frame(file)
        return MarketRepository._frame_market_timestamp(clocks)

    def _read_market_ordered(self, files: list[Path], limit: int, *, frames_by_identity: dict | None = None) -> list[pd.DataFrame]:
        def observations():
            for file in files:
                try:
                    stat = file.stat()
                    timestamp = self._snapshot_market_timestamp(str(file), stat.st_mtime_ns, stat.st_size)
                except (OSError, ValueError):
                    continue
                yield timestamp, stat.st_mtime_ns, stat.st_size, file
        # Inspect the same factual tail, loading payloads only for selected files.
        observed = nlargest(len(files), observations(), key=lambda item: (item[0], item[1]))
        frames = []
        selected = {}
        for _, modified_ns, size_bytes, file in observed:
            if len(frames) >= limit:
                break
            try:
                identity = (str(file), modified_ns, size_bytes)
                frame = frames_by_identity.get(identity) if frames_by_identity is not None else None
                if frame is None:
                    frame = self._read_parquet_frame(file)
                frames.append(frame)
                if frames_by_identity is not None:
                    selected[identity] = frame
            except (OSError, ValueError):
                continue
        if frames_by_identity is not None:
            frames_by_identity.clear()
            frames_by_identity.update(selected)
        return frames

    def write_raw(self, exchange: str, dataset: str, payload: object) -> Path:
        digest = hashlib.sha256(self._canonical_json(payload)).hexdigest()
        latest_root = self._latest_root("raw", exchange, dataset)
        latest_path = latest_root / "latest.json"
        metadata_path = latest_root / "metadata.json"
        lock = InterProcessFileLock(latest_root / ".write.lock")
        with lock:
            try:
                previous = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                previous = {}
            record = {"received_at": datetime.now(timezone.utc).isoformat(), "exchange": exchange, "dataset": dataset, "payload": payload}
            temporary_latest = latest_path.with_suffix(f".{uuid4().hex}.tmp")
            temporary_latest.write_text(json.dumps(record, separators=(",", ":"), default=str), encoding="utf-8")
            temporary_latest.replace(latest_path)
            policy = snapshot_policy("raw", dataset)
            # Public candles are reproducible facts. Their normalized bars are
            # UPSERTed in SQLite; duplicating every REST page in RAW adds no
            # recovery value and was the largest source of snapshot churn.
            history_written = False if self._candle_dataset(dataset) or self._is_current_only_dataset(dataset) else self._history_due(
                metadata_path, digest, policy.history_interval_seconds, policy.history_on_change_only
            )
            result = latest_path
            if history_written:
                result = self._partition("raw", exchange, dataset) / f"{uuid4().hex}.json"
                temporary = result.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(record, separators=(",", ":"), default=str), encoding="utf-8")
                temporary.replace(result)
                self.manifest.register(result)
            self._write_metadata(metadata_path, digest, history_written, previous)
            return result

    def write_frame(
        self,
        layer: str,
        exchange: str,
        dataset: str,
        frame: pd.DataFrame,
        *,
        full_replace: bool = False,
        full_trade_event_window: bool = False,
        event_journal_only: bool | Callable[[], bool] = False,
    ) -> Path:
        if (layer, dataset.lower()) in {("normalized", "trades"), ("derived", "market_trades")} and "cross_sequence" in frame:
            # Diagnostic sequence, not trade identity. Keep large IDs exact and
            # nulls absent when merging legacy numeric and current text values.
            frame = frame.assign(cross_sequence=frame["cross_sequence"].astype("string"))
        native_trades = layer == "normalized" and dataset.lower() == "trades"
        if event_journal_only and not native_trades:
            raise ValueError("Journal-only persistence requires native trade facts")
        if native_trades and frame.empty:
            # A quiet root/page contains no revision of the venue's durable tape.
            return self._latest_root(layer, exchange, dataset) / "latest.parquet"
        # The durable trade checkpoint already needs clocks; reuse its hash
        # for the alias too, including receipt-only revisions after restart.
        tape_alias = layer == "derived" and dataset.lower() == "market_trades"
        digest = None if native_trades else self._frame_digest(frame, include_clocks=tape_alias)
        latest_root = self._latest_root(layer, exchange, dataset)
        latest_path = latest_root / "latest.parquet"
        metadata_path = latest_root / "metadata.json"
        lock = InterProcessFileLock(latest_root / ".write.lock")
        if native_trades:
            previous = self._read_metadata(metadata_path)
            # These explicitly labelled totals belong to the displayed window,
            # not each print. New trades must not rewrite all historical hours.
            # Keep native/ambiguous fields and the full current alias unchanged.
            derived_columns = []
            for basis, columns in (
                ("quote_volume_basis", ("bid_volume", "ask_volume", "neutral_volume")),
                ("side_premium_basis", ("bid_premium_usd", "ask_premium_usd", "neutral_premium_usd")),
            ):
                if not frame.empty and basis in frame and frame[basis].astype(str).str.startswith("OBSERVED_PRINTS").all():
                    derived_columns.extend((basis, *columns))
            event_frame = frame.drop(columns=derived_columns, errors="ignore") if derived_columns else frame
            def finish_journal_only(event_path: Path | None, checkpoints: dict) -> Path:
                if not self._acquire_lock_with_retries(lock, attempts=4, timeout=0.75, backoff_seconds=0.05):
                    raise TimeoutError(f"Trade events were persisted, but journal checkpoints are locked: {lock.path}")
                try:
                    previous = self._read_metadata(metadata_path)
                    previous["event_hour_checkpoints"] = self._merge_trade_hour_checkpoints(
                        layer, exchange, previous.get("event_hour_checkpoints"), checkpoints)
                    # Saving journal proofs must not refresh the untouched alias's clock.
                    temporary = metadata_path.with_suffix(f".{uuid4().hex}.tmp")
                    temporary.write_text(json.dumps(previous, separators=(",", ":")), encoding="utf-8")
                    temporary.replace(metadata_path)
                finally:
                    lock.release()
                return event_path or latest_path
            journal_only = event_journal_only() if callable(event_journal_only) else event_journal_only
            if journal_only:
                # Shutdown keeps all native facts and the shared startup alias;
                # per-venue aliases/indexes can be rebuilt from these journals.
                checkpoints = previous.get("event_hour_checkpoints", {})
                checkpoints = dict(checkpoints) if isinstance(checkpoints, dict) else {}
                event_path = self._write_trade_events(layer, exchange, event_frame, checkpoints)
                return finish_journal_only(event_path, checkpoints)
            digest = self._frame_digest(frame, include_clocks=True)
            event_digest = digest if event_frame is frame else self._frame_digest(event_frame, include_clocks=True)
            checkpoint = self._trade_event_checkpoint(layer, exchange, event_frame)
            unchanged = (checkpoint is not None and previous.get("event_window_digest") == event_digest
                         and previous.get("event_window_files") == checkpoint)
            if unchanged and previous.get("latest_digest") == digest and latest_path.is_file():
                return latest_path
            incremental, watermarks = self._incremental_trade_events(
                event_frame,
                previous,
                force_full_window=full_trade_event_window,
            )
            hour_checkpoints = previous.get("event_hour_checkpoints", {})
            if not isinstance(hour_checkpoints, dict):
                hour_checkpoints = {}
            hours = (pd.to_datetime(incremental["timestamp"], errors="coerce", utc=True).dropna().dt.floor("h").drop_duplicates()
                     if "timestamp" in incremental else [])
            incoming_hours = {hour.isoformat() for hour in hours}
            hour_checkpoints = {hour: value for hour, value in hour_checkpoints.items() if hour in incoming_hours}
            event_path = None if unchanged else self._write_trade_events(layer, exchange, incremental, hour_checkpoints)
            # An active merge can cross the stop signal; its facts are now durable.
            if callable(event_journal_only) and event_journal_only():
                return finish_journal_only(event_path, hour_checkpoints)
            checkpoint = self._trade_event_checkpoint(layer, exchange, frame)
            if not self._acquire_lock_with_retries(lock, attempts=4, timeout=0.75, backoff_seconds=0.05):
                raise TimeoutError(f"Trade events were persisted, but latest alias metadata is locked: {lock.path}")
            try:
                previous = self._read_metadata(metadata_path)
                incoming_market_ns = self._frame_market_timestamp(frame)
                try:
                    previous_market_ns = int(previous.get("latest_market_timestamp_ns", -1))
                except (TypeError, ValueError):
                    previous_market_ns = -1
                if previous_market_ns < 0:
                    previous_market_ns = self._latest_alias_market_timestamp(latest_path)
                replace_latest = (incoming_market_ns >= previous_market_ns
                                  and (previous.get("latest_digest") != digest or not latest_path.is_file()))
                if replace_latest:
                    temporary_latest = latest_path.with_suffix(f".{uuid4().hex}.tmp")
                    frame.to_parquet(temporary_latest, index=False, compression="zstd")
                    temporary_latest.replace(latest_path)
                    previous["latest_market_timestamp_ns"] = incoming_market_ns
                previous["event_watermarks_ns"] = watermarks
                previous["event_window_digest"] = event_digest
                previous["event_window_files"] = checkpoint
                # A narrow REST page must not discard other durable hours' replay checks.
                previous["event_hour_checkpoints"] = self._merge_trade_hour_checkpoints(
                    layer, exchange, previous.get("event_hour_checkpoints"), hour_checkpoints)
                metadata_digest = digest if replace_latest else str(previous.get("latest_digest") or digest)
                self._write_metadata(metadata_path, metadata_digest, event_path is not None, previous)
                if replace_latest:
                    self._update_lookup_indexes(layer, exchange, dataset, frame)
                return event_path or latest_path
            finally:
                lock.release()
        if full_replace and layer == "normalized" and self._is_contract_state_dataset(dataset):
            self.state_store.upsert_contract_state(exchange, dataset, frame, full_replace=True)
            if not self._acquire_lock_with_retries(lock, attempts=4, timeout=0.75, backoff_seconds=0.05):
                raise TimeoutError(f"Contract state was replaced, but latest alias metadata is locked: {lock.path}")
            try:
                previous = self._read_metadata(metadata_path)
                incoming_market_ns = self._frame_market_timestamp(frame)
                try:
                    previous_market_ns = int(previous.get("latest_market_timestamp_ns", -1))
                except (TypeError, ValueError):
                    previous_market_ns = -1
                if previous_market_ns < 0:
                    previous_market_ns = self._latest_alias_market_timestamp(latest_path)
                replace_latest = frame.empty or incoming_market_ns >= previous_market_ns
                if replace_latest:
                    temporary_latest = latest_path.with_suffix(f".{uuid4().hex}.tmp")
                    frame.to_parquet(temporary_latest, index=False, compression="zstd")
                    temporary_latest.replace(latest_path)
                    previous["latest_market_timestamp_ns"] = incoming_market_ns
                metadata_digest = digest if replace_latest else str(previous.get("latest_digest") or digest)
                self._write_metadata(metadata_path, metadata_digest, False, previous)
                if replace_latest:
                    self._update_lookup_indexes(layer, exchange, dataset, frame)
                return latest_path
            finally:
                lock.release()
        # Cache aliases are an optimisation, never part of the market-data
        # contract returned to callers.  A collector and a background refresh
        # can legitimately race on the same alias.  Waiting here used to pin a
        # FastAPI worker (and sometimes the SQLite writer) long enough for
        # every module request to queue behind it.  If another writer owns the
        # alias, keep its last complete atomic file and let that writer finish.
        if not lock.acquire(timeout=0.05):
            return latest_path
        try:
            previous = self._read_metadata(metadata_path)
            if tape_alias and previous.get("latest_digest") == digest and latest_path.is_file():
                return latest_path
            incoming_market_ns = self._frame_market_timestamp(frame)
            try:
                previous_market_ns = int(previous.get("latest_market_timestamp_ns", -1))
            except (TypeError, ValueError):
                previous_market_ns = -1
            # Compatibility path for aliases written before the timestamp was
            # persisted in metadata.  Once migrated, ordinary writes no longer
            # deserialize the complete Parquet snapshot just to compare age.
            if previous_market_ns < 0:
                previous_market_ns = self._latest_alias_market_timestamp(latest_path)
            replace_latest = incoming_market_ns >= previous_market_ns
            if replace_latest:
                temporary_latest = latest_path.with_suffix(f".{uuid4().hex}.tmp")
                frame.to_parquet(temporary_latest, index=False, compression="zstd")
                for attempt in range(5):
                    try:
                        temporary_latest.replace(latest_path)
                        previous["latest_market_timestamp_ns"] = incoming_market_ns
                        break
                    except PermissionError:
                        if attempt == 4:
                            temporary_latest.unlink(missing_ok=True)
                            replace_latest = False
                            break
                        time.sleep(0.025 * (attempt + 1))
            metadata_digest = digest if replace_latest else str(previous.get("latest_digest") or digest)
            candle_identity = self._candle_dataset(dataset)
            if layer == "normalized" and candle_identity is not None:
                enriched = frame.copy()
                symbol, interval = candle_identity
                if "symbol" not in enriched:
                    enriched["symbol"] = symbol
                if "interval" not in enriched:
                    enriched["interval"] = interval
                if "source" not in enriched:
                    enriched["source"] = exchange
                if replace_latest:
                    self.state_store.upsert_candles(enriched)
                self._write_metadata(metadata_path, metadata_digest, False, previous)
                if replace_latest:
                    self._update_lookup_indexes(layer, exchange, dataset, frame)
                return latest_path
            if layer == "normalized" and self._is_contract_state_dataset(dataset):
                self.state_store.upsert_contract_state(exchange, dataset, frame, full_replace=full_replace)
                if self._is_current_only_dataset(dataset):
                    self._write_metadata(metadata_path, metadata_digest, False, previous)
                    if replace_latest:
                        self._update_lookup_indexes(layer, exchange, dataset, frame)
                    return latest_path
            if self._is_current_only_dataset(dataset):
                self._write_metadata(metadata_path, metadata_digest, False, previous)
                if replace_latest:
                    self._update_lookup_indexes(layer, exchange, dataset, frame)
                return latest_path
            policy = snapshot_policy(layer, dataset)
            history_written = self._history_due(metadata_path, digest, policy.history_interval_seconds, policy.history_on_change_only)
            path = latest_path
            if history_written:
                path = self._partition(layer, exchange, dataset) / f"{uuid4().hex}.parquet"
                temporary = path.with_suffix(".parquet.tmp")
                frame.to_parquet(temporary, index=False, compression="zstd")
                temporary.replace(path)
                self.manifest.register(path)
            self._write_metadata(metadata_path, metadata_digest, history_written, previous)
        finally:
            lock.release()
        self._update_lookup_indexes(layer, exchange, dataset, frame)
        return path

    @staticmethod
    def _index_key(value: str) -> str:
        """Return a filesystem-safe, human-readable categorical key."""
        normalized = str(value).strip().upper()
        return re.sub(r"[^A-Z0-9._-]+", "_", normalized).strip("._") or "UNKNOWN"

    def _index_path(self, layer: str, exchange: str, dataset: str, column: str, value: str) -> Path:
        return CACHE_ROOT / "indexes" / layer / exchange / dataset / column / f"{self._index_key(value)}.parquet"

    def _write_index(self, layer: str, exchange: str, dataset: str, column: str, value: str, frame: pd.DataFrame) -> None:
        path = self._index_path(layer, exchange, dataset, column, value)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Collector and request handlers can refresh the same compact alias at
        # the same time. Windows may briefly keep the destination open while a
        # reader loads it, so an atomic replace needs a bounded retry instead
        # of turning a healthy market response into a 500 error.
        for attempt in range(5):
            temporary = path.with_suffix(f".{uuid4().hex}.tmp")
            try:
                frame.to_parquet(temporary, index=False)
                temporary.replace(path)
                return
            except PermissionError:
                temporary.unlink(missing_ok=True)
                if attempt == 4:
                    # The index is an acceleration artefact only. The immutable
                    # normalized snapshot was already committed successfully.
                    return
                time.sleep(0.025 * (attempt + 1))

    def _update_lookup_indexes(self, layer: str, exchange: str, dataset: str, frame: pd.DataFrame) -> None:
        """Maintain replaceable lookup indexes outside immutable partitions.

        Snapshot history remains append-only. These compact aliases only avoid
        rescanning that history after every API restart.
        """
        if frame.empty:
            return
        # Global chain consumers read the complete atomic alias. Per-venue
        # indexes remain useful; copying the global catalogue per root did not.
        if layer == "derived" and dataset.lower() in {"market_option_chain_raw", "market_option_chain_aggregated"}:
            return
        for column in ("underlying",):
            if column not in frame:
                continue
            # Reuse one grouping instead of rescanning the full tape per root.
            groups = frame.groupby(frame[column].astype(str).str.upper(), sort=False).indices
            values = frame[column].dropna().astype(str).str.strip()
            for value in values.loc[values.ne("")].unique():
                positions = groups.get(value.upper())
                if positions is not None:
                    self._write_index(layer, exchange, dataset, column, value, frame.iloc[positions])

    def latest_frame(self, layer: str, exchange: str, dataset: str, *, candle_limit: int | None = None) -> pd.DataFrame:
        candle_identity = self._candle_dataset(dataset)
        if layer == "normalized" and candle_identity is not None:
            read_limit = 50_000 if candle_identity[1] == "5m" else 20_000
            if candle_limit is not None:
                read_limit = min(read_limit, max(1, int(candle_limit)))
            stored = self.state_store.candles(*candle_identity, limit=read_limit)
            if not stored.empty:
                return stored
        # Dedicated Volatility histories are atomic Parquet aliases, never SQL contracts.
        if layer in {"normalized", "aggregated", "derived"} and self._is_current_only_dataset(dataset) and not dataset.lower().startswith("volatility_history_module_"):
            stored = self.state_store.contract_state(exchange, dataset)
            if not stored.empty or self.state_store.has_contract_generation(exchange, dataset):
                return stored
        latest_alias = CACHE_ROOT / "latest" / layer / exchange / dataset / "latest.parquet"
        if latest_alias.is_file():
            try:
                return self._read_parquet_frame(latest_alias)
            except (OSError, ValueError):
                pass
        # Inspect a small tail rather than trusting the last writer. See
        # ``_frame_market_timestamp`` for the multi-launcher failure mode.
        indexed = self.manifest.files(layer, exchange, dataset, limit=16)
        if indexed:
            ordered = self._read_market_ordered(indexed, limit=1)
            if ordered:
                return ordered[0]
        root = CACHE_ROOT / layer / exchange / dataset
        if not root.exists():
            return pd.DataFrame()
        # Date/hour partition names are chronological. Walking only the newest
        # partition avoids stat+sorting tens of thousands of snapshot files on
        # every process restart.
        dates = sorted((path for path in root.glob("date=????-??-??") if path.is_dir()), reverse=True)
        for date_path in dates:
            hours = sorted((path for path in date_path.glob("hour=??") if path.is_dir()), reverse=True)
            for hour_path in hours:
                files = list(hour_path.glob("*.parquet"))
                if not files:
                    continue
                try:
                    latest = max(files, key=lambda item: item.stat().st_mtime)
                    self.manifest.register(latest)
                    return self._read_parquet_frame(latest)
                except (OSError, ValueError):
                    continue
        return pd.DataFrame()

    def latest_matching_frame(self, layer: str, exchange: str, dataset: str, column: str, value: str, scan_limit: int = 96) -> pd.DataFrame:
        """Return the newest snapshot containing a requested categorical row."""
        if layer == "derived" and dataset.lower() in {"market_option_chain_raw", "market_option_chain_aggregated"}:
            current = self.latest_frame(layer, exchange, dataset)
            if column not in current:
                return pd.DataFrame()
            return current.loc[current[column].astype(str).str.upper().eq(value.upper())].copy()
        if layer in {"normalized", "aggregated", "derived"} and self._is_current_only_dataset(dataset) and not dataset.lower().startswith("volatility_history_module_"):
            stored = self.state_store.contract_state(exchange, dataset)
            if not stored.empty and column in stored:
                return stored.loc[stored[column].astype(str).str.upper().eq(value.upper())].copy()
            if self.state_store.has_contract_generation(exchange, dataset):
                return pd.DataFrame()
        indexed = self.lookup_index_frame(layer, exchange, dataset, column, value)
        if not indexed.empty:
            return indexed
        root = CACHE_ROOT / layer / exchange / dataset
        if not root.exists():
            return pd.DataFrame()
        indexed_files = self.manifest.files(layer, exchange, dataset, limit=scan_limit)
        if indexed_files:
            partitions: list[Path] = []
            candidate_files = indexed_files
        else:
            partitions = sorted(root.glob("date=????-??-??/hour=??"), reverse=True)
            candidate_files = []
        scanned = 0
        sources = [candidate_files] if candidate_files else [sorted(partition.glob("*.parquet"), key=lambda item: item.stat().st_mtime, reverse=True) for partition in partitions]
        for files in sources:
            for file in files:
                if scanned >= scan_limit:
                    return pd.DataFrame()
                scanned += 1
                try:
                    frame = self._read_parquet_frame(file)
                except (OSError, ValueError):
                    continue
                if column not in frame:
                    continue
                matched = frame.loc[frame[column].astype(str).str.upper().eq(value.upper())]
                if not matched.empty:
                    self.manifest.register(file)
                    self._write_index(layer, exchange, dataset, column, value, matched)
                    return matched.copy()
        return pd.DataFrame()

    def lookup_index_frame(self, layer: str, exchange: str, dataset: str, column: str, value: str) -> pd.DataFrame:
        """Read a compact lookup alias only, without scanning immutable history."""
        index_path = self._index_path(layer, exchange, dataset, column, value)
        if not index_path.exists():
            return pd.DataFrame()
        try:
            indexed = self._read_parquet_frame(index_path)
            if column in indexed:
                matched = indexed.loc[indexed[column].astype(str).str.upper().eq(value.upper())]
                if not matched.empty:
                    return matched.copy()
        except (OSError, ValueError):
            pass
        return pd.DataFrame()

    def read_recent_frames(self, layer: str, exchange: str, dataset: str, limit: int = 300) -> list[pd.DataFrame]:
        """Read bounded historical snapshots newest first; corrupt files are skipped."""
        root = CACHE_ROOT / layer / exchange / dataset
        # Over-read a bounded tail because another obsolete launcher can keep
        # appending stale snapshots. The returned limit is still respected and
        # ordering follows factual market time, not last filesystem writer.
        candidate_limit = min(512, max(limit, limit * 4))
        files = self.manifest.files(layer, exchange, dataset, limit=candidate_limit)
        if not files and root.exists():
            files = sorted(root.glob("**/*.parquet"), key=lambda item: item.stat().st_mtime, reverse=True)[:candidate_limit]
            for file in files:
                self.manifest.register(file)
        # OI and VI repeatedly read unchanged metrics; file reads are capped at
        # 512 above, and the existing LRU stays capped at 64 scopes/32 MiB.
        if not dataset.startswith("option_metrics_") or limit <= 0:
            return self._read_market_ordered(files, limit=limit)
        signature = []
        for file in files:
            try:
                stat = file.stat()
                signature.append((str(file), stat.st_mtime_ns, stat.st_size))
            except OSError:
                continue
        key, fingerprint = (str(root), limit), tuple(signature)
        cls = type(self)
        with cls._metric_tail_cache_guard:
            cached = cls._metric_tail_cache.get(key)
            if cached is not None and cached[0] == fingerprint:
                cls._metric_tail_cache.move_to_end(key)
                return [frame.copy() for frame in cached[1]]
        # An appended snapshot must not force a reread of the entire unchanged tail.
        frames_by_identity = dict(cached[3]) if cached is not None else {}
        frames = self._read_market_ordered([Path(item[0]) for item in fingerprint], limit=limit, frames_by_identity=frames_by_identity)
        retained_bytes = sum(int(frame.memory_usage(index=True, deep=True).sum()) for frame in frames)
        if retained_bytes <= cls._METRIC_TAIL_CACHE_MAX_BYTES:
            with cls._metric_tail_cache_guard:
                previous = cls._metric_tail_cache.pop(key, None)
                if previous is not None:
                    cls._metric_tail_cache_bytes -= previous[2]
                cls._metric_tail_cache[key] = (fingerprint, frames, retained_bytes, frames_by_identity)
                cls._metric_tail_cache_bytes += retained_bytes
                while len(cls._metric_tail_cache) > cls._METRIC_TAIL_CACHE_LIMIT or cls._metric_tail_cache_bytes > cls._METRIC_TAIL_CACHE_MAX_BYTES:
                    _, evicted = cls._metric_tail_cache.popitem(last=False)
                    cls._metric_tail_cache_bytes -= evicted[2]
        return [frame.copy() for frame in frames]

    def read_daily_frames(self, layer: str, exchange: str, dataset: str, limit: int = 400) -> list[pd.DataFrame]:
        """Read the newest observation from each UTC date partition.

        This prevents a busy intraday session from consuming the entire read
        budget and hiding older sessions required by rolling analytics.
        """
        root = CACHE_ROOT / layer / exchange / dataset
        if not root.exists():
            return []
        newest_by_date: dict[str, Path] = {}
        candidates = self.manifest.files(layer, exchange, dataset)
        if not candidates:
            candidates = list(root.glob("date=????-??-??/hour=??/*.parquet"))
            for file in candidates:
                self.manifest.register(file)
        for file in candidates:
            date_partition = next((part for part in file.parts if part.startswith("date=")), "")
            current = newest_by_date.get(date_partition)
            try:
                if current is None or file.stat().st_mtime > current.stat().st_mtime:
                    newest_by_date[date_partition] = file
            except OSError:
                continue
        files = sorted(newest_by_date.values(), key=lambda item: item.stat().st_mtime, reverse=True)[:limit]
        frames: list[pd.DataFrame] = []
        for file in files:
            try:
                frames.append(self._read_parquet_frame(file))
            except (OSError, ValueError):
                continue
        return frames

    def read_sampled_frames(self, layer: str, exchange: str, dataset: str, since_ms: int, limit: int = 512, *, every_snapshot: bool = False) -> list[pd.DataFrame]:
        return list(self.iter_sampled_frames(layer, exchange, dataset, since_ms, limit, every_snapshot=every_snapshot))

    def iter_sampled_frames(self, layer: str, exchange: str, dataset: str, since_ms: int, limit: int = 512, *, every_snapshot: bool = False) -> Iterator[pd.DataFrame]:
        """Read one representative snapshot per UTC hour across a time range.

        Polling can create hundreds of overlapping Parquet files per hour. Taking
        the newest file from every hourly partition preserves the accumulated
        factual history without rereading thousands of near-identical snapshots.
        """
        root = CACHE_ROOT / layer / exchange / dataset
        if not root.exists() or limit <= 0:
            return
        # A recent-trades response can itself contain the preceding 24 hours,
        # hence retain the first partition immediately before the requested cut.
        earliest_mtime = since_ms / 1000 - 86_400
        indexed = self.manifest.files(layer, exchange, dataset)
        if not indexed:
            indexed = list(root.glob("**/*.parquet"))
            for file in indexed:
                self.manifest.register(file)
        candidates = [file for file in indexed if file.stat().st_mtime >= earliest_mtime]
        newest_by_hour: dict[Path, Path] = {}
        for file in candidates:
            current = newest_by_hour.get(file.parent)
            if current is None or file.stat().st_mtime > current.stat().st_mtime:
                newest_by_hour[file.parent] = file
        # VI replay needs actual retained checkpoints, including several in an
        # hour. Other callers keep the original bounded hourly sampling.
        files = sorted(candidates if every_snapshot else newest_by_hour.values(), key=lambda item: item.stat().st_mtime)
        if len(files) > limit:
            # Even temporal coverage is preferable to taking only the latest
            # hours, which was the reason multi-day overview charts collapsed.
            indexes = sorted({round(index * (len(files) - 1) / (limit - 1)) for index in range(limit)}) if limit > 1 else [len(files) - 1]
            files = [files[index] for index in indexes]
        for file in files:
            try:
                yield self._read_parquet_frame(file)
            except (OSError, ValueError):
                continue

    def read_trade_events(
        self,
        exchange: str,
        since_ms: int,
        until_ms: int | None = None,
        *,
        symbol: str = "ALL",
        cancelled: Callable[[], bool] | None = None,
    ) -> pd.DataFrame:
        """Read every retained normalized trade event in a factual time window.

        Trade pages and rolling aliases are deliberately bounded, whereas API
        totals and stable cursors need the append-only hourly event journal.
        Enumerating the exact UTC partitions avoids both snapshot sampling and
        accidental resurrection of overlapping REST pages.
        """
        if cancelled is not None and cancelled():
            raise RuntimeError("Trade history read cancelled during shutdown")
        since = pd.to_datetime(since_ms, unit="ms", errors="coerce", utc=True)
        until = pd.to_datetime(
            until_ms if until_ms is not None else int(time.time() * 1000),
            unit="ms",
            errors="coerce",
            utc=True,
        )
        if pd.isna(since) or pd.isna(until) or until < since:
            empty = pd.DataFrame()
            empty.attrs.update({"window_complete": False, "read_errors": ("invalid time window",)})
            return empty

        root = CACHE_ROOT / "normalized" / exchange / "trades"
        frames: list[pd.DataFrame] = []
        errors: list[str] = []
        partitions_read = 0
        for hour in pd.date_range(since.floor("h"), until.floor("h"), freq="h"):
            if cancelled is not None and cancelled():
                raise RuntimeError("Trade history read cancelled during shutdown")
            path = root / f"date={hour:%Y-%m-%d}" / f"hour={hour:%H}" / "events.parquet"
            if not path.is_file():
                continue
            try:
                frame = self._trade_event_frame(path)
                # Filter borrowed hourly partitions before assembling a multi-day
                # journal; leave the shared immutable cache untouched.
                if symbol.upper() != "ALL" and "underlying" in frame:
                    frame = frame.loc[frame["underlying"].astype(str).str.upper().eq(symbol.upper())]
                frames.append(frame)
                del frame
                partitions_read += 1
            except (OSError, ValueError) as error:
                errors.append(f"{path}: {type(error).__name__}")

        if cancelled is not None and cancelled():
            raise RuntimeError("Trade history read cancelled during shutdown")
        if frames:
            result = pd.concat(frames, ignore_index=True, sort=False)
            frames.clear()
            timestamps = pd.to_datetime(result.get("timestamp"), errors="coerce", utc=True)
            selected = timestamps.notna() & timestamps.ge(since) & timestamps.le(until)
            if not selected.all():
                result = result.loc[selected].copy()
            del timestamps, selected
            # The concatenated journal is owned here; cached partitions stay untouched.
            result = deduplicate_trade_events(result, copy=False)
            if "timestamp" in result:
                result.sort_values("timestamp", kind="stable", inplace=True)
                result.reset_index(drop=True, inplace=True)
        else:
            result = pd.DataFrame()
        if cancelled is not None and cancelled():
            raise RuntimeError("Trade history read cancelled during shutdown")
        result.attrs.update({
            "window_complete": not errors,
            "read_errors": tuple(errors),
            "partitions_read": partitions_read,
        })
        return result
