"""JSON-safe view-model builders for the local HTTP boundary.

The API module is intentionally limited to validation, status codes, and route
wiring.  Quantitative enrichment and dataframe-to-record conversion live here
so they can be reused by another local UI without importing FastAPI.
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Sequence

import pandas as pd

from app.core.capabilities import ContractDataState, DataState
from app.data.connectors import CONNECTOR_TYPES
from app.services.gex import calculate_exposures, gamma_flip_input, gamma_flip_spot
from app.services.greeks import black_scholes
from app.services.market_models import MarketSnapshot
from app.services.option_history import (
    OPTION_ANALYTICS_METHODOLOGY_VERSION,
    attach_comparable_oi_changes,
    history_scope_id,
    load_option_metric_history,
    load_option_surface_history,
    option_metric_row,
    option_surface_snapshot,
    persist_option_metric_snapshot,
    persist_option_surface_snapshot,
)
from app.services.volatility import atm_iv, market_risk_summary, volatility_maturity_frame, volatility_quant_payload, volatility_risk_metrics, volatility_summary

META_SCHEMA_VERSION = 2
LIVE_SNAPSHOT_READY_SECONDS = 120.0
PARTIAL_HISTORY_STALE_SECONDS = 600.0
STALE_RETAINED_REASON = "stale_snapshot_retained"

CHAIN_FIELD_UNITS: dict[str, dict[str, object]] = {
    "volume_24h": {"unit": "venue_native_quantity", "basis": "venue reported 24h volume; not comparable across venues without multiplier normalization"},
    "volume_underlying": {"unit": "underlying", "basis": "24h volume normalized to underlying units"},
    "volume_notional_usd": {"unit": "USD", "basis": "24h volume notional"},
    "premium_notional_usd": {"unit": "USD", "basis": "premium or mark-derived notional"},
    "open_interest": {"unit": "venue_native_quantity", "basis": "venue reported open interest; not comparable across venues without multiplier normalization"},
    "open_interest_underlying": {"unit": "underlying", "basis": "open interest normalized to underlying units"},
    "oi_notional_usd": {"unit": "USD", "basis": "open interest notional"},
    "mark_iv": {"unit": "volatility_percent", "basis": "venue mark implied volatility"},
    "delta": {"unit": "delta_ratio", "basis": "venue observed, aggregated observed, or declared model fallback"},
}

KEY_FIELD_SPECS: dict[str, tuple[str, ...]] = {
    "delta": ("delta",),
    "iv": ("mark_iv", "iv"),
    "volume": ("volume_underlying", "volume_24h"),
    "open_interest": ("open_interest_underlying", "open_interest"),
    "premium_notional": ("premium_notional_usd", "volume_notional_usd"),
    "oi_notional": ("oi_notional_usd",),
}


def records(frame: pd.DataFrame) -> list[dict[str, object]]:
    """Serialize pandas missing values and timestamps to strict JSON records."""
    date_columns = [index for index, dtype in enumerate(frame.dtypes)
                    if pd.api.types.is_datetime64_any_dtype(dtype)]
    if date_columns:
        prepared = frame.copy(deep=False)
        for index in date_columns:
            values = frame.iloc[:, index]
            unique = values.dropna().unique()
            if len(unique) == values.count():
                continue  # No repeated clock to amortize the lookup table.
            formatted = {}
            # Quote clocks repeat across contracts; format each unique value once.
            for value in unique:
                timestamp = pd.Timestamp(value)
                timestamp = timestamp if timestamp.tzinfo is not None else timestamp.tz_localize("UTC")
                formatted[value] = timestamp.tz_convert("UTC").isoformat(timespec="milliseconds").replace("+00:00", "Z")
            prepared.isetitem(index, values.map(formatted))
        frame = prepared
    rows = frame.to_dict(orient="records")
    for index, record in enumerate(rows):
        row: dict[str, object] = {}
        nested = False
        for key, value in record.items():
            if value is None or isinstance(value, (str, int, float, bool)):
                if isinstance(value, float):
                    if math.isinf(value):
                        raise ValueError("Out of range float values are not JSON compliant")
                    value = None if math.isnan(value) else value
                row[str(key)] = value
                continue
            if isinstance(value, pd.Timestamp):
                timestamp = value if value.tzinfo is not None else value.tz_localize("UTC")
                row[str(key)] = timestamp.tz_convert("UTC").isoformat(timespec="milliseconds").replace("+00:00", "Z")
                continue
            try:
                row[str(key)] = value if not pd.isna(value) else None
            except (TypeError, ValueError):
                row[str(key)] = value
            nested = nested or row[str(key)] is not None
        # Keep shared column keys and release each input row as it is converted;
        # never hold a second decoded chain plus its complete JSON string.
        if nested:
            row.update(json.loads(json.dumps(row, allow_nan=False, default=str)))
        rows[index] = row
    return rows


def finite_metrics(values: dict[str, object]) -> dict[str, object]:
    """Preserve method/status metadata while normalizing numeric values."""
    result: dict[str, object] = {}
    for key, value in values.items():
        if isinstance(value, (str, bool)):
            result[key] = value
            continue
        try:
            result[key] = float(value) if value is not None and math.isfinite(float(value)) else None
        except (TypeError, ValueError):
            result[key] = None
    return result


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _timestamp_iso(value: object) -> str | None:
    try:
        timestamp = pd.to_datetime(value, errors="raise", utc=True)
        if timestamp is None or pd.isna(timestamp):
            return None
    except (TypeError, ValueError):
        return None
    return timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _freshness_ms(observed_at: str | None, generated_at: str) -> int | None:
    if observed_at is None:
        return None
    try:
        observed = pd.to_datetime(observed_at, errors="raise", utc=True)
        generated = pd.to_datetime(generated_at, errors="raise", utc=True)
    except (TypeError, ValueError):
        return None
    return int(max(0.0, (generated - observed).total_seconds() * 1_000.0))


def _source_names(sources: Sequence[object] | None) -> list[str] | None:
    if sources is None:
        return None
    names: list[str] = []
    for source in sources:
        if isinstance(source, dict):
            value = source.get("name") or source.get("exchange") or source.get("source")
        else:
            value = source
        name = str(value or "").strip()
        if name:
            names.append(name)
    return list(dict.fromkeys(names))


def _failed_requested_sources(
    requested_sources: Sequence[object] | None,
    failure_reasons: Sequence[object],
) -> list[str]:
    requested = _source_names(requested_sources)
    if requested is None:
        return []
    reasons = [str(reason or "").strip().lower() for reason in failure_reasons if str(reason or "").strip()]
    failed: list[str] = []
    for source in requested:
        normalized = source.lower()
        if any(reason == normalized or reason.startswith(f"{normalized}_") or reason.startswith(f"{normalized}:") or reason.startswith(f"{normalized}-") for reason in reasons):
            failed.append(source)
    return failed


def _valid_field_values(frame: pd.DataFrame, field: str, column: str) -> pd.Series:
    values = pd.to_numeric(frame[column], errors="coerce")
    finite = values.map(lambda value: pd.notna(value) and math.isfinite(float(value)))
    if field == "delta":
        return finite & values.between(-1.0, 1.0, inclusive="both")
    if field == "iv":
        return finite & values.gt(0)
    if field in {"volume", "open_interest", "premium_notional", "oi_notional"}:
        return finite & values.ge(0)
    return finite


def _unsupported_field_mask(frame: pd.DataFrame, field: str) -> pd.Series:
    if "exchange" not in frame or field not in {"volume", "open_interest", "premium_notional", "oi_notional"}:
        return pd.Series(False, index=frame.index)
    capability = "contract_volume" if field in {"volume", "premium_notional"} else "open_interest"
    unsupported = {
        venue for venue, connector in CONNECTOR_TYPES.items()
        if not bool(getattr(connector.capabilities(), capability, True))
    }
    return frame["exchange"].fillna("").astype(str).str.lower().isin(unsupported)


def _field_quality(frame: pd.DataFrame) -> dict[str, object]:
    total = int(len(frame))
    quality: dict[str, object] = {}
    for field, candidates in KEY_FIELD_SPECS.items():
        available = pd.Series(False, index=frame.index)
        present_columns = [column for column in candidates if column in frame]
        for column in present_columns:
            available |= _valid_field_values(frame, field, column)
        unsupported = _unsupported_field_mask(frame, field)
        available_count = int(available.sum()) if total else 0
        unsupported_count = int((unsupported & ~available).sum()) if total else 0
        supported_total = max(0, total - unsupported_count)
        missing_count = max(0, supported_total - int((available & ~unsupported).sum()))
        reasons: dict[str, int] = {}
        if missing_count:
            reasons[f"missing_{field}"] = missing_count
        if unsupported_count:
            reasons[f"not_published_{field}"] = unsupported_count
        quality[field] = {
            "available": available_count,
            "missing": missing_count,
            "total": total,
            "supported_total": supported_total,
            "unsupported": unsupported_count,
            "unsupported_sources": sorted(frame.loc[unsupported, "exchange"].dropna().astype(str).str.lower().unique()) if unsupported_count else [],
            "ratio": round(available_count / supported_total, 6) if supported_total else None,
            "columns": present_columns,
            "missing_reasons": reasons,
        }
    return quality


def exposure_coverage(
    frame: pd.DataFrame, connected_venues: Sequence[object] | None = None,
) -> dict[str, object]:
    """State which rows can produce all public GEX/DEX/Vanna/Charm values."""
    total = int(len(frame))
    index = frame.index

    def positive(column: str) -> pd.Series:
        return pd.to_numeric(frame.get(column, pd.Series(float("nan"), index=index)), errors="coerce").gt(0)

    def nonnegative(column: str) -> pd.Series:
        return pd.to_numeric(frame.get(column, pd.Series(float("nan"), index=index)), errors="coerce").ge(0)

    oi_notional = nonnegative("oi_notional_usd")
    oi = oi_notional | (nonnegative("open_interest") & positive("contract_multiplier"))
    iv = positive("mark_iv")
    spot = positive("underlying_price")
    multiplier = positive("contract_multiplier")
    strike = positive("strike")
    dte = positive("dte")
    option_type = frame.get("option_type", pd.Series("", index=index)).astype(str).str.upper().isin(("C", "CALL", "P", "PUT"))
    # Consolidated rows intentionally have no synthetic multiplier: their USD
    # OI notional is already authoritative, so it remains calculable.
    eligible = oi & iv & spot & (multiplier | oi_notional) & strike & dte & option_type
    venues = frame.get("exchange", pd.Series("", index=index)).fillna("").astype(str).str.strip().str.lower()
    connected = _source_names(connected_venues) or sorted(venue for venue in venues.unique() if venue)
    memberships = frame.get("active_venues", venues).fillna("").astype(str).str.lower()

    def includes(values: pd.Series, venue: str) -> pd.Series:
        return values.str.split(",").map(lambda names: venue in {name.strip() for name in names})

    aggregate = venues.eq("aggregated").all()
    coverage_venues = connected if aggregate else sorted(venue for venue in venues.unique() if venue)
    if aggregate:
        # ``active_venues`` only says a venue supplied a contract. A venue is
        # an exposure contributor only when it supplied every factual input.
        provenance = {
            field: frame.get(field, pd.Series("", index=index)).fillna("").astype(str).str.lower()
            for field in ("oi_venues", "oi_notional_venues", "mark_iv_venues", "spot_venues")
        }
        contributor_masks = {
            venue: eligible
            & includes(memberships, venue)
            & (includes(provenance["oi_venues"], venue) | includes(provenance["oi_notional_venues"], venue))
            & includes(provenance["mark_iv_venues"], venue)
            & includes(provenance["spot_venues"], venue)
            for venue in coverage_venues
        }
        contributing_rows = pd.Series(False, index=index)
        for mask in contributor_masks.values():
            contributing_rows |= mask
        excluded = {
            venue: int((includes(memberships, venue) & ~mask).sum())
            for venue, mask in contributor_masks.items()
            if bool((includes(memberships, venue) & ~mask).any())
        }
        contributors = sorted(venue for venue, mask in contributor_masks.items() if bool(mask.any()))
        eligible_rows = int(contributing_rows.sum())
    else:
        excluded = {
            venue: int((venues.eq(venue) & ~eligible).sum())
            for venue in coverage_venues
            if bool((venues.eq(venue) & ~eligible).any())
        }
        contributors = sorted(venue for venue in coverage_venues if bool((venues.eq(venue) & eligible).any()))
        eligible_rows = int(eligible.sum())
    return {
        "total_rows": total,
        "eligible_rows": eligible_rows,
        "contributor_venues": contributors,
        "connected_venues": connected,
        "excluded_by_venue": excluded,
        "missing_oi": int((~oi).sum()),
        "missing_iv": int((~iv).sum()),
        "missing_spot": int((~spot).sum()),
        "missing_multiplier": int((~multiplier).sum()),
    }


def _contract_data_state(
    state: DataState | str,
    *,
    record_count: int | None,
    complete: bool | None,
    missing_reasons: Sequence[str],
) -> ContractDataState:
    value = state.value if isinstance(state, DataState) else str(state or "")
    if value in {DataState.FAILED.value, ContractDataState.ERROR.value}:
        return ContractDataState.ERROR
    if value == ContractDataState.NOT_SUPPORTED.value:
        return ContractDataState.NOT_SUPPORTED
    if value == DataState.STALE.value or value == ContractDataState.STALE.value:
        return ContractDataState.STALE
    if value == DataState.SYNCHRONIZING.value or value == ContractDataState.SYNCHRONIZING.value:
        return ContractDataState.SYNCHRONIZING
    if value == DataState.PARTIAL_HISTORY.value or value == ContractDataState.PARTIAL.value or complete is False or missing_reasons:
        return ContractDataState.PARTIAL
    if record_count == 0:
        return ContractDataState.NO_DATA
    if value == ContractDataState.NO_DATA.value:
        return ContractDataState.NO_DATA
    return ContractDataState.READY


def canonical_meta(
    *,
    state: DataState | str,
    scope: str,
    observed_at: object,
    sources: Sequence[object] = (),
    record_count: int | None,
    complete: bool | None = True,
    generation: object | None = None,
    missing_reasons: Sequence[object] = (),
    generated_at: str | None = None,
    completeness_scope: str | None = None,
    requested_sources: Sequence[object] | None = None,
    source_failures: Sequence[object] = (),
    expected_count: int | None = None,
) -> dict[str, object]:
    """Return the versioned data-contract metadata shared by API view models."""
    generated = generated_at or _utc_now_iso()
    observed = _timestamp_iso(observed_at)
    freshness = _freshness_ms(observed, generated)
    reasons = [str(reason) for reason in missing_reasons if str(reason or "").strip()]
    data_state = _contract_data_state(
        state,
        record_count=record_count,
        complete=complete,
        missing_reasons=reasons,
    )
    if data_state is ContractDataState.NO_DATA and "no_records" not in reasons:
        reasons.append("no_records")
    ratio = (
        min(1.0, max(0.0, float(record_count) / float(expected_count)))
        if record_count is not None and expected_count is not None and expected_count > 0
        else None
    )
    return {
        "schema_version": META_SCHEMA_VERSION,
        "data_state": data_state.value,
        "observed_at": observed,
        "generated_at": generated,
        "freshness_ms": freshness,
        "generation": generation,
        "scope": scope,
        "completeness": {
            "complete": complete,
            "received": record_count,
            "expected": expected_count,
            "ratio": ratio,
            "scope": completeness_scope or scope,
        },
        "sources": {
            "requested": _source_names(requested_sources),
            "succeeded": _source_names(sources) or [],
            "failed": _source_names(source_failures) or [],
        },
        "missing_reasons": reasons,
    }


def snapshot_metadata(
    snapshot: MarketSnapshot,
    *,
    frame: pd.DataFrame | None = None,
    requested_sources: Sequence[object] | None = None,
) -> dict[str, object]:
    try:
        observed = pd.to_datetime(snapshot.updated_at, errors="raise", utc=True)
        age = max(
            0.0,
            (datetime.now(timezone.utc) - observed.to_pydatetime()).total_seconds(),
        )
    except (TypeError, ValueError):
        age = float("inf")
    retained_stale_snapshot = (
        (snapshot.state is DataState.LIVE and age > LIVE_SNAPSHOT_READY_SECONDS)
        or (snapshot.state is DataState.PARTIAL_HISTORY and age > PARTIAL_HISTORY_STALE_SECONDS)
    )
    effective_state = DataState.STALE if retained_stale_snapshot else snapshot.state
    if snapshot.state is DataState.LIVE:
        freshness = (
            "LIVE" if age <= LIVE_SNAPSHOT_READY_SECONDS
            else "DELAYED" if age <= 600.0
            else "CACHE_FALLBACK"
        )
    elif snapshot.state is DataState.PARTIAL_HISTORY:
        freshness = "STALE" if retained_stale_snapshot else "PARTIAL"
    else:
        freshness = snapshot.state.value
    record_frame = snapshot.chain if frame is None else frame
    missing_reasons = list(snapshot.failures)
    if retained_stale_snapshot and STALE_RETAINED_REASON not in missing_reasons:
        missing_reasons.append(STALE_RETAINED_REASON)
    succeeded_sources = _source_names(snapshot.exchanges) or []
    requested = _source_names(snapshot.requested_venues) or _source_names(requested_sources)
    fresh_sources = _source_names(snapshot.fresh_venues) or []
    retained_sources = _source_names(snapshot.retained_venues) or []
    retained_set = {source.lower() for source in retained_sources}
    failed_sources = list(dict.fromkeys([
        *(_source_names(snapshot.failed_venues) or []),
        *(
            source for source in _failed_requested_sources(requested, snapshot.failures)
            if source.lower() not in retained_set
        ),
    ]))
    expected_source_count = len(requested) if requested is not None else None
    if requested is None:
        source_count = len(succeeded_sources)
        sources_complete = None
    else:
        succeeded_set = {source.lower() for source in succeeded_sources}
        source_count = sum(1 for source in requested if source.lower() in succeeded_set)
        covered_sources = {
            *succeeded_set,
            *(source.lower() for source in fresh_sources),
            *(source.lower() for source in retained_sources),
        }
        sources_complete = (
            all(source.lower() in covered_sources for source in requested)
            and not failed_sources
            and not retained_sources
        )
    complete = None
    if effective_state is not DataState.LIVE or sources_complete is False or snapshot.failures or retained_sources:
        complete = False
    meta = canonical_meta(
        state=effective_state,
        scope=snapshot.scope,
        observed_at=snapshot.updated_at,
        sources=snapshot.exchanges,
        record_count=int(len(record_frame)),
        complete=complete,
        generation={
            "kind": "market_snapshot",
            "legacy_state": snapshot.state.value,
            "generation_id": snapshot.generation_id or None,
            "published_at": snapshot.published_at or None,
        },
        missing_reasons=missing_reasons,
        source_failures=failed_sources,
        requested_sources=requested,
    )
    meta["exposure_coverage"] = exposure_coverage(record_frame, requested)
    missing_reasons = list(meta["missing_reasons"])
    completeness = {
        **dict(meta["completeness"]),
        "source_count": source_count,
        "expected_source_count": expected_source_count,
        "sources_complete": sources_complete,
        "source_ratio": round(source_count / expected_source_count, 6) if expected_source_count else None,
    }
    return {
        "scope": snapshot.scope,
        "venues": list(snapshot.exchanges),
        "failures": list(snapshot.failures),
        "state": snapshot.state.value,
        "updated_at": snapshot.updated_at,
        "requested_venues": requested,
        "fresh_venues": fresh_sources,
        "retained_venues": retained_sources,
        "failed_venues": failed_sources,
        "generation_id": snapshot.generation_id or None,
        "published_at": snapshot.published_at or None,
        "freshness": freshness,
        "data_age_seconds": None if age == float("inf") else round(age, 3),
        "sync_state": meta["data_state"],
        "observed_at": meta["observed_at"],
        "source_count": source_count,
        "expected_source_count": expected_source_count,
        "sources_complete": sources_complete,
        "missing_reasons": missing_reasons,
        "completeness": completeness,
        "field_units": CHAIN_FIELD_UNITS,
        "field_quality": _field_quality(record_frame),
        "meta": meta,
    }


def _finite_numeric_mask(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    return numeric.map(lambda value: pd.notna(value) and math.isfinite(float(value)))


def screener_delta_coverage(frame: pd.DataFrame) -> dict[str, object]:
    """Summarize Delta provenance for the exact screener rows being returned."""
    total = int(len(frame))
    source = frame.get("delta_source", pd.Series("UNAVAILABLE", index=frame.index)).astype(str)
    observed_count = int(source.isin(["VENUE_OBSERVED", "AGGREGATED_OBSERVED"]).sum())
    modeled_count = int(source.isin(["BLACK_SCHOLES_SPOT", "BLACK_76_FORWARD_UNDISCOUNTED"]).sum())
    unavailable = source.eq("UNAVAILABLE")
    unavailable_count = int(unavailable.sum())
    available_count = observed_count + modeled_count

    missing_reasons: dict[str, int] = {}
    numeric_requirements = ("underlying_price", "strike", "dte", "mark_iv")
    for field in numeric_requirements:
        values = pd.to_numeric(
            frame.get(field, pd.Series(float("nan"), index=frame.index)),
            errors="coerce",
        )
        invalid = unavailable & (~_finite_numeric_mask(values) | values.le(0))
        count = int(invalid.sum())
        if count:
            missing_reasons[f"missing_or_invalid_{field}"] = count
    forward = frame.get("pricing_basis", pd.Series("", index=frame.index)).eq("FORWARD_PREMIUM")
    for field in ("forward_price", "strike_model"):
        values = pd.to_numeric(frame.get(field, pd.Series(float("nan"), index=frame.index)), errors="coerce")
        count = int((unavailable & forward & (~_finite_numeric_mask(values) | values.le(0))).sum())
        if count:
            missing_reasons[f"missing_or_invalid_{field}"] = count
    option_type = frame.get("option_type", pd.Series("", index=frame.index)).astype(str).str.upper().str.strip()
    option_type = option_type.replace({"CALL": "C", "PUT": "P"}).str[:1]
    invalid_option_type = unavailable & ~option_type.isin(["C", "P"])
    if bool(invalid_option_type.any()):
        missing_reasons["missing_or_invalid_option_type"] = int(invalid_option_type.sum())

    return {
        "scope": "returned_records",
        "total": total,
        "observed": observed_count,
        "modeled": modeled_count,
        "unavailable": unavailable_count,
        "ratio": round(available_count / total, 6) if total else None,
        "missing_reasons": missing_reasons,
    }


def screener_delta_enrichment(
    frame: pd.DataFrame,
    *,
    mode: str,
) -> tuple[pd.DataFrame, dict[str, object]]:
    """Fill missing screener deltas from per-row Black-Scholes inputs.

    This is intentionally row-local for the market-wide screener: no
    cross-underlying aggregation or current request-time chain lookup is used.
    Source deltas remain authoritative whenever they are finite.
    """
    result = frame.copy()
    if result.empty:
        result["delta_source"] = pd.Series(dtype="object")
        return result, screener_delta_coverage(result)

    missing_numeric = pd.Series(float("nan"), index=result.index)
    delta = pd.to_numeric(result.get("delta", missing_numeric), errors="coerce")
    observed = _finite_numeric_mask(delta) & delta.between(-1.0, 1.0, inclusive="both")
    observed_source = (
        "AGGREGATED_OBSERVED"
        if str(mode or "").upper() == "AGGREGATED"
        else "VENUE_OBSERVED"
    )
    result["delta"] = delta.where(observed)
    result["delta_source"] = observed.map({True: observed_source, False: "UNAVAILABLE"})

    option_type = result.get("option_type", pd.Series("", index=result.index)).astype(str).str.upper().str.strip()
    option_type = option_type.replace({"CALL": "C", "PUT": "P"}).str[:1]
    candidates = pd.DataFrame({
        "underlying_price": pd.to_numeric(result.get("underlying_price", missing_numeric), errors="coerce"),
        "strike": pd.to_numeric(result.get("strike", missing_numeric), errors="coerce"),
        "dte": pd.to_numeric(result.get("dte", missing_numeric), errors="coerce"),
        "mark_iv": pd.to_numeric(result.get("mark_iv", missing_numeric), errors="coerce"),
        "option_type": option_type,
    }, index=result.index)
    for column in ("pricing_basis", "forward_price", "strike_model"):
        if column in result:
            candidates[column] = result[column]
    calculable = (
        ~observed
        & candidates["underlying_price"].gt(0)
        & candidates["strike"].gt(0)
        & candidates["dte"].gt(0)
        & candidates["mark_iv"].gt(0)
        & candidates["option_type"].isin(["C", "P"])
    )
    if bool(calculable.any()):
        modeled = black_scholes(candidates.loc[calculable])
        modeled_delta = pd.to_numeric(modeled.get("delta"), errors="coerce")
        valid_model = _finite_numeric_mask(modeled_delta) & modeled_delta.between(-1.0, 1.0, inclusive="both")
        valid_index = modeled_delta.loc[valid_model].index
        result.loc[valid_index, "delta"] = modeled_delta.loc[valid_model]
        result.loc[valid_index, "delta_source"] = modeled.loc[valid_index, "greeks_model"]

    final_delta = pd.to_numeric(result.get("delta"), errors="coerce")
    valid_final = _finite_numeric_mask(final_delta) & final_delta.between(-1.0, 1.0, inclusive="both")
    result["delta"] = final_delta.where(valid_final)
    result.loc[~valid_final, "delta_source"] = "UNAVAILABLE"
    return result, screener_delta_coverage(result)


def attach_trade_price_statistics(
    chain: pd.DataFrame, trades: pd.DataFrame
) -> pd.DataFrame:
    """Attach factual recent print statistics to matching option contracts."""
    if chain.empty or trades.empty or "price" not in trades:
        return chain
    observations = trades.copy()
    usd = pd.to_numeric(observations.get("price_usd"), errors="coerce")
    native = pd.to_numeric(observations.get("price"), errors="coerce")
    currency = observations.get(
        "price_currency", pd.Series("", index=observations.index)
    ).astype(str).str.upper()
    # Native prices are comparable only for explicitly USD-quoted contracts.
    observations["_display_price"] = usd.where(usd.gt(0))
    observations["_display_price"] = observations["_display_price"].where(
        observations["_display_price"].notna(), native.where(currency.eq("USD"))
    )
    observations["_time"] = pd.to_datetime(
        observations.get("timestamp"), errors="coerce", utc=True
    )
    observations = observations.dropna(subset=["_display_price", "_time"])
    if observations.empty:
        return chain
    aggregated = chain.get("exchange", pd.Series("", index=chain.index)).astype(str).str.lower().eq("aggregated").all()
    keys = (
        ["underlying", "expiry", "strike", "option_type"]
        if aggregated
        else ["exchange", "instrument"]
    )
    if aggregated and "pricing_basis" in chain:
        observations["pricing_basis"] = observations.get(
            "pricing_basis", pd.Series("SPOT_PREMIUM", index=observations.index)
        ).fillna("SPOT_PREMIUM").replace("", "SPOT_PREMIUM")
        keys.append("pricing_basis")
    if aggregated and "aggregation_contract_terms" in chain:
        from app.data.aggregator import forward_contract_terms
        observations["aggregation_contract_terms"] = forward_contract_terms(observations)
        keys.append("aggregation_contract_terms")
    if not set(keys).issubset(observations.columns) or not set(keys).issubset(chain.columns):
        return chain
    ordered = observations.sort_values("_time")
    statistics = ordered.groupby(keys, dropna=False).agg(
        avg=("_display_price", "mean"),
        high=("_display_price", "max"),
        low=("_display_price", "min"),
        last_price=("_display_price", "last"),
        print_count=("_display_price", "count"),
    ).reset_index()
    return chain.merge(statistics, on=keys, how="left")


def chain_response(
    symbol: str,
    snapshot: MarketSnapshot,
    spot_history: pd.DataFrame,
    recent_trades: pd.DataFrame | None = None,
    requested_sources: Sequence[object] | None = None,
    persist_history: bool = True,
    *,
    render_if: Callable[[], bool] | None = None,
) -> dict[str, object] | None:
    """Build the calculated, JSON-safe option-chain response."""
    enriched_chain = attach_trade_price_statistics(
        snapshot.chain, recent_trades if recent_trades is not None else pd.DataFrame()
    )
    calculated = calculate_exposures(enriched_chain)
    volatility_chain = volatility_maturity_frame(calculated, snapshot.updated_at)
    mode = snapshot.scope.split("·", 1)[0].strip().split(" ", 1)[0].upper()
    scope_sources = requested_sources if requested_sources is not None else snapshot.exchanges
    scope_id = history_scope_id(
        symbol,
        mode,
        list(_source_names(scope_sources) or []),
        methodology=OPTION_ANALYTICS_METHODOLOGY_VERSION,
    )
    pending = calculated.empty and snapshot.state == DataState.SYNCHRONIZING and not persist_history
    daily_metric_history = pd.DataFrame() if pending else load_option_metric_history(symbol, resolution="daily", scope_id=scope_id)
    snapshot_metric_history = pd.DataFrame() if pending else load_option_metric_history(symbol, resolution="snapshot", scope_id=scope_id)
    current_session = pd.to_datetime(snapshot.updated_at, errors="coerce", utc=True)
    if pd.notna(current_session) and "timestamp" in daily_metric_history:
        daily_metric_history = daily_metric_history.loc[pd.to_datetime(daily_metric_history["timestamp"], errors="coerce", utc=True).le(current_session)]
    # ``volatility_summary`` runs the model-free strip; only ATM IV is needed
    # before the historical series is assembled, so do not run that strip twice.
    current_iv = atm_iv(volatility_chain)
    daily_sessions = pd.DataFrame({
        "session_date": daily_metric_history.get("session_date", pd.Series(dtype="object")),
        "iv_atm": pd.to_numeric(daily_metric_history.get("iv_atm"), errors="coerce"),
    })
    daily_sessions["session_date"] = pd.to_datetime(daily_sessions["session_date"], errors="coerce", utc=True).dt.strftime("%Y-%m-%d")
    current_session = pd.to_datetime(snapshot.updated_at, errors="coerce", utc=True)
    if pd.notna(current_session):
        daily_sessions = daily_sessions.loc[daily_sessions["session_date"].le(current_session.strftime("%Y-%m-%d"))]
    if pd.notna(current_session) and current_iv is not None and math.isfinite(float(current_iv)):
        daily_sessions = pd.concat([daily_sessions, pd.DataFrame([{
            "session_date": current_session.strftime("%Y-%m-%d"), "iv_atm": current_iv,
        }])], ignore_index=True)
    iv_observations = pd.to_numeric(
        daily_sessions.dropna(subset=["session_date"]).drop_duplicates("session_date", keep="last")["iv_atm"],
        errors="coerce",
    ).dropna()
    volatility_metrics = volatility_summary(volatility_chain, iv_observations)
    risk_metrics = market_risk_summary(spot_history, as_of=snapshot.updated_at)
    gamma_input = gamma_flip_input(snapshot)
    analytics = finite_metrics({
        **volatility_metrics,
        **risk_metrics,
        **volatility_risk_metrics(volatility_metrics.get("iv_atm"), risk_metrics.get("realized_vol_30d")),
        "gamma_flip_spot": gamma_flip_spot(gamma_input),
    })
    current_metrics = option_metric_row(symbol, calculated, analytics, snapshot.updated_at, scope_id=scope_id)
    from app.services.volatility_history import input_fingerprint
    current_metrics["input_fingerprint"] = input_fingerprint(volatility_chain)
    current_metrics["generation_id"] = snapshot.generation_id
    current_metrics["iv_method"] = "MARK_IV"
    if persist_history:
        persist_option_metric_snapshot(symbol, current_metrics, scope_id=scope_id)
    current_surface = option_surface_snapshot(symbol, volatility_chain, snapshot.updated_at, scope_id=scope_id, generation_id=snapshot.generation_id)
    if persist_history:
        persist_option_surface_snapshot(symbol, current_surface, scope_id=scope_id)
    if render_if is not None and not render_if():
        return None  # Facts are durable; closing views need neither panel calculations nor JSON.
    history_frame = snapshot_metric_history.drop(columns=["session_date"], errors="ignore")
    history_columns = list(dict.fromkeys([*history_frame.columns, *current_metrics.columns]))
    response_history = pd.concat(
        [frame.dropna(axis=1, how="all") for frame in (history_frame, current_metrics) if not frame.empty],
        ignore_index=True,
    ).reindex(columns=history_columns)
    response_history["timestamp"] = pd.to_datetime(response_history["timestamp"], errors="coerce", utc=True)
    response_history = response_history.dropna(subset=["timestamp"]).sort_values("timestamp")
    if pd.notna(current_session):
        response_history = response_history.loc[response_history["timestamp"].le(current_session)]
    response_history = response_history.drop_duplicates("timestamp", keep="last")
    response_history = attach_comparable_oi_changes(response_history)
    return {
        "symbol": symbol,
        "history_scope_id": scope_id,
        **snapshot_metadata(snapshot, frame=calculated, requested_sources=requested_sources),
        "exposure_model": {
            "version": "BLACK_SCHOLES_SPOT_EXPOSURES_V1",
            "assumption": "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
            "gamma_flip_inputs": "RAW_COMPONENTS" if mode != "AGGREGATED" or not gamma_input.empty else "UNVERIFIED_RAW_COMPONENTS",
            "units": {
                "gex": "USD_DELTA_PER_1PCT_SPOT",
                "dex": "USD_DELTA",
                "vex": "USD_DELTA_PER_IV_POINT",
                "cex": "USD_DELTA_PER_CALENDAR_DAY",
            },
        },
        "analytics": analytics,
        "volatility_quant": volatility_quant_payload(volatility_chain),
        "metric_history": records(response_history),
        "surface_history": [] if pending else load_option_surface_history(symbol, scope_id=scope_id),
        "records": records(calculated),
    }


def market_chain_response(
    snapshot: MarketSnapshot,
    frame: pd.DataFrame | None = None,
    *,
    delta_coverage: dict[str, object] | None = None,
    requested_sources: Sequence[object] | None = None,
    include_records: bool = True,
) -> dict[str, object]:
    """Serialize a multi-underlying chain without cross-asset analytics.

    Greeks already present in the venue snapshots remain available.  A single
    VIX, IV rank or gamma-flip number across unrelated assets would be
    dimensionally meaningless, so this endpoint deliberately exposes no
    portfolio-style headline analytics.
    """
    empty_analytics = {
        "iv_atm": None,
        "iv_rank": None,
        "skew": None,
        "vix_style_30d": None,
        "realized_vol_30d": None,
        "sharpe_annualized": None,
        "daily_observations": None,
        "gamma_flip_spot": None,
    }
    record_frame = snapshot.chain if frame is None else frame
    payload = {
        "symbol": "ALL",
        **snapshot_metadata(snapshot, frame=record_frame, requested_sources=requested_sources),
        "analytics": empty_analytics,
        "records": records(record_frame) if include_records else [],
    }
    if delta_coverage is not None:
        payload["delta_coverage"] = delta_coverage
    return payload


def merge_contract_fields(trades: pd.DataFrame, chain: pd.DataFrame) -> pd.DataFrame:
    """Fill missing trade metadata from its venue contract without overwrites."""
    chain_columns = [
        column
        for column in (
            "exchange", "instrument", "expiry", "strike", "option_type", "dte",
            "contract_id", "canonical_instrument_id",
            "bid", "ask", "bid_usd", "ask_usd", "mark", "mark_usd", "mark_iv", "open_interest", "volume_24h",
            "open_interest_underlying", "volume_underlying", "oi_notional_usd", "volume_notional_usd",
            "underlying_price", "contract_multiplier", "bid_size", "ask_size",
            "bid_volume", "ask_volume", "neutral_volume", "premium_notional_usd", "price_currency",
            "pricing_basis", "settlement_style", "premium_style", "quote_currency", "settlement_currency",
        )
        if column in chain.columns
    ]
    if not {"exchange", "instrument"}.issubset(chain_columns):
        return trades
    key_columns = ["_contract_exchange_key", "_contract_instrument_key"]
    result = trades.copy()
    result[key_columns[0]] = result.get("exchange", pd.Series("", index=result.index)).astype(str).str.strip().str.lower()
    result[key_columns[1]] = result.get("instrument", pd.Series("", index=result.index)).astype(str).str.strip().str.upper()
    exchanges = chain["exchange"].astype(str).str.strip().str.lower()
    instruments = chain["instrument"].astype(str).str.strip().str.upper()
    # Only exact trade pairs can participate in this left join. Filter before
    # copying the wide metadata; keep the same ordered last revision per pair.
    matching = pd.MultiIndex.from_arrays([exchanges, instruments]).isin(pd.MultiIndex.from_frame(result[key_columns]))
    contracts = chain.loc[matching, chain_columns].copy()
    contracts[key_columns[0]] = exchanges.loc[matching]
    contracts[key_columns[1]] = instruments.loc[matching]
    contracts = contracts.drop_duplicates(key_columns, keep="last").drop(columns=["exchange", "instrument"])
    result = result.merge(contracts, on=key_columns, how="left", suffixes=("", "_chain"))
    for column in chain_columns:
        if column in {"exchange", "instrument"}:
            continue
        chain_column = f"{column}_chain"
        if chain_column not in result.columns:
            continue
        result[column] = result[column].where(result[column].notna(), result[chain_column]) if column in result else result[chain_column]
    return result.drop(columns=[column for column in result.columns if column.endswith("_chain") or column in key_columns], errors="ignore")
