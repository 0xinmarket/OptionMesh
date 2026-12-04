"""Independent regression counterexamples from the quantitative audit.

Deterministic counterexamples from the audits. Expected prices/statistics use
stdlib scalar arithmetic, never the production helper under test.
"""
import math
import statistics

import pandas as pd
import pytest

from app.data.aggregator import aggregate_option_chain
from app.data.schemas import add_dte, canonicalize_observations, deduplicate_trade_events, enrich_trade_notional, enrich_usd_notional, positive_or_one
from app.services.gex import gamma_flip_spot
from app.services.market_frames import repair_catalog_underlyings
from app.services.volatility import _single_term_diagnostics, risk_neutral_crash_probability_30d
from app.services.volatility_history import rolling_statistics
from app.services.volatility_index import build_volatility_index_response
from app.services.market_models import MarketSnapshot

NOW = pd.Timestamp('2026-10-02T08:00:00Z')


def row(venue='deribit', **values):
    result = dict(exchange=venue, instrument=f'{venue}-contract', underlying='BTC',
                  expiry='2026-11-01', strike=100., option_type='C', bid=5., ask=7.,
                  mark=6., last=6., mark_iv=50., open_interest=2., volume_24h=3.,
                  contract_multiplier=1., underlying_price=100., timestamp=NOW,
                  settlement_currency='USD', price_currency='USD', dte=30.)
    result.update(values)
    return result


def aggregate(rows):
    return aggregate_option_chain(enrich_usd_notional(pd.DataFrame(rows), False), now=NOW)


def scalar_price(spot, strike, days, sigma, side):
    t = days / 365
    a = (math.log(spot / strike) + sigma * sigma * t / 2) / (sigma * math.sqrt(t))
    b = a - sigma * math.sqrt(t)
    cdf = lambda x: math.erfc(-x / math.sqrt(2)) / 2
    return spot * cdf(a) - strike * cdf(b) if side == 'C' else strike * cdf(-b) - spot * cdf(-a)


def scalar_gamma_root(frame, low, high):
    contracts = frame.to_dict('records')
    def signed_gamma(spot):
        terms = []
        for contract in contracts:
            t, sigma = contract['dte'] / 365, contract['mark_iv'] / 100
            d1 = (math.log(spot / contract['strike']) + sigma * sigma * t / 2) / (sigma * math.sqrt(t))
            terms.append((1 if contract['option_type'] == 'C' else -1,
                          -.5 * d1 * d1 - math.log(spot * sigma * math.sqrt(t)) + math.log(contract['open_interest'])))
        peak = max(value for _, value in terms)
        return sum(sign * math.exp(value - peak) for sign, value in terms)
    sign = signed_gamma(low) > 0
    assert sign != (signed_gamma(high) > 0)
    for _ in range(60):
        middle = (low + high) / 2
        if (signed_gamma(middle) > 0) == sign:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def strip(days=30., spot=100., sigma=.5, strikes=(65, 75, 85, 90, 95, 100, 105, 115, 130)):
    return pd.DataFrame([row(expiry='2026-11-01', strike=k, dte=days, underlying_price=spot,
                             option_type=side, bid_usd=scalar_price(spot, k, days, sigma, side) * .999,
                             ask_usd=scalar_price(spot, k, days, sigma, side) * 1.001)
                         for k in strikes for side in ('C', 'P')])


def test_a01_mark_contributors_exclude_rejected_zero():
    result = aggregate([row('a', mark=0.), row('b', mark=8.)]).iloc[0]
    assert result.mark == 8.
    assert result.mark_venues == 'b'


def test_a02_unknown_multiplier_never_invents_underlying_units():
    result = enrich_usd_notional(pd.DataFrame([row(contract_multiplier=float('nan'))]), False).iloc[0]
    assert pd.isna(result.open_interest_underlying)
    assert pd.isna(result.oi_notional_usd)
    assert pd.isna(result.volume_underlying)


@pytest.mark.parametrize('value', [None, -1., float('inf')])
def test_a02_multiplier_normalization_requires_finite_positive_evidence(value):
    assert pd.isna(positive_or_one(value))


def test_a03_nonfinite_quote_cannot_win_best_bid():
    result = aggregate([row('a', bid=float('inf')), row('b', bid=4.)]).iloc[0]
    assert result.bid == 4.
    assert result.bid_venue == 'b'


def test_a01_a03_values_and_contributors_share_the_finite_field_mask():
    result = aggregate([row('a', mark_iv=0., open_interest=-2., gamma=float('inf'), theta=-2.),
                        row('b', mark_iv=60., open_interest=0., gamma=0., theta=0.)]).iloc[0]
    assert result.mark_iv == 60.
    assert result.mark_iv_venues == 'b'
    assert result.open_interest == 0.
    assert result.oi_venues == 'b'
    assert result.gamma == 0.
    assert result.theta == -1.


@pytest.mark.parametrize('field', ['underlying', 'expiry'])
def test_a04_missing_identity_never_becomes_none_contract(field):
    assert aggregate([row(**{field: None})]).empty


def test_a05_revision_selection_is_temporal_not_arrival_order():
    trades = pd.DataFrame([dict(exchange='deribit', instrument='BTC-1-C', trade_id='1',
                               timestamp=NOW + pd.Timedelta(seconds=seconds), price=price, size=1., side='BUY')
                           for seconds, price in [(0, 5.), (1, 7.)]])
    forward = deduplicate_trade_events(trades)
    reverse = deduplicate_trade_events(trades.iloc[::-1])
    assert forward.iloc[0].price == reverse.iloc[0].price == 7.


def test_a05_equal_clock_conflicting_revisions_are_order_invariant():
    trades = pd.DataFrame([dict(exchange='deribit', instrument='BTC-1-C', trade_id='1',
                               timestamp=NOW, price=price, size=1., side='BUY')
                           for price in (5., 7.)])
    first = deduplicate_trade_events(trades)
    second = deduplicate_trade_events(trades.iloc[::-1])
    assert len(first) == len(second) == 1
    assert first.iloc[0].price == second.iloc[0].price


def test_a06_duplicate_stale_row_is_not_freshness_exclusion():
    stale = row(timestamp=NOW - pd.Timedelta(seconds=601))
    result = aggregate([stale, stale]).iloc[0]
    assert result.aggregate_is_stale
    assert not result.stale_aggregation_excluded


def test_a07_oi_subtotal_does_not_mix_unknown_native_and_underlying_units():
    from app.api import _oi_ticker_summaries
    frame = pd.DataFrame([row('a', open_interest=2., open_interest_underlying=20.),
                          row('b', option_type='P', open_interest=4., open_interest_underlying=float('nan'))])
    section = _oi_ticker_summaries(frame)[0]['all']
    assert section['oi'] == 20.
    assert section['oi_available_contracts'] == 1
    assert section['oi_contracts'] == 2
    assert section['oi_unit'] == 'UNDERLYING'


def test_a07_volume_subtotal_preserves_unknown_units_and_factual_zero():
    from app.api import _oi_ticker_summaries
    frame = pd.DataFrame([row('a', open_interest_underlying=0., volume_underlying=0.),
                          row('b', option_type='P', open_interest_underlying=float('nan'), volume_underlying=float('nan'))])
    section = _oi_ticker_summaries(frame)[0]['all']
    assert section['oi'] == section['volume'] == 0.
    assert section['volume_available_contracts'] == 1
    assert section['volume_contracts'] == 2


def test_a07_oi_comparison_keeps_partial_facts_without_filling_unknown_units(monkeypatch):
    from app import api
    calls = []
    monkeypatch.setattr(api, 'load_option_metric_history', lambda *args, **kwargs: calls.append(kwargs) or pd.DataFrame())
    frame = pd.DataFrame([row(option_type=side, volume_underlying=known,
                              instrument=f'contract-{index}', volume_24h=100.)
                          for index, (side, known) in enumerate([('C', 2.), ('P', 3.), ('C', float('nan'))])])
    result = api._attach_oi_volume_averages(frame, mode='RAW', active_venues=['deribit'])
    assert len(calls) == 1  # Only a prior snapshot with the same exclusion signature may match.
    assert result.average_volume_state.eq('WARMING').all()
    assert result.reference_volume_ticker.isna().all()
    assert result.reference_reason.str.contains('2/3 contracts').all()
    assert pd.isna(result.iloc[-1].volume_underlying)


def test_a07_oi_coverage_unknown_quantity_is_not_zero():
    from app.api import _oi_source_coverage
    frame = pd.DataFrame([row(open_interest_underlying=float('nan'))])
    result = _oi_source_coverage(frame, ['deribit'])[0]
    assert result['oi_available'] == 0
    assert result['oi_fresh_underlying'] is None
    assert result['oi_retained_underlying'] is None


def test_a07_aggregated_underlying_coverage_excludes_unknown_multiplier():
    from app.services.option_history import option_metric_row
    frame = aggregate([row('a', contract_multiplier=10.), row('b', contract_multiplier=float('nan'))])
    assert frame.iloc[0].open_interest_underlying == 20.
    assert pd.isna(frame.iloc[0].open_interest)  # Native units are not comparable.
    assert frame.iloc[0].oi_venues == ''
    assert frame.iloc[0].active_venues == 'a, b'
    assert frame.iloc[0].oi_underlying_venues == 'a'
    history = option_metric_row('BTC', frame, {}, NOW.isoformat()).iloc[0]
    assert history.oi_observed_cells == 1
    assert history.oi_expected_cells == 2
    assert history.oi_coverage_ratio == .5


@pytest.mark.parametrize('spot_at', [None, NOW + pd.Timedelta(hours=1)])
def test_a08_explicit_spot_provenance_must_precede_the_trade(spot_at):
    trade = pd.DataFrame([dict(exchange='deribit', instrument='contract', timestamp=NOW,
                              price=.1, size=2., underlying_price=110., price_currency='UNDERLYING',
                              contract_multiplier=1., spot_source='contract_snapshot', spot_observed_at=spot_at)])
    result = enrich_trade_notional(trade).iloc[0]
    assert pd.isna(result.underlying_price)
    assert pd.isna(result.price_usd)
    assert pd.isna(result.premium_usd)


@pytest.mark.parametrize('venue', ['deribit', 'delta', 'okx', 'bybit'])
def test_a08_future_contract_spot_cannot_price_historical_trade(venue):
    trade = pd.DataFrame([dict(exchange=venue, instrument='contract', underlying='BTC',
                              timestamp=NOW, price=.1, size=2., underlying_price=float('nan'))])
    chain = pd.DataFrame([dict(exchange=venue, instrument='contract', timestamp=NOW + pd.Timedelta(hours=1),
                              price_currency='UNDERLYING', contract_multiplier=1., underlying_price=110.)])
    result = enrich_trade_notional(trade, chain).iloc[0]
    assert pd.isna(result.price_usd)
    assert pd.isna(result.premium_usd)


def test_d02_catalog_repair_preserves_native_settlement():
    frame = pd.DataFrame([row(instrument='BTC-1NOV26-100-C', expiry='2026-11-01T12:00:00Z')])
    result = repair_catalog_underlyings(frame).iloc[0]
    assert pd.Timestamp(result.expiry) == pd.Timestamp('2026-11-01T12:00:00Z')


def test_d02_canonicalization_does_not_replace_existing_native_expiration():
    frame = pd.DataFrame([row(expiry='2026-11-01', source_expiry='2026-11-01T12:00:00Z')])
    first = canonicalize_observations(frame)
    second = canonicalize_observations(first)
    assert first.iloc[0].source_expiry == second.iloc[0].source_expiry == '2026-11-01T12:00:00Z'
    assert pd.Timestamp(second.iloc[0].expiry) == pd.Timestamp('2026-11-01T12:00:00Z')
    assert first.iloc[0].contract_id == second.iloc[0].contract_id


def test_d02_dte_uses_native_settlement_at_the_factual_snapshot_clock():
    frame = pd.DataFrame([row(expiry='2026-11-01', source_expiry='2026-11-01T12:00:00Z')])
    assert add_dte(frame, now=NOW).iloc[0].dte == pytest.approx(30 + 4 / 24, rel=1e-9, abs=1e-10)


def test_d03_current_aggregation_revalues_existing_dte_at_expiration():
    result = aggregate([row(expiry='2026-10-01T08:00:00Z', dte=30.)])
    assert result.empty or result.dte.eq(0.).all()


def test_d03_historical_cutoff_preserves_contract_before_its_expiration():
    frame = enrich_usd_notional(pd.DataFrame([row(expiry='2026-10-03', dte=99.)]), False)
    result = aggregate_option_chain(frame, now=NOW)
    assert len(result) == 1
    assert result.iloc[0].dte == 1.
    assert aggregate_option_chain(frame, now=NOW + pd.Timedelta(days=2)).empty
    assert frame.iloc[0].dte == 99.


def test_d03_native_settlement_and_aliases_define_the_aggregation_cohort():
    result = aggregate([row('a', expiry='1NOV26'), row('b', expiry='2026-11-01T08:00:00Z'),
                        row('c', expiry='2026-11-01', source_expiry='2026-11-01T12:00:00Z')])
    assert len(result) == 2
    cohorts = {record['dte']: record['active_venues'] for record in result.to_dict('records')}
    assert cohorts == {30.: 'a, b', 30. + 4 / 24: 'c'}


def test_d03_repeated_expiry_optimization_preserves_scalar_native_identity():
    frame = enrich_usd_notional(pd.DataFrame([row('a'), row('b')]), False)
    frame['source_expiry'] = pd.Series([20261030, 20261030.0], dtype='object')
    for candidate in (frame, frame.iloc[::-1]):
        result = aggregate_option_chain(candidate, now=NOW)
        assert dict(zip(result.expiry, result.active_venues)) == {'2026-10-30': 'a', '2026-11-01': 'b'}
        assert dict(zip(result.expiry, result.dte)) == {'2026-10-30': 28., '2026-11-01': 30.}


def test_d03_derived_snapshot_uses_market_clock_not_consultation_time():
    from app.data.aggregator import aggregation_source_rows
    from app.services.market import derive_aggregated_chain_snapshot
    frame = enrich_usd_notional(pd.DataFrame([row(expiry='2024-01-02', dte=99.)]), False)
    cutoff = pd.Timestamp('2024-01-01T08:00:00Z')
    raw = MarketSnapshot(frame, 'RAW', ('deribit',), updated_at=cutoff.isoformat(), generation_id='old-generation')
    derived = derive_aggregated_chain_snapshot(raw)
    contributors = aggregation_source_rows(frame, now=cutoff)
    assert derived.generation_id == raw.generation_id
    assert derived.updated_at == raw.updated_at
    assert len(derived.chain) == len(contributors) == 1
    assert derived.chain.iloc[0].dte == contributors.iloc[0].dte == 1.


def test_d03_retained_market_chain_uses_native_settlement():
    from app.services.market import _unexpired_retained_market_chain
    frame = pd.DataFrame([row(expiry='2026-10-02', source_expiry='2026-10-02T12:00:00Z')])
    assert len(_unexpired_retained_market_chain(frame, now=NOW)) == 1
    assert _unexpired_retained_market_chain(frame, now=pd.Timestamp('2026-10-02T12:00:00Z')).empty


def test_d03_legacy_snapshot_contributors_share_its_factual_row_clock():
    from app.api import _venue_exposure_source_summary
    from app.services.market import derive_aggregated_chain_snapshot
    frame = enrich_usd_notional(pd.DataFrame([
        row(expiry='2024-01-02', timestamp=pd.Timestamp('2024-01-01T08:00:00Z'), dte=99.),
    ]), False)
    raw = MarketSnapshot(frame, 'RAW', ('deribit',))
    derived = derive_aggregated_chain_snapshot(raw)
    contributors = _venue_exposure_source_summary(raw, 'AGGREGATED')
    assert len(derived.chain) == len(contributors) == 1
    assert contributors.iloc[0].contracts == 1
    assert contributors.iloc[0].gex == derived.chain.iloc[0].gex


@pytest.mark.parametrize('rows', [
    [row(strike=1000., dte=1., open_interest=10., oi_notional_usd=1000.)],
    [row(option_type='C', strike=90., open_interest=0., oi_notional_usd=0.),
     row(option_type='P', strike=110., open_interest=0., oi_notional_usd=0.)],
    [row(option_type='C', strike=100., open_interest=10., oi_notional_usd=1000.),
     row(option_type='P', strike=100., open_interest=10., oi_notional_usd=1000.)],
])
def test_m01_zero_or_one_sided_underflow_has_no_gamma_flip(rows):
    assert gamma_flip_spot(pd.DataFrame(rows)) is None


def test_m02_missing_notional_falls_back_to_verified_economic_weights():
    frame = pd.DataFrame([row(strike=90., option_type='C', open_interest=10., oi_notional_usd=float('nan')),
                          row(strike=110., option_type='P', open_interest=10., oi_notional_usd=float('nan'))])
    # Equal sigma/T/weights: analytic equality of the two Gaussian densities.
    expected = math.sqrt(90 * 110) * math.exp(-.5 * .5 ** 2 * 30 / 365)
    assert gamma_flip_spot(frame) == pytest.approx(expected, rel=1e-9, abs=1e-10)


def test_m04_gamma_flip_finds_the_nearest_narrow_sign_change():
    frame = pd.DataFrame([row(strike=100., option_type='C', open_interest=10., oi_notional_usd=1000.),
                          row(strike=100.2, option_type='P', dte=.0001, open_interest=1., oi_notional_usd=100.)])
    assert gamma_flip_spot(frame) == pytest.approx(scalar_gamma_root(frame, 100.1, 100.14), rel=1e-9, abs=1e-10)


def _gamma_portfolio_snapshot():
    frame = pd.DataFrame([row('deribit', strike=90., mark_iv=20., open_interest=100., oi_notional_usd=10000.),
                          row('okx', strike=90., mark_iv=120., open_interest=1., oi_notional_usd=100.),
                          row('deribit', strike=110., option_type='P', mark_iv=50., open_interest=100., oi_notional_usd=10000.)])
    frame = enrich_usd_notional(frame, False)
    return MarketSnapshot(frame, 'RAW', ('deribit', 'okx'), updated_at=NOW.isoformat(), generation_id='audit-portfolio')


def test_m03_aggregate_chain_flip_reprices_the_same_raw_portfolio():
    from app.services.market import derive_aggregated_chain_snapshot
    from app.services.view_models import chain_response
    raw = _gamma_portfolio_snapshot()
    before = raw.chain.copy(deep=True)
    aggregated = derive_aggregated_chain_snapshot(raw)
    assert aggregated.raw_snapshot is raw
    result = chain_response('BTC', aggregated, pd.DataFrame(), persist_history=False)
    assert result['generation_id'] == raw.generation_id
    assert result['analytics']['gamma_flip_spot'] == pytest.approx(scalar_gamma_root(raw.chain, 98., 99.), rel=1e-9, abs=1e-10)
    assert result['analytics']['gamma_flip_spot'] == pytest.approx(chain_response('BTC', raw, pd.DataFrame(), persist_history=False)['analytics']['gamma_flip_spot'], rel=1e-9, abs=1e-10)
    assert result['exposure_model']['gamma_flip_inputs'] == 'RAW_COMPONENTS'
    assert 'raw_snapshot' not in result
    pd.testing.assert_frame_equal(raw.chain, before)


@pytest.mark.parametrize('changed', [
    {'generation_id': 'other-generation'}, {'updated_at': (NOW + pd.Timedelta(seconds=1)).isoformat()},
    {'exchanges': ('deribit',)}, {'requested_venues': ('okx',)}, {'raw_snapshot': None},
])
def test_m03_aggregate_gamma_rejects_mismatched_raw_provenance(changed):
    from dataclasses import replace
    from app.services.market import derive_aggregated_chain_snapshot
    from app.services.view_models import chain_response
    snapshot = replace(derive_aggregated_chain_snapshot(_gamma_portfolio_snapshot()), **changed)
    result = chain_response('BTC', snapshot, pd.DataFrame(), persist_history=False)
    assert result['analytics']['gamma_flip_spot'] is None
    assert result['exposure_model']['gamma_flip_inputs'] == 'UNVERIFIED_RAW_COMPONENTS'


def test_m03_aggregate_gamma_uses_only_admissible_selected_components():
    from dataclasses import replace
    from app.services.gex import gamma_flip_input
    from app.services.market import derive_aggregated_chain_snapshot
    raw = _gamma_portfolio_snapshot()
    stale = raw.chain.iloc[[1]].assign(timestamp=NOW - pd.Timedelta(minutes=11), exchange='stale', mark_iv=300.)
    raw = replace(raw, chain=pd.concat([raw.chain, stale], ignore_index=True))
    aggregated = derive_aggregated_chain_snapshot(raw)
    components = gamma_flip_input(aggregated)
    assert 'stale' not in components.exchange.tolist()
    assert gamma_flip_spot(components) == pytest.approx(scalar_gamma_root(_gamma_portfolio_snapshot().chain, 98., 99.), rel=1e-9, abs=1e-10)
    call_view = replace(aggregated, chain=aggregated.chain.loc[aggregated.chain.option_type.eq('C')])
    assert gamma_flip_input(call_view).option_type.eq('C').all()
    assert gamma_flip_spot(gamma_flip_input(call_view)) is None


@pytest.mark.parametrize('mode', ['RAW', 'AGGREGATED'])
def test_m03_venue_exposure_reprices_filtered_actual_raw_components(monkeypatch, mode):
    from dataclasses import replace
    from app import api
    raw = _gamma_portfolio_snapshot()
    expected = scalar_gamma_root(raw.chain, 98., 99.)
    extra = enrich_usd_notional(pd.DataFrame([row('other', expiry='2026-12-01', strike=100., open_interest=1e6)]), False)
    raw = replace(raw, chain=pd.concat([raw.chain, extra], ignore_index=True))
    before = raw.chain.copy(deep=True)
    monkeypatch.setattr(api, 'load_chain', lambda *args, **kwargs: raw)
    monkeypatch.setattr(api, '_view_cache_get', lambda *args: None)
    monkeypatch.setattr(api, '_view_cache_put', lambda key, payload: payload)
    monkeypatch.setattr(api, 'persist_exposure_profile', lambda *args, **kwargs: None)
    monkeypatch.setattr(api, 'load_exposure_profiles', lambda *args, **kwargs: [])
    result = api._venue_exposure_profile_payload('BTC', 'gamma', '2026-11-01', 31, 'absolute', 0, list(raw.exchanges), mode)
    assert result['gamma_flip'] == pytest.approx(expected, rel=1e-9, abs=1e-10)
    assert result['gamma_flip_status'] == 'AVAILABLE'
    pd.testing.assert_frame_equal(raw.chain, before)


def test_m05_vi_current_rv_excludes_open_daily_candle():
    timestamps = pd.date_range(end=NOW.floor('D') - pd.Timedelta(days=1), periods=31, freq='D')
    closes = [100 * math.exp(.001 * i + .03 * math.sin(i / 3)) for i in range(31)]
    expected = statistics.stdev([math.log(b / a) for a, b in zip(closes, closes[1:])]) * math.sqrt(365) * 100
    candles = pd.DataFrame({'timestamp': [*timestamps, NOW.floor('D')], 'close': [*closes, closes[-1] * 1.05]})
    snapshot = MarketSnapshot(strip(), 'RAW', ('deribit',), updated_at=NOW.isoformat())
    result = build_volatility_index_response('BTC', 30, snapshot, snapshot, pd.DataFrame(), candles,
                                            pd.DataFrame(), ['deribit'])
    assert result['current']['rv'] == pytest.approx(expected, rel=1e-9, abs=1e-10)
    assert result['quality']['coverage_to'] == NOW.floor('D').isoformat().replace('+00:00', 'Z')


def test_m07_vi_requires_call_and_put_at_k0():
    frame = strip(spot=102.)
    frame = frame.loc[~(frame.strike.eq(100) & frame.option_type.eq('C'))]
    term = _single_term_diagnostics(frame, 0.)
    assert term.variance is None
    assert term.reason == 'MISSING_CALL_PUT_AT_K0'


def test_m06_vi_keeps_same_date_native_settlements_separate():
    early = strip(days=30 - 8 / 24, sigma=.3).assign(source_expiry='2026-11-01T00:00:00Z', exchange='early')
    late = strip(sigma=.7).assign(source_expiry='2026-11-01T08:00:00Z', exchange='late')
    # Independent model-free strip: spot/forward=100, K0=100, r=0.
    strikes = sorted(late.strike.unique())
    integral = 0.
    for index, strike in enumerate(strikes):
        width = strikes[1] - strikes[0] if index == 0 else strikes[-1] - strikes[-2] if index == len(strikes) - 1 else (strikes[index + 1] - strikes[index - 1]) / 2
        premium = scalar_price(100, strike, 30, .7, 'P' if strike < 100 else 'C')
        integral += width / strike ** 2 * premium
    expected = math.sqrt(2 / (30 / 365) * integral) * 100
    snapshot = MarketSnapshot(pd.concat([early, late], ignore_index=True), 'RAW', ('early', 'late'), updated_at=NOW.isoformat())
    result = build_volatility_index_response('BTC', 30, snapshot, snapshot, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), ['early', 'late'])
    assert result['current']['vi'] == pytest.approx(expected, rel=1e-9, abs=1e-10)
    assert result['consolidated']['near_term']['expiry'] == '2026-11-01T08:00:00+00:00'
    from app.services.volatility_index_history import replay_vi
    replay_chain = snapshot.chain.assign(instrument=snapshot.chain.exchange + '-' + snapshot.chain.strike.astype(str) + '-' + snapshot.chain.option_type)
    replay = replay_vi([replay_chain], 'BTC', ['early', 'late'], 30)
    assert replay[0]['value'] == pytest.approx(expected, rel=1e-9, abs=1e-10)


def test_m08_crash_uses_covered_barrier_not_irrelevant_tail_iv():
    puts = strip(sigma=.2, strikes=tuple(range(60, 100, 2)))
    puts = puts.loc[puts.option_type.eq('P')]
    expected = (scalar_price(100, 92, 30, .2, 'P') - scalar_price(100, 88, 30, .2, 'P')) / 4
    result = risk_neutral_crash_probability_30d(puts, symbol='BTC')
    assert result['probability'] == pytest.approx(expected, rel=1e-9, abs=1e-10)
    assert result['coverage']['uninvertible_wing_strikes']
    assert all(item['strike'] < 88 for item in result['coverage']['uninvertible_wing_strikes'])


@pytest.mark.parametrize('changed', [
    {'generation_id': 'other'}, {'updated_at': (NOW + pd.Timedelta(seconds=1)).isoformat()},
    {'exchanges': ('other',)}, {'requested_venues': ('other',)},
])
def test_m06_vi_rejects_components_of_a_different_snapshot(changed):
    from dataclasses import replace
    from app.services.market import derive_aggregated_chain_snapshot
    quotes = strip().assign(mark_usd=1., last_usd=1., oi_notional_usd=200., volume_notional_usd=300.)
    raw = MarketSnapshot(quotes, 'RAW', ('deribit',), updated_at=NOW.isoformat(), generation_id='vi-proof')
    consolidated = replace(derive_aggregated_chain_snapshot(raw), **changed)
    result = build_volatility_index_response('BTC', 30, consolidated, raw, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), ['deribit'])
    assert result['current']['vi'] is None
    assert result['current']['drift_vol_points'] is None
    assert result['consolidated']['reason'] == 'SNAPSHOT_PROVENANCE_MISMATCH'
    assert all(row['value'] is None for row in result['by_venue'])


@pytest.mark.parametrize('clock', ['', 'not a market timestamp'])
def test_m06_vi_never_invents_a_market_clock(clock):
    raw = MarketSnapshot(strip(), 'RAW', ('deribit',), updated_at=clock)
    result = build_volatility_index_response('BTC', 30, raw, raw, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), ['deribit'])
    assert result['current']['vi'] is None
    assert result['consolidated']['reason'] == 'INVALID_MARKET_TIMESTAMP'
    assert result['timestamp'] == ''
    assert result['data_age_seconds'] is None
    assert result['history'] == []


@pytest.mark.parametrize('clock', ['', 'not a market timestamp'])
def test_m06_autonomous_vi_never_records_without_a_market_clock(monkeypatch, clock):
    from app import api
    published = []
    monkeypatch.setattr(api, 'persist_option_metric_snapshot', lambda *args, **kwargs: published.append(args))
    raw = MarketSnapshot(strip(), 'RAW', ('deribit',), updated_at=clock)
    api._record_volatility_index_chain('BTC', 30, ['deribit'], raw)
    assert published == []


@pytest.mark.parametrize('strike, value', [(88., 0.), (60., float('nan'))])
def test_m08_crash_keeps_interior_and_solver_failure_checks(monkeypatch, strike, value):
    from app.services import volatility
    puts = strip(sigma=.2, strikes=tuple(range(60, 100, 2)))
    puts = puts.loc[puts.option_type.eq('P')]
    original = volatility.implied_volatility
    monkeypatch.setattr(volatility, 'implied_volatility', lambda price, spot, k, *args: value if k == strike else original(price, spot, k, *args))
    result = risk_neutral_crash_probability_30d(puts, symbol='BTC')
    assert result['probability'] is None
    assert result['unavailable_reason'] == 'implied_volatility_unavailable'


def test_m09_iv_method_change_resets_statistical_windows():
    frame = pd.DataFrame({'timestamp': pd.date_range('2026-09-01', periods=70, freq='15min', tz='UTC'),
                          'iv_atm': [40 + i / 10 for i in range(70)],
                          'variance_risk_premium': [.1 + i / 1000 for i in range(70)],
                          'scope_id': 'audit', 'history_method': 'same', 'realized_vol_method': 'same',
                          'iv_method': 'MARK_IV', 'provisional': False})
    frame.loc[frame.index[-1], 'iv_method'] = 'BID_ASK_MIDPOINT_IV'
    result, windows = rolling_statistics(frame)
    assert pd.isna(result.iloc[-1].vol_of_vol)
    assert pd.isna(result.iloc[-1].regime)
    assert windows['vol_of_vol']['observations'] == windows['regime']['observations'] == 1
