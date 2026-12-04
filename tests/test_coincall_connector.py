import pandas as pd
import pytest
import requests

from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.coincall import CoinCallConnector
from app.data.schemas import canonicalize_observations, enrich_usd_notional


def market(monkeypatch):
    connector = CoinCallConnector()
    expiry = int(pd.Timestamp('2030-01-25T08:00:00Z').timestamp() * 1000)
    calls = []

    def public(url, **kwargs):
        calls.append(url)
        if url.endswith('/config/v1'):
            data = {'optionConfig': {asset + 'USD': {'base': asset, 'settle': 'USD', 'minQty': .01}
                                     for asset in ('BTC', 'SOL', 'XAG', 'EMPTY')}}
        elif '/futures/market/symbol/' in url:
            data = [{'symbol': asset + 'USD', 'baseToken': asset, 'indexPrice': 100,
                     'ts': 1675408117600} for asset in ('BTC', 'SOL', 'XAG')]
        elif '/getInstruments/' in url:
            asset = url.rsplit('/', 1)[1]
            data = [] if asset == 'EMPTY' else [
                {'baseCurrency': asset, 'symbolName': f'{asset}USD-25JAN30-100-{side}',
                 'expirationTimestamp': expiry, 'strike': 100, 'isActive': True}
                for side in ('C', 'P')]
        else:
            asset = url.rsplit('/', 1)[1][:-3]
            data = [{'strike': 100, side + 'Option': {
                'symbol': f'{asset}USD-25JAN30-100-{kind}', 'baseToken': asset,
                'endTime': expiry, 'strike': 100, 'markIv': .5, 'bidIv': .4, 'askIv': .6,
                'markPrice': 8, 'bid': 7, 'ask': 9, 'underlyingPrice': 105,
                'openInterest': 2, 'volume': 999, 'delta': .5 if kind == 'C' else -.5,
                'vega': 1, 'theta': -2, 'gamma': .01}}
                for side, kind in (('call', 'C'), ('put', 'P'))]
        return {'code': 0, 'data': data}

    monkeypatch.setattr(connector, '_get', public)
    return connector, calls


def test_complete_catalogue_uses_config_not_btc_eth_whitelist(monkeypatch):
    connector, calls = market(monkeypatch)
    catalog = connector.list_instruments()
    assert set(catalog.underlying) == {'BTC', 'SOL', 'XAG'}
    assert len(catalog) == 6
    assert catalog.instrument.is_unique
    assert all(pd.to_datetime(catalog.expiry, utc=True).dt.hour == 8)
    assert any('/getInstruments/EMPTY' in path for path in calls)
    first_count = len(calls)
    connector.list_instruments()
    assert len(calls) == first_count


def test_chain_preserves_iv_sides_units_and_local_timestamp_provenance(monkeypatch):
    connector, _ = market(monkeypatch)
    chain = connector.get_option_chain('SOL')
    assert len(chain) == 2
    assert set(chain.option_type) == {'C', 'P'}
    assert chain.mark_iv.tolist() == [50, 50]
    assert chain.bid_iv.tolist() == [40, 40]
    assert chain.ask_iv.tolist() == [60, 60]
    assert chain.contract_multiplier.tolist() == [1, 1]  # underlying quantities, not minQty
    assert chain.volume_24h.isna().all()  # unspecified source period is not 24h
    assert chain.source_volume.tolist() == [999, 999]
    assert chain.underlying_price.tolist() == [100, 100]
    assert chain.forward_price_native.tolist() == [105, 105]
    assert (chain.index_received_timestamp <= chain.timestamp).all()
    normalized = canonicalize_observations(enrich_usd_notional(chain, price_is_underlying=False))
    assert normalized.oi_notional_usd.tolist() == [200, 200]
    assert normalized.exchange_timestamp.isna().all()
    assert normalized.received_timestamp.notna().all()


def test_catalogue_discovers_new_underlyings_after_config_refresh(monkeypatch):
    connector, _ = market(monkeypatch)
    original = connector._get
    clock = [0.0]
    monkeypatch.setattr('app.data.connectors.coincall.monotonic', lambda: clock[0])
    initial = connector.list_instruments()

    def expanded(url, **kwargs):
        payload = original(url, **kwargs)
        if url.endswith('/config/v1'):
            payload['data']['optionConfig']['QQQUSD'] = {'base': 'QQQ', 'settle': 'USD'}
        return payload

    monkeypatch.setattr(connector, '_get', expanded)
    clock[0] = 301.0
    refreshed = connector.list_instruments()
    assert set(refreshed.underlying) == {'BTC', 'SOL', 'XAG', 'QQQ'}
    assert set(initial.instrument).issubset(set(refreshed.instrument))
    assert len(refreshed) == 8 and refreshed.instrument.is_unique
    assert len(refreshed.loc[refreshed.underlying.eq('QQQ')]) == 2


def test_chain_nonfinite_and_missing_values_never_become_zero(monkeypatch):
    connector, _ = market(monkeypatch)
    original = connector._get

    def nonfinite(url, **kwargs):
        payload = original(url, **kwargs)
        if '/get/v1/' in url:
            for row in payload['data']:
                quote = row.get('callOption') or row.get('putOption')
                quote.update({'bid': 0, 'ask': float('inf'), 'markIv': None,
                              'openInterest': 0, 'vega': float('nan')})
        return payload

    monkeypatch.setattr(connector, '_get', nonfinite)
    chain = connector.get_option_chain('BTC')
    assert chain.bid.isna().all() and chain.ask.isna().all()
    assert chain.mark_iv.isna().all() and chain.vega.isna().all()
    assert chain.open_interest.tolist() == [0, 0]


def test_public_error_and_malformed_catalogue_fail_without_partial_publication(monkeypatch):
    connector, _ = market(monkeypatch)
    original = connector._get

    def broken(url, **kwargs):
        if url.endswith('/getInstruments/SOL'):
            return {'code': 10574, 'data': []}
        return original(url, **kwargs)

    monkeypatch.setattr(connector, '_get', broken)
    with pytest.raises(ConnectorError, match='10574'):
        connector.list_instruments()


def test_unknown_asset_does_not_trigger_unbounded_requests(monkeypatch):
    connector, calls = market(monkeypatch)
    assert connector.get_option_chain('UNKNOWN').empty
    assert len(calls) == 1
    assert connector.capabilities().public_websocket is False


def test_retry_after_prevents_immediate_repeated_requests(monkeypatch):
    connector = CoinCallConnector()
    attempted = []
    response = requests.Response()
    response.status_code = 429
    response.headers['Retry-After'] = '120'

    def unavailable(*args, **kwargs):
        attempted.append(1)
        try:
            raise requests.HTTPError(response=response)
        except requests.HTTPError as error:
            raise ConnectorError('CoinCall request failed (HTTPError).') from error

    monkeypatch.setattr(connector, '_get', unavailable)
    monkeypatch.setattr('app.data.connectors.coincall.monotonic', lambda: 1000.)
    with pytest.raises(ConnectorError, match='HTTPError'):
        connector.list_instruments()
    assert connector._retry_at >= 1120
    with pytest.raises(ConnectorError, match='backoff'):
        connector.list_instruments()
    assert len(attempted) == 1


@pytest.mark.parametrize('invalid', ['other_instrument', 'missing_side', 'nonfinite', 'negative_size', 'crossed'])
def test_rest_orderbook_rejects_invalid_snapshot_without_rewriting_quotes(monkeypatch, invalid):
    connector = CoinCallConnector()
    instrument = 'XAGUSD-25JAN30-100-C'
    book = {'symbol': instrument, 'bids': [{'price': '7', 'size': '2'}],
            'asks': [{'price': '9', 'size': '3'}]}
    monkeypatch.setattr(connector, '_get', lambda *args, **kwargs: {'code': 0, 'data': book})
    assert connector.get_orderbook(instrument) == book
    if invalid == 'other_instrument':
        book['symbol'] = 'XAGUSD-25JAN30-100-P'
    elif invalid == 'missing_side':
        del book['asks']
    elif invalid == 'nonfinite':
        book['bids'][0]['price'] = 'nan'
    elif invalid == 'negative_size':
        book['asks'][0]['size'] = '-1'
    else:
        book['bids'][0]['price'] = '10'
    with pytest.raises(ConnectorError, match='orderbook'):
        connector.get_orderbook(instrument)


def test_rest_orderbook_preserves_a_real_empty_side_and_zero_size(monkeypatch):
    connector = CoinCallConnector()
    instrument = 'XAGUSD-25JAN30-100-C'
    book = {'symbol': instrument, 'bids': [], 'asks': [{'price': '9', 'size': '0'}]}
    monkeypatch.setattr(connector, '_get', lambda *args, **kwargs: {'code': 0, 'data': book})
    assert connector.get_orderbook(instrument) == book


def test_large_catalogue_and_reverse_order_preserve_every_identity(monkeypatch):
    connector, _ = market(monkeypatch)
    original = connector._get

    def large(url, **kwargs):
        payload = original(url, **kwargs)
        if url.endswith('/getInstruments/BTC'):
            template = payload['data'][0]
            payload['data'] = [dict(template, symbolName=f'BTCUSD-25JAN30-{strike}-C', strike=strike)
                               for strike in reversed(range(1, 1501))]
        return payload

    monkeypatch.setattr(connector, '_get', large)
    catalog = connector.list_instruments()
    btc = catalog.loc[catalog.underlying.eq('BTC')]
    assert len(btc) == 1500 and btc.instrument.is_unique
    assert set(btc.strike) == set(range(1, 1501))


def test_quote_contract_mismatch_is_not_silently_merged(monkeypatch):
    connector, _ = market(monkeypatch)
    original = connector._get

    def mismatch(url, **kwargs):
        payload = original(url, **kwargs)
        if '/get/v1/' in url:
            payload['data'][0]['callOption']['endTime'] += 4 * 3600 * 1000
        return payload

    monkeypatch.setattr(connector, '_get', mismatch)
    with pytest.raises(ConnectorError, match='identity disagree'):
        connector.get_option_chain('BTC')


def test_chain_reordering_does_not_change_normalized_values(monkeypatch):
    connector, _ = market(monkeypatch)
    original = connector._get
    first = connector.get_option_chain('XAG').set_index('instrument').sort_index()

    def reversed_chain(url, **kwargs):
        payload = original(url, **kwargs)
        if '/get/v1/' in url:
            payload['data'].reverse()
        return payload

    monkeypatch.setattr(connector, '_get', reversed_chain)
    second = connector.get_option_chain('XAG').set_index('instrument').sort_index()
    for column in ('strike', 'option_type', 'mark_iv', 'open_interest', 'underlying_price'):
        pd.testing.assert_series_equal(first[column], second[column])


def test_coincall_is_registered_for_the_full_discovered_universe():
    from app.core.config import MARKET_EXCHANGES
    from app.data.connectors import CONNECTOR_TYPES

    assert CONNECTOR_TYPES.get('coincall') is CoinCallConnector
    assert 'coincall' in MARKET_EXCHANGES


def test_unverified_trades_are_not_polled_or_opened_as_a_socket(monkeypatch):
    from app.services.live_options import PublicOptionTradeHub

    monkeypatch.setattr('app.services.live_options.CONNECTORS.public',
                        lambda venue: pytest.fail('Unsupported trade transport must not be opened'))
    plan = PublicOptionTradeHub().delivery_plan(('coincall',))
    assert plan['rest_trade_venues'] == []
    assert plan['websocket_primary_venues'] == []
    assert plan['delivery_mode_by_venue']['coincall'] == 'NOT_SUPPORTED'


def test_native_index_is_not_reinterpreted_as_the_option_underlying(monkeypatch):
    from app.services.market_frames import repair_catalog_underlyings

    connector, _ = market(monkeypatch)
    catalogue = repair_catalog_underlyings(connector.list_instruments())
    assert set(catalogue.underlying) == {'BTC', 'SOL', 'XAG'}
    chain = repair_catalog_underlyings(connector.get_option_chain('XAG'))
    assert chain.underlying.tolist() == ['XAG', 'XAG']


def test_quote_only_long_tail_refresh_does_not_require_option_trades(monkeypatch):
    from app.services import market as service

    connector, _ = market(monkeypatch)
    snapshot = service.MarketSnapshot(connector.get_option_chain('XAG'), 'RAW', ('coincall',))
    monkeypatch.setattr(service, 'refresh_chain_snapshot', lambda *args, **kwargs: snapshot)
    monkeypatch.setattr(service, '_refresh_trades_uncached',
                        lambda *args, **kwargs: pytest.fail('Unverified trades must not prevent quote publication'))
    monkeypatch.setattr(service, '_trade_cache', {})
    returned, trades = service.refresh_flow_snapshot('XAG', ['coincall'], 'test')
    assert returned is snapshot and len(returned.chain) == 2
    assert trades.empty and trades.attrs['checked_exchanges'] == ()
