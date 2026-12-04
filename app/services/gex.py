"""Exposure profiles derived from normalized options chains."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from app.services.greeks import black_scholes
from app.services.market_models import MarketSnapshot


EXPOSURE_METRICS = {
    "gamma": "gex",
    "delta": "dex",
    "vanna": "vex",
    "charm": "cex",
}

_GREEK_COLUMNS = ("delta", "gamma", "vega", "theta", "vanna", "charm", "rho")


def _oi_notional(frame: pd.DataFrame) -> pd.Series:
    def numeric(name: str) -> pd.Series:
        return pd.to_numeric(frame.get(name, pd.Series(float("nan"), index=frame.index)), errors="coerce").replace(
            [float("inf"), -float("inf")], float("nan"))
    spot, multiplier, oi = numeric("underlying_price"), numeric("contract_multiplier"), numeric("open_interest")
    fallback = (oi.where(oi.ge(0)) * multiplier.where(multiplier.gt(0)) * spot.where(spot.gt(0))).replace(
        [float("inf"), -float("inf")], float("nan"))
    notional = numeric("oi_notional_usd")
    return notional.where(notional.ge(0)).fillna(fallback)


def add_exposures(chain: pd.DataFrame) -> pd.DataFrame:
    """Add USD-normalized exposure proxies to a chain carrying scaled Greeks.

    Net GEX/VEX/CEX require a position-sign assumption because public OI does
    not identify the holder.  The terminal uses the conventional proxy
    ``calls positive / puts negative`` and records that assumption on every row.
    """
    frame = chain.copy()
    if frame.empty:
        return frame
    if not {"option_type", "underlying_price"}.issubset(frame.columns):
        for column in ("gex", "dex", "vex", "cex"):
            frame[column] = float("nan")
        frame["exposure_assumption"] = "UNAVAILABLE"
        return frame
    option_type = frame["option_type"].astype(str).str.strip().str.upper()
    sign = option_type.map({"C": 1.0, "CALL": 1.0, "P": -1.0, "PUT": -1.0})
    spot = pd.to_numeric(frame["underlying_price"], errors="coerce")
    # Missing public OI means the exposure is unknown, not zero.  Preserve the
    # distinction so downstream totals cannot silently understate exposure.
    oi_notional = _oi_notional(frame)
    forward = frame.get("pricing_basis", pd.Series("", index=frame.index)).eq("FORWARD_PREMIUM")
    if forward.any():
        # Forward-coordinate Greeks describe a shock to the dated future, not
        # a spot-dollar shock. A 1% forward proxy remains explicitly labelled.
        futures = pd.to_numeric(frame.get("forward_price", pd.Series(float("nan"), index=frame.index)), errors="coerce")
        quantities = pd.to_numeric(frame.get("open_interest_underlying", pd.Series(float("nan"), index=frame.index)), errors="coerce")
        fallback = (pd.to_numeric(frame.get("open_interest", pd.Series(float("nan"), index=frame.index)), errors="coerce")
                    * pd.to_numeric(frame.get("contract_multiplier", pd.Series(float("nan"), index=frame.index)), errors="coerce"))
        quantities = quantities.combine_first(fallback).where(lambda values: values.ge(0))
        futures = futures.replace([np.inf, -np.inf], np.nan).where(lambda values: values.gt(0))
        oi_notional = oi_notional.where(~forward, quantities * futures)
        spot = spot.where(~forward, futures)
    gamma = pd.to_numeric(frame.get("gamma"), errors="coerce")
    delta = pd.to_numeric(frame.get("delta"), errors="coerce")
    vanna = pd.to_numeric(frame.get("vanna"), errors="coerce")
    charm = pd.to_numeric(frame.get("charm"), errors="coerce")
    frame["gex"] = sign * gamma * oi_notional * spot * 0.01
    frame["dex"] = delta * oi_notional
    frame["vex"] = sign * vanna * oi_notional
    frame["cex"] = sign * charm * oi_notional
    frame["exposure_assumption"] = np.where(
        sign.notna(),
        "CALL_POSITIVE_PUT_NEGATIVE_PROXY",
        "UNAVAILABLE_OPTION_TYPE",
    )
    frame.loc[forward & sign.notna(), "exposure_assumption"] = "CALL_POSITIVE_PUT_NEGATIVE_FORWARD_PROXY"
    return frame


def calculate_exposures(chain: pd.DataFrame) -> pd.DataFrame:
    """Calculate RAW rows and retain factual aggregate Greeks and totals."""
    calculated = add_exposures(black_scholes(chain))
    aggregated = chain.get("exchange", pd.Series("", index=chain.index)).astype(str).str.lower().eq("aggregated")
    for column in (*EXPOSURE_METRICS.values(), "exposure_assumption"):
        if column in chain:
            calculated.loc[aggregated, column] = chain.loc[aggregated, column]
    for column in _GREEK_COLUMNS:
        if column in chain:
            published = pd.to_numeric(chain[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
            factual = aggregated & published.notna()
            calculated.loc[factual, column] = published.loc[factual]
    return calculated


def gex_profile(chain: pd.DataFrame) -> pd.DataFrame:
    if chain.empty:
        return pd.DataFrame(columns=["strike", "gex", "dex", "vex", "cex"])
    frame = add_exposures(chain)
    return frame.groupby("strike", as_index=False)[["gex", "dex", "vex", "cex"]].sum(min_count=1).sort_values("strike")


def exposure_matrix(
    calculated: pd.DataFrame,
    greek: str = "gamma",
    expiry: str | None = None,
    dte_min: int = 0,
    dte_max: int = 3650,
) -> pd.DataFrame:
    """Aggregate a complete option snapshot into strike x expiry cells.

    Filtering deliberately happens before grouping. Missing source exposure is
    kept unknown through ``sum(min_count=1)`` and venue provenance remains on
    every cell for RAW auditability.
    """
    metric = EXPOSURE_METRICS.get(greek.lower())
    required = {"strike", "expiry", "option_type", "exchange", "instrument"}
    if metric is None:
        raise ValueError(f"Unsupported exposure Greek: {greek}")
    if calculated.empty or not required.issubset(calculated.columns) or metric not in calculated:
        return pd.DataFrame(columns=["strike", "expiry", "dte", "value", "call", "put", "contracts", "venues"])

    frame = calculated.copy()
    frame["strike"] = pd.to_numeric(frame["strike"], errors="coerce")
    frame["dte"] = pd.to_numeric(frame.get("dte"), errors="coerce")
    frame[metric] = pd.to_numeric(frame[metric], errors="coerce")
    # Normalize expiry before converting to text.  Converting missing values
    # first creates the literal strings "nan" / "none", which previously
    # leaked into the matrix as a fake expiry column.
    valid_expiry = frame["expiry"].notna()
    frame["expiry"] = frame["expiry"].astype("string").str.strip()
    valid_expiry &= frame["expiry"].notna() & frame["expiry"].ne("")
    valid_expiry &= ~frame["expiry"].str.lower().isin({"nan", "none", "nat"}).fillna(True)
    frame = frame.loc[frame["strike"].notna() & valid_expiry]
    frame = frame.loc[frame["dte"].between(dte_min, dte_max, inclusive="both")]
    if expiry:
        frame = frame.loc[frame["expiry"].eq(expiry)]
    if frame.empty:
        return pd.DataFrame(columns=["strike", "expiry", "dte", "value", "call", "put", "contracts", "venues"])

    option_type = frame["option_type"].astype(str).str.strip().str.upper()
    frame["side"] = option_type.map({"C": "call", "CALL": "call", "P": "put", "PUT": "put"})
    keys = ["strike", "expiry"]
    aggregated = frame["exchange"].astype(str).str.lower().eq("aggregated").all()
    metric_venues = f"{metric}_venues"
    if aggregated and metric_venues not in frame:
        frame[metric_venues] = ""
    venue_column = metric_venues if aggregated else "exchange"
    totals = frame.groupby(keys, as_index=False).agg(
        dte=("dte", "median"),
        value=(metric, lambda values: values.sum(min_count=1)),
    )
    contributors = frame.loc[frame[metric].notna()].groupby(keys, as_index=False).agg(
        contracts=("instrument", "nunique"),
        venues=(venue_column, lambda values: ",".join(sorted({venue.strip().lower() for value in values.dropna().astype(str) for venue in value.split(",") if venue.strip()}))),
    )
    sides = frame.dropna(subset=["side"]).groupby([*keys, "side"])[metric].sum(min_count=1).unstack("side").reset_index()
    result = totals.merge(contributors, on=keys, how="left").merge(sides, on=keys, how="left")
    result["contracts"] = result["contracts"].fillna(0).astype(int)
    result["venues"] = result["venues"].fillna("")
    for side in ("call", "put"):
        if side not in result:
            result[side] = float("nan")
    return result.sort_values(["strike", "expiry"]).reset_index(drop=True)


def gamma_flip(profile: pd.DataFrame) -> float | None:
    """Legacy zero crossing across strike buckets (not a spot gamma flip)."""
    if profile.empty:
        return None
    values = profile.sort_values("strike").reset_index(drop=True)
    for index in range(1, len(values)):
        left, right = values.iloc[index - 1], values.iloc[index]
        if left["gex"] == 0:
            return float(left["strike"])
        if left["gex"] * right["gex"] < 0:
            return float(left["strike"] + (-left["gex"]) * (right["strike"] - left["strike"]) / (right["gex"] - left["gex"]))
    return None


def gamma_flip_input(snapshot: MarketSnapshot) -> pd.DataFrame:
    """Return the exact RAW portfolio behind this view, or no verified inputs."""
    if snapshot.scope.split("·", 1)[0].strip().split(" ", 1)[0].upper() != "AGGREGATED":
        return snapshot.chain
    raw = snapshot.raw_snapshot
    if (raw is None or raw.raw_snapshot is not None
            or not raw.scope.startswith("RAW")
            or snapshot.generation_id != raw.generation_id
            or not snapshot.updated_at or snapshot.updated_at != raw.updated_at
            or snapshot.scope != raw.scope.replace("RAW", "AGGREGATED", 1)
            or snapshot.exchanges != raw.exchanges
            or snapshot.requested_venues != raw.requested_venues):
        return snapshot.chain.iloc[0:0]
    # Local import: the existing aggregator itself consumes exposure helpers.
    from app.data.aggregator import aggregation_source_rows
    components = aggregation_source_rows(raw.chain, now=pd.Timestamp(raw.updated_at))
    keys = ["underlying", "expiry", "strike", "option_type"]
    if "pricing_basis" in components and "pricing_basis" in snapshot.chain:
        keys.append("pricing_basis")
    if "aggregation_contract_terms" in snapshot.chain:
        from app.data.aggregator import forward_contract_terms
        components = components.assign(aggregation_contract_terms=forward_contract_terms(components))
        keys.append("aggregation_contract_terms")
    if not set(keys).issubset(components) or not set(keys).issubset(snapshot.chain):
        return components.iloc[0:0]
    return components.loc[pd.MultiIndex.from_frame(components[keys]).isin(
        pd.MultiIndex.from_frame(snapshot.chain[keys]))]


def gamma_flip_spot(
    chain: pd.DataFrame,
    risk_free_rate: float = 0.0,
    carry_rate: float = 0.0,
    lower_multiple: float = 0.5,
    upper_multiple: float = 1.5,
    grid_points: int = 241,
) -> float | None:
    """Reprice portfolio Gamma over spot and return the nearest zero crossing.

    Public OI still requires the same calls-positive/puts-negative proxy as
    :func:`add_exposures`.  Unlike a strike-profile interpolation, each grid
    point recomputes Black-Scholes Gamma at the candidate underlying price.
    """
    required = {"option_type", "strike", "dte", "mark_iv", "underlying_price"}
    if chain.empty or not required.issubset(chain.columns):
        return None
    # A sum of GEX at today's spot does not identify tomorrow's Gamma curve.
    # Callers must pass the factual RAW components, never median-IV surrogates.
    if chain.get("exchange", pd.Series("", index=chain.index)).astype(str).str.lower().eq("aggregated").any():
        return None
    strike = pd.to_numeric(chain["strike"], errors="coerce").to_numpy(dtype=float)
    maturity = pd.to_numeric(chain["dte"], errors="coerce").to_numpy(dtype=float) / 365.0
    sigma = pd.to_numeric(chain["mark_iv"], errors="coerce").to_numpy(dtype=float) / 100.0
    original_spot = pd.to_numeric(chain["underlying_price"], errors="coerce").to_numpy(dtype=float)
    forward = chain.get("pricing_basis", pd.Series("", index=chain.index)).eq("FORWARD_PREMIUM").to_numpy()
    basis = np.ones(len(chain))
    if forward.any():
        futures = pd.to_numeric(chain.get("forward_price", pd.Series(float("nan"), index=chain.index)), errors="coerce").to_numpy(dtype=float)
        native_strike = pd.to_numeric(chain.get("strike_model", pd.Series(float("nan"), index=chain.index)), errors="coerce").to_numpy(dtype=float)
        basis[forward] = np.divide(futures[forward], original_spot[forward],
                                   out=np.full(int(forward.sum()), np.nan),
                                   where=np.isfinite(original_spot[forward]) & (original_spot[forward] > 0))
        strike[forward] = native_strike[forward]
    rate = np.where(forward, 0.0, risk_free_rate)
    carry = np.where(forward, 0.0, carry_rate)
    signs = (
        chain["option_type"].astype(str).str.strip().str.upper()
        .map({"C": 1.0, "CALL": 1.0, "P": -1.0, "PUT": -1.0})
        .to_numpy(dtype=float)
    )
    position_units = np.divide(
        _oi_notional(chain).to_numpy(dtype=float), original_spot,
        out=np.full(len(chain), np.nan, dtype=float),
        where=np.isfinite(original_spot) & (original_spot > 0),
    )
    position_weight = signs * position_units
    valid_position = np.isfinite(position_units) & (position_units >= 0) & np.isfinite(signs)
    valid = (
        np.isfinite(strike) & np.isfinite(maturity) & np.isfinite(sigma)
        & valid_position & np.isfinite(position_weight) & (position_weight != 0)
        & (strike > 0) & (maturity > 0) & (sigma > 0)
        & np.isfinite(basis) & (basis > 0)
    )
    if not valid.any():
        return None
    strike, maturity, sigma, position_weight, basis, rate, carry = (
        values[valid] for values in (strike, maturity, sigma, position_weight, basis, rate, carry)
    )
    if not (np.any(position_weight > 0) and np.any(position_weight < 0)):
        return None
    reference = float(pd.Series(original_spot[np.isfinite(original_spot) & (original_spot > 0)]).median())
    if not np.isfinite(reference) or reference <= 0:
        return None

    root_t = np.sqrt(maturity)
    # Forward proxies move proportionally with spot under a F/S held-constant
    # scenario. This is a stated scenario, not an observed forward/spot beta.
    log_weight = np.log(np.abs(position_weight)) + np.log(basis) - carry * maturity - np.log(sigma * root_t)
    weight_sign = np.sign(position_weight)

    def total_gex(candidate_spot: float) -> float:
        d1 = (
            np.log(candidate_spot * basis / strike)
            + (rate - carry + 0.5 * sigma ** 2) * maturity
        ) / (sigma * root_t)
        # A strictly positive common scale preserves the roots without tail underflow.
        terms = log_weight - 0.5 * d1 ** 2
        return float(np.sum(weight_sign * np.exp(terms - terms.max())))

    lower, upper = reference * lower_multiple, reference * upper_multiple
    uniform = np.linspace(lower, upper, max(25, grid_points))
    centers = strike / basis * np.exp(-(rate - carry + 0.5 * sigma ** 2) * maturity)
    # Resolve sharp short-maturity components without adding every broad IV center.
    local = np.concatenate([strike / basis, centers[centers * sigma * root_t <= uniform[1] - uniform[0]]])
    grid = np.unique(np.concatenate([
        uniform, local[(local >= lower) & (local <= upper)],
    ]))
    values = np.array([total_gex(spot) for spot in grid])
    roots: list[float] = []
    nonzero = np.flatnonzero(np.isfinite(values) & (values != 0))
    for left, right in zip(nonzero, nonzero[1:]):
        if np.signbit(values[left]) != np.signbit(values[right]):
            roots.append(float(brentq(total_gex, grid[left], grid[right])))
    return min(roots, key=lambda root: abs(root - reference)) if roots else None
