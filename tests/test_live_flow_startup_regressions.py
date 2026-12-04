import pandas as pd
import pytest

from app import api
from app.data.schemas import enrich_trade_notional
from app.services import market
from app.services.market_models import MarketSnapshot


@pytest.mark.parametrize('venue,instrument,price,spot,expected', [
    ('bybit', 'SOL-19OCT26-103-P-USDT', 1.71, 101.75, 10.26),
    ('bybit', 'BTC-19OCT26-81000-C', 100., 81000., 600.),
    ('deribit', 'BTC-19OCT26-81000-C', .01, 81000., 4860.),
    ('deribit', 'BTC_USDC-19OCT26-81000-C', 100., 81000., 600.),
])
def test_known_trade_quotation_does_not_wait_for_option_chain(venue, instrument, price, spot, expected):
    trade = pd.DataFrame([dict(exchange=venue, instrument=instrument, timestamp='2026-10-18T15:41:13Z',
                              price=price, size=6., contract_multiplier=1., underlying_price=spot)])
    result = enrich_trade_notional(trade).iloc[0]
    assert result.premium_usd == pytest.approx(expected)
    assert 'price_currency' not in trade


@pytest.mark.parametrize('updates', [
    {'exchange': 'unknown'}, {'instrument': 'UNKNOWN'},
    {'contract_multiplier': None}, {'price_currency': 'EUR'},
])
def test_unverified_trade_inputs_remain_missing(updates):
    trade = dict(exchange='bybit', instrument='SOL-19OCT26-103-P-USDT', timestamp='2026-10-18T15:41:13Z',
                 price=1.71, size=6., contract_multiplier=1.)
    result = enrich_trade_notional(pd.DataFrame([{**trade, **updates}])).iloc[0]
    assert pd.isna(result.premium_usd)


def test_inverse_trade_still_requires_a_preceding_spot():
    trade = dict(exchange='deribit', instrument='BTC-19OCT26-81000-C', timestamp='2026-10-18T15:41:13Z',
                 price=.01, size=6., contract_multiplier=1., underlying_price=81000.,
                 spot_source='contract_snapshot', spot_observed_at='2026-10-18T15:41:14Z')
    result = enrich_trade_notional(pd.DataFrame([trade])).iloc[0]
    assert pd.isna(result.premium_usd)


def test_flow_enrichment_can_refresh_one_venue_while_general_collector_starts(monkeypatch):
    from app.services.collector import MARKET_COLLECTOR
    calls = []
    class ImmediateThread:
        def __init__(self, target, args, **_):
            self.target, self.args = target, args
        def start(self):
            self.target(*self.args)
    monkeypatch.setattr(market, 'Thread', ImmediateThread)
    monkeypatch.setattr(market, '_chain_refreshing', set())
    monkeypatch.setattr(market, '_chain_cache', {})
    monkeypatch.setattr(market, '_flow_chain_fragments', {})
    monkeypatch.setattr(market, '_flow_enrichment_refresh_at', {})
    monkeypatch.setattr(MARKET_COLLECTOR, 'status', lambda: dict(
        running=True, writer=True, symbols=['SOL'], venues=['bybit', 'deribit']))
    def fetch(venue, symbol):
        calls.append((venue, symbol))
        return pd.DataFrame([dict(exchange=venue, instrument='SOL-19OCT26-103-P-USDT')]), {}, 1.
    monkeypatch.setattr(market, '_fetch_live_chain', fetch)
    monkeypatch.setattr(market, 'refresh_chain_snapshot', lambda *_a, **_k: pytest.fail('no general refresh'))
    market.schedule_flow_enrichment_refresh('bybit', 'SOL')
    market.schedule_flow_enrichment_refresh('bybit', 'SOL')
    assert calls == [('bybit', 'SOL')]
    assert ('bybit', 'SOL') in market._flow_chain_fragments


def test_targeted_flow_refresh_backs_off_after_failure(monkeypatch):
    monkeypatch.setattr(market, '_flow_chain_fragments', {})
    monkeypatch.setattr(market, '_flow_enrichment_refresh_at', {})
    monkeypatch.setattr(market, '_chain_cache', {})
    calls = []
    monkeypatch.setattr(market, '_schedule_chain_refresh', lambda *args: calls.append(args))
    market.schedule_flow_enrichment_refresh('bybit', 'SOL')
    market.schedule_flow_enrichment_refresh('bybit', 'SOL')
    assert len(calls) == 1


@pytest.mark.parametrize('age,expected', [(1, 'READY'), (700, 'STALE')])
def test_live_print_freshness_does_not_inherit_chain_pending_state(age, expected):
    stamp = (pd.Timestamp.now(tz='UTC') - pd.Timedelta(seconds=age)).isoformat()
    snapshot = MarketSnapshot(pd.DataFrame(), 'RAW', (), ('market_chain_snapshot_pending',),
                              state=market.DataState.SYNCHRONIZING)
    sources = dict(requested=['bybit'], publishing=['bybit'], retained=[], failed=[])
    result = api._flow_metadata(snapshot, stamp, record_count=1, complete=True, trade_sources=sources)
    assert result['meta']['data_state'] == expected
    assert result['meta']['sources']['succeeded'] == ['bybit']
    assert result['meta']['sources']['failed'] == []


def test_publication_keeps_paid_premium_distinct_from_forward_value():
    from app.services.live_options import PublicOptionTradeHub
    trade = pd.DataFrame([dict(exchange='bullish', instrument='BTC-19OCT26-81000-C',
        timestamp='2026-10-18T15:41:13Z', price=100., size=6., contract_multiplier=1.,
        price_currency='USD', pricing_basis='FORWARD_PREMIUM')])
    converted = enrich_trade_notional(trade)
    assert pd.isna(converted.iloc[0].premium_usd)
    published = PublicOptionTradeHub._publication_delta_rows(converted)[0]
    assert published['premium_usd'] is None
    assert published['pricing_basis'] == 'FORWARD_PREMIUM'
    assert published['forward_value_usd'] == 600.
