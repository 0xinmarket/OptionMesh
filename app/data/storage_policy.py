"""Explicit persistence rules for mutable snapshots and factual events."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SnapshotPolicy:
    history_interval_seconds: int
    history_on_change_only: bool = True


def snapshot_policy(layer: str, dataset: str) -> SnapshotPolicy:
    """Return a conservative policy without affecting analytical histories."""
    name = dataset.lower()
    if name == "instrument_catalog":
        # Catalog state is replaceable and a historical revision is useful only
        # when the canonical content actually changes.
        return SnapshotPolicy(86_400 if layer == "raw" else 21_600, True)
    if name.startswith("spot_candles_"):
        # Candles are persisted by deterministic key in SQLite. Historical
        # full-frame snapshots would duplicate the same bars on every request.
        return SnapshotPolicy(0, True)
    if name == "option_chain" or name.startswith("market_option_chain_"):
        # Current contract state and per-contract deltas are persisted in the
        # compact state store. Parquet/JSON history is only a sparse checkpoint.
        return SnapshotPolicy(21_600 if layer == "raw" else 3_600, True)
    if name == "trades":
        return SnapshotPolicy(3_600 if layer == "raw" else 0, True)
    if name in {"underlying_quotes", "market_trades"}:
        return SnapshotPolicy(60, True)
    # Derived IV/surface/exposure histories deliberately retain every caller
    # observation unless their owning service applies its own cadence.
    return SnapshotPolicy(0, False)
