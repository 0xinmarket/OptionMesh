import pandas as pd

import math

from app.services.gex import calculate_exposures, gamma_flip, gamma_flip_spot, gex_profile
from app.services.greeks import black_scholes, implied_volatility


def test_scalar_price_uses_the_same_normal_cdf_without_distribution_dispatch(monkeypatch):
    from scipy.stats import norm
    from app.services import greeks
    values = []
    for kind in ("C", "P"):
        for strike in (10., 80., 100., 120., 1000.):
            for maturity in (1e-5, 30 / 365, 2.):
                args = (100., strike, maturity, .7, kind, .03, .01)
                d1 = (math.log(100. / strike) + (.03 - .01 + .5 * .7**2) * maturity) / (.7 * math.sqrt(maturity))
                d2 = d1 - .7 * math.sqrt(maturity)
                s, k = 100. * math.exp(-.01 * maturity), strike * math.exp(-.03 * maturity)
                expected = s * norm.cdf(d1) - k * norm.cdf(d2) if kind == "C" else k * norm.cdf(-d2) - s * norm.cdf(-d1)
                values.append((args, expected))
    monkeypatch.setattr(norm, "cdf", lambda *_: (_ for _ in ()).throw(AssertionError("scalar CDF dispatch repeated inside solver")))
    for args, expected in values:
        assert greeks._option_price(*args) == expected


def test_black_scholes_returns_expected_call_delta_range() -> None:
    frame = pd.DataFrame([{"underlying_price": 100., "strike": 100., "dte": 30., "mark_iv": 50., "option_type": "C", "open_interest": 1.}])
    result = black_scholes(frame).iloc[0]
    assert .4 < result.delta < .6
    assert result.gamma > 0
    assert result.theo > 0


def test_black_scholes_preserves_tiny_put_delta_instead_of_rounding_to_zero() -> None:
    row = black_scholes(pd.DataFrame([{
        "underlying_price": 100.0,
        "strike": 10.0,
        "dte": 30.0,
        "mark_iv": 50.0,
        "option_type": "P",
    }])).iloc[0]

    assert -1e-20 < row.delta < 0.0


def test_black_scholes_matches_reference_values_and_terminal_units() -> None:
    frame = pd.DataFrame([{"underlying_price": 100., "strike": 100., "dte": 365., "mark_iv": 20., "option_type": "C"}])
    result = black_scholes(frame, risk_free_rate=.05).iloc[0]
    assert math.isclose(result.theo, 10.45058357, rel_tol=1e-7)
    assert math.isclose(result.delta, .63683065, rel_tol=1e-7)
    assert math.isclose(result.gamma, .01876202, rel_tol=1e-6)
    assert math.isclose(result.vega, .37524042, rel_tol=1e-6)  # one vol point
    assert math.isclose(result.theta, -6.41402755 / 365., rel_tol=1e-6)  # one day


def test_implied_volatility_inverts_reference_price_and_rejects_arbitrage() -> None:
    assert math.isclose(implied_volatility(10.45058357, 100., 100., 1., "C", risk_free_rate=.05), 20., rel_tol=1e-7)
    assert math.isnan(implied_volatility(101., 100., 100., 1., "C"))


def test_expired_contract_does_not_receive_artificial_greeks() -> None:
    row = black_scholes(pd.DataFrame([{"underlying_price": 100., "strike": 100., "dte": 0., "mark_iv": 20., "option_type": "C"}])).iloc[0]
    assert math.isnan(row.gamma)
    assert math.isnan(row.theta)


def test_gex_profile_and_flip() -> None:
    frame = pd.DataFrame([{"strike": 90., "option_type": "P", "gamma": .01, "delta": -.3, "vanna": .1, "charm": .1, "open_interest": 10., "contract_multiplier": 1., "underlying_price": 100.}, {"strike": 110., "option_type": "C", "gamma": .01, "delta": .3, "vanna": .1, "charm": .1, "open_interest": 10., "contract_multiplier": 1., "underlying_price": 100.}])
    profile = gex_profile(frame)
    assert gamma_flip(profile) == 100.


def test_spot_gamma_flip_returns_none_without_a_real_zero_crossing() -> None:
    chain = pd.DataFrame([{"strike": 100., "option_type": "C", "dte": 30., "mark_iv": 50., "open_interest": 10., "contract_multiplier": 1., "underlying_price": 100.}])
    assert gamma_flip_spot(chain) is None


def test_spot_gamma_flip_returns_none_when_position_size_is_absent() -> None:
    chain = pd.DataFrame([{
        "strike": 100., "option_type": "C", "dte": 30.,
        "mark_iv": 50., "underlying_price": 100.,
    }])
    assert gamma_flip_spot(chain) is None


def test_missing_open_interest_keeps_exposure_unknown() -> None:
    frame = pd.DataFrame([{
        "strike": 100., "option_type": "C", "gamma": .01, "delta": .5,
        "vanna": .1, "charm": .1, "open_interest": float("nan"),
        "contract_multiplier": 1., "underlying_price": 100.,
    }])
    profile = gex_profile(frame).iloc[0]
    assert math.isnan(profile.gex)
    assert math.isnan(profile.dex)
    assert math.isnan(profile.vex)
    assert math.isnan(profile.cex)


def test_calculation_preserves_published_aggregate_greeks_and_exposures() -> None:
    frame = pd.DataFrame([{
        "exchange": "aggregated", "option_type": "C", "strike": 100.,
        "dte": 30., "mark_iv": 50., "underlying_price": 100.,
        "oi_notional_usd": 1_000., "delta": .12, "gamma": .34,
        "vanna": .56, "charm": .78, "gex": 11., "dex": 22.,
        "vex": 33., "cex": 44.,
    }])

    result = calculate_exposures(frame).iloc[0]

    assert result[["delta", "gamma", "vanna", "charm", "gex", "dex", "vex", "cex"]].tolist() == [
        .12, .34, .56, .78, 11., 22., 33., 44.,
    ]


def test_calculation_fills_only_missing_aggregate_greeks_from_existing_model() -> None:
    frame = pd.DataFrame([{
        "exchange": "aggregated", "option_type": "C", "strike": 100.,
        "dte": 30., "mark_iv": 50., "underlying_price": 100.,
        "oi_notional_usd": 1_000., "delta": .12, "gamma": float("nan"),
        "theta": float("inf"), "vega": None, "vanna": float("nan"),
        "charm": .78, "gex": 11., "dex": 22., "vex": 33., "cex": 44.,
    }])

    expected = black_scholes(frame).iloc[0]
    result = calculate_exposures(frame).iloc[0]

    assert result.delta == .12
    assert result.charm == .78
    for greek in ("gamma", "theta", "vega", "vanna"):
        assert math.isfinite(result[greek])
        assert result[greek] == expected[greek]
    assert result.theo == expected.theo
    assert result[["gex", "dex", "vex", "cex"]].tolist() == [11., 22., 33., 44.]


def test_missing_aggregate_greeks_stay_null_when_model_inputs_are_missing() -> None:
    frame = pd.DataFrame([{
        "exchange": "aggregated", "option_type": "P", "strike": 100.,
        "dte": 30., "mark_iv": None, "underlying_price": 100.,
        "gamma": None, "theta": None, "vega": None, "vanna": None,
    }])

    result = calculate_exposures(frame).iloc[0]

    assert result[["gamma", "theta", "vega", "vanna", "theo"]].isna().all()


def test_calculation_recomputes_raw_rows_instead_of_trusting_persisted_exposures() -> None:
    frame = pd.DataFrame([{
        "exchange": "deribit", "option_type": "C", "strike": 100.,
        "dte": 30., "mark_iv": 50., "underlying_price": 100.,
        "oi_notional_usd": 1_000., "gex": 999., "dex": 999.,
        "vex": 999., "cex": 999.,
    }])

    result = calculate_exposures(frame).iloc[0]

    assert result.gex != 999.
    assert result.dex != 999.
    assert result.vex != 999.
    assert result.cex != 999.


def test_spot_gamma_flip_refuses_aggregate_surrogates_without_raw_components() -> None:
    chain = pd.DataFrame([
        {"exchange": "aggregated", "option_type": "C", "strike": 90., "dte": 30., "mark_iv": 50., "underlying_price": 100., "oi_notional_usd": 1e12, "gex": 100.},
        {"exchange": "aggregated", "option_type": "P", "strike": 110., "dte": 30., "mark_iv": 50., "underlying_price": 100., "oi_notional_usd": 1., "gex": -100.},
    ])

    first = gamma_flip_spot(chain)
    second = gamma_flip_spot(chain.assign(oi_notional_usd=[1., 1e12]))

    assert first is second is None
    assert gamma_flip_spot(chain.drop(columns="oi_notional_usd")) == first
