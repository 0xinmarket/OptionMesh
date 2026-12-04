"""Read-only planning and explicit execution for the legacy snapshot lake."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from app.core.config import APP_CONFIG, CACHE_ROOT
from app.data.cache_manifest import cache_manifest


def remaining_budget(cache_root: Path) -> int:
    total = 0
    for path in cache_root.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except FileNotFoundError:
            pass
    return min(APP_CONFIG.local_cache_max_bytes - total, shutil.disk_usage(cache_root).free) - 64 * 1024**2


@dataclass(frozen=True)
class MaintenanceSummary:
    files_scanned: int
    files_selected: int
    bytes_selected: int
    bytes_retained: int
    groups: dict[str, dict[str, int]]

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _partition_date(path: Path) -> datetime | None:
    part = next((value for value in path.parts if value.startswith("date=")), "")
    try:
        return datetime.strptime(part[5:], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def plan_legacy_cleanup(now: datetime | None = None) -> tuple[MaintenanceSummary, list[Path]]:
    """Select superseded legacy UUID snapshots without mutating the lake.

    RAW older than the configured window is removable. Mutable normalized,
    aggregated and market-wide derived snapshots are sampled to one file per
    five-minute bucket after their short hot window. Unique trade event files
    and analytical histories are never selected by this planner.
    """
    observed_now = now or datetime.now(timezone.utc)
    raw_cutoff = observed_now - timedelta(days=APP_CONFIG.raw_retention_days)
    normalized_cutoff = observed_now - timedelta(days=APP_CONFIG.normalized_retention_days)
    # Mutable snapshots are useful at five-minute resolution for the configured
    # history window, while snapshots older than that window are superseded by
    # compact derived time series and can be selected in full.
    hot_snapshot_cutoff = observed_now - timedelta(hours=1)
    snapshot_cutoff = observed_now - timedelta(days=APP_CONFIG.snapshot_retention_days)
    selected: set[Path] = set()
    retained_bytes = 0
    scanned = 0
    groups: dict[str, dict[str, int]] = {}
    mutable_derived = {"market_option_chain_raw", "market_option_chain_aggregated", "market_trades"}

    def sampling_seconds(layer: str, dataset: str) -> int | None:
        if layer == "raw":
            if dataset == "instrument_catalog":
                return 21_600
            if dataset in {"option_chain", "trades"}:
                return 900
            if dataset == "underlying_quotes":
                return 60
            if dataset.startswith("spot_candles_"):
                return 3_600
        if layer in {"normalized", "aggregated", "derived"}:
            if dataset == "instrument_catalog":
                return 21_600
            if dataset == "option_chain" or dataset in mutable_derived:
                return 300
        return None

    for layer in ("raw", "normalized", "aggregated", "derived"):
        layer_root = CACHE_ROOT / layer
        if not layer_root.exists():
            continue
        bucket_latest: dict[tuple[str, str, str, int], Path] = {}
        candidates: list[Path] = []
        for path in layer_root.glob("**/*"):
            if not path.is_file() or path.suffix.lower() not in {".json", ".parquet"}:
                continue
            scanned += 1
            relative = path.relative_to(CACHE_ROOT)
            if len(relative.parts) < 4:
                retained_bytes += path.stat().st_size
                continue
            _, exchange, dataset = relative.parts[:3]
            stat = path.stat()
            observed = _partition_date(path) or datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            key = f"{layer}/{exchange}/{dataset}"
            group = groups.setdefault(key, {"scanned": 0, "selected": 0, "bytes_selected": 0})
            group["scanned"] += 1
            if layer == "raw" and observed.date() < raw_cutoff.date():
                selected.add(path)
                continue
            if layer == "normalized" and dataset == "trades" and observed.date() < normalized_cutoff.date():
                selected.add(path)
                continue
            mutable = dataset in {"option_chain", "instrument_catalog"} or dataset in mutable_derived
            interval = sampling_seconds(layer, dataset)
            if layer in {"normalized", "aggregated", "derived"} and mutable and observed < snapshot_cutoff:
                selected.add(path)
                continue
            if interval is not None and observed < hot_snapshot_cutoff:
                if observed < snapshot_cutoff:
                    selected.add(path)
                    continue
                candidates.append(path)
                bucket = int(stat.st_mtime // interval)
                bucket_key = (layer, exchange, dataset, bucket)
                previous = bucket_latest.get(bucket_key)
                if previous is None or previous.stat().st_mtime_ns < stat.st_mtime_ns:
                    bucket_latest[bucket_key] = path
            else:
                retained_bytes += stat.st_size
        retained = set(bucket_latest.values())
        for path in candidates:
            if path in retained:
                retained_bytes += path.stat().st_size
            else:
                selected.add(path)

    bytes_selected = 0
    for path in selected:
        size = path.stat().st_size
        bytes_selected += size
        relative = path.relative_to(CACHE_ROOT)
        key = "/".join(relative.parts[:3])
        group = groups.setdefault(key, {"scanned": 0, "selected": 0, "bytes_selected": 0})
        group["selected"] += 1
        group["bytes_selected"] += size
    summary = MaintenanceSummary(scanned, len(selected), bytes_selected, retained_bytes, groups)
    return summary, sorted(selected)


def execute_legacy_cleanup(paths: list[Path]) -> int:
    """Delete only a previously reviewed explicit list inside cache layers."""
    allowed_roots = [(CACHE_ROOT / layer).resolve() for layer in ("raw", "normalized", "aggregated", "derived")]
    validated: list[Path] = []
    for path in paths:
        resolved = path.resolve()
        if not any(root in resolved.parents for root in allowed_roots):
            raise ValueError(f"Unsafe cache maintenance target: {resolved}")
        if resolved.is_file():
            validated.append(resolved)
    removed: list[Path] = []
    for path in validated:
        try:
            path.unlink()
            removed.append(path)
        except PermissionError:
            # A running collector may have its current hourly journal open on
            # Windows. It remains in the next reviewed plan instead of making
            # the whole bounded cleanup fail halfway through.
            continue
    cache_manifest(CACHE_ROOT).unregister(removed)
    return len(removed)
