import json
import pandas as pd
import pytest
from app import api
from app.core.capabilities import DataState
from app.services.market_models import MarketSnapshot


@pytest.mark.parametrize('mode', ['RAW', 'AGGREGATED'])
def test_quotes_project_all_factual_contracts_without_volatility_work(monkeypatch, mode):
    frame = pd.DataFrame([{'instrument': f'BTC-{i}', 'option_type': 'C', 'underlying': 'BTC', 'exchange': 'okx',
                           'strike': 100., 'expiry': '2027-01-01T08:00:00Z', 'delta': None, 'open_interest': 0.,
                           'settlement_currency': 'USD', 'contract_multiplier': .01, 'unused_heavy_field': 'large'} for i in range(701)])
    snapshot = MarketSnapshot(frame, mode, ('okx',), (), DataState.LIVE, pd.Timestamp.now(tz='UTC').isoformat(),
                              generation_id='same-g')
    monkeypatch.setattr(api, '_require_session', lambda _: ('session', ['okx']))
    monkeypatch.setattr(api, 'load_chain', lambda *_: snapshot)
    monkeypatch.setattr(api, 'cached_market_trades', lambda *_: pd.DataFrame())
    monkeypatch.setattr(api, 'calculate_exposures', lambda value: value.assign(charm=-.2, theo=2.))
    monkeypatch.setattr(api, 'chain_response', lambda *_a, **_k: pytest.fail('Quotes waited for full analytics'))
    monkeypatch.setattr(api, '_read_model_payload', lambda _name, _parts, _ttl, builder, *_args: builder())
    response = json.loads(api.option_chain('BTC', mode, 'session', ['okx'], 'quotes').body)
    rows = [dict(zip(response['record_columns'], row)) for row in response['records']]
    assert len(rows) == 701
    assert rows[0]['delta'] is None and rows[0]['open_interest'] == 0
    assert rows[0]['charm'] == -.2 and rows[0]['contract_multiplier'] == .01
    assert 'unused_heavy_field' not in rows[0]
    assert response['generation_id'] == 'same-g'
    assert response['requested_venues'] == ['okx']
    assert 'volatility_quant' not in response and 'metric_history' not in response


def test_cold_quotes_are_honest_and_do_not_build_full_chain(monkeypatch):
    monkeypatch.setattr(api, '_read_chain_wire', lambda *_: None)
    monkeypatch.setattr(api, '_require_session', lambda _: ('session', ['okx']))
    monkeypatch.setattr(api, '_read_model_payload', lambda _name, _parts, _ttl, _builder, _usable, cold: cold())
    payload = json.loads(api.option_chain('ETH', 'RAW', 'session', ['okx'], 'quotes').body)
    assert payload['records'] == [] and payload['symbol'] == 'ETH'
    assert payload['freshness'] == 'UPDATING' and payload['updating']
    assert payload['meta']['data_state'] == 'SYNCHRONIZING'


def test_quote_upgrade_borrows_only_verified_same_scope_wire(monkeypatch):
    monkeypatch.setattr(api, '_require_session', lambda _: ('session', ['okx', 'bybit']))
    monkeypatch.setattr(api, '_read_model_payload', lambda _n, _p, _t, _b, _u, cold: cold())
    reads = []
    body = b'{"symbol":"ETH","records":[{"gamma":null}],"generation_id":"retained-g","freshness":"LAST AVAILABLE"}'
    monkeypatch.setattr(api, '_read_chain_wire', lambda key: reads.append(key) or (body, {}))
    response = api.option_chain('ETH', 'RAW', 'session', ['okx'], 'quotes')
    assert reads == [api._chain_view_key('ETH', 'RAW', ['okx']) + '-compact']
    assert response.body == body
    # Confirmed absence does not revive old quotes.
    monkeypatch.setattr(api, '_read_model_payload', lambda *_: {'symbol': 'ETH', 'records': [], 'meta': {'data_state': 'NO_DATA'}})
    result = json.loads(api.option_chain('ETH', 'RAW', 'session', ['okx'], 'quotes').body)
    assert len(reads) == 1 and result['freshness'] == 'NO DATA'


def test_publication_correlates_generation_without_retaining_rows():
    payload = {'generation_id': 'g1', 'symbol': 'ETH', 'scope': 'RAW', 'requested_venues': ['okx'],
               'records': [{'large': 'never retained'}]}
    api._mark_read_model_publication('chain-quotes', payload)
    event = api._read_model_publication_metadata
    assert event['generation_id'] == 'g1' and event['symbol'] == 'ETH'
    assert event['view'] == 'chain-quotes' and event['published_at']
    assert event['sequence'] == api._read_model_publication()[0]
    assert 'records' not in event


def test_raw_collector_projection_does_not_wait_for_unused_aggregate(monkeypatch):
    from app.services import market
    from app.services.collector import MARKET_COLLECTOR
    from time import monotonic
    source = MarketSnapshot(pd.DataFrame([{'underlying': 'BTC', 'exchange': 'okx', 'strike': 100.,
      'option_type': 'C', 'expiry': '2027-01-01T08:00:00Z', 'timestamp': pd.Timestamp.now(tz='UTC')}]),
      'RAW', ('okx',), (), DataState.LIVE, pd.Timestamp.now(tz='UTC').isoformat(), generation_id='published-g')
    monkeypatch.setattr(MARKET_COLLECTOR, 'status', lambda: {'running': True, 'writer': True, 'venues': ['okx']})
    monkeypatch.setattr(market, '_market_snapshot_cache', {(('okx',), 'RAW'): (monotonic(), source)})
    monkeypatch.setattr(market, '_chain_cache', {})
    monkeypatch.setattr(market, '_chain_cache_sizes', {})
    monkeypatch.setattr(market, 'derive_aggregated_chain_snapshot', lambda _: pytest.fail('RAW calculated unused AGG'))
    result = market._collector_market_snapshot(('okx',), 'RAW', symbol='BTC')
    assert len(result.chain) == 1 and result.generation_id == 'published-g'
    assert ('BTC', ('okx',), 'RAW') in market._chain_cache
    assert ('BTC', ('okx',), 'AGGREGATED') not in market._chain_cache
