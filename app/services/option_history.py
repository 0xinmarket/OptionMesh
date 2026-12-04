"""Persistent, factual option-summary history used by temporal analytics."""
from __future__ import annotations

import hashlib
import json
from threading import RLock
from time import monotonic
from typing import Literal

import numpy as np
import pandas as pd

from app.core.quant_conventions import VOLATILITY_QUANT_SCHEMA_VERSION
from app.data.repository import MarketRepository
from app.data.schemas import expiry_to_dte


_write_guard = RLock()
_metric_write_locks: dict[tuple[str, str | None], RLock] = {}
_last_write: dict[str, float] = {}
_last_persisted_timestamp: dict[str, pd.Timestamp] = {}
_last_surface_write: dict[str, float] = {}
_last_surface_timestamp: dict[str, pd.Timestamp] = {}
_WRITE_INTERVAL_SECONDS = 900.0
METRIC_SCHEMA_VERSION = 7
QUANTITY_SCHEMA_VERSION = 7
OPTION_ANALYTICS_METHODOLOGY_VERSION = f"OPTION_ANALYTICS_V2_Q{VOLATILITY_QUANT_SCHEMA_VERSION}"
OI_VOLUME_METHODOLOGY_VERSION = "OI_VOLUME_V5_UNDERLYING_UNITS"


def history_scope_id(
    symbol: str,
    mode: str,
    venues: tuple[str, ...] | list[str],
    *,
    expiry: str | None = None,
    dte_min: float | None = None,
    dte_max: float | None = None,
    methodology: str = OPTION_ANALYTICS_METHODOLOGY_VERSION,
) -> str:
    """Return a stable, filename-safe identity for comparable history."""
    payload = {
        "symbol": symbol.upper(),
        "mode": str(mode).upper(),
        "venues": sorted({str(venue).strip().lower() for venue in venues if str(venue).strip()}),
        "expiry": str(expiry or ""),
        "dte_min": dte_min,
        "dte_max": dte_max,
        "methodology": methodology,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _scoped_dataset(prefix: str, symbol: str, scope_id: str | None) -> str:
    base = f"{prefix}_{symbol.lower()}"
    return f"{base}_{scope_id}" if scope_id else base


def _numeric(frame: pd.DataFrame, *names: str) -> pd.Series:
    for name in names:
        if name in frame:
            return pd.to_numeric(frame[name], errors="coerce").replace([np.inf, -np.inf], np.nan)
    return pd.Series(np.nan, index=frame.index, dtype="float64")


def _sum(frame: pd.DataFrame, *names: str) -> float:
    values = _numeric(frame, *names)
    result = values.where(values.ge(0)).sum(min_count=1)
    return float(result) if pd.notna(result) else float("nan")


def _coverage(frame: pd.DataFrame, value_columns: tuple[str, ...], venue_column: str) -> dict[str, object]:
    """Describe the exact venue-contract cells behind one metric."""
    values = pd.Series(np.nan, index=frame.index, dtype="float64")
    for column in value_columns:
        if column in frame:
            values = values.combine_first(_numeric(frame, column).where(lambda value: value.ge(0)))
    aggregated = frame.get("exchange", pd.Series("", index=frame.index)).astype(str).str.lower().eq("aggregated").all()
    observed = 0
    expected = 0
    identities: list[str] = []
    venues: set[str] = set()
    def venue_set(value: object) -> set[str]:
        return {item.strip().lower() for item in str(value).split(",") if pd.notna(value) and item.strip()}

    rows = frame.reindex(columns=["instrument", "active_venues", venue_column, "exchange"])
    for position, (row, value) in enumerate(zip(rows.itertuples(index=False, name=None), values.array)):
        instrument_value, active_value, present_value, exchange = row
        instrument = str(instrument_value).strip() if pd.notna(instrument_value) and str(instrument_value).strip() else f"row-{position}"
        active = venue_set(active_value)
        present = venue_set(present_value)
        if not aggregated:
            venue = str(exchange).strip().lower() if pd.notna(exchange) and str(exchange).strip() else "unknown"
            active = {venue}
            present = {venue} if pd.notna(value) and value >= 0 else set()
        expected += max(len(active), 1)
        if pd.notna(value) and value >= 0:
            observed += len(present) if aggregated else 1
            venues.update(present - {"unknown"})
        identities.append(f"{instrument}:{','.join(sorted(active))}:{','.join(sorted(present))}")
    signature = hashlib.sha256(json.dumps(sorted(identities)).encode("utf-8")).hexdigest()[:16] if identities else None
    return {
        "signature": signature,
        "observed_cells": observed,
        "expected_cells": expected,
        "coverage_ratio": observed / expected if expected else float("nan"),
        "venues": venues,
    }


def metric_coverage(frame: pd.DataFrame) -> dict[str, object]:
    oi = _coverage(frame, ("open_interest_underlying",), "oi_underlying_venues")
    volume = _coverage(frame, ("volume_underlying",), "volume_venues")
    venues = sorted(oi["venues"] | volume["venues"])
    return {
        "contributing_venues": ",".join(venues),
        "contributing_venue_count": len(venues),
        **{f"oi_{key}": value for key, value in oi.items() if key != "venues"},
        **{f"volume_{key}": value for key, value in volume.items() if key != "venues"},
    }


def attach_comparable_oi_changes(history: pd.DataFrame) -> pd.DataFrame:
    """Compare adjacent snapshots only when their factual OI coverage matches."""
    result = history.copy()
    result["historical_oi_change_pct"] = float("nan")
    result["oi_comparison_state"] = "UNVERIFIED"
    if result.empty:
        return result
    result = result.sort_values("timestamp").reset_index(drop=True)
    signatures = result.get("oi_signature", pd.Series(index=result.index, dtype="object"))
    totals = pd.to_numeric(result.get("total_open_interest"), errors="coerce")
    for index in range(len(result)):
        if "quantity_state" in result and result.loc[index, "quantity_state"] == "UNVERIFIED":
            continue
        signature = str(signatures.iloc[index]).strip() if pd.notna(signatures.iloc[index]) else ""
        if not signature:
            continue
        if index == 0 or ("quantity_state" in result and result.loc[index - 1, "quantity_state"] == "UNVERIFIED"):
            result.loc[index, "oi_comparison_state"] = "BASELINE"
            continue
        previous_signature = str(signatures.iloc[index - 1]).strip() if pd.notna(signatures.iloc[index - 1]) else ""
        if signature != previous_signature:
            result.loc[index, "oi_comparison_state"] = "COVERAGE_CHANGED" if previous_signature else "BASELINE"
            continue
        previous, current = totals.iloc[index - 1], totals.iloc[index]
        if pd.notna(previous) and previous > 0 and pd.notna(current):
            result.loc[index, "historical_oi_change_pct"] = (current / previous - 1.0) * 100.0
            result.loc[index, "oi_comparison_state"] = "COMPARABLE"
    return result


def oi_volume_comparison_cohort(frame: pd.DataFrame, *, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Mask unverified volumes, not entire venues; keep identities for coverage matching."""
    result = frame.copy()
    volumes = _numeric(result, "volume_underlying")
    times = pd.to_datetime(result.get("timestamp", pd.Series(pd.NaT, index=result.index)), utc=True, errors="coerce")
    observed_now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    fresh = ~result.get("is_stale", pd.Series(False, index=result.index)).fillna(True).astype(bool)
    if "stale_row_count" in result:
        fresh &= _numeric(result, "stale_row_count").fillna(0).eq(0)
    if "volume_observed_at" in result:
        volume_times = pd.to_datetime(result["volume_observed_at"], utc=True, errors="coerce")
        fresh = fresh.where(volume_times.isna(), volume_times.between(observed_now - pd.Timedelta(seconds=600), observed_now))
        times = volume_times.combine_first(times)
    valid = fresh & times.notna() & times.le(observed_now) & np.isfinite(volumes) & volumes.ge(0)
    result["volume_underlying"] = volumes.where(valid)
    result["timestamp"] = times.where(valid)
    return result


def oi_volume_contributors(frame: pd.DataFrame) -> str | None:
    """Identify volume venues and the exact missing-contract cohort."""
    if frame.empty or not {"exchange", "option_type"}.issubset(frame.columns):
        return None
    aggregated = frame["exchange"].astype(str).str.lower().eq("aggregated").all()
    if aggregated and not {"volume_venues", "active_venues"}.issubset(frame.columns):
        return None
    if not aggregated and "volume_underlying" not in frame:
        return ""
    frame = frame.loc[:, frame.columns.isin((
        "exchange", "option_type", "instrument", "volume_underlying", "active_venues", "volume_venues",
    ))]
    parts = []
    missing: list[str] = []
    def venue_set(value: object) -> set[str]:
        return {venue.strip().lower() for venue in value.split(",") if venue.strip()} if isinstance(value, str) else set()

    for side, labels in (("C", {"C", "CALL"}), ("P", {"P", "PUT"})):
        selected = frame.loc[frame["option_type"].astype(str).str.upper().isin(labels)]
        if aggregated:
            venues = set().union(*(venue_set(value) for value in selected["volume_venues"]))
            measured = _numeric(selected, "volume_underlying")
            for position, (_, row) in enumerate(selected.iterrows()):
                active = venue_set(row.get("active_venues"))
                present = venue_set(row.get("volume_venues"))
                if not active:
                    return None
                absent = sorted(active - present)
                if absent or not np.isfinite(measured.iloc[position]) or measured.iloc[position] < 0:
                    instrument = str(row.get("instrument") or "").strip()
                    if not instrument:
                        return None
                    missing.append(f"{side}:{instrument}:{','.join(absent) or 'value'}")
        else:
            volume = _numeric(selected, "volume_underlying")
            valid = volume.ge(0) & np.isfinite(volume)
            venues = set(selected.loc[valid, "exchange"].dropna().astype(str).str.lower())
            for _, row in selected.loc[~valid].iterrows():
                instrument = str(row.get("instrument") or "").strip()
                if not instrument:
                    return None
                missing.append(f"{side}:{str(row['exchange']).lower()}:{instrument}")
        parts.append(f"{side}:{','.join(sorted(venues))}")
    contributors = "|".join(parts)
    if not missing:
        return contributors
    cohort = hashlib.sha256(json.dumps(sorted(missing)).encode("utf-8")).hexdigest()[:12]
    return f"{contributors}|M:{cohort}"


def _premium_proxy(frame: pd.DataFrame) -> float:
    """Return mark premium, not underlying notional.

    volume_notional_usd is intentionally the underlying notional used for
    cross-venue comparison (volume units x spot). Calling it option premium
    inflated the history by roughly spot/mark. Premium is dimensionally
    mark_usd x volume_underlying.
    """
    if "premium_notional_usd" in frame:
        aggregate_safe = _numeric(frame, "premium_notional_usd")
        total = aggregate_safe.where(aggregate_safe.ge(0)).sum(min_count=1)
        if pd.notna(total):
            return float(total)
    mark = _numeric(frame, "mark_usd")
    volume = _numeric(frame, "volume_underlying")
    values = mark.where(mark.gt(0)) * volume.where(volume.ge(0))
    result = values.sum(min_count=1)
    return float(result) if pd.notna(result) else float("nan")


def option_metric_row(
    symbol: str,
    chain: pd.DataFrame,
    analytics: dict[str, object],
    timestamp: str,
    scope_id: str | None = None,
) -> pd.DataFrame:
    """Reduce one calculated chain to dimensionally explicit daily metrics."""
    chain = chain.loc[:, chain.columns.isin((
        "option_type", "volume_underlying", "open_interest_underlying", "previous_open_interest_underlying",
        "premium_notional_usd", "mark_usd", "exchange", "instrument", "active_venues",
        "oi_underlying_venues", "volume_venues",
    ))]
    option_type = chain.get("option_type", pd.Series("", index=chain.index)).astype(str).str.upper()
    calls = chain.loc[option_type.isin({"C", "CALL"})]
    puts = chain.loc[option_type.isin({"P", "PUT"})]
    call_volume = _sum(calls, "volume_underlying")
    put_volume = _sum(puts, "volume_underlying")
    call_oi = _sum(calls, "open_interest_underlying")
    put_oi = _sum(puts, "open_interest_underlying")
    previous_call_oi = _sum(calls, "previous_open_interest_underlying")
    previous_put_oi = _sum(puts, "previous_open_interest_underlying")
    call_premium = _premium_proxy(calls)
    put_premium = _premium_proxy(puts)
    total_oi = call_oi + put_oi if np.isfinite(call_oi) and np.isfinite(put_oi) else float("nan")
    previous_oi = previous_call_oi + previous_put_oi if np.isfinite(previous_call_oi) and np.isfinite(previous_put_oi) else float("nan")
    oi_change_pct = (total_oi / previous_oi - 1.0) * 100.0 if np.isfinite(total_oi) and np.isfinite(previous_oi) and previous_oi > 0 else float("nan")
    coverage = metric_coverage(chain)
    return pd.DataFrame([{
        "metric_schema_version": METRIC_SCHEMA_VERSION,
        "quantity_state": "VERIFIED",
        "timestamp": pd.to_datetime(timestamp, errors="coerce", utc=True),
        "symbol": symbol.upper(),
        "scope_id": scope_id or "legacy_unscoped",
        "iv_atm": analytics.get("iv_atm"),
        "iv_rank": analytics.get("iv_rank"),
        "vi_target_days": analytics.get("vi_target_days"),
        "vi_value": analytics.get("vi_value"),
        "rv_target_days": analytics.get("rv_target_days", analytics.get("vi_target_days")),
        "rv_value": analytics.get("rv_value"),
        "rv_methodology_version": analytics.get("rv_methodology_version"),
        # ``vix_style_30d`` remains as a read/write compatibility alias. VI30
        # is the product-neutral name used by the dedicated index module.
        "vix_style_30d": analytics.get("vix_style_30d", analytics.get("vi30")),
        "vi30": analytics.get("vi30", analytics.get("vix_style_30d")),
        "vi_methodology_version": analytics.get("vi_methodology_version"),
        "rv30": analytics.get("rv30", analytics.get("realized_vol_30d")),
        "drift_vol_points": analytics.get("drift_vol_points"),
        "variance_risk_premium": analytics.get("variance_risk_premium"),
        "quality_state": analytics.get("quality_state"),
        **coverage,
        "methodology_version": analytics.get("methodology_version"),
        "skew": analytics.get("skew"),
        "skew_method": analytics.get("skew_method"),
        "realized_vol_30d": analytics.get("realized_vol_30d"),
        "realized_vol_status": analytics.get("realized_vol_status"),
        "realized_vol_method": analytics.get("realized_vol_method"),
        "sharpe_annualized": analytics.get("sharpe_annualized"),
        "call_volume": call_volume,
        "put_volume": put_volume,
        "call_open_interest": call_oi,
        "put_open_interest": put_oi,
        "total_open_interest": total_oi,
        "oi_change_pct": oi_change_pct,
        "call_premium_proxy": call_premium,
        "put_premium_proxy": put_premium,
        "net_premium_proxy": call_premium - put_premium if np.isfinite(call_premium) and np.isfinite(put_premium) else float("nan"),
        "total_premium_proxy": call_premium + put_premium if np.isfinite(call_premium) and np.isfinite(put_premium) else float("nan"),
    }])


def load_option_metric_history(
    symbol: str,
    limit: int = 400,
    resolution: Literal["daily", "snapshot"] = "daily",
    scope_id: str | None = None,
) -> pd.DataFrame:
    """Load factual option metrics at daily-close or snapshot resolution.

    Daily observations are appropriate for rolling statistics such as IV rank.
    Snapshot observations preserve the intraday history required by the
    volatility charts. Both views originate from the same immutable files.
    """
    repository = MarketRepository()
    dataset = _scoped_dataset("option_metrics", symbol, scope_id)
    if resolution == "daily":
        # Long-horizon representatives keep old sessions visible while a small
        # recent window captures multiple timestamped observations that may
        # have been imported into the same physical date partition.
        frames = repository.read_daily_frames("derived", "all", dataset, limit=limit)
        frames += repository.read_recent_frames("derived", "all", dataset, limit=min(limit, 96))
    else:
        frames = repository.read_recent_frames("derived", "all", dataset, limit=limit)
    if scope_id:
        compact = repository.latest_frame("derived", "all", _scoped_dataset("volatility_history", symbol, scope_id))
        if not compact.empty:
            frames.append(compact)
    if not frames:
        return pd.DataFrame()
    columns = list(dict.fromkeys(column for frame in frames for column in frame.columns))
    history = pd.concat(
        [frame.dropna(axis=1, how="all") for frame in frames],
        ignore_index=True,
    ).reindex(columns=columns)
    if "symbol" in history:
        history = history.loc[history["symbol"].astype(str).str.upper().eq(symbol.upper())]
    if scope_id is not None:
        if "scope_id" not in history:
            return pd.DataFrame()
        history = history.loc[history["scope_id"].astype(str).eq(scope_id)]
    history["timestamp"] = pd.to_datetime(history.get("timestamp"), errors="coerce", utc=True)
    version_source = history["metric_schema_version"] if "metric_schema_version" in history else pd.Series(1, index=history.index)
    metric_version = pd.to_numeric(version_source, errors="coerce").replace([np.inf, -np.inf], np.nan)
    # Earlier schemas could substitute native quantities for underlying units.
    # Keep their originals available for diagnostics without rewriting the tape.
    unverified_quantities = metric_version.fillna(1).lt(QUANTITY_SCHEMA_VERSION) | history.get(
        "quantity_state", pd.Series("", index=history.index)
    ).eq("UNVERIFIED")
    history["quantity_state"] = "VERIFIED"
    history.loc[unverified_quantities, "quantity_state"] = "UNVERIFIED"
    for column in ("call_volume", "put_volume", "call_open_interest", "put_open_interest", "total_open_interest", "oi_change_pct", "call_premium_proxy", "put_premium_proxy", "net_premium_proxy", "total_premium_proxy"):
        if column in history and unverified_quantities.any():
            legacy = f"legacy_{column}"
            history[legacy] = history.get(legacy, pd.Series(float("nan"), index=history.index)).combine_first(history[column].where(unverified_quantities))
            history.loc[unverified_quantities, column] = float("nan")
    # Backward-compatible aliases are derived only in memory. Historical
    # files are never rewritten and no value is invented beyond an equivalent
    # field that was already persisted.
    if "vi30" not in history:
        history["vi30"] = history.get("vix_style_30d")
    elif "vix_style_30d" in history:
        history["vi30"] = pd.to_numeric(history["vi30"], errors="coerce").where(
            pd.to_numeric(history["vi30"], errors="coerce").notna(),
            pd.to_numeric(history["vix_style_30d"], errors="coerce"),
        )
    if "rv30" not in history:
        history["rv30"] = history.get("realized_vol_30d")
    if "vi_value" not in history:
        history["vi_value"] = history.get("vi30")
    elif "vi30" in history:
        history["vi_value"] = pd.to_numeric(history["vi_value"], errors="coerce").where(
            pd.to_numeric(history["vi_value"], errors="coerce").notna(),
            pd.to_numeric(history["vi30"], errors="coerce"),
        )
    if "rv_value" not in history:
        history["rv_value"] = history.get("rv30")
    elif "rv30" in history:
        history["rv_value"] = pd.to_numeric(history["rv_value"], errors="coerce").where(
            pd.to_numeric(history["rv_value"], errors="coerce").notna(),
            pd.to_numeric(history["rv30"], errors="coerce"),
        )
    history = history.dropna(subset=["timestamp"]).sort_values("timestamp")
    history["session_date"] = history["timestamp"].dt.strftime("%Y-%m-%d")
    if resolution == "snapshot":
        return history.drop_duplicates("timestamp", keep="last").tail(limit).reset_index(drop=True)
    # Rolling IV statistics are session-oriented and must not overweight days
    # merely because the terminal refreshed more often during that session.
    return history.drop_duplicates("session_date", keep="last").tail(limit).reset_index(drop=True)


def persist_option_metric_snapshot(symbol: str, row: pd.DataFrame, scope_id: str | None = None, *, interval_seconds: float = _WRITE_INTERVAL_SECONDS) -> None:
    """Append a factual snapshot at the caller's cadence (normally fifteen minutes)."""
    now = monotonic()
    normalized = symbol.upper()
    horizon_values = pd.to_numeric(row.get("vi_target_days"), errors="coerce")
    horizon = horizon_values.dropna().max() if hasattr(horizon_values, "dropna") and not horizon_values.dropna().empty else 30.0
    vi_values = pd.to_numeric(row.get("vi_value"), errors="coerce")
    is_vi = bool(scope_id and hasattr(vi_values, "notna") and vi_values.notna().any())
    write_key = f"{normalized}:{scope_id or 'legacy_unscoped'}:{float(horizon):.6f}"
    with _write_guard:
        # Different horizons can share a dataset; serialize its read/merge/write,
        # without holding every visible metric behind another scope's disk I/O.
        lock = _metric_write_locks.setdefault((normalized, scope_id), RLock())
    with lock:
        previous = _last_write.get(write_key)
        if not is_vi and previous is not None and now - previous < interval_seconds:
            return
        row_timestamp = pd.to_datetime(row.get("timestamp"), errors="coerce", utc=True)
        candidate = row_timestamp.dropna().max() if hasattr(row_timestamp, "dropna") else pd.NaT
        persisted = _last_persisted_timestamp.get(write_key)
        if persisted is None:
            latest = MarketRepository().latest_frame("derived", "all", _scoped_dataset("option_metrics", symbol, scope_id))
            latest_horizon = pd.to_numeric(latest.get("vi_target_days"), errors="coerce")
            if hasattr(latest_horizon, "notna") and latest_horizon.notna().any():
                latest = latest.loc[latest_horizon.sub(float(horizon)).abs().le(1e-9)]
            elif not np.isclose(float(horizon), 30.0):
                latest = latest.iloc[0:0]
            latest_timestamp = pd.to_datetime(latest.get("timestamp"), errors="coerce", utc=True)
            persisted = latest_timestamp.dropna().max() if hasattr(latest_timestamp, "dropna") else pd.NaT
        if pd.isna(candidate):
            return
        same_window = (
            pd.Timestamp(candidate).value // int(interval_seconds * 1_000_000_000) <= pd.Timestamp(persisted).value // int(interval_seconds * 1_000_000_000)
            if is_vi and interval_seconds > 0 and pd.notna(persisted)
            else pd.notna(persisted) and pd.Timestamp(candidate).value - pd.Timestamp(persisted).value < interval_seconds * 1_000_000_000
        )
        if same_window:
            _last_persisted_timestamp[write_key] = persisted
            return
        # Do not postpone the next eligible observation on a skipped or failed write.
        repository = MarketRepository()
        if is_vi:
            dataset = _scoped_dataset("volatility_history", symbol, scope_id)
            retained = repository.latest_frame("derived", "all", dataset)
            columns = list(dict.fromkeys([*retained.columns, *row.columns]))
            combined = pd.concat(
                [frame.dropna(axis=1, how="all") for frame in (retained, row) if not frame.empty],
                ignore_index=True,
            ).reindex(columns=columns)
            combined["timestamp"] = pd.to_datetime(combined.timestamp, utc=True, errors="coerce")
            combined = combined.loc[combined.timestamp.ge(pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=365))]
            combined = combined.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
            repository.write_frame("derived", "all", dataset, combined)
        repository.write_frame("derived", "all", _scoped_dataset("option_metrics", symbol, scope_id), row)
        _last_write[write_key] = now
        _last_persisted_timestamp[write_key] = candidate


def persist_oi_volume_snapshots(frame: pd.DataFrame, *, mode: str, venues: tuple[str, ...] | list[str]) -> None:
    """Persist one factual per-ticker OI/volume snapshot for this exact scope."""
    if frame.empty or "underlying" not in frame or "timestamp" not in frame:
        return
    if mode == "RAW" and len(venues) > 1 and "exchange" in frame:
        # Readers compare one venue at a time; one stale venue must not prevent
        # the other venues from recording their own compatible reference.
        for venue, cohort in frame.groupby(frame["exchange"].astype(str).str.lower()):
            if venue in venues:
                persist_oi_volume_snapshots(cohort, mode="RAW", venues=[venue])
        return
    for symbol in sorted(frame["underlying"].dropna().astype(str).str.upper().unique()):
        scope_id = history_scope_id(
            symbol,
            mode,
            venues,
            methodology=OI_VOLUME_METHODOLOGY_VERSION + ("_DELTA_UNITS_V2" if "delta" in venues else ""),
        )
        # These OI-only rows have no VI horizon. Reuse the successful-write
        # cooldown before reducing a chain; the writer still checks atomically.
        with _write_guard:
            previous = _last_write.get(f"{symbol}:{scope_id}:30.000000")
            if previous is not None and monotonic() - previous < _WRITE_INTERVAL_SECONDS:
                continue
        ticker = oi_volume_comparison_cohort(frame.loc[frame["underlying"].astype(str).str.upper().eq(symbol)])
        # Keep partial facts, with the exact exclusion signature; absent sides
        # remain null in option_metric_row, never an invented zero.
        if not ticker["volume_underlying"].notna().any():
            continue
        timestamps = pd.to_datetime(ticker["timestamp"], errors="coerce", utc=True).dropna()
        if timestamps.empty:
            continue
        timestamp = timestamps.max().isoformat().replace("+00:00", "Z")
        row = option_metric_row(symbol, ticker, {}, timestamp, scope_id=scope_id)
        row["volume_contributors"] = oi_volume_contributors(ticker)
        persist_option_metric_snapshot(symbol, row, scope_id=scope_id)


def _surface_budget(surface: pd.DataFrame, spot: float | None, limit: int = 4_000) -> pd.DataFrame:
    ordered = surface.sort_values(["dte", "strike"])
    if len(ordered) <= limit:
        return ordered
    selections = []
    for _, group in ordered.groupby("expiry" if "expiry" in ordered else "dte", sort=True):
        indexes = list(group.index)
        reference = spot if spot is not None and np.isfinite(spot) else float(group.strike.median())
        atm = int(np.argmin(np.abs(group.strike.to_numpy() - reference)))
        positions = [0, len(indexes) - 1, atm]
        intervals = [(0, len(indexes) - 1)]
        for left, right in intervals:
            if right - left <= 1:
                continue
            middle = (left + right) // 2
            positions.append(middle)
            intervals.extend(((left, middle), (middle, right)))
        selections.append([indexes[position] for position in dict.fromkeys(positions)])
    chosen = []
    for position in range(max(map(len, selections))):
        for group in selections:
            if position < len(group):
                chosen.append(group[position])
                if len(chosen) == limit:
                    return ordered.loc[chosen].sort_values(["dte", "strike"])
    return ordered.loc[chosen].sort_values(["dte", "strike"])


def option_surface_snapshot(symbol: str, chain: pd.DataFrame, timestamp: str, scope_id: str | None = None, generation_id: str | None = None) -> pd.DataFrame:
    """Create a compact factual IV surface by strike and maturity."""
    required = {"strike", "dte", "mark_iv"}
    if chain.empty or not required.issubset(chain.columns):
        return pd.DataFrame(columns=["timestamp", "symbol", "strike", "dte", "mark_iv"])
    columns = [column for column in ("strike", "dte", "mark_iv", "expiry", "underlying_price", "exchange", "venues") if column in chain]
    surface = chain[columns].copy()
    for column in ("strike", "dte", "mark_iv"):
        surface[column] = pd.to_numeric(surface[column], errors="coerce")
    surface = surface.loc[
        surface["strike"].gt(0)
        & surface["dte"].between(0, 730)
        & surface["mark_iv"].between(0, 500, inclusive="neither")
    ]
    if surface.empty:
        return pd.DataFrame(columns=["timestamp", "symbol", "strike", "dte", "mark_iv"])
    observations = len(surface)
    surface["contributors"] = surface.get("venues", surface.get("exchange", pd.Series("", index=surface.index))).fillna("")
    keys = ["strike", "expiry" if "expiry" in surface else "dte"]
    aggregation = {"mark_iv": "median", "contributors": lambda values: ",".join(sorted({venue.strip() for value in values for venue in str(value).split(",") if venue.strip()})), "observation_count": "sum"}
    surface["observation_count"] = 1
    if "expiry" in surface:
        aggregation["dte"] = "median"
    if "underlying_price" in surface:
        aggregation["underlying_price"] = "median"
    surface = surface.groupby(keys, as_index=False).agg(aggregation)
    total_cells = len(surface)
    surface.insert(0, "symbol", symbol.upper())
    surface.insert(0, "scope_id", scope_id or "legacy_unscoped")
    surface.insert(0, "timestamp", pd.to_datetime(timestamp, errors="coerce", utc=True))
    surface["generation_id"] = generation_id
    surface["method"] = "OBSERVED_MARK_IV_MEDIAN_V1"
    spot = pd.to_numeric(chain.get("underlying_price", pd.Series(dtype=float)), errors="coerce").median()
    surface = _surface_budget(surface, float(spot) if pd.notna(spot) else None)
    surface["admissible_observations"] = observations
    surface["total_cells"] = total_cells
    surface["represented_cells"] = len(surface)
    # One compact copy per snapshot, never thousands of repeated JSON strings.
    from app.services.volatility import term_structure
    terms = json.loads(term_structure(chain).rename(columns={"mark_iv": "iv"}).to_json(orient="records"))
    surface["term_structure_json"] = None
    surface.loc[surface.index[0], "term_structure_json"] = json.dumps(terms, allow_nan=False, separators=(",", ":"))
    surface["term_method"] = "ATM_NEAREST_LOG_MONEYNESS_MARK_IV_V1"
    return surface


def load_option_surface_history(symbol: str, limit: int = 72, scope_id: str | None = None) -> list[dict[str, object]]:
    frames = MarketRepository().read_recent_frames("derived", "all", _scoped_dataset("option_surface", symbol, scope_id), limit=limit)
    snapshots: list[dict[str, object]] = []
    while frames:
        frame = frames.pop()
        if frame.empty:
            continue
        if scope_id is not None:
            if "scope_id" not in frame:
                continue
            frame = frame.loc[frame["scope_id"].astype(str).eq(scope_id)]
            if frame.empty:
                continue
        timestamp = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
        if timestamp.empty:
            continue
        points = frame[["strike", "dte", "mark_iv"]].apply(pd.to_numeric, errors="coerce").dropna()
        snapshot = {
            "timestamp": timestamp.max().isoformat().replace("+00:00", "Z"),
            "observations": points.round({"strike": 6, "dte": 4, "mark_iv": 6}).values.tolist(),
            "scope_id": scope_id,
        }
        if {"admissible_observations", "total_cells", "represented_cells"}.issubset(frame):
            snapshot["surface_counts"] = {name: int(frame[name].iloc[0]) for name in ("admissible_observations", "total_cells", "represented_cells")}
        if {"expiry", "underlying_price", "method", "generation_id"}.issubset(frame.columns):
            valid = frame.dropna(subset=["strike", "dte", "mark_iv", "expiry"])
            snapshot["points"] = [{"strike": float(row.strike), "dte": float(row.dte), "iv": float(row.mark_iv), "expiry": str(row.expiry), "contributors": str(getattr(row, "contributors", ""))} for row in valid.itertuples()]
            spot = pd.to_numeric(frame["underlying_price"], errors="coerce").dropna()
            snapshot["spot"] = float(spot.median()) if not spot.empty else None
            snapshot["method"] = str(frame["method"].iloc[0])
            snapshot["generation_id"] = None if pd.isna(frame["generation_id"].iloc[0]) else str(frame["generation_id"].iloc[0])
        snapshots.append(snapshot)
        if "term_structure_json" in frame and "term_method" in frame:
            saved = frame["term_structure_json"].dropna()
            if not saved.empty:
                try:
                    snapshot["term_structure"] = json.loads(saved.iloc[0])
                    snapshot["term_method"] = str(frame["term_method"].iloc[0])
                except (ValueError, TypeError):
                    pass  # Legacy/corrupt metadata cannot qualify a comparison.
    unique = {str(snapshot["timestamp"]): snapshot for snapshot in snapshots}
    return [unique[key] for key in sorted(unique)][-limit:]


def persist_option_surface_snapshot(symbol: str, frame: pd.DataFrame, scope_id: str | None = None) -> None:
    if frame.empty:
        return
    now = monotonic()
    normalized = f"{symbol.upper()}:{scope_id or 'legacy_unscoped'}"
    with _write_guard:
        if now - _last_surface_write.get(normalized, -_WRITE_INTERVAL_SECONDS) < _WRITE_INTERVAL_SECONDS:
            return
        candidate_values = pd.to_datetime(frame.get("timestamp"), errors="coerce", utc=True).dropna()
        candidate = candidate_values.max() if not candidate_values.empty else pd.NaT
        persisted = _last_surface_timestamp.get(normalized)
        if persisted is None:
            latest = MarketRepository().latest_frame("derived", "all", _scoped_dataset("option_surface", symbol, scope_id))
            latest_values = pd.to_datetime(latest.get("timestamp"), errors="coerce", utc=True)
            persisted = latest_values.dropna().max() if hasattr(latest_values, "dropna") and not latest_values.dropna().empty else pd.NaT
        _last_surface_write[normalized] = now
        if pd.notna(candidate) and pd.notna(persisted) and pd.Timestamp(candidate).value - pd.Timestamp(persisted).value < _WRITE_INTERVAL_SECONDS * 1_000_000_000:
            _last_surface_timestamp[normalized] = pd.Timestamp(persisted)
            return
        if pd.notna(candidate):
            _last_surface_timestamp[normalized] = pd.Timestamp(candidate)
    MarketRepository().write_frame("derived", "all", _scoped_dataset("option_surface", symbol, scope_id), frame)
