"""Independent Black-76 reference, units and separation from spot contracts."""
import math

import pandas as pd
import pytest

from app.data.aggregator import aggregate_option_chain
from app.data.schemas import add_dte, enrich_usd_notional, enrich_trade_notional
from app.services.gex import calculate_exposures, gamma_flip_spot
from app.services.greeks import black_scholes
from app.services.view_models import screener_delta_enrichment, attach_trade_price_statistics, merge_contract_fields
from app.services.volatility import risk_neutral_crash_probability_30d, volatility_index_calculation
from app.services.market_frames import repair_normalized_price_conventions


def scalar_forward_price(f, k, t, sigma, side):
    n = lambda value: .5 * (1 + math.erf(value / math.sqrt(2)))
    d1 = (math.log(f / k) + .5 * sigma * sigma * t) / (sigma * math.sqrt(t))
    d2 = d1 - sigma * math.sqrt(t)
    return f * n(d1) - k * n(d2) if side == 'C' else k * n(-d2) - f * n(-d1)


def forward_row(side='C'):
    return {'exchange': 'bullish', 'instrument': f'BTC-USDC-20300125-100-{side}',
            'underlying': 'BTC', 'expiry': '2030-01-25T08:00:00Z', 'strike': 100.,
            'strike_model': 101., 'forward_price': 111.1, 'forward_price_native': 110.,
            'quote_usd_rate': 1.01, 'quote_currency': 'USDC', 'underlying_price': 100., 'option_type': side,
            'dte': 30., 'mark_iv': 50., 'bid': 8., 'ask': 10., 'mark': 9., 'last': None,
            'contract_multiplier': 1., 'open_interest': 2., 'volume_24h': 3.,
            'timestamp': pd.Timestamp('2030-01-01T08:00:00Z'), 'pricing_basis': 'FORWARD_PREMIUM'}


@pytest.mark.parametrize('side', ['C', 'P'])
def test_forward_price_and_derivatives_match_independent_scalar(side):
    frame = pd.DataFrame([forward_row(side)])
    result = black_scholes(frame, risk_free_rate=.05, carry_rate=.02).iloc[0]
    f, k, t, sigma = 111.1, 101., 30 / 365, .5
    expected = scalar_forward_price(f, k, t, sigma, side)
    assert result.theo == pytest.approx(expected, abs=1e-10)
    for h in [.01, .02]:
        up, down = (scalar_forward_price(f + step, k, t, sigma, side) for step in [h, -h])
        assert result.delta == pytest.approx((up - down) / (2 * h), abs=2e-7)
        assert result.gamma == pytest.approx((up - 2 * expected + down) / h ** 2, abs=2e-7)
    dv = 1e-5
    vega = (scalar_forward_price(f, k, t, sigma + dv, side)
            - scalar_forward_price(f, k, t, sigma - dv, side)) / (2 * dv * 100)
    assert result.vega == pytest.approx(vega, abs=1e-8)
    dt = 1e-5
    theta = (scalar_forward_price(f, k, t - dt, sigma, side)
             - scalar_forward_price(f, k, t + dt, sigma, side)) / (2 * dt * 365)
    assert result.theta == pytest.approx(theta, abs=1e-8)
    assert result.greeks_model == 'BLACK_76_FORWARD_UNDISCOUNTED'
    assert result.greeks_coordinate == 'FORWARD_USD'
    assert result.underlying_price == 100.  # Spot identity/value unmodified.


def test_legacy_model_unchanged_in_mixed_input():
    spot = {**forward_row(), 'exchange': 'other', 'pricing_basis': 'SPOT_PREMIUM'}
    alone = black_scholes(pd.DataFrame([spot]), risk_free_rate=.05, carry_rate=.02).iloc[0]
    mixed = black_scholes(pd.DataFrame([spot, forward_row()]), risk_free_rate=.05, carry_rate=.02).iloc[0]
    for column in ['theo', 'delta', 'gamma', 'vega', 'theta', 'vanna', 'charm', 'vomma']:
        assert mixed[column] == alone[column]
    assert mixed.greeks_model == 'BLACK_SCHOLES_SPOT'


@pytest.mark.parametrize('missing', ['forward_price', 'strike_model'])
def test_forward_model_never_falls_back_to_spot_inputs(missing):
    row = forward_row()
    del row[missing]
    result = black_scholes(pd.DataFrame([row]))
    assert result[['theo', 'delta', 'gamma', 'vega', 'theta']].isna().all().all()


def test_stable_quote_uses_explicit_product_parity_even_without_fx():
    frame = pd.DataFrame([forward_row()])
    converted = enrich_usd_notional(frame, False)
    assert converted.bid_usd.tolist() == pytest.approx([8.])
    assert converted.mark_usd.tolist() == pytest.approx([9.])
    assert converted.open_interest_underlying.tolist() == [2]
    assert converted.oi_notional_usd.tolist() == [200]  # USD spot, NOT dated future.
    frame['quote_usd_rate'] = float('nan')
    missing = enrich_usd_notional(frame, False)
    assert missing[['bid_usd', 'ask_usd', 'mark_usd']].iloc[0].tolist() == [8., 10., 9.]


def test_forward_exposure_is_labelled_and_uses_its_coordinate():
    frame = enrich_usd_notional(pd.DataFrame([forward_row()]), False)
    result = calculate_exposures(frame).iloc[0]
    assert result.gex == pytest.approx(result.gamma * 2 * 111.1 ** 2 * .01)
    assert result.dex == pytest.approx(result.delta * 2 * 111.1)
    assert result.exposure_assumption == 'CALL_POSITIVE_PUT_NEGATIVE_FORWARD_PROXY'


def test_spot_and_forward_premiums_do_not_share_aggregate_cell():
    now = pd.Timestamp('2030-01-01T08:00:00Z')
    spot = {**forward_row(), 'exchange': 'other', 'instrument': 'spot-C', 'pricing_basis': None}
    frame = enrich_usd_notional(pd.DataFrame([spot, forward_row()]), False)
    result = aggregate_option_chain(frame, now=now)
    assert len(result) == 2
    assert set(result.pricing_basis) == {'SPOT_PREMIUM', 'FORWARD_PREMIUM'}
    assert result.instrument.nunique() == 2
    assert set(result.venues) == {'other', 'bullish'}
    forward = result.loc[result.pricing_basis.eq('FORWARD_PREMIUM')].iloc[0]
    raw = calculate_exposures(add_dte(frame.loc[frame.exchange.eq('bullish')], now=now)).iloc[0]
    assert forward.gex == pytest.approx(raw.gex)
    assert forward.gamma == pytest.approx(raw.gamma)
    assert forward.forward_price == 111.1
    assert pd.isna(forward.premium_notional_usd)
    assert forward.forward_value_notional_usd == pytest.approx(9. * 3)
    assert forward.premium_venues == ''
    again = aggregate_option_chain(frame.iloc[::-1], now=now)
    pd.testing.assert_frame_equal(result, again)


def test_forward_flip_is_spot_scenario_with_frozen_native_basis():
    rows = [{**forward_row(side), 'strike': strike, 'strike_model': strike,
             'forward_price': 110., 'quote_usd_rate': 1., 'open_interest': 1., 'dte': 90.}
            for side, strike in [('C', 100.), ('P', 120.)]]
    frame = enrich_usd_notional(pd.DataFrame(rows), False)
    expected = math.sqrt(100 * 120) * math.exp(-.5 * .5 ** 2 * 90 / 365) / 1.1
    assert gamma_flip_spot(frame) == pytest.approx(expected, abs=1e-8)


def test_forward_aggregate_keeps_thalex_and_bullish_settlement_terms_separate():
    now = pd.Timestamp('2030-01-01T08:00:00Z')
    bullish = {**forward_row(), 'quote_currency': 'USDC', 'settlement_currency': 'USDC',
               'settlement_style': 'FUTURES_STYLE_MARGINED_OPTION'}
    thalex = {**bullish, 'exchange': 'thalex', 'instrument': 'BTC-25JAN30-100-C',
              'quote_currency': 'USD', 'settlement_currency': 'USDt', 'open_interest': 7.}
    frame = enrich_usd_notional(pd.DataFrame([bullish, thalex]), False)
    result = aggregate_option_chain(frame, now=now)
    assert len(result) == result.instrument.nunique() == 2
    assert set(result.venues) == {'bullish', 'thalex'}
    assert result.set_index('venues').open_interest.to_dict() == {'bullish': 2., 'thalex': 7.}
    assert result.premium_notional_usd.isna().all()
    print_row = {**bullish, 'expiry': result.iloc[0].expiry, 'price': 9., 'price_usd': 9.,
                 'size': 1., 'price_currency': 'USDC'}
    enriched = attach_trade_price_statistics(result, pd.DataFrame([print_row])).set_index('venues')
    assert enriched.loc['bullish', 'avg'] == 9.
    assert pd.isna(enriched.loc['thalex', 'avg'])
    pd.testing.assert_frame_equal(result, aggregate_option_chain(frame.iloc[::-1], now=now))
    equivalent = {**bullish, 'exchange': 'other', 'instrument': 'equivalent'}
    combined = aggregate_option_chain(enrich_usd_notional(pd.DataFrame([bullish, equivalent]), False), now=now)
    assert len(combined) == 1 and combined.iloc[0].open_interest == 4.


def test_screener_forward_fallback_provenance_and_missing_inputs():
    frame = pd.DataFrame([forward_row(), {**forward_row(), 'forward_price': None}])
    result, coverage = screener_delta_enrichment(frame, mode='RAW')
    assert result.iloc[0].delta == pytest.approx(black_scholes(frame.iloc[:1]).iloc[0].delta)
    assert result.delta_source.tolist() == ['BLACK_76_FORWARD_UNDISCOUNTED', 'UNAVAILABLE']
    assert coverage['modeled'] == 1 and coverage['unavailable'] == 1
    assert coverage['missing_reasons']['missing_or_invalid_forward_price'] == 1


@pytest.mark.parametrize('offset,valid', [(-1, True), (0, True), (1, False), (-121, False)])
def test_forward_trade_fixed_stable_parity_is_not_paid_premium(offset, valid):
    row = {**forward_row(), 'price': 8., 'size': 2., 'price_currency': 'USDC', 'quote_currency': 'USDC',
           'quote_rate_observed_at': pd.Timestamp('2030-01-01T08:00:00Z') + pd.Timedelta(seconds=offset)}
    result = enrich_trade_notional(pd.DataFrame([row])).iloc[0]
    assert pd.isna(result.premium_usd)
    assert result.price_usd == pytest.approx(8.)
    assert result.forward_value_usd == pytest.approx(16.)


def test_forward_chain_value_is_not_upfront_premium():
    result = enrich_usd_notional(pd.DataFrame([forward_row()]), False).iloc[0]
    assert pd.isna(result.premium_notional_usd)
    assert result.forward_value_notional_usd == pytest.approx(9. * 3)
    restored = repair_normalized_price_conventions(pd.DataFrame([result])).iloc[0]
    assert pd.isna(restored.premium_notional_usd)
    assert restored.forward_value_notional_usd == pytest.approx(result.forward_value_notional_usd)


def test_aggregate_print_statistics_do_not_mix_price_bases():
    spot = {**forward_row(), 'pricing_basis': 'SPOT_PREMIUM', 'exchange': 'other'}
    chain = pd.DataFrame([spot, forward_row()]).assign(exchange='aggregated')
    trades = pd.DataFrame([{**spot, 'price': 5., 'price_usd': 5.},
                           {**forward_row(), 'price': 9., 'price_usd': 9.}])
    result = attach_trade_price_statistics(chain, trades)
    assert len(result) == 2
    assert result.avg.tolist() == [5., 9.]


def test_contract_enrichment_keeps_static_basis_not_future_forward():
    chain = pd.DataFrame([forward_row()])
    trade = pd.DataFrame([{'exchange': 'bullish', 'instrument': forward_row()['instrument'],
                           'timestamp': pd.Timestamp('2029-12-01T08:00:00Z')}])
    result = merge_contract_fields(trade, chain)
    assert result.pricing_basis.tolist() == ['FORWARD_PREMIUM']
    assert 'forward_price' not in result and 'quote_usd_rate' not in result


def test_forward_quotes_not_relabelled_as_spot_terminal_probability():
    frame = enrich_usd_notional(pd.DataFrame([forward_row('P')]), False)
    crash = risk_neutral_crash_probability_30d(frame)
    assert crash['probability'] is None
    assert crash['unavailable_reason'] == 'forward_premium_probability_model_not_supported'
    assert crash['excluded_pricing_bases'] == {'FORWARD_PREMIUM': 1}
    vi = volatility_index_calculation(frame)
    assert vi.value is None and vi.reason == 'FORWARD_PREMIUM_VARIANCE_MODEL_NOT_SUPPORTED'


def test_other_venues_risk_results_unchanged_by_ineligible_forward_quotes():
    spot = enrich_usd_notional(pd.DataFrame([{**forward_row('P'), 'pricing_basis': 'SPOT_PREMIUM', 'exchange': 'other'}]), False)
    future = enrich_usd_notional(pd.DataFrame([forward_row('P')]), False)
    mixed = pd.concat([spot, future], ignore_index=True)
    before = risk_neutral_crash_probability_30d(spot)
    after = risk_neutral_crash_probability_30d(mixed)
    assert {key: value for key, value in after.items() if key != 'excluded_pricing_bases'} == before
    assert volatility_index_calculation(mixed) == volatility_index_calculation(spot)
