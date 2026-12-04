from copy import deepcopy

import pandas as pd
import pytest

from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.bullish import BullishConnector
from app.data.schemas import deduplicate_trade_events


def market(asset='BTC', side='CALL', identity='100'):
    return {'marketId': identity, 'symbol': f'{asset}-USDC-20300125-100-{side[0]}',
            'marketType': 'OPTION', 'underlyingBaseSymbol': asset, 'underlyingQuoteSymbol': 'USDC',
            'baseSymbol': asset, 'quoteSymbol': 'USDC', 'expiryDatetime': '2030-01-25T08:00:00Z',
            'optionStrikePrice': '100', 'optionType': side, 'marketEnabled': True,
            'settlementAssetSymbol': 'USDC', 'contractMultiplier': '1', 'premiumCapRatio': '.1'}


def ladder(native):
    return {'symbol': native['symbol'], 'baseSymbol': native['underlyingBaseSymbol'],
            'settlementAssetSymbol': native['settlementAssetSymbol'],
            'expiryDatetime': native['expiryDatetime'], 'optionType': native['optionType'],
            'optionStrikePrice': native['optionStrikePrice'], 'quantity': '999999',
            'underlyingPrice': '110', 'markPrice': '9', 'last': None, 'bid': '8', 'ask': '10',
            'openInterest': '0', 'openInterestUSD': '0', 'impliedVolatility': '.50',
            'bidIVPercentage': '45', 'askIVPercentage': '55',
            'greeks': {'delta': '.6', 'gamma': '.01', 'theta': '-1', 'vega': '2'}}


def connector(monkeypatch, natives=None):
    natives = natives if natives is not None else [market(), market('NEW', identity='101')]
    quotes = [ladder(native) for native in natives]
    calls = []
    instance = BullishConnector()

    def public(url, params=None, **kwargs):
        calls.append((url, params))
        if url.endswith('/markets'):
            return deepcopy(natives)
        if url.endswith('/option-ladder'):
            return deepcopy([row for row in quotes if row['baseSymbol'] == params['baseSymbol']])
        if url.endswith('/index-prices'):
            return [{'assetSymbol': asset, 'price': value,
                     'updatedAtTimestamp': str(pd.Timestamp.now(tz='UTC').value // 1_000_000)}
                    for asset, value in [('BTC', '100'), ('NEW', '200'), ('USDC', '1.01')]]
        if url.endswith('/tick'):
            return {'symbol': url.split('/')[-2], 'baseVolume': '0', 'quoteVolume': '0',
                    'createdAtTimestamp': str(pd.Timestamp.now(tz='UTC').value // 1_000_000)}
        if url.endswith('/orderbook/hybrid'):
            return {'symbol': url.split('/')[-3], 'sequenceNumber': 1,
                    'bids': [{'price': 8, 'priceLevelQuantity': 1}],
                    'asks': [{'price': 10, 'priceLevelQuantity': 2}]}
        if url.endswith('/history/option-trades'):
            return []
        raise AssertionError(url)

    monkeypatch.setattr(instance, '_get', public)
    return instance, calls, quotes, natives


def test_entire_catalogue_unrestricted_roots_and_native_eight_utc(monkeypatch):
    instance, calls, _, _ = connector(monkeypatch)
    frame = instance.list_instruments()
    assert set(frame.underlying) == {'BTC', 'NEW'}
    assert frame.expiry.str.contains('08:00:00').all()
    assert frame.native_instrument_id.tolist() == ['100', '101']
    assert frame.pricing_basis.eq('FORWARD_PREMIUM').all()
    assert frame.settlement_style.eq('FUTURES_STYLE_MARGINED_OPTION').all()
    instance.list_instruments()
    assert len(calls) == 1
    assert len(instance.get_option_chain('NEW')) == 1


def test_no_documentary_max_items_truncation(monkeypatch):
    natives = [market(f'ROOT{i}', identity=str(i)) for i in range(15)]
    instance, _, _, _ = connector(monkeypatch, natives)
    assert len(instance.list_instruments()) == 15
    assert len(instance.list_assets()) == 15


def test_forward_index_fx_and_iv_units_never_conflated(monkeypatch):
    instance, _, _, _ = connector(monkeypatch)
    chain = instance.get_option_chain('BTC')
    assert chain.underlying_price.tolist() == [100]
    assert chain.ladder_index_price_native.tolist() == [110]
    assert chain.forward_price_native.isna().all() and chain.forward_price.isna().all()
    assert chain.model_unavailable_reason.tolist() == ['BULLISH_FORWARD_NOT_VERIFIED']
    assert chain.strike_model.tolist() == [100]
    assert chain.mark_iv.tolist() == [50]
    assert chain.bid_iv.tolist() == [45]
    assert chain.ask_iv.tolist() == [55]
    assert chain.contract_multiplier.tolist() == [1]
    assert chain.open_interest.tolist() == [0]
    assert chain.native_delta.tolist() == [.6]
    assert 'delta' not in chain  # No forward sensitivity relabeled as spot.
    assert chain['last'].isna().all()
    assert chain.price_currency.tolist() == ['USDC']
    assert chain.timestamp_source.tolist() == ['LOCAL_RECEIVED_TIME']


def test_quantity_is_not_silently_used_as_volume(monkeypatch):
    instance, _, _, _ = connector(monkeypatch)
    chain = instance.get_option_chain('BTC')
    assert chain.source_quantity.tolist() == [999999]
    assert chain.volume_24h.tolist() == [0]  # Proven tick zero, not absent.
    assert chain.volume_24h_basis.tolist() == ['BULLISH_TICK_BASE_24H']


def test_missing_multiplier_stays_unknown(monkeypatch):
    native = market()
    del native['contractMultiplier']
    instance, _, _, _ = connector(monkeypatch, [native])
    assert instance.get_option_chain('BTC').contract_multiplier.isna().all()


@pytest.mark.parametrize('change', [{'marketId': None}, {'expiryDatetime': 'invalid'},
                                  {'optionStrikePrice': 'nan'}, {'marketType': 'PERPETUAL'}])
def test_invalid_metadata_does_not_publish_partial_catalogue(monkeypatch, change):
    native = market('BAD', identity='102')
    native.update(change)
    instance, _, _, _ = connector(monkeypatch, [market(), native])
    with pytest.raises(ConnectorError):
        instance.list_instruments()
    assert instance._catalog_cache is None


def test_duplicate_contract_identity_rejected(monkeypatch):
    instance, _, _, _ = connector(monkeypatch, [market(), market()])
    with pytest.raises(ConnectorError, match='duplicate'):
        instance.list_instruments()


@pytest.mark.parametrize('field,value', [('optionStrikePrice', '101'),
                                       ('expiryDatetime', '2030-01-25T12:00:00Z'),
                                       ('settlementAssetSymbol', 'USDT'), ('optionType', 'PUT')])
def test_quotes_cannot_cross_contract_identity(monkeypatch, field, value):
    instance, _, quotes, _ = connector(monkeypatch)
    quotes[0][field] = value
    with pytest.raises(ConnectorError, match='matching native'):
        instance.get_option_chain('BTC')
    assert instance._catalog_cache is None


def test_disabled_and_expired_catalogue_retained_but_not_quoted(monkeypatch):
    disabled, expired = market(), market('NEW', identity='101')
    disabled['marketEnabled'] = False
    expired['expiryDatetime'] = '2020-01-25T08:00:00Z'
    instance, _, _, _ = connector(monkeypatch, [disabled, expired])
    assert len(instance.list_instruments()) == 2
    assert instance.get_option_chain('BTC').empty
    assert instance.get_option_chain('NEW').empty


def test_book_and_explicit_trade_ids_exact_taker_side(monkeypatch):
    instance, _, _, _ = connector(monkeypatch)
    name = market()['symbol']
    assert instance.get_orderbook(name)['sequenceNumber'] == 1
    trades = [{'symbol': name, 'tradeId': '100132000019644357', 'price': 8, 'quantity': 2,
               'createdAtTimestamp': '1791147554496', 'isTaker': True, 'side': 'BUY'},
              {'symbol': name, 'tradeId': '100132000019644358', 'price': 8, 'quantity': 2,
               'createdAtTimestamp': '1791147554496', 'isTaker': False, 'side': 'SELL'}]
    frame = instance.trade_frame(trades)
    assert frame.trade_id.tolist() == ['100132000019644357', '100132000019644358']
    assert frame.side.tolist() == ['BUY', '']
    assert frame.timestamp.eq(pd.Timestamp('2026-10-04T20:59:14.496Z')).all()
    assert frame.expiry.str.contains('08:00:00').all()
    assert len(deduplicate_trade_events(pd.concat([frame, frame]))) == 2
    assert instance.trade_frame(trades, since=1791147554497).empty


def test_socket_control_not_mistaken_for_print(monkeypatch):
    instance, _, _, _ = connector(monkeypatch)
    assert instance.websocket_trade_frame({'jsonrpc': '2.0', 'result': {}}).empty
    with pytest.raises(ConnectorError, match='batch'):
        instance.websocket_trade_frame({'data': {'trades': 'invalid'}})


def test_rotating_tick_budget_keeps_entire_catalogue(monkeypatch):
    natives = [market(identity=str(i)) for i in range(11)]
    for i, row in enumerate(natives):
        row['symbol'] += str(i)
    instance, calls, _, _ = connector(monkeypatch, natives)
    chain = instance.get_option_chain('BTC')
    assert len(chain) == 11
    assert chain.volume_24h.notna().sum() == 8
    instance.get_option_chain('BTC')
    checked = [path.split('/')[-2] for path, _ in calls if path.endswith('/tick')]
    assert len(checked) == 11
    assert len(set(checked)) == 11


def test_shared_ticks_full_catalogue_and_compact_monotonic_cache(monkeypatch):
    instance, _, _, natives = connector(monkeypatch)
    calls = []
    class Worker:
        def is_alive(self):
            return True
    def socket(url, messages, callback, **kwargs):
        calls.append((url, messages, callback))
        return Worker()
    monkeypatch.setattr(instance, '_websocket', socket)
    instance.subscribe_ticks()
    instance.subscribe_ticks()
    assert len(calls) == 1
    assert {message['params']['symbol'] for message in calls[0][1]} == {row['symbol'] for row in natives}
    assert all(isinstance(message['id'], str) and message['id'].isdigit() for message in calls[0][1])
    name = natives[0]['symbol']
    now = pd.Timestamp.now(tz='UTC')
    tick = {'symbol': name, 'createdAtTimestamp': str(now.value // 1_000_000), 'baseVolume': '12', 'large_field': 'discard'}
    instance.websocket_tick({'dataType': 'V1TATickerResponse', 'data': tick})
    instance.websocket_tick({'dataType': 'V1TATickerResponse', 'data': {**tick, 'createdAtTimestamp': str((now.value // 1_000_000) - 1), 'baseVolume': '5'}})
    assert len(instance._ticks) == 1
    assert instance._ticks[name]['baseVolume'] == '12'
    assert 'large_field' not in instance._ticks[name]
    with pytest.raises(ConnectorError, match='invalid contract'):
        instance.websocket_tick({'dataType': 'V1TATickerResponse', 'data': {**tick, 'symbol': 'not-listed'}})
    with pytest.raises(ConnectorError, match='rejected'):
        instance.websocket_tick({'result': {'responseCode': 429}})
    with pytest.raises(ConnectorError, match='future'):
        instance.websocket_tick({'dataType': 'V1TATickerResponse', 'data': {**tick, 'createdAtTimestamp': str((now.value // 1_000_000) + 10000)}})


def test_source_error_does_not_replace_last_catalogue(monkeypatch):
    instance, _, _, _ = connector(monkeypatch)
    saved = instance.list_instruments()
    instance._catalog_cache = (0, instance._catalog_cache[1])
    monkeypatch.setattr(instance, '_get', lambda *args, **kwargs: {'message': 'rate limit'})
    with pytest.raises(ConnectorError, match='malformed'):
        instance.list_instruments()
    assert len(instance._catalog_cache[1]) == len(saved)


def test_hub_uses_shared_complete_catalogue_not_priority_root_whitelist(monkeypatch):
    from app.services.live_options import PublicOptionTradeHub
    instance, _, _, natives = connector(monkeypatch)
    calls = []
    class Worker:
        def is_alive(self):
            return True
    monkeypatch.setattr(instance, '_websocket', lambda url, messages, callback, **kwargs:
                        calls.append((url, messages, callback, kwargs)) or Worker())
    monkeypatch.setattr('app.services.live_options.CONNECTORS.public', lambda venue: instance)
    hub = PublicOptionTradeHub()
    hub._subscribe('bullish', ['BTC'])
    hub._subscribe('bullish', ['NEW', 'ETH'])
    assert len(calls) == 2  # One tick socket and one trades socket, not per root.
    expected = {native['symbol'] for native in natives}
    for _, messages, _, kwargs in calls:
        assert {message['params']['symbol'] for message in messages} == expected
        assert kwargs['heartbeat']['id'] == '0'
    natives.append(market('NEXT', identity='102'))
    instance._catalog_cache = (0, instance._catalog_cache[1])
    instance.list_instruments()
    for _, messages, _, _ in calls:
        assert {message['params']['symbol'] for message in messages} == {native['symbol'] for native in natives}
    assert not hub._subscribed['delta_global']
