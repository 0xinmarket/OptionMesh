from copy import deepcopy

import pandas as pd
import pytest

from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.delta import DeltaConnector
from app.data.connectors.delta_global import DeltaGlobalConnector
from app.data.schemas import canonicalize_observations, enrich_usd_notional, deduplicate_trade_events


def product(asset='BTC', identity=1, side='call_options', state='live'):
    return {'id': identity, 'symbol': f'{"C" if side == "call_options" else "P"}-{asset}-100-250130',
            'contract_type': side, 'state': state, 'strike_price': '100',
            'settlement_time': '2030-01-25T12:00:00Z', 'is_quanto': False, 'notional_type': 'vanilla',
            'contract_unit_currency': asset, 'contract_value': '.001',
            'underlying_asset': {'symbol': asset, 'networks': ['not retained']},
            'quoting_asset': {'symbol': 'USDT'}, 'settling_asset': {'symbol': 'USDT'}}


def ticker(native):
    return {'symbol': native['symbol'], 'product_id': native['id'], 'contract_type': native['contract_type'],
            'oi_contracts': 0, 'oi': '99', 'volume': '2', 'spot_price': '100', 'mark_price': '8',
            'timestamp': 1791141553080717, 'time': '2023-01-01T00:00:00Z',
            'quotes': {'best_bid': '7', 'best_ask': '9', 'mark_iv': '.5', 'bid_iv': '.4', 'ask_iv': '.6'},
            'greeks': {'delta': '.5', 'gamma': '.01', 'theta': '-2', 'vega': '1'}}


def market(monkeypatch, natives=None):
    connector = DeltaGlobalConnector()
    natives = natives or [product(), product('ETH', 2), product('SOL', 3, state='upcoming'), product('NEW', 4)]
    ticks = [ticker(item) for item in natives if item['state'] == 'live']
    calls = []

    def public(url, params=None, **kwargs):
        calls.append((url, params))
        if url.endswith('/products'):
            after = (params or {}).get('after')
            result = natives[:2] if after is None else natives[2:]
            return {'success': True, 'result': deepcopy(result), 'meta': {'after': 'next' if after is None else None}}
        if url.endswith('/tickers'):
            return {'success': True, 'result': deepcopy(ticks)}
        if '/l2orderbook/' in url:
            return {'success': True, 'result': {'symbol': url.rsplit('/', 1)[1],
                    'buy': [{'price': '7', 'size': 1}], 'sell': [{'price': '9', 'size': 1}]}}
        return {'success': True, 'result': [{'price': '8', 'size': 2, 'timestamp': 1791141553080717,
                                           'buyer_role': 'taker'}]}

    monkeypatch.setattr(connector, '_get', public)
    return connector, calls, ticks


def test_complete_paged_catalogue_including_new_assets_and_inactive(monkeypatch):
    connector, calls, _ = market(monkeypatch)
    catalogue = connector.list_instruments()
    assert len(catalogue) == 4
    assert set(catalogue.underlying) == {'BTC', 'ETH', 'SOL', 'NEW'}
    assert catalogue.expiry.str.contains('12:00:00').all()
    assert calls[1][1]['after'] == 'next'
    assert all(params['states'] == 'live,upcoming' for path, params in calls if path.endswith('/products'))
    assert 'networks' not in connector._products()[0]['underlying_asset']
    first = len(calls)
    connector.list_instruments()
    assert len(calls) == first
    assert connector.get_option_chain('SOL').empty
    assert len(connector.get_option_chain('NEW')) == 1


def test_native_units_zero_oi_iv_sides_and_microsecond_clock(monkeypatch):
    connector, _, _ = market(monkeypatch)
    chain = connector.get_option_chain('BTC')
    assert chain.open_interest.tolist() == [0]  # no fallback to oi=99
    assert chain.volume_24h.tolist() == [2000]
    assert chain.contract_multiplier.tolist() == [.001]
    assert chain.mark_iv.tolist() == [50]
    assert chain.bid_iv.tolist() == [40]
    assert chain.ask_iv.tolist() == [60]
    assert chain.timestamp.iloc[0] == pd.Timestamp('2026-10-04T19:19:13.080717Z')
    assert chain.expiry.iloc[0] == '2030-01-25T12:00:00+00:00'
    normalized = canonicalize_observations(enrich_usd_notional(chain, price_is_underlying=False))
    assert normalized.oi_notional_usd.tolist() == [0]
    assert normalized.volume_notional_usd.tolist() == [200]
    assert normalized.bid_usd.tolist() == [7]
    assert normalized.exchange_timestamp.notna().all()


def test_incomplete_upcoming_native_placeholder_is_preserved_not_quoted(monkeypatch):
    native = product('SOL', state='upcoming')
    native['settlement_time'] = None
    connector, _, _ = market(monkeypatch, [native])
    catalogue = connector.list_instruments()
    assert len(catalogue) == 1
    assert catalogue.contract_metadata_verified.tolist() == [False]
    assert catalogue.expiry.tolist() == ['']
    assert connector.get_option_chain('SOL').empty


@pytest.mark.parametrize('change', [{'contract_value': None}, {'contract_unit_currency': 'USD'},
                                  {'is_quanto': True}, {'notional_type': 'inverse'}])
def test_unknown_or_incompatible_multiplier_never_becomes_one(monkeypatch, change):
    native = product()
    native.update(change)
    connector, _, _ = market(monkeypatch, [native])
    chain = connector.get_option_chain('BTC')
    assert chain.contract_multiplier.isna().all()
    assert chain.volume_24h.isna().all()


@pytest.mark.parametrize('bad', ['cursor', 'meta', 'identity', 'empty'])
def test_broken_catalogue_never_publishes_partial(monkeypatch, bad):
    connector = DeltaGlobalConnector()

    def public(url, params=None, **kwargs):
        row = product()
        if bad == 'identity' and (params or {}).get('after'):
            row['strike_price'] = '101'
        return {'success': True, 'result': [] if bad == 'empty' else [row],
                'meta': {} if bad == 'meta' else {'after': 'same'}}

    monkeypatch.setattr(connector, '_get', public)
    with pytest.raises(ConnectorError):
        connector.list_instruments()
    assert connector._catalog_cache is None


def test_quote_product_id_cannot_cross_india_global(monkeypatch):
    connector, _, ticks = market(monkeypatch)
    ticks[0]['product_id'] = 999
    with pytest.raises(ConnectorError, match='product ID'):
        connector.get_option_chain('BTC')
    assert DeltaConnector.exchange == 'delta'
    assert 'india.' in DeltaConnector.rest_url
    assert connector.exchange == 'delta_global'
    assert connector.rest_url == 'https://api.delta.exchange/v2'
    assert connector.ws_url == 'wss://socket.delta.exchange'


def test_trade_roles_native_ids_and_exact_contract_settlement(monkeypatch):
    connector, _, _ = market(monkeypatch)
    entries = [{'symbol': product()['symbol'], 'price': 8, 'size': 2,
                'timestamp': 1791141553080717, 'buyer_role': role} for role in ('taker', 'maker', 'unknown')]
    entries[1]['trade_id'] = 'native-2'
    frame = connector.trade_frame(entries)
    assert frame.side.tolist() == ['BUY', 'SELL', '']
    assert frame.trade_id.tolist() == ['', 'native-2', '']
    assert frame.expiry.str.contains('12:00:00').all()
    canonical = deduplicate_trade_events(frame)
    assert len(canonical) == 3
    assert canonical.attrs['heuristic_identity_rows'] == 2
    assert connector.trade_frame(entries, since=1791141553081).empty


def test_socket_schema_aliases_and_no_timestamp_id(monkeypatch):
    connector, _, _ = market(monkeypatch)
    frame = connector.websocket_trade_frame({'type': 'all_trades', 'symbol': product()['symbol'],
            'price': '8', 'size': 1, 'timestamp': 1791141553080717, 'buyer_role': 'maker'})
    assert frame.exchange.tolist() == ['delta_global']
    assert frame.side.tolist() == ['SELL']
    assert frame.trade_id.tolist() == ['']
    compact = connector.websocket_trade_frame({'type': 'trades', 'sy': product()['symbol'],
            'p': '8', 's': 1, 't': 1791141553080717, 'r': 't'})
    assert compact.side.tolist() == ['BUY']
    assert compact.trade_id.tolist() == ['']
    assert connector.websocket_trade_frame({'type': 'subscriptions'}).empty


def test_rest_rotation_covers_full_catalogue_without_first_contract_bias(monkeypatch):
    natives = [product('BTC', identity) for identity in range(1, 36)]
    for native in natives:
        native['symbol'] = native['symbol'].replace('-100-', f'-{native["id"]}-')
    connector, calls, _ = market(monkeypatch, natives)
    for _ in range(3):
        frame = connector.get_trades('BTC')
        assert frame.attrs['contracts_available'] == 35
        assert frame.attrs['contracts_checked'] == 16
        assert frame.attrs['coverage_complete'] is False
    observed = {path.rsplit('/', 1)[1] for path, _ in calls if '/trades/' in path}
    assert observed == {native['symbol'] for native in natives}


def test_orderbook_identity_and_crossed_levels(monkeypatch):
    connector, _, _ = market(monkeypatch)
    assert connector.get_orderbook(product()['symbol'])['buy'][0]['price'] == '7'
    monkeypatch.setattr(connector, '_get', lambda *a, **kw: {'success': True, 'result': {
        'symbol': product()['symbol'], 'buy': [{'price': 10, 'size': 1}], 'sell': [{'price': 9, 'size': 1}]}})
    with pytest.raises(ConnectorError, match='crossed'):
        connector.get_orderbook(product()['symbol'])


def test_global_hub_one_category_socket_preserves_india_feed(monkeypatch):
    from app.services.live_options import PublicOptionTradeHub
    from app.data.connectors.base_connector import BaseConnector
    connector, _, _ = market(monkeypatch)
    captured = []
    monkeypatch.setattr(connector, '_websocket', lambda url, subscription, callback, **kw:
                        captured.append((url, subscription, callback)))
    monkeypatch.setattr('app.services.live_options.CONNECTORS.public', lambda venue: connector)
    hub = PublicOptionTradeHub()
    hub._subscribe('delta_global', ['BTC', 'ETH'])
    hub._subscribe('delta_global', ['SOL', 'NEW'])
    assert len(captured) == 1
    assert captured[0][0] == 'wss://socket.delta.exchange'
    assert captured[0][1]['payload']['channels'] == [{'name': 'all_trades', 'symbols': ['call_options', 'put_options']}]
    assert hub._subscribed['delta_global'] == {'BTC', 'ETH', 'SOL', 'NEW'}
    assert not hub._subscribed['delta']
    assert BaseConnector._ws_is_market_message({'type': 'all_trades', 'symbol': product()['symbol']})


def test_failed_api_enters_backoff_without_returning_empty_data(monkeypatch):
    connector = DeltaGlobalConnector()
    calls = []
    monkeypatch.setattr(connector, '_get', lambda *a, **kw: calls.append(1) or {'success': False})
    with pytest.raises(ConnectorError, match='invalid'):
        connector.list_instruments()
    with pytest.raises(ConnectorError, match='backoff'):
        connector.list_instruments()
    assert len(calls) == 1
