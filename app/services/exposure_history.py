"""Persistent strike exposure profiles for Venue Exposure comparisons."""
from __future__ import annotations

from threading import RLock
from time import monotonic

import pandas as pd

from app.data.repository import MarketRepository
from app.services.option_history import history_scope_id


_guard = RLock()
_last_write: dict[tuple[str, str], float] = {}
_WRITE_INTERVAL_SECONDS = 300.0


def exposure_scope_id(
    symbol: str,
    greek: str,
    mode: str,
    venues: tuple[str, ...] | list[str],
    *,
    expiry: str | None,
    dte_max: float,
) -> str:
    return history_scope_id(
        symbol,
        mode,
        venues,
        expiry=expiry,
        dte_min=0.0,
        dte_max=dte_max,
        methodology=f"EXPOSURE_{greek.upper()}_V1",
    )


def _dataset(symbol: str, greek: str, scope_id: str | None) -> str:
    base = f"exposure_profile_{symbol.lower()}_{greek.lower()}"
    return f"{base}_{scope_id}" if scope_id else base


def persist_exposure_profile(
    symbol: str,
    greek: str,
    frame: pd.DataFrame,
    timestamp: str,
    scope_id: str | None = None,
) -> None:
    if frame.empty:
        return
    key = (symbol.upper(), f"{greek.lower()}:{scope_id or 'legacy_unscoped'}")
    now = monotonic()
    with _guard:
        if now - _last_write.get(key, -_WRITE_INTERVAL_SECONDS) < _WRITE_INTERVAL_SECONDS:
            return
        _last_write[key] = now
    stored = frame.copy()
    stored.insert(0, "greek", greek.lower())
    stored.insert(0, "symbol", symbol.upper())
    stored.insert(0, "scope_id", scope_id or "legacy_unscoped")
    stored.insert(0, "timestamp", pd.to_datetime(timestamp, errors="coerce", utc=True))
    MarketRepository().write_frame("derived", "all", _dataset(symbol, greek, scope_id), stored)


def load_exposure_profiles(symbol: str, greek: str, limit: int = 72, scope_id: str | None = None) -> list[pd.DataFrame]:
    frames = MarketRepository().read_recent_frames(
        "derived", "all", _dataset(symbol, greek, scope_id), limit=max(512, limit)
    )
    usable: dict[tuple[int, str], pd.DataFrame] = {}
    for frame in frames:
        if frame.empty or "timestamp" not in frame:
            continue
        copied = frame.copy()
        if scope_id is not None:
            if "scope_id" not in copied:
                continue
            copied = copied.loc[copied["scope_id"].astype(str).eq(scope_id)]
            if copied.empty:
                continue
        copied["timestamp"] = pd.to_datetime(copied["timestamp"], errors="coerce", utc=True)
        timestamps = copied["timestamp"].dropna()
        if timestamps.empty:
            continue
        generation = copied.get("generation_id", pd.Series("", index=copied.index)).dropna().astype(str)
        key = (int(timestamps.max().value), generation.iloc[-1] if not generation.empty else "")
        usable.setdefault(key, copied)
    return [usable[key] for key in sorted(usable)[-limit:]]


def previous_profile(
    frames: list[pd.DataFrame], current_timestamp: str, lookback_minutes: int, scope_id: str | None = None
) -> tuple[pd.DataFrame, str | None]:
    if lookback_minutes <= 0:
        return pd.DataFrame(), None
    current = pd.to_datetime(current_timestamp, errors="coerce", utc=True)
    if pd.isna(current):
        return pd.DataFrame(), None
    target = current - pd.Timedelta(int(lookback_minutes), unit="min")
    candidates: list[tuple[pd.Timestamp, pd.DataFrame]] = []
    for frame in frames:
        if scope_id is not None:
            if "scope_id" not in frame or not frame["scope_id"].astype(str).eq(scope_id).all():
                continue
        timestamp = frame["timestamp"].dropna().max()
        if pd.notna(timestamp) and timestamp <= target:
            candidates.append((timestamp, frame))
    if not candidates:
        return pd.DataFrame(), None
    timestamp, selected = max(candidates, key=lambda item: item[0])
    return selected, timestamp.isoformat().replace("+00:00", "Z")
