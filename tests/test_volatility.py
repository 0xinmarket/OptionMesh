import math

import pandas as pd
import pytest
from scipy.stats import norm

from app.services.greeks import black_scholes
from app.services.volatility import atm_iv, historical_atm_iv, iv_distribution_moments, market_risk_summary, put_call_skew_details, put_call_skew_by_expiry, realized_volatility, risk_neutral_crash_probability_30d, sharpe_ratio, term_structure, vix_style_index, volatility_index_calculation, volatility_quant_payload, volatility_risk_metrics, volatility_summary


def _chain(iv: float) -> pd.DataFrame:
    return pd.DataFrame([
        {"strike": 95., "underlying_price": 100., "mark_iv": iv + 5, "expiry": "30AUG24", "dte": 30.},
        {"strike": 100., "underlying_price": 100., "mark_iv": iv, "expiry": "30AUG24", "dte": 30.},
        {"strike": 105., "underlying_price": 100., "mark_iv": iv + 4, "expiry": "27SEP24", "dte": 58.},
    ])


def test_atm_iv_uses_near_money_contracts_not_arbitrary_chain_order() -> None:
    assert 49 < atm_iv(_chain(50)) < 55


def test_atm_and_delta_helpers_copy_only_their_numeric_inputs(monkeypatch) -> None:
    from app.services.volatility import _atm_iv_for_frame, _iv_at_absolute_delta

    chain = pd.DataFrame([
        {"strike": 100, "underlying_price": 100, "mark_iv": 40, "delta": .2, "option_type": "C"},
        {"strike": 100, "underlying_price": 100, "mark_iv": 60, "delta": .3, "option_type": "P"},
    ])
    chain["unused_payload"] = ["a" * 1000, "b" * 1000]
    original = chain.copy(deep=True)
    copied = []
    assign = pd.DataFrame.assign

    def capture(frame, **kwargs):
        copied.append(set(frame.columns))
        return assign(frame, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "assign", capture)
    assert _atm_iv_for_frame(chain) == 50
    assert _atm_iv_for_frame(chain, "C") == 40
    assert _iv_at_absolute_delta(chain) == 50
    assert copied == [{"strike", "underlying_price", "mark_iv"}] * 2
    pd.testing.assert_frame_equal(chain, original)


def test_skew_by_expiry_reuses_25_delta_pairs_and_never_crosses_sources() -> None:
    rows = []
    for source, call_iv, put_iv in [("a", 40, 44), ("b", 30, 40), ("c", 60, 61)]:
        for side, delta, iv in [("C", .25, call_iv), ("P", -.25, put_iv)]:
            rows.append({"exchange": source, "expiry": "E", "dte": 30, "option_type": side, "delta": delta, "mark_iv": iv})
    chain = pd.DataFrame(rows)
    result = put_call_skew_by_expiry(chain)[0]
    assert result["value"] == put_call_skew_details(chain)[0] == 4
    assert result["put_iv"] - result["call_iv"] == result["value"]
    assert result["contributing_pairs"] == 3
    broken = chain.loc[(chain.exchange.eq("a") & chain.option_type.eq("C")) | (chain.exchange.eq("b") & chain.option_type.eq("P"))]
    assert put_call_skew_by_expiry(broken)[0]["value"] is None
    assert put_call_skew_by_expiry(chain.drop(columns="delta"))[0]["method"] == "UNAVAILABLE"


def test_skew_by_expiry_preserves_exact_settlement_and_even_median() -> None:
    rows = [{"exchange": venue, "expiry": expiry, "dte": dte, "option_type": side, "delta": delta, "mark_iv": iv}
            for expiry, dte in [("2026-10-30T08:00:00Z", 29), ("2026-10-30T16:00:00Z", 29.33)]
            for venue, call, put in [("a", 40, 44), ("b", 30, 40)]
            for side, delta, iv in [("C", .25, call), ("P", -.25, put)]]
    output = put_call_skew_by_expiry(pd.DataFrame(rows))
    assert len(output) == 2
    assert output[0]["value"] == output[1]["value"] == 7
    assert output[0]["put_iv"] - output[0]["call_iv"] == 7


def test_iv_rank_requires_252_sessions() -> None:
    history = historical_atm_iv([_chain(20), _chain(30), _chain(40)])
    summary = volatility_summary(_chain(40), history)
    assert summary["iv_rank"] is None
    assert summary["iv_rank_status"] == "WARMING"
    assert summary["iv_rank_sessions"] == 3.
    assert summary["iv_rank_required_sessions"] == 252.


def test_iv_rank_uses_a_full_252_session_window() -> None:
    history = pd.Series(range(1, 253), dtype="float64")

    summary = volatility_summary(_chain(40), history)

    assert summary["iv_rank"] == 100.
    assert summary["iv_percentile"] == 100.
    assert summary["iv_rank_status"] == "AVAILABLE"


def test_iv_rank_reports_a_constant_window_as_undefined() -> None:
    summary = volatility_summary(_chain(40), pd.Series([40.0] * 252))

    assert summary["iv_rank"] is None
    assert summary["iv_rank_status"] == "UNAVAILABLE_CONSTANT_WINDOW"


def test_term_structure_and_realized_volatility_are_well_formed() -> None:
    assert len(term_structure(_chain(40))) == 2
    values = realized_volatility(pd.Series([100., 101., 100., 102., 103.]), periods=2)
    assert values.dropna().gt(0).all()


def test_term_structure_uses_atm_not_all_strike_median() -> None:
    chain = pd.DataFrame([
        {"expiry": "A", "dte": 20., "strike": 90., "underlying_price": 100., "mark_iv": 90.},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 40., "option_type": "C"},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 42., "option_type": "P"},
    ])
    assert term_structure(chain).iloc[0].mark_iv == 41.


def test_volatility_quant_payload_documents_backend_methodology_and_moments() -> None:
    chain = pd.DataFrame([
        {"expiry": "A", "dte": 20., "strike": 90., "underlying_price": 100., "mark_iv": 30.},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 42.},
        {"expiry": "A", "dte": 20., "strike": 110., "underlying_price": 100., "mark_iv": 60.},
        {"expiry": "B", "dte": 45., "strike": 100., "underlying_price": 100., "mark_iv": 50.},
    ])

    payload = volatility_quant_payload(chain)
    moments = iv_distribution_moments(chain).iloc[0]

    assert payload["schema_version"] == 1
    assert payload["methodology"]["year_basis_days"] == 365
    assert payload["methodology"]["atm"] == "minimum_abs_log_moneyness_per_expiry_with_median_ties"
    assert payload["methodology"]["term_structure"]["call_iv"] == "minimum_abs_log_moneyness_per_expiry_with_median_ties_for_calls"
    assert payload["methodology"]["variance_risk_premium_unit"] == "decimal_variance"
    assert payload["variance_risk_premium_unit"] == "decimal_variance"
    assert payload["term_structure"] == [
        {"expiry": "A", "dte": 20.0, "iv": 41.0, "call_iv": None, "put_iv": None},
        {"expiry": "B", "dte": 45.0, "iv": 50.0, "call_iv": None, "put_iv": None},
    ]
    expected_forward = (((50.0 / 100.0) ** 2 * (45.0 / 365.0)) - ((41.0 / 100.0) ** 2 * (20.0 / 365.0))) / ((45.0 - 20.0) / 365.0)
    assert len(payload["forward_variance"]) == 1
    assert payload["forward_variance"][0]["near_expiry"] == "A"
    assert payload["forward_variance"][0]["far_expiry"] == "B"
    assert payload["forward_variance"][0]["unit"] == "decimal_variance_annualized"
    assert payload["forward_variance"][0]["reason"] is None
    assert math.isclose(payload["forward_variance"][0]["value"], expected_forward)
    assert payload["forward_variance_unit"] == "decimal_variance_annualized"
    assert payload["crash_probability"]["probability"] is None
    assert payload["crash_probability"]["methodology_version"] == "RN_CRASH_PROBABILITY_30D_V1"
    assert payload["unavailable_metrics"] == {
        "crash_probability": "invalid_or_missing_inputs",
    }
    assert len(payload["iv_distribution_moments"]) == 1
    assert payload["iv_distribution_moments"][0]["expiry"] == "A"
    assert math.isclose(payload["iv_distribution_moments"][0]["skew"], moments["skew"])
    assert math.isclose(payload["iv_distribution_moments"][0]["excess_kurtosis"], moments["excess_kurtosis"])
    payload["methodology"]["dte"]["fallback_expiry_time"] = "mutated"
    assert volatility_quant_payload(chain)["methodology"]["dte"]["fallback_expiry_time"] == "08:00:00Z"


def _put_chain(
    vols: tuple[float, ...] = (50.0, 50.0),
    dtes: tuple[float, ...] = (20.0, 40.0),
    strikes: tuple[float, ...] = tuple(float(value) for value in range(60, 131, 2)),
    risk_free_rate: float = 0.0,
    carry_rate: float = 0.0,
) -> pd.DataFrame:
    rows = []
    for dte, iv in zip(dtes, vols, strict=True):
        maturity = dte / 365.0
        sigma = iv / 100.0
        for strike in strikes:
            root_t = math.sqrt(maturity)
            d1 = (
                math.log(100.0 / strike)
                + (risk_free_rate - carry_rate + 0.5 * sigma**2) * maturity
            ) / (sigma * root_t)
            d2 = d1 - sigma * root_t
            price = (
                strike * math.exp(-risk_free_rate * maturity) * norm.cdf(-d2)
                - 100.0 * math.exp(-carry_rate * maturity) * norm.cdf(-d1)
            )
            rows.append({
                "underlying": "BTC",
                "exchange": "test",
                "expiry": f"E{int(dte)}",
                "dte": dte,
                "strike": strike,
                "underlying_price": 100.0,
                "option_type": "P",
                "bid_usd": max(float(price) * 0.999, 0.0),
                "ask_usd": float(price) * 1.001 + 1e-12,
            })
    return pd.DataFrame(rows)


def test_crash_uses_common_snapshot_clock_and_preserves_settlement_identity() -> None:
    chain = _put_chain()
    as_of = pd.Timestamp("2026-09-01T08:00:00Z")
    chain["expiry"] = chain["dte"].map({20.: "2026-09-21", 40.: "2026-10-11"})
    chain.loc[chain.groupby("expiry").tail(1).index, "dte"] += 2 / 86400
    result = risk_neutral_crash_probability_30d(chain, as_of=as_of)
    assert result["probability"] is not None
    assert [row["dte"] for row in result["expirations"]] == [20., 40.]
    from app.services.volatility import volatility_maturity_frame
    chain["source_expiry"] = chain["expiry"]
    chain.loc[0, "source_expiry"] = "2026-09-21T00:00:00Z"
    adjusted = volatility_maturity_frame(chain, as_of)
    assert adjusted.loc[0, "expiry"] != adjusted.loc[1, "expiry"]
    assert adjusted.loc[0, "dte"] == pytest.approx(20 - 8 / 24)


def test_crash_unverifiable_maturities_have_their_own_diagnostic() -> None:
    chain = _put_chain()
    chain.loc[chain.groupby("expiry").tail(1).index, "dte"] += 2 / 86400
    assert risk_neutral_crash_probability_30d(chain)["unavailable_reason"] == "inconsistent_expiry_maturities"


def test_crash_probability_matches_black_scholes_and_is_order_stable() -> None:
    rate, carry, sigma = 0.03, 0.01, 0.50
    chain = _put_chain(risk_free_rate=rate, carry_rate=carry)
    result = risk_neutral_crash_probability_30d(chain, rate, carry, symbol="BTC")
    reversed_result = risk_neutral_crash_probability_30d(chain.iloc[::-1], rate, carry, symbol="BTC")
    maturity = 30.0 / 365.0
    expected = norm.cdf((math.log(0.9) - (rate - carry - 0.5 * sigma**2) * maturity) / (sigma * math.sqrt(maturity)))

    assert result["unavailable_reason"] is None
    assert result["probability"] == pytest.approx(expected, abs=0.004)
    assert result["probability"] == pytest.approx(reversed_result["probability"], abs=1e-12)
    assert 0.0 <= result["probability"] <= 1.0
    assert result["threshold_return"] == -0.10
    assert result["measure"] == "risk_neutral"
    assert result["methodology_version"] == "RN_CRASH_PROBABILITY_30D_V1"
    assert result["expirations"] == [{"expiry": "E20", "dte": 20.0}, {"expiry": "E40", "dte": 40.0}]
    assert result["venues"] == ["test"]
    assert result["coverage"]["barrier"] == 90.0
    assert result["coverage"]["strike_max"] < 100.0 * math.exp((rate - carry) * 20.0 / 365.0)


def test_volatility_quant_payload_exposes_validated_crash_probability() -> None:
    payload = volatility_quant_payload(_put_chain())

    assert payload["crash_probability"]["probability"] is not None
    assert payload["crash_probability"]["threshold_return"] == -0.10
    assert payload["crash_probability"]["measure"] == "risk_neutral"
    assert "crash_probability" not in payload["unavailable_metrics"]


def test_crash_probability_interpolates_total_variance() -> None:
    chain = _put_chain(vols=(40.0, 60.0))
    result = risk_neutral_crash_probability_30d(chain)
    near_t, target_t, far_t = 20 / 365, 30 / 365, 40 / 365
    weight = (target_t - near_t) / (far_t - near_t)
    sigma = math.sqrt(((0.4**2 * near_t) * (1 - weight) + (0.6**2 * far_t) * weight) / target_t)
    expected = norm.cdf((math.log(0.9) + 0.5 * sigma**2 * target_t) / (sigma * math.sqrt(target_t)))

    assert result["probability"] == pytest.approx(expected, abs=0.004)


def test_crash_skips_invalid_nearest_cohort_without_extrapolation():
    good = _put_chain(dtes=(20., 40.))
    bad = _put_chain(vols=(50.,), dtes=(29.,)).assign(bid_usd=float("nan"))
    result = risk_neutral_crash_probability_30d(pd.concat([good, bad], ignore_index=True))
    assert result["probability"] == pytest.approx(risk_neutral_crash_probability_30d(good)["probability"])
    assert [term["dte"] for term in result["expirations"]] == [20., 40.]
    assert result["rejected_maturity_pairs"]


def test_crash_probability_uses_an_exact_30_day_expiry_without_extrapolation() -> None:
    result = risk_neutral_crash_probability_30d(_put_chain(vols=(50.0,), dtes=(30.0,)))
    maturity, sigma = 30 / 365, 0.5
    expected = norm.cdf((math.log(0.9) + 0.5 * sigma**2 * maturity) / (sigma * math.sqrt(maturity)))

    assert result["probability"] == pytest.approx(expected, abs=0.004)
    assert result["expirations"] == [{"expiry": "E30", "dte": 30.0}]


@pytest.mark.parametrize("volatility", [20.0, 150.0])
def test_crash_probability_remains_a_probability_at_extreme_volatility(volatility: float) -> None:
    strikes = tuple(float(value) for value in range(80, 111, 2))
    result = risk_neutral_crash_probability_30d(_put_chain(vols=(volatility, volatility), strikes=strikes))
    assert result["unavailable_reason"] is None
    assert 0.0 <= result["probability"] <= 1.0


def test_crash_probability_rejects_incomplete_smile_and_static_arbitrage() -> None:
    incomplete = _put_chain(strikes=(88.0, 89.0, 90.0, 91.0, 92.0))
    incomplete_result = risk_neutral_crash_probability_30d(incomplete)
    assert incomplete_result["probability"] is None
    assert incomplete_result["unavailable_reason"] == "insufficient_strike_coverage"

    arbitrage = _put_chain(strikes=(80.0, 85.0, 88.0, 90.0, 92.0, 95.0, 100.0))
    mask = arbitrage["strike"].eq(92.0)
    arbitrage.loc[mask, "bid_usd"] = 20.0
    arbitrage.loc[mask, "ask_usd"] = 20.0001
    arbitrage_result = risk_neutral_crash_probability_30d(arbitrage)
    assert arbitrage_result["probability"] is None
    assert arbitrage_result["unavailable_reason"] == "arbitrage_free_put_fit_unavailable"

    strikes = tuple(float(value) for value in range(80, 100, 2))
    calendar_arbitrage = risk_neutral_crash_probability_30d(_put_chain(vols=(80.0, 20.0), strikes=strikes))
    assert calendar_arbitrage["probability"] is None
    assert calendar_arbitrage["unavailable_reason"] == "calendar_variance_arbitrage"


def test_crash_probability_requires_usd_normalized_quotes() -> None:
    native_quotes = _put_chain().rename(columns={"bid_usd": "bid", "ask_usd": "ask"})
    result = risk_neutral_crash_probability_30d(native_quotes)
    assert result["probability"] is None
    assert result["unavailable_reason"] == "usd_put_quotes_required"


def test_crash_keeps_valid_venue_quotes_without_replacing_missing_prices() -> None:
    chain = _put_chain()
    missing = chain.assign(exchange="missing", bid_usd=float("nan"), ask_usd=float("nan"))
    expected = risk_neutral_crash_probability_30d(chain)
    result = risk_neutral_crash_probability_30d(pd.concat([chain, missing], ignore_index=True))
    assert result["probability"] == pytest.approx(expected["probability"])
    assert result["coverage"]["rejected_quote_count"] == len(missing)
    assert risk_neutral_crash_probability_30d(missing)["unavailable_reason"] == "invalid_put_quotes"


def test_crash_probability_never_extrapolates_maturity_or_strike() -> None:
    maturity_result = risk_neutral_crash_probability_30d(_put_chain(dtes=(10.0, 20.0)))
    assert maturity_result["unavailable_reason"] == "target_maturity_not_bracketed"

    near = _put_chain(strikes=(60.0, 65.0, 70.0, 75.0, 80.0, 85.0)).loc[lambda rows: rows["dte"].eq(20.0)]
    far = _put_chain(strikes=(95.0, 96.0, 97.0, 98.0, 99.0)).loc[lambda rows: rows["dte"].eq(40.0)]
    strike_result = risk_neutral_crash_probability_30d(pd.concat([near, far], ignore_index=True))
    assert strike_result["probability"] is None
    assert strike_result["unavailable_reason"] == "barrier_not_covered_without_strike_extrapolation"


def test_volatility_quant_payload_forward_variance_reports_negative_arbitrage_without_clamping() -> None:
    chain = pd.DataFrame([
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 80.},
        {"expiry": "B", "dte": 45., "strike": 100., "underlying_price": 100., "mark_iv": 20.},
    ])

    payload = volatility_quant_payload(chain)

    assert payload["forward_variance"] == [{
        "near_expiry": "A",
        "far_expiry": "B",
        "near_dte": 20.0,
        "far_dte": 45.0,
        "dte": 45.0,
        "value": None,
        "unit": "decimal_variance_annualized",
        "reason": "non_positive_forward_variance",
    }]


def test_term_structure_exposes_backend_call_and_put_iv_without_overwriting_atm() -> None:
    chain = pd.DataFrame([
        {"expiry": "A", "dte": 20., "strike": 90., "underlying_price": 100., "mark_iv": 80., "option_type": "C"},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 40., "option_type": "C"},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 42., "option_type": "P"},
        {"expiry": "A", "dte": 20., "strike": 110., "underlying_price": 100., "mark_iv": 90., "option_type": "P"},
    ])

    payload = volatility_quant_payload(chain)

    assert payload["term_structure"] == [
        {"expiry": "A", "dte": 20.0, "iv": 41.0, "call_iv": 40.0, "put_iv": 42.0},
    ]


def test_volatility_quant_payload_rejects_aberrant_iv_percent_values() -> None:
    chain = pd.DataFrame([
        {"expiry": "A", "dte": 20., "strike": 95., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 105., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 110., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 500.},
        {"expiry": "B", "dte": 45., "strike": 100., "underlying_price": 100., "mark_iv": 600.},
        {"expiry": "C", "dte": 60., "strike": 100., "underlying_price": 100., "mark_iv": 55.},
    ])

    payload = volatility_quant_payload(chain)

    assert payload["term_structure"] == [
        {"expiry": "A", "dte": 20.0, "iv": 40.0, "call_iv": None, "put_iv": None},
        {"expiry": "C", "dte": 60.0, "iv": 55.0, "call_iv": None, "put_iv": None},
    ]
    assert payload["iv_distribution_moments"][0]["observation_count"] == 4
    assert payload["iv_distribution_moments"][0]["mean_iv"] == 40.0
    assert payload["forward_variance"][0]["near_expiry"] == "A"
    assert payload["forward_variance"][0]["far_expiry"] == "C"


def test_volatility_quant_payload_omits_missing_expiry_and_serializes_moments_json_safe() -> None:
    chain = pd.DataFrame([
        {"expiry": None, "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 44.},
        {"expiry": float("nan"), "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 45.},
        {"expiry": "A", "dte": 20., "strike": 95., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 100., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 105., "underlying_price": 100., "mark_iv": 40.},
        {"expiry": "A", "dte": 20., "strike": 110., "underlying_price": 100., "mark_iv": 40.},
    ])

    payload = volatility_quant_payload(chain)

    assert payload["term_structure"] == [
        {"expiry": "A", "dte": 20.0, "iv": 40.0, "call_iv": None, "put_iv": None},
    ]
    assert payload["iv_distribution_moments"] == [
        {
            "expiry": "A",
            "dte": 20.0,
            "observation_count": 4,
            "mean_iv": 40.0,
            "std_iv": 0.0,
            "skew": None,
            "excess_kurtosis": None,
        },
    ]


def test_realized_volatility_infers_hourly_crypto_annualization() -> None:
    index = pd.date_range("2026-01-01", periods=6, freq="h", tz="UTC")
    prices = pd.Series([100., 101., 100., 102., 101., 103.], index=index)
    inferred = realized_volatility(prices, periods=3).dropna().iloc[-1]
    explicit = realized_volatility(prices, periods=3, periods_per_year=365 * 24).dropna().iloc[-1]
    assert math.isclose(inferred, explicit)


def test_sharpe_ratio_uses_excess_return_and_sample_volatility() -> None:
    returns = pd.Series([.01, .02, -.01, .03])
    expected = returns.mean() / returns.std(ddof=1) * math.sqrt(365)
    assert math.isclose(sharpe_ratio(returns), expected)


def test_vix_style_index_recovers_flat_implied_volatility() -> None:
    rows = []
    for dte in (20., 40.):
        for strike in range(50, 151, 5):
            for option_type in ("C", "P"):
                priced = black_scholes(pd.DataFrame([{"underlying_price": 100., "strike": float(strike), "dte": dte, "mark_iv": 50., "option_type": option_type}])).iloc[0]
                mid = float(priced.theo)
                rows.append({"expiry": f"E{int(dte)}", "dte": dte, "strike": float(strike), "option_type": option_type, "bid_usd": max(mid * .995, 1e-8), "ask_usd": mid * 1.005})
    result = vix_style_index(pd.DataFrame(rows))
    assert 48. < result < 52.


def test_vi30_accepts_full_call_put_labels_and_exposes_term_diagnostics() -> None:
    rows = []
    for dte in (20., 40.):
        for strike in range(50, 151, 5):
            for option_type in ("call", "put"):
                priced = black_scholes(pd.DataFrame([{"underlying_price": 100., "strike": float(strike), "dte": dte, "mark_iv": 50., "option_type": option_type[0].upper()}])).iloc[0]
                mid = float(priced.theo)
                rows.append({"underlying": "BTC", "exchange": "test", "expiry": f"E{int(dte)}", "dte": dte, "strike": float(strike), "option_type": option_type, "bid_usd": max(mid * .995, 1e-8), "ask_usd": mid * 1.005})
    result = volatility_index_calculation(pd.DataFrame(rows), symbol="BTC")
    assert result.value is not None and 48. < result.value < 52.
    assert result.near_term is not None and result.near_term.strike_count > 10
    assert result.next_term is not None and result.next_term.venues == ("test",)


def test_vi30_never_extrapolates_outside_available_maturities() -> None:
    rows = []
    for strike in range(70, 131, 5):
        for option_type in ("C", "P"):
            priced = black_scholes(pd.DataFrame([{"underlying_price": 100., "strike": float(strike), "dte": 10., "mark_iv": 45., "option_type": option_type}])).iloc[0]
            mid = float(priced.theo)
            rows.append({"underlying": "BTC", "expiry": "E10", "dte": 10., "strike": float(strike), "option_type": option_type, "bid_usd": max(mid * .99, 1e-8), "ask_usd": mid * 1.01})
    result = volatility_index_calculation(pd.DataFrame(rows), target_days=30, symbol="BTC")
    assert result.value is None
    assert result.reason == "TARGET_NOT_BRACKETED"


def test_volatility_risk_metrics_keep_units_explicit() -> None:
    result = volatility_risk_metrics(60., 40.)
    assert result["drift_vol_points"] == 20.
    assert math.isclose(result["variance_risk_premium"], .2)


def test_market_risk_summary_uses_utc_daily_closes() -> None:
    timestamps = pd.date_range("2026-01-01T23:00:00Z", periods=31, freq="D")
    history = pd.DataFrame({"timestamp": timestamps, "spot": [100.0 + index + (-1) ** index for index in range(31)]})
    result = market_risk_summary(history)
    assert result["daily_observations"] == 31.
    assert math.isfinite(result["realized_vol_30d"])
    assert math.isfinite(result["sharpe_annualized"])
    assert result["realized_vol_status"] == "AVAILABLE"


def test_market_risk_snapshot_cutoff_excludes_open_days_and_future_prices() -> None:
    history = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01T00:00:00Z", periods=34, freq="D"),
        "spot": [100.0 + index + (-1) ** index for index in range(34)],
    })
    expected = market_risk_summary(history.iloc[:31])
    history.loc[31:, "spot"] = 1_000_000.0
    actual = market_risk_summary(history, as_of="2026-02-01T12:00:00Z")
    assert actual["realized_vol_30d"] == pytest.approx(expected["realized_vol_30d"])
    assert actual["sharpe_annualized"] == pytest.approx(expected["sharpe_annualized"])
    assert math.isnan(float(market_risk_summary(history.drop(index=15), as_of="2026-02-01T12:00:00Z")["realized_vol_30d"]))
    assert market_risk_summary(history.iloc[:31], as_of="2026-02-03T12:00:00Z")["realized_vol_status"] == "STALE_PRICE_HISTORY"


def test_crash_probability_ignores_invalid_quotes_outside_selected_expiries() -> None:
    chain = _put_chain()
    irrelevant = chain.iloc[[0]].assign(expiry="E100", dte=100.0, bid_usd=float("nan"))
    expected = risk_neutral_crash_probability_30d(chain)
    result = risk_neutral_crash_probability_30d(pd.concat([chain, irrelevant], ignore_index=True))
    assert result["probability"] == pytest.approx(expected["probability"])


def test_market_risk_summary_rejects_short_or_gapped_history() -> None:
    short = pd.DataFrame({
        "timestamp": pd.to_datetime(["2026-01-01T23:00:00Z", "2026-01-02T23:00:00Z", "2026-01-03T23:00:00Z"]),
        "spot": [100.0, 101.0, 99.0],
    })
    gapped_timestamps = list(pd.date_range("2026-01-01", periods=15, freq="D", tz="UTC")) + list(pd.date_range("2026-02-01", periods=16, freq="D", tz="UTC"))
    gapped = pd.DataFrame({"timestamp": gapped_timestamps, "spot": [100.0 + index for index in range(31)]})
    assert math.isnan(float(market_risk_summary(short)["realized_vol_30d"]))
    result = market_risk_summary(gapped)
    assert math.isnan(float(result["realized_vol_30d"]))
    assert result["realized_vol_status"] == "INSUFFICIENT_CALENDAR_COVERAGE"


def test_put_call_skew_interpolates_matched_25_delta_within_each_venue() -> None:
    chain = pd.DataFrame([
        {"exchange": "a", "expiry": "E30", "dte": 30.0, "option_type": "C", "delta": 0.20, "mark_iv": 40.0},
        {"exchange": "a", "expiry": "E30", "dte": 30.0, "option_type": "C", "delta": 0.30, "mark_iv": 42.0},
        {"exchange": "a", "expiry": "E30", "dte": 30.0, "option_type": "P", "delta": -0.20, "mark_iv": 48.0},
        {"exchange": "a", "expiry": "E30", "dte": 30.0, "option_type": "P", "delta": -0.30, "mark_iv": 50.0},
    ])
    value, method = put_call_skew_details(chain)
    assert math.isclose(value, 8.0)
    assert method == "INTERPOLATED_25_DELTA"


def test_put_call_skew_never_compares_unmatched_fallback_strikes() -> None:
    chain = pd.DataFrame([
        {"exchange": "a", "expiry": "E30", "dte": 30.0, "option_type": "C", "strike": 110.0, "underlying_price": 100.0, "mark_iv": 40.0},
        {"exchange": "a", "expiry": "E30", "dte": 30.0, "option_type": "P", "strike": 90.0, "underlying_price": 100.0, "mark_iv": 60.0},
    ])
    value, method = put_call_skew_details(chain)
    assert math.isnan(value)
    assert method == "UNAVAILABLE"


def test_volatility_index_is_invariant_to_multivenue_row_order() -> None:
    rows = []
    for dte in (20.0, 40.0):
        for strike in range(70, 131, 5):
            for option_type in ("C", "P"):
                priced = black_scholes(pd.DataFrame([{"underlying_price": 100.0, "strike": float(strike), "dte": dte, "mark_iv": 50.0, "option_type": option_type}])).iloc[0]
                for venue, spread in (("a", 0.01), ("b", 0.02)):
                    rows.append({"exchange": venue, "underlying": "BTC", "expiry": f"E{int(dte)}", "dte": dte, "strike": float(strike), "option_type": option_type, "bid_usd": max(float(priced.theo) * (1 - spread), 1e-8), "ask_usd": float(priced.theo) * (1 + spread)})
    frame = pd.DataFrame(rows)
    forward = volatility_index_calculation(frame, symbol="BTC").value
    reverse = volatility_index_calculation(frame.iloc[::-1], symbol="BTC").value
    assert forward is not None and reverse is not None
    assert math.isclose(forward, reverse, rel_tol=0.0, abs_tol=1e-12)
@pytest.mark.parametrize("deltas,method,used", [([.25],"EXACT_25_DELTA",[.25]),
    ([.2,.3],"INTERPOLATED_25_DELTA",[.2,.3]), ([.2],"APPROXIMATE_25_DELTA",[.2])])
def test_skew_reports_actual_delta_selection_without_changing_values(deltas,method,used):
    chain = pd.DataFrame([{"exchange":"test","expiry":"E","dte":30.,"option_type":side,
                           "delta":delta*sign,"mark_iv":iv} for side,sign,iv in [("C",1,40.),("P",-1,44.)] for delta in deltas])
    value, actual = put_call_skew_details(chain)
    assert value == 4. and actual == method
    row = put_call_skew_by_expiry(chain)[0]
    assert row["value"] == 4. and row["method"] == method
    for side in ("call","put"):
        selection = row["selection_details"][0][side]
        assert selection["abs_deltas"] == used and selection["target_abs_delta"] == .25

