"""Option valuation primitives with explicit terminal display conventions.

The chain-wide IV convention is percentage points (``50`` means 50%).  Greeks
are exposed in the units normally used by an options terminal: Vega and Vanna
per one volatility point, and Theta and Charm per calendar day.
"""
from __future__ import annotations

from math import exp, log, sqrt

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import ndtr
from scipy.stats import norm


def _option_price(
    spot: float,
    strike: float,
    maturity: float,
    sigma: float,
    option_type: str,
    risk_free_rate: float,
    carry_rate: float,
) -> float:
    if maturity <= 0 or sigma <= 0 or spot <= 0 or strike <= 0:
        return float("nan")
    root_t = sqrt(maturity)
    d1 = (log(spot / strike) + (risk_free_rate - carry_rate + 0.5 * sigma * sigma) * maturity) / (sigma * root_t)
    d2 = d1 - sigma * root_t
    spot_discount = exp(-carry_rate * maturity)
    strike_discount = exp(-risk_free_rate * maturity)
    if option_type == "C":
        return spot * spot_discount * ndtr(d1) - strike * strike_discount * ndtr(d2)
    if option_type == "P":
        return strike * strike_discount * ndtr(-d2) - spot * spot_discount * ndtr(-d1)
    return float("nan")


def black_scholes(
    frame: pd.DataFrame,
    risk_free_rate: float = 0.0,
    carry_rate: float = 0.0,
    calendar_days: float = 365.0,
) -> pd.DataFrame:
    """Return consistently scaled spot or explicitly forward-coordinate Greeks.

    ``vega`` is price change per one volatility percentage point; ``theta`` is
    price change per calendar day.  ``vanna`` is Delta change per one
    volatility point and ``charm`` is Delta change per calendar day.  Rows with
    invalid or non-positive maturity are deliberately left missing.
    ``FORWARD_PREMIUM`` rows use Black-76 without discounting, with native
    forward/strike converted to USD; their sensitivities hold forward fixed
    under calendar passage. Their native Greeks remain separate observations.
    """
    result = frame.copy()
    if result.empty:
        for column in ("delta", "gamma", "vega", "theta", "vanna", "charm", "vomma", "theo"):
            result[column] = pd.Series(dtype="float64")
        return result

    def column(name: str) -> np.ndarray:
        values = result[name] if name in result else pd.Series(float("nan"), index=result.index)
        return pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)

    forward = result.get("pricing_basis", pd.Series("", index=result.index)).eq("FORWARD_PREMIUM").to_numpy()
    # Futures-style options quote an undiscounted forward value. Forward/strike are
    # already converted to USD by the connector; never substitute the spot if
    # either native input is missing. Other rows retain the original model.
    spot = np.where(forward, column("forward_price"), column("underlying_price"))
    strike = np.where(forward, column("strike_model"), column("strike"))
    rate = np.where(forward, 0.0, risk_free_rate)
    carry = np.where(forward, 0.0, carry_rate)
    dte = column("dte")
    maturity = dte / calendar_days
    sigma = column("mark_iv") / 100.0
    option_type = result.get("option_type", pd.Series("", index=result.index)).astype(str).str.upper().to_numpy()
    is_call = option_type == "C"
    is_put = option_type == "P"
    valid = (
        np.isfinite(spot) & np.isfinite(strike) & np.isfinite(maturity) & np.isfinite(sigma)
        & (spot > 0) & (strike > 0) & (maturity > 0) & (sigma > 0) & (is_call | is_put)
    )

    d1 = np.full(len(result), np.nan)
    root_t = np.full(len(result), np.nan)
    root_t[valid] = np.sqrt(maturity[valid])
    d1[valid] = (
        np.log(spot[valid] / strike[valid])
        + (rate[valid] - carry[valid] + 0.5 * sigma[valid] ** 2) * maturity[valid]
    ) / (sigma[valid] * root_t[valid])
    d2 = d1 - sigma * root_t
    density = norm.pdf(d1)
    spot_discount = np.exp(-carry * maturity)
    strike_discount = np.exp(-rate * maturity)

    delta = np.where(is_call, spot_discount * norm.cdf(d1), -spot_discount * norm.cdf(-d1))
    gamma = spot_discount * density / (spot * sigma * root_t)
    vega_raw = spot * spot_discount * density * root_t
    common_theta = -spot * spot_discount * density * sigma / (2.0 * root_t)
    theta_annual = np.where(
        is_call,
        common_theta - rate * strike * strike_discount * norm.cdf(d2) + carry * spot * spot_discount * norm.cdf(d1),
        common_theta + rate * strike * strike_discount * norm.cdf(-d2) - carry * spot * spot_discount * norm.cdf(-d1),
    )
    vanna_raw = -spot_discount * density * d2 / sigma
    charm_common = spot_discount * density * (
        2.0 * (rate - carry) * maturity - d2 * sigma * root_t
    ) / (2.0 * maturity * sigma * root_t)
    # Charm is calendar passage (-dDelta/dT), not derivative with respect to
    # remaining maturity.  This sign convention matches the terminal label.
    charm_annual = np.where(
        is_call,
        carry * spot_discount * norm.cdf(d1) - charm_common,
        -carry * spot_discount * norm.cdf(-d1) - charm_common,
    )
    vomma_raw = vega_raw * d1 * d2 / sigma
    theo = np.where(
        is_call,
        spot * spot_discount * norm.cdf(d1) - strike * strike_discount * norm.cdf(d2),
        strike * strike_discount * norm.cdf(-d2) - spot * spot_discount * norm.cdf(-d1),
    )

    for values in (delta, gamma, vega_raw, theta_annual, vanna_raw, charm_annual, vomma_raw, theo):
        values[~valid] = np.nan
    result["delta"] = delta
    result["gamma"] = gamma
    result["vega"] = vega_raw / 100.0
    result["theta"] = theta_annual / calendar_days
    result["vanna"] = vanna_raw / 100.0
    result["charm"] = charm_annual / calendar_days
    result["vomma"] = vomma_raw / 10_000.0
    result["theo"] = theo
    result["greeks_model"] = np.where(forward, "BLACK_76_FORWARD_UNDISCOUNTED", "BLACK_SCHOLES_SPOT")
    if forward.any():
        result["greeks_coordinate"] = np.where(forward, "FORWARD_USD", "SPOT_USD")
    return result


def implied_volatility(
    price: float,
    spot: float,
    strike: float,
    maturity_years: float,
    option_type: str,
    risk_free_rate: float = 0.0,
    carry_rate: float = 0.0,
    max_sigma: float = 10.0,
) -> float:
    """Invert a European option price and return IV in percentage points.

    Invalid prices and prices outside static no-arbitrage bounds return NaN.
    The solver is intentionally independent from venue-provided mark IV so it
    can be used as a validation diagnostic without overwriting source data.
    """
    values = (price, spot, strike, maturity_years)
    if not all(np.isfinite(value) for value in values) or spot <= 0 or strike <= 0 or maturity_years <= 0:
        return float("nan")
    kind = str(option_type).upper()
    if kind not in {"C", "P"}:
        return float("nan")
    discounted_spot = spot * exp(-carry_rate * maturity_years)
    discounted_strike = strike * exp(-risk_free_rate * maturity_years)
    lower = max(0.0, discounted_spot - discounted_strike) if kind == "C" else max(0.0, discounted_strike - discounted_spot)
    upper = discounted_spot if kind == "C" else discounted_strike
    tolerance = max(1e-10, upper * 1e-10)
    if price < lower - tolerance or price > upper + tolerance:
        return float("nan")
    if abs(price - lower) <= tolerance:
        return 0.0

    def objective(sigma: float) -> float:
        return _option_price(spot, strike, maturity_years, sigma, kind, risk_free_rate, carry_rate) - price

    try:
        low_sigma = 1e-8
        if objective(low_sigma) * objective(max_sigma) > 0:
            return float("nan")
        return float(brentq(objective, low_sigma, max_sigma, xtol=1e-12, rtol=1e-12, maxiter=200) * 100.0)
    except (ValueError, RuntimeError, OverflowError):
        return float("nan")
