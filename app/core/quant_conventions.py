"""Central quantitative conventions shared by backend analytics."""
from __future__ import annotations

from copy import deepcopy

CRYPTO_YEAR_DAYS = 365.0
DATE_ONLY_EXPIRY_HOUR_UTC = 8
VOLATILITY_INDEX_METHODOLOGY_VERSION = "VI_MODEL_FREE_V3_NATIVE_CLOSED_K0"

VOLATILITY_QUANT_SCHEMA_VERSION = 1
VOLATILITY_VRP_UNIT = "decimal_variance"
VOLATILITY_IV_PERCENT_UPPER_BOUND = 500.0

VOLATILITY_METHODOLOGY: dict[str, object] = {
    "schema_version": VOLATILITY_QUANT_SCHEMA_VERSION,
    "year_basis_days": int(CRYPTO_YEAR_DAYS),
    "dte": {
        "timezone": "UTC",
        "fallback_expiry_time": f"{DATE_ONLY_EXPIRY_HOUR_UTC:02d}:00:00Z",
        "basis": "fractional calendar days to listed expiry",
    },
    "atm": "minimum_abs_log_moneyness_per_expiry_with_median_ties",
    "term_structure": {
        "combined_iv": "minimum_abs_log_moneyness_per_expiry_with_median_ties",
        "call_iv": "minimum_abs_log_moneyness_per_expiry_with_median_ties_for_calls",
        "put_iv": "minimum_abs_log_moneyness_per_expiry_with_median_ties_for_puts",
        "missing_side": "null",
        "mark_iv_percent_bounds": f"0 < iv < {int(VOLATILITY_IV_PERCENT_UPPER_BOUND)}",
    },
    "variance_risk_premium": "(iv_atm/100)^2 - (realized_vol_30d/100)^2",
    "variance_risk_premium_unit": VOLATILITY_VRP_UNIT,
    "forward_variance": {
        "unit": "decimal_variance_annualized",
        "formula": "((iv2/100)^2*T2 - (iv1/100)^2*T1) / (T2 - T1)",
        "pairing": "adjacent_backend_term_structure_expiries_sorted_by_dte",
        "invalid_result": "null_with_reason_when_inputs_invalid_delta_t_non_positive_or_forward_variance_non_positive",
    },
    "moments": {
        "scope": "cross_sectional_mark_iv_by_expiry",
        "minimum_observations": 4,
        "skew": "pandas.Series.skew unbiased normalized moment",
        "excess_kurtosis": "pandas.Series.kurt Fisher unbiased excess kurtosis",
    },
}


def volatility_methodology() -> dict[str, object]:
    """Return an isolated methodology payload safe for callers to mutate."""
    return deepcopy(VOLATILITY_METHODOLOGY)
