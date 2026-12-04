"""Volatility analytics with explicit sampling and maturity conventions."""
from __future__ import annotations

from dataclasses import dataclass
from math import exp, sqrt

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from app.core.quant_conventions import (
    CRYPTO_YEAR_DAYS,
    VOLATILITY_INDEX_METHODOLOGY_VERSION,
    VOLATILITY_IV_PERCENT_UPPER_BOUND,
    VOLATILITY_QUANT_SCHEMA_VERSION,
    VOLATILITY_VRP_UNIT,
    volatility_methodology,
)
from app.services.greeks import black_scholes, implied_volatility
from app.data.schemas import expiry_timestamp


CRASH_PROBABILITY_METHODOLOGY_VERSION = "RN_CRASH_PROBABILITY_30D_V1"


def volatility_maturity_frame(chain: pd.DataFrame, as_of: object | None) -> pd.DataFrame:
    """One factual clock; explicit native settlement times outrank display dates.

    This projection is analytical only: source rows and exposure totals stay intact.
    Date-only contracts retain the documented 08:00 UTC convention.
    """
    if chain.empty or "expiry" not in chain or as_of is None:
        return chain.copy()
    cutoff = pd.to_datetime(as_of, utc=True, errors="coerce")
    if pd.isna(cutoff):
        return chain.copy()
    frame = chain.copy()
    native = frame.get("source_expiry", frame["expiry"]).fillna(frame["expiry"])
    parsed = native.map({value: expiry_timestamp(value) for value in native.dropna().unique()})
    parsed = pd.to_datetime(parsed, utc=True, errors="coerce")
    valid = parsed.notna()
    frame.loc[valid, "dte"] = ((parsed.loc[valid] - cutoff).dt.total_seconds() / 86400).clip(lower=0)
    # Distinct settlements must not become one cohort through a YYYY-MM-DD label.
    frame.loc[valid, "expiry"] = parsed.loc[valid].map(lambda value: value.isoformat())
    return frame


@dataclass(frozen=True)
class VarianceTerm:
    """Auditable inputs and result for one listed option maturity."""

    expiry: str
    dte: float
    maturity: float
    variance: float | None
    forward: float | None
    k0: float | None
    strike_count: int
    strike_min: float | None
    strike_max: float | None
    venues: tuple[str, ...]
    reason: str | None = None


@dataclass(frozen=True)
class VolatilityIndexCalculation:
    """Pure constant-maturity model-free variance-index result."""

    value: float | None
    target_days: float
    near_term: VarianceTerm | None
    next_term: VarianceTerm | None
    terms: tuple[VarianceTerm, ...]
    reason: str | None = None


def _periods_per_year(series: pd.Series, fallback: float = CRYPTO_YEAR_DAYS) -> float:
    if isinstance(series.index, pd.DatetimeIndex) and len(series.index) >= 2:
        spacing = series.index.to_series().sort_values().diff().dropna().dt.total_seconds()
        median_seconds = float(spacing.median()) if not spacing.empty else float("nan")
        if np.isfinite(median_seconds) and median_seconds > 0:
            return CRYPTO_YEAR_DAYS * 86_400.0 / median_seconds
    return fallback


def realized_volatility(
    close: pd.Series,
    periods: int = 30,
    periods_per_year: float | None = None,
) -> pd.Series:
    """Annualized close-to-close log-return volatility in percentage points.

    A DatetimeIndex makes the annualization frequency data-driven.  Otherwise
    the crypto daily convention of 365 observations per year is used.
    """
    prices = pd.to_numeric(close, errors="coerce").where(lambda values: values > 0)
    returns = np.log(prices / prices.shift(1))
    annualization = periods_per_year or _periods_per_year(prices)
    return returns.rolling(periods, min_periods=periods).std(ddof=1) * np.sqrt(annualization) * 100.0


def sharpe_ratio(
    returns: pd.Series,
    annual_risk_free_rate: float = 0.0,
    periods_per_year: float | None = None,
) -> float:
    """Annualized Sharpe ratio from periodic simple returns.

    The risk-free rate is an effective annual rate and is converted to the
    observation frequency before excess returns are formed.
    """
    values = pd.to_numeric(returns, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if len(values) < 2:
        return float("nan")
    annualization = periods_per_year or _periods_per_year(values)
    if annualization <= 0 or annual_risk_free_rate <= -1:
        return float("nan")
    periodic_rf = (1.0 + annual_risk_free_rate) ** (1.0 / annualization) - 1.0
    excess = values - periodic_rf
    volatility = float(excess.std(ddof=1))
    if not np.isfinite(volatility) or volatility <= 0:
        return float("nan")
    return float(excess.mean() / volatility * sqrt(annualization))


def market_risk_summary(
    history: pd.DataFrame,
    annual_risk_free_rate: float = 0.0,
    window_days: int = 30,
    *,
    as_of: object | None = None,
) -> dict[str, float | str]:
    """Return daily-close realized volatility and Sharpe from real history.

    Intraday snapshots are first reduced to one UTC daily close. This avoids
    annualizing an irregular API refresh cadence as if it were a stable market
    sampling frequency. A 30-day result requires thirty-one daily closes.
    """
    empty: dict[str, float | str] = {
        "realized_vol_30d": float("nan"),
        "sharpe_annualized": float("nan"),
        "daily_observations": 0.0,
        "realized_vol_status": "INSUFFICIENT_HISTORY",
        "realized_vol_method": "CLOSED_UTC_DAILY_RETURNS_365_V1" if as_of is not None else "UTC_DAILY_RETURNS_365_V1",
    }
    if history.empty or not {"timestamp", "spot"}.issubset(history.columns):
        return empty
    frame = history.copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    frame["spot"] = pd.to_numeric(frame["spot"], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "spot"]).loc[lambda values: values["spot"].gt(0)].sort_values("timestamp")
    if frame.empty:
        return empty
    if as_of is not None:
        cutoff = pd.to_datetime(as_of, errors="coerce", utc=True)
        if pd.isna(cutoff):
            return empty
        # Candle timestamps identify the UTC day opening. Only days fully
        # closed before the options observation may contribute to its risk.
        frame = frame.loc[frame["timestamp"].lt(cutoff.floor("D"))]
        if frame.empty:
            return empty
    daily = frame.set_index("timestamp")["spot"].resample("1D").last().dropna()
    # A metric labelled 30D needs thirty daily returns, hence thirty-one
    # closes.  A handful of observations, or observations separated by a
    # large calendar gap, must never be presented as a 30-day estimate.
    required_closes = max(3, int(window_days) + 1)
    if len(daily) < required_closes:
        return {**empty, "daily_observations": float(len(daily))}
    selected = daily.iloc[-required_closes:]
    coverage_days = (selected.index[-1] - selected.index[0]).total_seconds() / 86_400.0
    spacing = selected.index.to_series().diff().dropna().dt.total_seconds() / 86_400.0
    if coverage_days != float(required_closes - 1) or (not spacing.empty and not spacing.eq(1.0).all()):
        return {**empty, "daily_observations": float(len(daily)), "realized_vol_status": "INSUFFICIENT_CALENDAR_COVERAGE"}
    if as_of is not None and selected.index[-1].value != cutoff.floor("D").value - 86_400_000_000_000:
        return {**empty, "daily_observations": float(len(daily)), "realized_vol_status": "STALE_PRICE_HISTORY"}
    returns = selected.pct_change().dropna()
    realized = realized_volatility(selected, periods=int(window_days), periods_per_year=CRYPTO_YEAR_DAYS).dropna()
    return {
        "realized_vol_30d": float(realized.iloc[-1]) if not realized.empty else float("nan"),
        "sharpe_annualized": sharpe_ratio(returns, annual_risk_free_rate, periods_per_year=CRYPTO_YEAR_DAYS),
        "daily_observations": float(len(daily)),
        "realized_vol_status": "AVAILABLE" if not realized.empty else "INSUFFICIENT_HISTORY",
        "realized_vol_method": empty["realized_vol_method"],
    }


def iv_rank(iv: pd.Series, periods: int = 252) -> pd.Series:
    values = pd.to_numeric(iv, errors="coerce")
    low = values.rolling(periods, min_periods=periods).min()
    high = values.rolling(periods, min_periods=periods).max()
    return (values - low) / (high - low).replace(0, np.nan) * 100.0


def _target_expiry(chain: pd.DataFrame, target_dte: float) -> pd.DataFrame:
    frame = chain.copy()
    if "dte" not in frame:
        return frame
    frame["dte"] = pd.to_numeric(frame["dte"], errors="coerce")
    valid = frame.loc[frame["dte"].gt(0)]
    if valid.empty:
        return valid
    if "expiry" not in valid:
        return valid
    expiries = valid.groupby("expiry")["dte"].median()
    selected = (expiries - target_dte).abs().idxmin()
    return valid.loc[valid["expiry"].eq(selected)]


def _valid_iv_percent(values: object) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return numeric.where(numeric.gt(0) & numeric.lt(VOLATILITY_IV_PERCENT_UPPER_BOUND))


def _atm_iv_for_frame(frame: pd.DataFrame, option_side: str | None = None) -> float:
    required = {"strike", "underlying_price", "mark_iv"}
    if frame.empty or not required.issubset(frame.columns):
        return float("nan")
    subset = frame
    if option_side is not None:
        if "option_type" not in subset:
            return float("nan")
        side = option_side.upper()[0]
        subset = subset.loc[subset["option_type"].astype(str).str.upper().str.startswith(side)]
    strike = pd.to_numeric(subset["strike"], errors="coerce")
    spot = pd.to_numeric(subset["underlying_price"], errors="coerce")
    iv = _valid_iv_percent(subset["mark_iv"])
    subset = subset[["strike", "underlying_price", "mark_iv"]].assign(distance=np.abs(np.log(strike / spot)), iv_value=iv)
    subset = subset.loc[np.isfinite(subset["distance"]) & np.isfinite(subset["iv_value"])]
    if subset.empty:
        return float("nan")
    minimum = float(subset["distance"].min())
    closest = subset.loc[np.isclose(subset["distance"], minimum, rtol=0.0, atol=1e-12)]
    return float(closest["iv_value"].median())


def _expiry_key(expiry: object) -> str | None:
    try:
        if pd.isna(expiry):
            return None
    except (TypeError, ValueError):
        pass
    text = str(expiry).strip()
    return text if text and text.lower() not in {"nan", "nat", "none"} else None


def _json_safe_value(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, float):
        return value if np.isfinite(value) else None
    return value


def _json_safe_records(frame: pd.DataFrame) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for row in frame.to_dict(orient="records"):
        records.append({key: _json_safe_value(value) for key, value in row.items()})
    return records


def atm_iv(chain: pd.DataFrame, target_dte: float = 30.0) -> float:
    """ATM IV for the listed expiry nearest the requested maturity.

    Calls and puts at the closest log-moneyness are paired via their median;
    different maturities are never mixed into one ATM observation.
    """
    if chain.empty:
        return float("nan")
    frame = _target_expiry(chain, target_dte)
    if frame.empty:
        return float("nan")
    return _atm_iv_for_frame(frame)


def historical_atm_iv(snapshots: list[pd.DataFrame]) -> pd.Series:
    values = [atm_iv(snapshot) for snapshot in snapshots]
    return pd.Series(values, dtype="float64").dropna()


def term_structure(chain: pd.DataFrame) -> pd.DataFrame:
    """Return backend-selected ATM IV observations per expiry and option side."""
    if chain.empty or "expiry" not in chain or "dte" not in chain:
        return pd.DataFrame(columns=["expiry", "dte", "mark_iv", "call_iv", "put_iv"])
    rows: list[dict[str, object]] = []
    for expiry, group in chain.groupby("expiry", dropna=False):
        expiry_key = _expiry_key(expiry)
        if expiry_key is None:
            continue
        dte = pd.to_numeric(group["dte"], errors="coerce").median()
        if pd.isna(dte) or dte <= 0:
            continue
        value = _atm_iv_for_frame(group)
        if np.isfinite(value):
            call_iv = _atm_iv_for_frame(group, "C")
            put_iv = _atm_iv_for_frame(group, "P")
            rows.append({
                "expiry": expiry_key,
                "dte": float(dte),
                "mark_iv": value,
                "call_iv": call_iv if np.isfinite(call_iv) else None,
                "put_iv": put_iv if np.isfinite(put_iv) else None,
            })
    return pd.DataFrame(rows, columns=["expiry", "dte", "mark_iv", "call_iv", "put_iv"]).sort_values("dte", ignore_index=True)


def iv_distribution_moments(chain: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional IV moments per expiry using pandas unbiased estimators."""
    if chain.empty or "expiry" not in chain or "mark_iv" not in chain:
        return pd.DataFrame(columns=["expiry", "dte", "observation_count", "mean_iv", "std_iv", "skew", "excess_kurtosis"])
    rows: list[dict[str, object]] = []
    for expiry, group in chain.groupby("expiry", dropna=False):
        expiry_key = _expiry_key(expiry)
        if expiry_key is None:
            continue
        values = _valid_iv_percent(group["mark_iv"]).dropna()
        if len(values) < 4:
            continue
        dte = pd.to_numeric(group.get("dte"), errors="coerce").dropna().median() if "dte" in group else float("nan")
        std = float(values.std(ddof=1))
        skew = float("nan") if not np.isfinite(std) or std <= 0 else float(values.skew())
        kurtosis = float("nan") if not np.isfinite(std) or std <= 0 else float(values.kurt())
        rows.append({
            "expiry": expiry_key,
            "dte": float(dte) if np.isfinite(dte) else None,
            "observation_count": int(len(values)),
            "mean_iv": float(values.mean()),
            "std_iv": std if np.isfinite(std) else None,
            "skew": skew if np.isfinite(skew) else None,
            "excess_kurtosis": kurtosis if np.isfinite(kurtosis) else None,
        })
    return pd.DataFrame(
        rows,
        columns=["expiry", "dte", "observation_count", "mean_iv", "std_iv", "skew", "excess_kurtosis"],
    ).sort_values(["dte", "expiry"], ignore_index=True, na_position="last")


def forward_variance_terms(term: pd.DataFrame) -> list[dict[str, object]]:
    """Adjacent-expiry forward variance in annualized decimal variance units."""
    required = {"expiry", "dte", "iv"}
    if term.empty or not required.issubset(term.columns):
        return []
    rows = term.copy()
    rows["dte"] = pd.to_numeric(rows["dte"], errors="coerce")
    rows["iv"] = pd.to_numeric(rows["iv"], errors="coerce")
    rows = rows.replace([np.inf, -np.inf], np.nan).sort_values(["dte", "expiry"], na_position="last")
    output: list[dict[str, object]] = []
    clean = rows.loc[rows["expiry"].notna()].reset_index(drop=True)
    for index in range(1, len(clean)):
        near = clean.iloc[index - 1]
        far = clean.iloc[index]
        near_dte = float(near["dte"]) if np.isfinite(near["dte"]) else float("nan")
        far_dte = float(far["dte"]) if np.isfinite(far["dte"]) else float("nan")
        near_iv = float(near["iv"]) if np.isfinite(near["iv"]) else float("nan")
        far_iv = float(far["iv"]) if np.isfinite(far["iv"]) else float("nan")
        reason: str | None = None
        value: float | None = None
        if not (np.isfinite(near_dte) and np.isfinite(far_dte) and np.isfinite(near_iv) and np.isfinite(far_iv)):
            reason = "invalid_forward_variance_inputs"
        elif near_dte <= 0 or far_dte <= 0 or near_iv <= 0 or far_iv <= 0:
            reason = "invalid_forward_variance_inputs"
        else:
            near_t = near_dte / CRYPTO_YEAR_DAYS
            far_t = far_dte / CRYPTO_YEAR_DAYS
            delta_t = far_t - near_t
            if delta_t <= 0:
                reason = "non_positive_forward_variance_interval"
            else:
                near_total = (near_iv / 100.0) ** 2 * near_t
                far_total = (far_iv / 100.0) ** 2 * far_t
                forward = (far_total - near_total) / delta_t
                if not np.isfinite(forward) or forward <= 0:
                    reason = "non_positive_forward_variance"
                else:
                    value = float(forward)
        output.append({
            "near_expiry": str(near["expiry"]),
            "far_expiry": str(far["expiry"]),
            "near_dte": near_dte if np.isfinite(near_dte) else None,
            "far_dte": far_dte if np.isfinite(far_dte) else None,
            "dte": far_dte if np.isfinite(far_dte) else None,
            "value": value,
            "unit": "decimal_variance_annualized",
            "reason": reason,
        })
    return output


def volatility_quant_payload(chain: pd.DataFrame, *, as_of: object | None = None) -> dict[str, object]:
    """Versioned source-backed volatility analytics for API clients."""
    chain = volatility_maturity_frame(chain, as_of)
    term = term_structure(chain).rename(columns={"mark_iv": "iv"})
    crash_probability = risk_neutral_crash_probability_30d(chain)
    unavailable_metrics = {}
    if crash_probability["unavailable_reason"]:
        unavailable_metrics["crash_probability"] = crash_probability["unavailable_reason"]
    return {
        "schema_version": VOLATILITY_QUANT_SCHEMA_VERSION,
        "methodology": volatility_methodology(),
        "variance_risk_premium_unit": VOLATILITY_VRP_UNIT,
        "term_structure": _json_safe_records(term),
        "skew_by_expiry": put_call_skew_by_expiry(chain),
        "iv_distribution_moments": _json_safe_records(iv_distribution_moments(chain)),
        "forward_variance": forward_variance_terms(term),
        "forward_variance_unit": "decimal_variance_annualized",
        "crash_probability": crash_probability,
        "unavailable_metrics": unavailable_metrics,
    }


def _arbitrage_free_put_curve(
    strikes: np.ndarray,
    bids: np.ndarray,
    asks: np.ndarray,
    spot: float,
    maturity: float,
    risk_free_rate: float,
    carry_rate: float,
) -> np.ndarray | None:
    """Fit a nondecreasing convex put curve inside the quoted market."""
    discount = exp(-risk_free_rate * maturity)
    discounted_spot = spot * exp(-carry_rate * maturity)
    lower = np.maximum(0.0, strikes * discount - discounted_spot)
    upper = strikes * discount
    lower = np.maximum(lower, bids)
    upper = np.minimum(upper, asks)
    if np.any(lower > upper) or len(strikes) < 5:
        return None
    scale = max(spot, 1.0)
    mids = (bids + asks) / 2.0

    def objective(prices: np.ndarray) -> float:
        return float(np.square((prices - mids) / scale).sum())

    def gradient(prices: np.ndarray) -> np.ndarray:
        return 2.0 * (prices - mids) / scale**2

    delta_strike = np.diff(strikes)
    constraints = ({
        "type": "ineq",
        "fun": lambda prices: np.concatenate((
            np.diff(prices),
            discount - np.diff(prices) / delta_strike,
            np.diff(np.diff(prices) / delta_strike),
        )),
    },)
    fitted = minimize(
        objective,
        np.minimum(np.maximum(mids, lower), upper),
        jac=gradient,
        method="SLSQP",
        bounds=list(zip(lower, upper, strict=True)),
        constraints=constraints,
        options={"ftol": 1e-12, "maxiter": 1000},
    )
    if not fitted.success or not np.all(np.isfinite(fitted.x)):
        return None
    slopes = np.diff(fitted.x) / delta_strike
    tolerance = 1e-8 / max(1.0, float(delta_strike.min()))
    if (
        np.any(fitted.x < lower - 1e-8)
        or np.any(fitted.x > upper + 1e-8)
        or np.any(slopes < -tolerance)
        or np.any(slopes > discount + tolerance)
        or np.any(np.diff(slopes) < -tolerance)
    ):
        return None
    return fitted.x


def risk_neutral_crash_probability_30d(
    chain: pd.DataFrame,
    risk_free_rate: float = 0.0,
    carry_rate: float = 0.0,
    symbol: str | None = None,
    *,
    as_of: object | None = None,
) -> dict[str, object]:
    """Closest admissible maturity pair, never selected by its probability."""
    # The current spot-terminal probability model must not reinterpret
    # futures-style margining as an upfront discounted spot put premium.
    # Raw observations remain available to the other Volatility panels.
    excluded_forward = 0
    if isinstance(chain, pd.DataFrame) and "pricing_basis" in chain:
        forward = chain.pricing_basis.eq("FORWARD_PREMIUM")
        excluded_forward = int(forward.sum())
        chain = chain.loc[~forward]
    fit_cache = {}
    first = _crash_probability_for_terms(chain, risk_free_rate, carry_rate, symbol, as_of=as_of, fit_cache=fit_cache)
    if excluded_forward:
        first["excluded_pricing_bases"] = {"FORWARD_PREMIUM": excluded_forward}
        if chain.empty:
            first["unavailable_reason"] = "forward_premium_probability_model_not_supported"
    if first["probability"] is not None or not isinstance(chain, pd.DataFrame) or chain.empty:
        return first
    if not {"expiry", "dte", "option_type"}.issubset(chain):
        return first
    frame = volatility_maturity_frame(chain, as_of)
    if symbol is not None and "underlying" in frame:
        frame = frame.loc[frame.underlying.astype(str).str.upper().eq(symbol.upper())]
    frame = frame.loc[frame.option_type.astype(str).str.upper().isin(["P", "PUT"])]
    terms = []
    for expiry, group in frame.groupby("expiry", sort=False):
        dtes = pd.to_numeric(group.dte, errors="coerce").to_numpy(dtype=float)
        if _expiry_key(expiry) and len(dtes) and np.isfinite(dtes).all() and dtes[0] > 0 and np.allclose(dtes, dtes[0], rtol=0., atol=1e-6):
            terms.append((float(dtes[0]), str(expiry)))
    exact = [(expiry,) for dte, expiry in sorted(terms) if abs(dte - 30.) <= 1e-8]
    pairs = sorted(((low, high) for low in terms for high in terms if low[0] < 30 < high[0]),
                   key=lambda pair: (pair[1][0] - pair[0][0], max(30 - pair[0][0], pair[1][0] - 30), pair[0][1], pair[1][1]))
    candidates = exact + [(low[1], high[1]) for low, high in pairs]
    attempted = {tuple(row["expiry"] for row in first["expirations"])}
    diagnostics = [{"expirations": first["expirations"], "reason": first["unavailable_reason"]}]
    for expiries in candidates:
        if expiries in attempted:
            continue
        attempted.add(expiries)
        value = _crash_probability_for_terms(frame.loc[frame.expiry.astype(str).isin(expiries)], risk_free_rate, carry_rate, symbol, as_of=as_of, fit_cache=fit_cache)
        if value["probability"] is not None:
            value["rejected_maturity_pairs"] = diagnostics
            if excluded_forward:
                value["excluded_pricing_bases"] = {"FORWARD_PREMIUM": excluded_forward}
            return value
        diagnostics.append({"expirations": value["expirations"], "reason": value["unavailable_reason"]})
    first["rejected_maturity_pairs"] = diagnostics
    return first


def _crash_probability_for_terms(
    chain: pd.DataFrame,
    risk_free_rate: float = 0.0,
    carry_rate: float = 0.0,
    symbol: str | None = None,
    *,
    as_of: object | None = None,
    fit_cache: dict | None = None,
) -> dict[str, object]:
    """Return the 30-day risk-neutral probability of ``S_T <= 0.9 * S_0``.

    Rates use the existing continuously compounded annual convention, carry is
    zero unless supplied, and time uses the crypto 365-day year.  Per-expiry
    midpoint put curves are fitted inside their bid/ask bounds subject to put
    monotonicity, convexity and slope bounds.  Implied total variance is then
    linearly interpolated between the two expiries bracketing 30 days at common
    strikes only (or used directly for an exact 30-day expiry).  The probability is ``exp(rT) * dP/dK`` from the resulting
    convex piecewise-linear put curve; the barrier itself is excluded from the
    knots so that this derivative is unambiguous.  No strike or maturity
    extrapolation, probability clipping, or synthetic market data is used.
    """
    result: dict[str, object] = {
        "probability": None,
        "threshold_return": -0.10,
        "horizon_days": 30,
        "measure": "risk_neutral",
        "methodology_version": CRASH_PROBABILITY_METHODOLOGY_VERSION,
        "expirations": [],
        "venues": [],
        "contributors": [],
        "coverage": None,
        "unavailable_reason": None,
    }

    def unavailable(reason: str) -> dict[str, object]:
        result["unavailable_reason"] = reason
        return result

    if not isinstance(chain, pd.DataFrame) or chain.empty:
        return unavailable("no_option_chain")
    required = {"expiry", "dte", "strike", "option_type", "underlying_price"}
    try:
        risk_free_rate = float(risk_free_rate)
        carry_rate = float(carry_rate)
    except (TypeError, ValueError):
        return unavailable("invalid_or_missing_inputs")
    if not required.issubset(chain.columns) or not np.isfinite(risk_free_rate) or not np.isfinite(carry_rate):
        return unavailable("invalid_or_missing_inputs")
    frame = volatility_maturity_frame(chain, as_of)
    if symbol is not None and "underlying" in frame:
        frame = frame.loc[frame["underlying"].astype(str).str.upper().eq(symbol.upper())]
    frame["option_type"] = frame["option_type"].astype(str).str.upper().replace({"PUT": "P"})
    frame = frame.loc[frame["option_type"].eq("P")]
    if frame.empty:
        return unavailable("no_put_quotes")
    if not {"bid_usd", "ask_usd"}.issubset(frame.columns):
        return unavailable("usd_put_quotes_required")
    bid_name, ask_name = "bid_usd", "ask_usd"
    for column in ("dte", "strike", "underlying_price", bid_name, ask_name):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    expiry_rows: list[tuple[float, str, pd.DataFrame]] = []
    inconsistent_maturities = False
    for expiry, group in frame.groupby("expiry", sort=False, dropna=False):
        key = _expiry_key(expiry)
        dtes = group["dte"].to_numpy(dtype=float)
        if np.all(np.isfinite(dtes)) and np.all(dtes <= 0):
            continue
        if key is None or not np.all(np.isfinite(dtes)) or dtes[0] <= 0 or not np.allclose(dtes, dtes[0], rtol=0.0, atol=1e-6):
            inconsistent_maturities = True
            continue
        expiry_rows.append((float(dtes[0]), key, group))
    target_maturity = 30.0 / CRYPTO_YEAR_DAYS
    exact_terms = sorted((row for row in expiry_rows if abs(row[0] - 30.0) <= 1e-8), key=lambda row: row[1])
    if exact_terms:
        selected = (exact_terms[0],)
    else:
        lower_terms = sorted((row for row in expiry_rows if row[0] < 30.0), key=lambda row: row[0])
        upper_terms = sorted((row for row in expiry_rows if row[0] > 30.0), key=lambda row: row[0])
        if not lower_terms or not upper_terms:
            return unavailable("inconsistent_expiry_maturities" if inconsistent_maturities else "target_maturity_not_bracketed")
        selected = (lower_terms[-1], upper_terms[0])
    result["expirations"] = [{"expiry": expiry, "dte": dte} for dte, expiry, _ in selected]

    selected_frame = pd.concat([group for _, _, group in selected], ignore_index=True)
    numeric = selected_frame[["dte", "strike", "underlying_price", bid_name, ask_name]].to_numpy(dtype=float)
    usable = (
        np.isfinite(numeric).all(axis=1)
        & selected_frame["strike"].gt(0)
        & selected_frame["underlying_price"].gt(0)
        & selected_frame[bid_name].ge(0)
        & selected_frame[ask_name].gt(0)
        & selected_frame[bid_name].le(selected_frame[ask_name])
    )
    rejected_quotes = int((~usable).sum())
    selected_frame = selected_frame.loc[usable]
    if selected_frame.empty:
        return unavailable("invalid_put_quotes")
    # Missing quotes from one venue do not invalidate other factual quotes.
    # All strike coverage and arbitrage tests below still apply to the retained cohort.
    selected = tuple((dte, expiry, selected_frame.loc[selected_frame.expiry.astype(str).str.strip().eq(expiry)]) for dte, expiry, _ in selected)
    spots = selected_frame["underlying_price"].to_numpy(dtype=float)
    spot = float(np.median(spots))
    if float(np.max(np.abs(spots / spot - 1.0))) > 0.02:
        return unavailable("inconsistent_underlying_price")
    barrier = 0.9 * spot

    venue_counts: dict[tuple[str, str], int] = {}
    all_venues: set[str] = set()
    uninvertible_wings: list[dict[str, object]] = []
    prepared: list[tuple[float, str, np.ndarray, np.ndarray]] = []
    for dte, expiry, group in selected:
        maturity = dte / CRYPTO_YEAR_DAYS
        exponents = (risk_free_rate * maturity, carry_rate * maturity, (risk_free_rate - carry_rate) * maturity)
        if max(map(abs, exponents)) >= 680:
            return unavailable("invalid_or_missing_inputs")
        forward = spot * exp((risk_free_rate - carry_rate) * maturity)
        group = group.loc[group["strike"].lt(forward)]
        if group.empty:
            return unavailable("insufficient_strike_coverage")
        venue_series = group.get("exchange", pd.Series("aggregated", index=group.index)).fillna("aggregated").astype(str)
        for venue_value in venue_series:
            tokens = [token.strip().lower() for token in venue_value.split(",") if token.strip()] or ["aggregated"]
            for venue in tokens:
                all_venues.add(venue)
                venue_counts[(expiry, venue)] = venue_counts.get((expiry, venue), 0) + 1
        quotes = group.groupby("strike", as_index=False, sort=True).agg(
            bid=(bid_name, "median"), ask=(ask_name, "median")
        )
        if len(quotes) < 5:
            return unavailable("insufficient_strike_coverage")
        strikes = quotes["strike"].to_numpy(dtype=float)
        bids = quotes["bid"].to_numpy(dtype=float)
        asks = quotes["ask"].to_numpy(dtype=float)
        key = (tuple(strikes), tuple(bids), tuple(asks), spot, maturity, risk_free_rate, carry_rate)
        if fit_cache is not None and key in fit_cache:
            implied = fit_cache[key]
        else:
            fitted_prices = _arbitrage_free_put_curve(strikes, bids, asks, spot, maturity, risk_free_rate, carry_rate)
            implied = None if fitted_prices is None else np.array([
                implied_volatility(price, spot, strike, maturity, "P", risk_free_rate, carry_rate) / 100.0
                for strike, price in zip(strikes, fitted_prices, strict=True)
            ])
            if fit_cache is not None:
                fit_cache[key] = implied
        if implied is None:
            return unavailable("arbitrage_free_put_fit_unavailable")
        if not np.all(np.isfinite(implied)) or np.any(implied < 0):
            return unavailable("implied_volatility_unavailable")
        # The shared inverter returns zero at its price/intrinsic tolerance.
        # An unidentifiable far wing does not invalidate the covered barrier.
        # Trim wings only: never bridge an uninvertible interior quote, nor
        # soften the full quoted curve's arbitrage/bid-ask checks above.
        positive = implied > 0
        support = np.flatnonzero(positive)
        if not len(support) or not positive[support[0]:support[-1] + 1].all():
            return unavailable("implied_volatility_unavailable")
        uninvertible_wings.extend({"expiry": expiry, "strike": float(strike)} for strike in strikes[~positive])
        strikes, implied = strikes[positive], implied[positive]
        prepared.append((maturity, expiry, strikes, implied))

    result["venues"] = sorted(all_venues)
    result["contributors"] = [
        {"expiry": expiry, "venue": venue, "quote_count": count}
        for (expiry, venue), count in sorted(venue_counts.items())
    ]
    common_min = max(float(term[2][0]) for term in prepared)
    common_max = min(float(term[2][-1]) for term in prepared)
    target_forward = spot * exp((risk_free_rate - carry_rate) * target_maturity)
    common_max = min(common_max, target_forward)
    if not common_min < barrier < common_max:
        return unavailable("barrier_not_covered_without_strike_extrapolation")
    common_strikes = np.unique(np.concatenate([term[2] for term in prepared]))
    common_strikes = common_strikes[(common_strikes >= common_min) & (common_strikes <= common_max)]
    common_strikes = common_strikes[~np.isclose(common_strikes, barrier, rtol=0.0, atol=max(spot, 1.0) * 1e-12)]
    below = int(np.count_nonzero(common_strikes < barrier))
    above = int(np.count_nonzero(common_strikes > barrier))
    result["coverage"] = {
        "rejected_quote_count": rejected_quotes,
        "uninvertible_wing_strikes": uninvertible_wings,
        "spot": spot,
        "barrier": barrier,
        "strike_min": common_min,
        "strike_max": common_max,
        "near_strike_count": int(len(prepared[0][2])),
        "far_strike_count": int(len(prepared[-1][2])),
        "common_strike_count": int(len(common_strikes)),
        "strikes_below_barrier": below,
        "strikes_above_barrier": above,
    }
    if len(common_strikes) < 5 or below < 2 or above < 2:
        return unavailable("insufficient_strike_coverage")

    near_t, _, near_strikes, near_iv = prepared[0]
    near_variance = np.square(np.interp(common_strikes, near_strikes, near_iv)) * near_t
    if len(prepared) == 1:
        total_variance = near_variance
    else:
        far_t, _, far_strikes, far_iv = prepared[1]
        far_variance = np.square(np.interp(common_strikes, far_strikes, far_iv)) * far_t
        if np.any(far_variance < near_variance - 1e-12):
            return unavailable("calendar_variance_arbitrage")
        weight = (target_maturity - near_t) / (far_t - near_t)
        total_variance = near_variance + weight * (far_variance - near_variance)
    if not np.all(np.isfinite(total_variance)) or np.any(total_variance <= 0):
        return unavailable("invalid_total_variance_interpolation")
    target_iv = np.sqrt(total_variance / target_maturity) * 100.0
    target_curve = black_scholes(pd.DataFrame({
        "underlying_price": spot,
        "strike": common_strikes,
        "dte": 30.0,
        "mark_iv": target_iv,
        "option_type": "P",
    }), risk_free_rate=risk_free_rate, carry_rate=carry_rate)["theo"].to_numpy(dtype=float)
    slopes = np.diff(target_curve) / np.diff(common_strikes)
    discount = exp(-risk_free_rate * target_maturity)
    tolerance = 1e-8 / max(1.0, float(np.diff(common_strikes).min()))
    if (
        not np.all(np.isfinite(target_curve))
        or np.any(slopes < -tolerance)
        or np.any(slopes > discount + tolerance)
        or np.any(np.diff(slopes) < -tolerance)
    ):
        return unavailable("target_put_curve_arbitrage")
    interval = int(np.searchsorted(common_strikes, barrier) - 1)
    derivative = float(slopes[interval])
    probability = exp(risk_free_rate * target_maturity) * derivative
    if not np.isfinite(probability) or not 0.0 <= probability <= 1.0:
        return unavailable("invalid_cdf_derivative")
    result["probability"] = probability
    return result


def _delta_iv_selection(rows: pd.DataFrame, target: float = 0.25) -> dict[str, object] | None:
    if "delta" not in rows or "mark_iv" not in rows or not np.isfinite(target):
        return None
    deltas = np.abs(pd.to_numeric(rows["delta"], errors="coerce").to_numpy(dtype=float, na_value=np.nan))
    ivs = pd.to_numeric(rows["mark_iv"], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    valid = (np.isfinite(deltas) & np.isfinite(ivs) & (deltas <= 1.0)
             & (ivs > 0.0) & (ivs < VOLATILITY_IV_PERCENT_UPPER_BOUND))
    deltas, ivs = deltas[valid], ivs[valid]
    if not len(deltas):
        return None
    # Duplicate deltas from the same source are reduced before interpolation,
    # making the result independent of input order.
    order = np.lexsort((ivs, deltas))
    deltas, ivs = deltas[order], ivs[order]
    deltas, starts, counts = np.unique(deltas, return_index=True, return_counts=True)
    middles = starts + counts // 2
    ivs = (ivs[middles] + ivs[middles - (counts % 2 == 0)]) / 2.0
    if deltas[0] <= target <= deltas[-1]:
        position = int(np.searchsorted(deltas, target))
        exact = deltas[position] == target
        used = [float(deltas[position])] if exact else [float(deltas[position - 1]), float(deltas[position])]
        return {"iv": float(np.interp(target, deltas, ivs)), "target_abs_delta": target,
                "method": "EXACT_25_DELTA" if exact else "INTERPOLATED_25_DELTA", "abs_deltas": used}
    nearest = int(np.argmin(np.abs(deltas - target)))
    if abs(float(deltas[nearest]) - target) <= 0.05:
        return {"iv": float(ivs[nearest]), "target_abs_delta": target,
                "method": "APPROXIMATE_25_DELTA", "abs_deltas": [float(deltas[nearest])]}
    return None


def _iv_at_absolute_delta(rows: pd.DataFrame, target: float = 0.25) -> float | None:
    selection = _delta_iv_selection(rows, target)
    return float(selection["iv"]) if selection is not None else None


def _delta_skew_pairs(frame: pd.DataFrame) -> list[dict[str, object]]:
    sources = frame.get("exchange", pd.Series("aggregated", index=frame.index)).fillna("aggregated").astype(str).str.lower()
    pairs = []
    for source, scoped in frame.assign(_source=sources).groupby("_source", sort=True):
        call = _delta_iv_selection(scoped.loc[scoped["option_type"].eq("C")])
        put = _delta_iv_selection(scoped.loc[scoped["option_type"].eq("P")])
        if call is not None and put is not None:
            pairs.append({"source": source, "call": call, "put": put})
    return pairs


def _delta_skew_method(pairs: list[dict[str, object]]) -> str:
    methods = {pair[side]["method"] for pair in pairs for side in ("call", "put")}
    return next((method for method in ("APPROXIMATE_25_DELTA", "INTERPOLATED_25_DELTA", "EXACT_25_DELTA") if method in methods), "UNAVAILABLE")


def put_call_skew_details(chain: pd.DataFrame, target_dte: float = 30.0) -> tuple[float, str]:
    """Return matched put-minus-call IV and the auditable matching method."""
    frame = _target_expiry(chain, target_dte)
    if frame.empty or not {"option_type", "mark_iv"}.issubset(frame.columns):
        return float("nan"), "UNAVAILABLE"
    frame = frame.copy()
    frame["mark_iv"] = _valid_iv_percent(frame["mark_iv"])
    frame["option_type"] = frame["option_type"].astype(str).str.upper().replace({"CALL": "C", "PUT": "P"})
    source = frame.get("exchange", pd.Series("aggregated", index=frame.index)).fillna("aggregated").astype(str).str.lower()
    pairs = _delta_skew_pairs(frame)
    if pairs:
        return float(np.median([pair["put"]["iv"] - pair["call"]["iv"] for pair in pairs])), _delta_skew_method(pairs)

    # Compatibility fallback: use only an exact common strike within the same
    # source.  The former independent ATM selection could compare 90P to 110C.
    if not {"strike", "underlying_price"}.issubset(frame.columns):
        return float("nan"), "UNAVAILABLE"
    matched_results: list[float] = []
    for _, scoped in frame.assign(_source=source).groupby("_source", sort=True):
        calls = scoped.loc[scoped["option_type"].eq("C"), ["strike", "mark_iv", "underlying_price"]].copy()
        puts = scoped.loc[scoped["option_type"].eq("P"), ["strike", "mark_iv", "underlying_price"]].copy()
        paired = calls.merge(puts, on="strike", suffixes=("_call", "_put"))
        if paired.empty:
            continue
        spot = pd.concat([
            pd.to_numeric(paired["underlying_price_call"], errors="coerce"),
            pd.to_numeric(paired["underlying_price_put"], errors="coerce"),
        ]).dropna().median()
        if not np.isfinite(spot) or spot <= 0:
            continue
        paired["_distance"] = np.abs(np.log(pd.to_numeric(paired["strike"], errors="coerce") / float(spot)))
        row = paired.sort_values(["_distance", "strike"], kind="stable").iloc[0]
        call_value, put_value = float(row["mark_iv_call"]), float(row["mark_iv_put"])
        if np.isfinite(call_value) and np.isfinite(put_value):
            matched_results.append(put_value - call_value)
    if matched_results:
        return float(np.median(matched_results)), "MATCHED_ATM_STRIKE"
    return float("nan"), "UNAVAILABLE"


def put_call_skew(chain: pd.DataFrame, target_dte: float = 30.0) -> float:
    return put_call_skew_details(chain, target_dte)[0]


def put_call_skew_by_expiry(chain: pd.DataFrame) -> list[dict[str, object]]:
    """Expose existing 25-delta matching per expiry, never an ATM substitute."""
    if chain.empty or not {"expiry", "dte", "option_type", "mark_iv"}.issubset(chain.columns):
        return []
    output = []
    for expiry, frame in chain.groupby("expiry", sort=False):
        dte = pd.to_numeric(frame["dte"], errors="coerce").median()
        if not np.isfinite(dte) or dte <= 0:
            continue
        frame = frame.copy()
        frame["mark_iv"] = _valid_iv_percent(frame["mark_iv"])
        frame["option_type"] = frame["option_type"].astype(str).str.upper().replace({"CALL": "C", "PUT": "P"})
        pairs = _delta_skew_pairs(frame)
        # Select the middle pair(s) by spread. Their averaged endpoints have
        # exactly the existing median put-minus-call skew, not a new formula.
        pairs.sort(key=lambda pair: pair["put"]["iv"] - pair["call"]["iv"])
        middle = len(pairs) // 2
        selected = pairs[middle:middle + 1] if len(pairs) % 2 else pairs[max(0, middle - 1):middle + 1]
        call_iv = float(np.mean([pair["call"]["iv"] for pair in selected])) if selected else None
        put_iv = float(np.mean([pair["put"]["iv"] for pair in selected])) if selected else None
        output.append({"expiry": str(expiry), "dte": float(dte), "call_iv": call_iv, "put_iv": put_iv,
                       "value": put_iv - call_iv if pairs else None,
                       "method": _delta_skew_method(pairs), "contributing_pairs": len(pairs), "selection_details": pairs})
    return sorted(output, key=lambda row: row["dte"])


def _quote_columns(frame: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    bid_name = "bid_usd" if "bid_usd" in frame else "bid"
    ask_name = "ask_usd" if "ask_usd" in frame else "ask"
    return pd.to_numeric(frame.get(bid_name), errors="coerce"), pd.to_numeric(frame.get(ask_name), errors="coerce")


def _single_term_diagnostics(chain: pd.DataFrame, risk_free_rate: float) -> VarianceTerm:
    """Calculate one variance strip and retain every material selection input."""
    frame = chain.copy()
    dte_values = pd.to_numeric(
        frame.get("dte", pd.Series(dtype="float64")), errors="coerce"
    ).dropna()
    dte = float(dte_values.median()) if not dte_values.empty else float("nan")
    maturity = dte / CRYPTO_YEAR_DAYS
    expiry_values = frame.get("expiry", pd.Series("", index=frame.index)).dropna().astype(str)
    expiry = expiry_values.iloc[0] if not expiry_values.empty else ""
    def row_venues(row: pd.Series) -> tuple[str, ...]:
        tokens: set[str] = set()
        for column in ("exchange", "venues"):
            value = row.get(column)
            if pd.isna(value):
                continue
            tokens.update(token.strip().lower() for token in str(value).split(",") if token.strip())
        return tuple(sorted(token for token in tokens if token != "aggregated"))

    frame["_venues"] = frame.apply(row_venues, axis=1)

    def unavailable(reason: str) -> VarianceTerm:
        return VarianceTerm(expiry, dte, maturity, None, None, None, 0, None, None, (), reason)

    if not np.isfinite(maturity) or maturity <= 0:
        return unavailable("INVALID_MATURITY")
    frame["strike"] = pd.to_numeric(frame.get("strike"), errors="coerce")
    frame["bid"], frame["ask"] = _quote_columns(frame)
    frame["mid"] = (frame["bid"] + frame["ask"]) / 2.0
    frame["option_type"] = (
        frame.get("option_type", pd.Series("", index=frame.index))
        .astype(str).str.upper().replace({"CALL": "C", "PUT": "P"})
    )
    frame = frame.dropna(subset=["strike", "mid"])
    # Crossed consolidated quotes may reflect venue latency or a fleeting
    # arbitrage, but they are not a valid variance-strip input.
    frame = frame.loc[np.isfinite(frame[["strike", "bid", "ask", "mid"]]).all(axis=1)
                      & frame["strike"].gt(0) & frame["ask"].gt(0) & frame["bid"].ge(0) & frame["ask"].ge(frame["bid"])]
    if frame.empty:
        return unavailable("NO_ADMISSIBLE_QUOTES")
    # One deterministic quote per strike and side is required before the
    # variance-strip walk.  Otherwise repeated multi-venue strikes overwrite
    # each other in iteration order.
    frame = frame.groupby(["strike", "option_type"], as_index=False, sort=True).agg(
        bid=("bid", "median"),
        ask=("ask", "median"),
        mid=("mid", "median"),
        contributors=("_venues", lambda values: tuple(sorted({venue for group in values for venue in group}))),
    )
    pivot = frame.pivot_table(index="strike", columns="option_type", values="mid", aggfunc="median")
    paired = pivot.dropna(subset=["C", "P"]) if {"C", "P"}.issubset(pivot.columns) else pd.DataFrame()
    if paired.empty:
        return unavailable("NO_CALL_PUT_PAIR")
    forward_strike = (paired["C"] - paired["P"]).abs().idxmin()
    forward = float(forward_strike + exp(risk_free_rate * maturity) * (paired.loc[forward_strike, "C"] - paired.loc[forward_strike, "P"]))
    strikes = np.sort(frame["strike"].unique())
    below = strikes[strikes <= forward]
    if not len(below):
        return unavailable("NO_K0_BELOW_FORWARD")
    k0 = float(below[-1])

    selected: dict[float, float] = {}
    selected_venues: set[str] = set()
    at_k0_rows = frame.loc[frame["strike"].eq(k0) & frame["option_type"].isin(["C", "P"])]
    if set(at_k0_rows["option_type"]) != {"C", "P"}:
        return unavailable("MISSING_CALL_PUT_AT_K0")
    at_k0 = at_k0_rows["mid"]
    if not at_k0.empty:
        selected[k0] = float(at_k0.mean())
        selected_venues.update(venue for group in at_k0_rows["contributors"] for venue in group)

    def collect(rows: pd.DataFrame, descending: bool) -> None:
        zero_bids = 0
        for _, row in rows.sort_values("strike", ascending=not descending).iterrows():
            if not np.isfinite(row["bid"]) or row["bid"] <= 0:
                zero_bids += 1
                if zero_bids >= 2:
                    break
                continue
            zero_bids = 0
            selected[float(row["strike"])] = float(row["mid"])
            selected_venues.update(row["contributors"])

    collect(frame.loc[frame["option_type"].eq("P") & frame["strike"].lt(k0)], descending=True)
    collect(frame.loc[frame["option_type"].eq("C") & frame["strike"].gt(k0)], descending=False)
    selected_strikes = np.array(sorted(selected), dtype=float)
    if len(selected_strikes) < 2:
        return unavailable("INSUFFICIENT_STRIKES")
    delta_k = np.empty(len(selected_strikes), dtype=float)
    delta_k[0] = selected_strikes[1] - selected_strikes[0]
    delta_k[-1] = selected_strikes[-1] - selected_strikes[-2]
    if len(selected_strikes) > 2:
        delta_k[1:-1] = (selected_strikes[2:] - selected_strikes[:-2]) / 2.0
    option_prices = np.array([selected[strike] for strike in selected_strikes], dtype=float)
    contribution = np.sum(delta_k / selected_strikes ** 2 * exp(risk_free_rate * maturity) * option_prices)
    variance = 2.0 / maturity * contribution - 1.0 / maturity * (forward / k0 - 1.0) ** 2
    valid_variance = float(variance) if np.isfinite(variance) and variance > 0 else None
    return VarianceTerm(
        expiry=expiry,
        dte=dte,
        maturity=maturity,
        variance=valid_variance,
        forward=forward,
        k0=k0,
        strike_count=len(selected_strikes),
        strike_min=float(selected_strikes[0]),
        strike_max=float(selected_strikes[-1]),
        venues=tuple(sorted(selected_venues)),
        reason=None if valid_variance is not None else "NON_POSITIVE_VARIANCE",
    )


def _single_term_variance(chain: pd.DataFrame, risk_free_rate: float) -> tuple[float, float]:
    """Compatibility wrapper around the auditable one-term calculation."""
    term = _single_term_diagnostics(chain, risk_free_rate)
    return (term.variance if term.variance is not None else float("nan")), term.maturity


def _batched_variance_terms(chain: pd.DataFrame, rate: float) -> tuple[VarianceTerm, ...] | None:
    columns = ("expiry", "dte", "strike", "option_type", "bid", "ask", "bid_usd", "ask_usd", "exchange", "venues")
    frame = chain.loc[:, [column for column in columns if column in chain]].copy()
    frame["dte"] = pd.to_numeric(frame.dte, errors="coerce")
    frame["strike"] = pd.to_numeric(frame.strike, errors="coerce")
    frame["bid"], frame["ask"] = _quote_columns(frame)
    frame["mid"] = (frame.bid + frame.ask) / 2.
    # Preserve the existing scalar path for reduced precision or extreme identities.
    largest_strike = frame.strike.abs().max()
    if (any(str(frame[column].dtype).lower() == "float32" for column in ("dte", "strike", "bid", "ask", "mid"))
            or (pd.notna(largest_strike) and largest_strike > 2**53)):
        return None
    cohorts = frame.groupby("expiry", sort=False, observed=False)
    maturities = cohorts.dte.median()
    labels = cohorts.expiry.agg(lambda values: values.astype(str).iloc[0] if len(values) else "")
    frame["option_type"] = frame.option_type.astype(str).str.upper().replace({"CALL": "C", "PUT": "P"})
    frame = frame.loc[np.isfinite(frame[["strike", "bid", "ask", "mid"]]).all(axis=1)
                      & frame.strike.gt(0) & frame.ask.gt(0) & frame.bid.ge(0) & frame.ask.ge(frame.bid)]
    identities = list(zip(*(frame.get(column, pd.Series("", index=frame.index)).astype("string").fillna("")
                            for column in ("exchange", "venues"))))
    tokens = {identity: {token.strip().lower() for value in identity for token in value.split(",")
                         if token.strip() and token.strip().lower() != "aggregated"} for identity in set(identities)}
    contributors = {}
    for expiry, strike, kind, identity in zip(frame.expiry, frame.strike, frame.option_type, identities):
        contributors.setdefault((expiry, strike, kind), set()).update(tokens[identity])
    prices = frame.groupby(["expiry", "strike", "option_type"], sort=True, observed=True)[["bid", "ask", "mid"]].median()
    quotes = {}
    for expiry, strike, kind, bid, ask, mid in prices.reset_index().itertuples(index=False, name=None):
        quotes.setdefault(expiry, {})[(strike, kind)] = (bid, ask, mid, contributors[(expiry, strike, kind)])

    def calculate(expiry, dte):
        dte = float(dte) if pd.notna(dte) else float("nan")
        maturity = dte / CRYPTO_YEAR_DAYS
        label = labels.loc[expiry]
        def unavailable(reason):
            return VarianceTerm(label, dte, maturity, None, None, None, 0, None, None, (), reason)
        if not np.isfinite(maturity) or maturity <= 0:
            return unavailable("INVALID_MATURITY")
        term = quotes.get(expiry, {})
        if not term:
            return unavailable("NO_ADMISSIBLE_QUOTES")
        strikes = np.array(sorted({strike for strike, _ in term}))
        paired = [strike for strike in strikes if (strike, "C") in term and (strike, "P") in term]
        if not paired:
            return unavailable("NO_CALL_PUT_PAIR")
        forward_strike = min(paired, key=lambda strike: abs(term[(strike, "C")][2] - term[(strike, "P")][2]))
        forward = float(forward_strike + exp(rate * maturity) * (term[(forward_strike, "C")][2] - term[(forward_strike, "P")][2]))
        below = strikes[strikes <= forward]
        if not len(below):
            return unavailable("NO_K0_BELOW_FORWARD")
        k0 = float(below[-1])
        if (k0, "C") not in term or (k0, "P") not in term:
            return unavailable("MISSING_CALL_PUT_AT_K0")
        call, put = term[(k0, "C")], term[(k0, "P")]
        selected = {k0: float(np.mean([call[2], put[2]]))}
        venues = call[3] | put[3]
        for side, ordered in (("P", strikes[strikes < k0][::-1]), ("C", strikes[strikes > k0])):
            zero_bids = 0
            for strike in ordered:
                quote = term.get((strike, side))
                if quote is None:
                    continue
                if quote[0] <= 0:
                    zero_bids += 1
                    if zero_bids >= 2:
                        break
                    continue
                zero_bids = 0
                selected[float(strike)] = float(quote[2])
                venues.update(quote[3])
        selected_strikes = np.array(sorted(selected), dtype=float)
        if len(selected_strikes) < 2:
            return unavailable("INSUFFICIENT_STRIKES")
        delta_k = np.empty(len(selected_strikes), dtype=float)
        delta_k[0] = selected_strikes[1] - selected_strikes[0]
        delta_k[-1] = selected_strikes[-1] - selected_strikes[-2]
        if len(selected_strikes) > 2:
            delta_k[1:-1] = (selected_strikes[2:] - selected_strikes[:-2]) / 2.
        option_prices = np.array([selected[strike] for strike in selected_strikes], dtype=float)
        contribution = np.sum(delta_k / selected_strikes ** 2 * exp(rate * maturity) * option_prices)
        variance = 2. / maturity * contribution - 1. / maturity * (forward / k0 - 1.) ** 2
        valid_variance = float(variance) if np.isfinite(variance) and variance > 0 else None
        return VarianceTerm(label, dte, maturity, valid_variance, forward, k0, len(selected_strikes),
                            float(selected_strikes[0]), float(selected_strikes[-1]), tuple(sorted(venues)),
                            None if valid_variance is not None else "NON_POSITIVE_VARIANCE")

    return tuple(calculate(expiry, dte) for expiry, dte in maturities.items())


def volatility_index_calculation(
    chain: pd.DataFrame,
    target_days: float = 30.0,
    risk_free_rate: float = 0.0,
    symbol: str | None = None,
) -> VolatilityIndexCalculation:
    """Return an auditable constant-maturity model-free volatility index.

    The chain is filtered to ``symbol`` when supplied.  A result is never
    extrapolated: valid maturities must either match or bracket the target.
    """
    if target_days <= 0:
        raise ValueError("target_days must be positive")
    frame = chain.copy()
    if symbol is not None and "underlying" in frame:
        frame = frame.loc[frame["underlying"].astype(str).str.upper().eq(symbol.upper())]
    if "pricing_basis" in frame:
        forward = frame.pricing_basis.eq("FORWARD_PREMIUM")
        if forward.any() and forward.all():
            return VolatilityIndexCalculation(None, target_days, None, None, (), "FORWARD_PREMIUM_VARIANCE_MODEL_NOT_SUPPORTED")
        frame = frame.loc[~forward]
    required = {"expiry", "dte", "strike", "option_type"}
    if frame.empty or not required.issubset(frame.columns):
        return VolatilityIndexCalculation(None, target_days, None, None, (), "NO_OPTION_CHAIN")
    batched = _batched_variance_terms(frame, risk_free_rate)
    terms = tuple(
        sorted(
            batched if batched is not None else (_single_term_diagnostics(group, risk_free_rate) for _, group in frame.groupby("expiry", sort=False)),
            key=lambda term: term.maturity if np.isfinite(term.maturity) else float("inf"),
        )
    )
    valid = [term for term in terms if term.variance is not None and np.isfinite(term.maturity)]
    if not valid:
        return VolatilityIndexCalculation(None, target_days, None, None, terms, "NO_VALID_VARIANCE_TERMS")
    target = target_days / CRYPTO_YEAR_DAYS
    exact = [term for term in valid if abs(term.maturity - target) < 1e-10]
    if exact:
        term = exact[0]
        value = 100.0 * sqrt(float(term.variance))
        return VolatilityIndexCalculation(value, target_days, term, term, terms)
    lower = [term for term in valid if term.maturity < target]
    upper = [term for term in valid if term.maturity > target]
    if not lower or not upper:
        return VolatilityIndexCalculation(None, target_days, lower[-1] if lower else None, upper[0] if upper else None, terms, "TARGET_NOT_BRACKETED")
    near = lower[-1]
    following = upper[0]
    weight_near = (following.maturity - target) / (following.maturity - near.maturity)
    weight_next = (target - near.maturity) / (following.maturity - near.maturity)
    target_variance = (
        weight_near * near.maturity * float(near.variance)
        + weight_next * following.maturity * float(following.variance)
    ) / target
    value = 100.0 * sqrt(target_variance) if np.isfinite(target_variance) and target_variance > 0 else None
    return VolatilityIndexCalculation(value, target_days, near, following, terms, None if value is not None else "NON_POSITIVE_TARGET_VARIANCE")


def vix_style_index(
    chain: pd.DataFrame,
    target_days: float = 30.0,
    risk_free_rate: float = 0.0,
) -> float:
    """Model-free constant-maturity crypto volatility index.

    This follows the Cboe variance-strip mathematics but is *not* the Cboe VIX:
    it uses the selected crypto chain, its public quotes and a 365-day year.
    A value is returned only when valid expiries bracket the target maturity.
    """
    result = volatility_index_calculation(chain, target_days, risk_free_rate)
    return result.value if result.value is not None else float("nan")


def volatility_risk_metrics(implied: float | None, realized: float | None) -> dict[str, float | None]:
    """Return drift in vol points and variance risk premium in variance units."""
    if implied is None or realized is None or not np.isfinite(implied) or not np.isfinite(realized):
        return {"drift_vol_points": None, "variance_risk_premium": None}
    return {
        "drift_vol_points": float(implied - realized),
        "variance_risk_premium": float((implied / 100.0) ** 2 - (realized / 100.0) ** 2),
    }


def volatility_summary(chain: pd.DataFrame, iv_history: pd.Series | None = None) -> dict[str, float | str | None]:
    current_atm = atm_iv(chain)
    history = pd.to_numeric(iv_history, errors="coerce").dropna() if iv_history is not None else pd.Series(dtype="float64")
    required_sessions = 252
    rank = iv_rank(history, required_sessions).iloc[-1] if len(history) >= required_sessions else float("nan")
    percentile = float(history.iloc[-required_sessions:].le(history.iloc[-1]).mean() * 100.0) if len(history) >= required_sessions else float("nan")
    rank_status = "WARMING" if len(history) < required_sessions else "AVAILABLE" if np.isfinite(rank) else "UNAVAILABLE_CONSTANT_WINDOW"
    skew, skew_method = put_call_skew_details(chain)
    return {
        "iv_atm": current_atm,
        "iv_rank": float(rank) if np.isfinite(rank) else None,
        "iv_percentile": percentile if np.isfinite(percentile) else None,
        "iv_rank_status": rank_status,
        "iv_rank_sessions": float(len(history)),
        "iv_rank_required_sessions": float(required_sessions),
        "skew": skew,
        "skew_method": skew_method,
        "vix_style_30d": vix_style_index(chain),
        "vi_methodology_version": VOLATILITY_INDEX_METHODOLOGY_VERSION,
    }
