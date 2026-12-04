"""View-model service for generic crypto volatility-index horizons."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import math

import numpy as np
import pandas as pd

from app.core.quant_conventions import CRYPTO_YEAR_DAYS, VOLATILITY_INDEX_METHODOLOGY_VERSION
from app.services.market_models import MarketSnapshot
from app.services.volatility import (
    VarianceTerm,
    volatility_index_calculation,
    volatility_maturity_frame,
    volatility_risk_metrics,
)


METHODOLOGY_VERSION = VOLATILITY_INDEX_METHODOLOGY_VERSION
RV_METHODOLOGY_VERSION = "RV_CURRENT_CLOSED_V1"


def _horizon_code(target_days: float) -> str:
    numeric = float(target_days)
    return str(int(numeric)) if numeric.is_integer() else f"{numeric:.2f}".rstrip("0").rstrip(".")


def index_name(symbol: str, target_days: float = 30.0) -> str:
    normalized = symbol.upper()
    horizon = _horizon_code(target_days)
    return f"VIB{horizon}" if normalized == "BTC" else f"VI{horizon}-{normalized}"


def display_name(symbol: str, target_days: float = 30.0) -> str:
    normalized = symbol.upper()
    horizon = _horizon_code(target_days)
    return f"Bitcoin Volatility Index {horizon}D" if normalized == "BTC" else f"{normalized} Volatility Index {horizon}D"


def _finite(value: object) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _iso(value: object) -> str | None:
    timestamp = pd.to_datetime(value, errors="coerce", utc=True)
    return timestamp.isoformat().replace("+00:00", "Z") if pd.notna(timestamp) else None


def _term_payload(term: VarianceTerm | None) -> dict[str, object] | None:
    if term is None:
        return None
    return {
        "expiry": term.expiry,
        "dte": _finite(term.dte),
        "strike_count": term.strike_count,
        "forward": _finite(term.forward),
        "k0": _finite(term.k0),
        "strike_min": _finite(term.strike_min),
        "strike_max": _finite(term.strike_max),
        "venues": list(term.venues),
        "reason": term.reason,
    }


def _regular_spacing(spacing: pd.Series, expected_seconds: float) -> bool:
    """Accept minor missing bars but reject concentrated cadence gaps.

    A median-only check treated a multi-day hole in an otherwise dense 5-minute
    series as regular. Such a return must never be annualized as one 5-minute
    observation.
    """
    numeric = pd.to_numeric(spacing, errors="coerce").dropna()
    numeric = numeric.loc[numeric.gt(0)]
    if numeric.empty:
        return False
    median_spacing = float(numeric.median())
    maximum_spacing = float(numeric.max())
    return (
        math.isfinite(median_spacing)
        and math.isfinite(maximum_spacing)
        and 0.5 * expected_seconds <= median_spacing <= 2.0 * expected_seconds
        and maximum_spacing <= 2.0 * expected_seconds
    )


def _annualized_realized_volatility(window: pd.DataFrame) -> float | None:
    """Annualize observed log-return variance over actual elapsed seconds."""
    log_prices = np.log(pd.to_numeric(window["close"], errors="coerce"))
    returns = log_prices.diff()
    elapsed = window["timestamp"].diff().dt.total_seconds()
    valid = returns.notna() & elapsed.notna() & elapsed.gt(0)
    observed_returns = returns.loc[valid].to_numpy(dtype=float)
    observed_seconds = elapsed.loc[valid].to_numpy(dtype=float)
    if len(observed_returns) < 2 or not np.isfinite(observed_returns).all() or not np.isfinite(observed_seconds).all():
        return None
    total_seconds = float(observed_seconds.sum())
    if total_seconds <= 0:
        return None
    drift_per_second = float(observed_returns.sum()) / total_seconds
    residuals = observed_returns - drift_per_second * observed_seconds
    annual_variance = float(np.square(residuals).sum()) * (len(residuals) / (len(residuals) - 1))
    annual_variance /= total_seconds / (CRYPTO_YEAR_DAYS * 86_400.0)
    value = math.sqrt(max(annual_variance, 0.0)) * 100.0
    return value if math.isfinite(value) else None


def realized_volatility(
    intraday: pd.DataFrame,
    daily: pd.DataFrame,
    target_days: float = 30.0,
    *,
    as_of: object | None = None,
) -> tuple[float | None, str | None, str | None, str | None]:
    """Calculate realized volatility for the requested horizon.

    Returns value, sampling label and exact coverage boundaries. Sparse or
    irregular API refresh observations are deliberately rejected.
    """
    horizon_days = max(float(target_days), 1.0)
    observed = pd.to_datetime(as_of, errors="coerce", utc=True) if as_of is not None else None
    if as_of is not None and pd.isna(observed):
        return None, None, None, None
    candidates = (
        (intraday, "5m", 5 * 60, max(12, int(horizon_days * 24 * 60 / 5 * 0.85))),
        (daily, "1d", 86_400, max(7, int(horizon_days * 0.85))),
    )
    for source, label, expected_seconds, minimum_rows in candidates:
        if source.empty or not {"timestamp", "close"}.issubset(source.columns):
            continue
        frame = source[["timestamp", "close"]].copy()
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
        if observed is not None:
            # API candles identify the opening; their closing price is only
            # factual after the entire interval, at this options snapshot.
            frame["timestamp"] += pd.Timedelta(seconds=expected_seconds)
            frame = frame.loc[frame["timestamp"].le(observed)]
        frame = frame.dropna().loc[lambda values: np.isfinite(values["close"]) & values["close"].gt(0)].sort_values("timestamp")
        frame = frame.drop_duplicates("timestamp", keep="last")
        if len(frame) < minimum_rows:
            continue
        if observed is not None and frame["timestamp"].iloc[-1] != observed.floor(f"{expected_seconds}s"):
            continue
        cutoff = frame["timestamp"].iloc[-1] - pd.to_timedelta(float(horizon_days) * 86_400.0, unit="s")
        window = frame.loc[frame["timestamp"].ge(cutoff)].copy()
        if len(window) < minimum_rows:
            continue
        coverage = (window["timestamp"].iloc[-1] - window["timestamp"].iloc[0]).total_seconds()
        if coverage < max(1.0, horizon_days * 0.85) * 86_400:
            continue
        spacing = window["timestamp"].diff().dt.total_seconds().dropna()
        if not _regular_spacing(spacing, expected_seconds):
            continue
        if len(window) - 1 < minimum_rows - 1:
            continue
        value = _annualized_realized_volatility(window)
        if value is not None:
            return value, f"{label}/{_horizon_code(horizon_days)}d", _iso(window["timestamp"].iloc[0]), _iso(window["timestamp"].iloc[-1])
    return None, None, None, None


def realized_volatility_30d(
    intraday: pd.DataFrame,
    daily: pd.DataFrame,
    *,
    as_of: object | None = None,
) -> tuple[float | None, str | None, str | None, str | None]:
    """Backward-compatible RV30 wrapper."""
    value, sampling, start, end = realized_volatility(intraday, daily, 30.0, as_of=as_of)
    return value, sampling.split("/", 1)[0] if sampling else None, start, end


def _history_payload(history: pd.DataFrame, target_days: float = 30.0) -> list[dict[str, object]]:
    if history.empty:
        return []
    frame = history.copy()
    if "vi_target_days" in frame:
        horizon = pd.to_numeric(frame["vi_target_days"], errors="coerce")
        legacy_30d = horizon.isna() & math.isclose(float(target_days), 30.0)
        frame = frame.loc[horizon.sub(float(target_days)).abs().le(1e-9) | legacy_30d].copy()
    elif not math.isclose(float(target_days), 30.0):
        return []
    if "vi_value" not in frame:
        frame["vi_value"] = frame.get("vi30", frame.get("vix_style_30d"))
    if "rv_value" not in frame:
        frame["rv_value"] = frame.get("rv30", frame.get("realized_vol_30d"))
    rows: list[dict[str, object]] = []
    for _, row in frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last").iterrows():
        vi = _finite(row.get("vi_value"))
        rv_version = row.get("rv_methodology_version")
        rv_compatible = isinstance(rv_version, str) and rv_version == RV_METHODOLOGY_VERSION
        recorded_rv = _finite(row.get("rv_value"))
        rv = recorded_rv if rv_compatible else None
        vi30 = _finite(row.get("vi30")) if math.isclose(float(target_days), 30.0) else None
        rv30 = _finite(row.get("rv30")) if rv_compatible and math.isclose(float(target_days), 30.0) else None
        # Legacy rows written while OKX USD-margined premiums were multiplied
        # by BTC spot can be thousands of volatility points. Preserve the
        # timestamp and audit state, but keep those known-impossible values out
        # of chart scales and downstream risk metrics. The conservative ratio
        # check avoids masking genuinely high-volatility assets.
        invalid_legacy_price_convention = (
            vi is not None
            and recorded_rv is not None
            and vi > 500.0
            and vi > max(500.0, recorded_rv * 10.0)
        )
        if invalid_legacy_price_convention:
            vi = None
            vi30 = None
        metrics = volatility_risk_metrics(vi, rv)
        quality_state = row.get("quality_state")
        state = (
            "INVALID_LEGACY_PRICE_CONVENTION"
            if invalid_legacy_price_convention
            else "UNVERIFIED_LEGACY_RV"
            if recorded_rv is not None and not rv_compatible
            else str(quality_state).upper()
            if quality_state is not None and pd.notna(quality_state) and str(quality_state).strip()
            else "HISTORICAL"
        )
        rows.append({
            "timestamp": _iso(row.get("timestamp")),
            "vi": vi,
            "rv": rv,
            "vi30": vi30,
            "rv30": rv30,
            "drift_vol_points": (
                metrics["drift_vol_points"]
                if invalid_legacy_price_convention or not rv_compatible
                else _finite(row.get("drift_vol_points")) if _finite(row.get("drift_vol_points")) is not None else metrics["drift_vol_points"]
            ),
            "variance_risk_premium": (
                metrics["variance_risk_premium"]
                if invalid_legacy_price_convention or not rv_compatible
                else _finite(row.get("variance_risk_premium")) if _finite(row.get("variance_risk_premium")) is not None else metrics["variance_risk_premium"]
            ),
            "state": state,
        })
    return rows


def build_volatility_index_response(
    symbol: str,
    target_days: float,
    consolidated_snapshot: MarketSnapshot,
    raw_snapshot: MarketSnapshot,
    intraday_candles: pd.DataFrame,
    daily_candles: pd.DataFrame,
    history: pd.DataFrame,
    expected_venues: list[str],
    risk_free_rate: float = 0.0,
) -> dict[str, object]:
    """Build one JSON-safe consolidated and per-venue VI30 response."""
    normalized = symbol.upper()
    timestamp = _iso(consolidated_snapshot.updated_at)
    provenance_reason = None
    if timestamp is None:
        provenance_reason = "INVALID_MARKET_TIMESTAMP"
    elif (consolidated_snapshot.generation_id != raw_snapshot.generation_id
            or timestamp != _iso(raw_snapshot.updated_at)
            or consolidated_snapshot.exchanges != raw_snapshot.exchanges
            or consolidated_snapshot.requested_venues != raw_snapshot.requested_venues
            or (consolidated_snapshot is not raw_snapshot
                and consolidated_snapshot.raw_snapshot is not raw_snapshot
                and not raw_snapshot.generation_id)):
        provenance_reason = "SNAPSHOT_PROVENANCE_MISMATCH"
    elif raw_snapshot.chain.empty and not consolidated_snapshot.chain.empty:
        provenance_reason = "MISSING_RAW_QUOTES"
    # The raw rows retain quote-level provenance. Grouping inside the variance
    # strip then excludes crossed quotes before it reports contributors.
    raw = volatility_maturity_frame(raw_snapshot.chain.iloc[0:0] if provenance_reason else raw_snapshot.chain, timestamp)
    consolidated = volatility_index_calculation(
        raw, target_days, risk_free_rate, normalized
    )
    if provenance_reason:
        consolidated = replace(consolidated, reason=provenance_reason)
    rv, rv_sampling, coverage_from, coverage_to = realized_volatility(
        intraday_candles, daily_candles, target_days, as_of=timestamp or "INVALID_SNAPSHOT_CLOCK",
    )
    risk = volatility_risk_metrics(consolidated.value, rv)
    warnings = [*consolidated_snapshot.failures, *raw_snapshot.failures]
    if consolidated.reason:
        warnings.append(consolidated.reason)
    if rv is None:
        warnings.append(f"INSUFFICIENT_REGULAR_PRICE_HISTORY_FOR_RV{_horizon_code(target_days)}")
        warnings.append("NO_COMPATIBLE_CURRENT_CLOSED_PRICE_WINDOW")

    raw_exchange = raw.get("exchange", pd.Series("", index=raw.index)).astype(str).str.lower()
    by_venue: list[dict[str, object]] = []
    for venue in sorted(set(expected_venues) | set(raw_exchange.dropna().unique())):
        venue_chain = raw.loc[raw_exchange.eq(venue)]
        calculation = volatility_index_calculation(venue_chain, target_days, risk_free_rate, normalized)
        if provenance_reason:
            calculation = replace(calculation, reason=provenance_reason)
        timestamps = pd.to_datetime(venue_chain.get("timestamp"), errors="coerce", utc=True)
        updated_at = _iso(timestamps.dropna().max()) if hasattr(timestamps, "dropna") and not timestamps.dropna().empty else None
        venue_observed = pd.to_datetime(updated_at, errors="coerce", utc=True)
        venue_age = max(0.0, (datetime.now(timezone.utc) - venue_observed.to_pydatetime()).total_seconds()) if pd.notna(venue_observed) else None
        venue_state = (
            "UNAVAILABLE" if calculation.value is None else
            "LIVE" if venue_age is not None and venue_age <= 120 else
            "DELAYED" if venue_age is not None and venue_age <= 600 else
            "LAST_AVAILABLE"
        )
        by_venue.append({
            "venue": venue,
            "index_name": f"{index_name(normalized, target_days)}@{venue.upper()}",
            "value": _finite(calculation.value),
            "difference_to_consolidated": _finite(calculation.value - consolidated.value) if calculation.value is not None and consolidated.value is not None else None,
            "state": venue_state,
            "updated_at": updated_at,
            "near_term": _term_payload(calculation.near_term),
            "next_term": _term_payload(calculation.next_term),
            "reason": calculation.reason,
        })

    timestamp = timestamp or ""
    observed = pd.to_datetime(timestamp, errors="coerce", utc=True)
    age = max(0.0, (datetime.now(timezone.utc) - observed.to_pydatetime()).total_seconds()) if pd.notna(observed) else None
    state = "UNAVAILABLE" if consolidated.value is None else consolidated_snapshot.state.value
    history_rows = _history_payload(history, target_days)
    legacy_30d = math.isclose(float(target_days), 30.0)
    current_point = {
        "timestamp": timestamp,
        "vi": _finite(consolidated.value),
        "rv": _finite(rv),
        "vi30": _finite(consolidated.value) if legacy_30d else None,
        "rv30": _finite(rv) if legacy_30d else None,
        **risk,
        "state": state,
    }
    # No factual clock: keep history, never invent a current observation.
    if timestamp:
        if not history_rows or history_rows[-1]["timestamp"] != timestamp:
            history_rows.append(current_point)
        else:
            history_rows[-1] = current_point
    return {
        "symbol": normalized,
        "index_name": index_name(normalized, target_days),
        "display_name": display_name(normalized, target_days),
        "target_days": target_days,
        "timestamp": timestamp,
        "data_age_seconds": round(age, 3) if age is not None else None,
        "current": {
            "vi": _finite(consolidated.value),
            "rv": _finite(rv),
            "vi30": _finite(consolidated.value) if legacy_30d else None,
            "rv30": _finite(rv) if legacy_30d else None,
            **risk,
        },
        "consolidated": {
            "value": _finite(consolidated.value),
            "state": state,
            "venues": sorted({venue for term in consolidated.terms for venue in term.venues}),
            "near_term": _term_payload(consolidated.near_term),
            "next_term": _term_payload(consolidated.next_term),
            "reason": consolidated.reason,
        },
        "by_venue": by_venue,
        "history": history_rows,
        "methodology": {
            "family": "MODEL_FREE_VARIANCE_STRIP",
            "version": METHODOLOGY_VERSION,
            "year_days": int(CRYPTO_YEAR_DAYS),
            "risk_free_rate": risk_free_rate,
            "rv_sampling": rv_sampling,
            "rv_version": RV_METHODOLOGY_VERSION,
            "target_days": target_days,
        },
        "quality": {
            "state": state,
            "warnings": list(dict.fromkeys(warnings)),
            "coverage_from": coverage_from,
            "coverage_to": coverage_to,
        },
    }
