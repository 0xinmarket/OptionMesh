from copy import deepcopy
from math import isnan
from types import SimpleNamespace

import pandas as pd
import pytest

from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.thalex import ThalexConnector
from app.data.schemas import enrich_usd_notional
from app.services.greeks import black_scholes
from app.data.aggregator import aggregate_option_chain


def native(root='BTC', side='call', strike=100., hour=8):
    stamp = pd.Timestamp('2030-01-25', tz='UTC') + pd.Timedelta(hours=hour)
    return {'instrument_name': f'{root}-25JAN30-{strike}-{side[0].upper()}',
            'product': 'O' + root + 'USD', 'underlying': root + 'USD', 'base_currency': 'USD',
            'type': 'option', 'option_type': side, 'strike_price': strike,
            'expiration_timestamp': stamp.timestamp(), 'expiry_date': '2030-01-25', 'tick_size': 1}


def setup(monkeypatch, entries=None):
    entries = [native(), native('ETH'), native('NEW')] if entries is None else entries
    instance, calls = ThalexConnector(), []
    def public(url, params=None, **kwargs):
        calls.append((url, params))
        if url.endswith('/instruments'):
            return {'result': deepcopy(entries)}
        if url.endswith('/book'):
            return {'result': {'time': pd.Timestamp.now(tz='UTC').timestamp(), 'bids': [[8, 1, 1]], 'asks': [[10, 2, 2]]}}
        if url.endswith('/index'):
            return {'result': {'price': 100}}
        raise AssertionError(url)
    monkeypatch.setattr(instance, '_get', public)
    monkeypatch.setattr(instance, 'subscribe_ticks', lambda: None)
    catalogue = instance._catalogue()
    instance._subscription.update(instance._command(catalogue))
    return instance, calls, entries


def tick(instance, item, **changes):
    values = {'mark_timestamp': pd.Timestamp.now(tz='UTC').timestamp(), 'mark_price': 9,
              'index': 100, 'forward': 110, 'iv': .5, 'delta': .6, 'open_interest': 0,
              'volume_24h': 0, 'value_24h': 999999., 'best_bid_price': 8, 'best_ask_price': 10}
    values.update(changes)
    instance.websocket_tick({'channel_name': f"ticker.{item['instrument_name']}.5000ms", 'notification': values})


def test_full_catalogue_all_roots_native_settlement_and_unknown_multiplier(monkeypatch):
    instance, calls, entries = setup(monkeypatch)
    result = instance.list_instruments()
    assert set(result.underlying) == {'BTC', 'ETH', 'NEW'}
    assert result.expiry.str.contains('08:00:00').all()
    assert result.quote_currency.eq('USD').all() and result.settlement_currency.eq('USDt').all()
    assert result.loc[result.underlying.eq('BTC'), 'contract_multiplier'].iloc[0] == 1
    assert isnan(result.loc[result.underlying.eq('NEW'), 'contract_multiplier'].iloc[0])
    instance.list_assets()
    assert len(calls) == 1 and calls[0][1] == {'instrument_type': 'options'}
    for item in entries:
        tick(instance, item)
    assert len(instance.get_option_chain('NEW')) == 1


def test_large_catalogue_not_truncated_and_tick_channel_budget_shared(monkeypatch):
    entries = [native(str(i)) for i in range(720)]
    instance, _, _ = setup(monkeypatch, entries)
    assert len(instance.list_instruments()) == 720
    calls = []
    thread = SimpleNamespace(is_alive=lambda: True)
    monkeypatch.undo()
    # Keep the already verified catalogue; no network request is needed.
    monkeypatch.setattr(instance, '_websocket', lambda *args, **kwargs: calls.append(args) or thread)
    assert instance.subscribe_ticks() is thread
    assert instance.subscribe_ticks() is thread
    assert len(calls) == 1
    assert len(calls[0][1]['params']['channels']) == 721


def test_usd_quote_is_not_usdt_fx_forward_and_native_delta_remain_separate(monkeypatch):
    instance, _, entries = setup(monkeypatch)
    tick(instance, entries[0])
    row = instance.get_option_chain('BTC').iloc[0]
    assert row.underlying_price == 100 and row.forward_price == 110 and row.strike_model == 100
    assert row.mark_iv == 50 and row.native_delta == .6
    assert row.quote_usd_rate == 1 and not row.settlement_conversion_applied
    assert row.open_interest == row.volume_24h == 0 and row.native_value_24h == 999999.
    assert 'delta' not in row.index  # Only the explicitly labelled model may calculate it.
    valued = enrich_usd_notional(instance.get_option_chain('BTC'), False)
    assert valued.mark_usd.iloc[0] == 9 and valued.premium_notional_usd.isna().all()
    model = black_scholes(valued.assign(dte=30.))
    assert model.greeks_coordinate.iloc[0] == 'FORWARD_USD'
    assert model.native_delta.iloc[0] == .6 and model.delta.iloc[0] != .6


@pytest.mark.parametrize('field,value', [('mark_price', None), ('open_interest', None), ('volume_24h', None), ('iv', None)])
def test_missing_values_are_not_zero(monkeypatch, field, value):
    instance, _, entries = setup(monkeypatch)
    tick(instance, entries[0], **{field: value})
    output = {'mark_price': 'mark', 'iv': 'mark_iv'}.get(field, field)
    assert isnan(instance.get_option_chain('BTC').iloc[0][output])


@pytest.mark.parametrize('change', [{'strike_price': float('inf')}, {'base_currency': 'USDt'},
    {'expiration_timestamp': float('inf')}, {'expiry_date': '2030-01-26'}, {'underlying': 'ETHUSD'}, {'type': 'future'}])
def test_invalid_identity_rejected_before_publication(monkeypatch, change):
    with pytest.raises(ConnectorError):
        setup(monkeypatch, [{**native(), **change}])


def test_duplicate_catalogue_and_same_day_different_settlement(monkeypatch):
    with pytest.raises(ConnectorError):
        setup(monkeypatch, [native(), native()])
    later = native(hour=12)
    later['instrument_name'] += '-LATE'
    instance, _, entries = setup(monkeypatch, [native(), later])
    for item in entries:
        tick(instance, item)
    normalized = enrich_usd_notional(instance.get_option_chain('BTC'), False)
    result = aggregate_option_chain(normalized.assign(dte=30., delta=.6, gamma=.01))
    assert len(result) == 2


def test_out_of_order_future_and_unknown_ticks(monkeypatch):
    instance, _, entries = setup(monkeypatch)
    tick(instance, entries[0], mark_price=9)
    last = instance._ticks[entries[0]['instrument_name']]['mark_timestamp']
    tick(instance, entries[0], mark_timestamp=last - 5, mark_price=99)
    assert instance.get_option_chain('BTC').mark.iloc[0] == 9
    with pytest.raises(ConnectorError):
        tick(instance, entries[0], mark_timestamp=last + 1000)
    with pytest.raises(ConnectorError):
        tick(instance, native('UNKNOWN'))


def test_bad_ack_closes_owned_socket_and_catalogue_change_refreshes_subscription(monkeypatch):
    instance, _, entries = setup(monkeypatch)
    closed = []
    socket = SimpleNamespace(url=instance.ws_url, close=lambda **kwargs: closed.append(kwargs))
    # SimpleNamespace is unhashable; the handler accepts the owned app collection.
    instance._ws_apps = [socket]
    with pytest.raises(ConnectorError):
        instance.websocket_tick({'id': 1, 'result': []})
    assert closed == [{'timeout': 0}]
    instance.websocket_tick({'id': 1, 'result': instance._subscription['params']['channels']})
    assert len(instance._accepted_channels) == 4
    instance.websocket_tick({'channel_name': 'instruments', 'notification': [{'added': native('NEWER')}]})
    assert instance._catalog_cache[0] == 0
    entries.append(native('NEWER'))
    instance._catalogue()
    assert len(instance._subscription['params']['channels']) == 5 and len(closed) == 2


def test_book_and_unverifiable_trade_capabilities(monkeypatch):
    instance, _, entries = setup(monkeypatch)
    assert instance.get_orderbook(entries[0]['instrument_name'])['continuity'] == 'REST_SNAPSHOT_ONLY_NO_SEQUENCE'
    assert not instance.capabilities().trades and instance.capabilities().orderbook
    assert instance.get_trades('BTC').empty
    assert instance.get_trades('BTC').attrs['coverage_complete'] is False
    with pytest.raises(ConnectorError):
        instance.subscribe_trades('BTC', lambda _: None)
    assert instance.get_underlying_quote('BTC') == 100
