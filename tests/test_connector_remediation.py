"""Counterexamples from the 20 October connector audit; no live network."""
import math
import json

import pandas as pd
import pytest

from app.data.connectors.base_connector import ConnectorError
from app.data.connectors.bybit import BybitConnector
from app.data.connectors.delta import DeltaConnector
from app.data.connectors.derive import DeriveConnector
from app.data.connectors.okx import OKXConnector
from app.data.connectors.base_connector import BaseConnector
from app.data.connectors.binance import BinanceConnector
from app.data.connectors.gate import GateConnector
from app.services.live_options import PublicOptionTradeHub
from app.services.live_options import parse_gate_option_trades, parse_okx_option_trades
from app.data.schemas import option_parts, enrich_trade_notional


def test_native_bybit_catalogue_includes_noncrypto_and_all_quote_families(monkeypatch):
    connector = BybitConnector({})
    calls = []
    monkeypatch.setattr(connector, "_market", lambda path, params: [
        {"baseCoin": "BTC", "quoteCoin": "USDT", "hasSymbol": 1},
        {"baseCoin": "XAU", "quoteCoin": "USDC", "hasSymbol": 1},
        {"baseCoin": "NOT_LIVE", "hasSymbol": 0},
    ])
    def pages(root=None):
        calls.append(root)
        root = root or "BTC"
        return [{"symbol": f"{root}-30DEC29-100-C", "baseCoin": root}]
    monkeypatch.setattr(connector, "_instrument_pages", pages)
    result = connector.list_instruments()
    assert set(result.underlying) == {"BTC", "XAU"}
    assert calls == [None, "XAU"]


def test_derive_v3_paginated_metadata_and_exact_settlement(monkeypatch):
    connector = DeriveConnector({})
    assert connector.rest_url == "https://api.derive.xyz/v3/public"
    assert connector.ws_url == "wss://api.derive.xyz/v3/ws"
    calls = []
    def rpc(method, body):
        calls.append((method, body))
        page = body["page"]
        return {"pagination": {"num_pages": 2}, "instruments": [{
            "instrument_name": f"ADA-20261030-0_{page}-C", "base_currency": "ADA",
            "option_details": {"expiry": 1793361600, "strike": page / 10, "option_type": "C"}}]}
    monkeypatch.setattr(connector, "_rpc", rpc)
    rows = connector._instruments("ADA")
    assert len(rows) == 2
    assert all(name == "get_all_instruments" for name, _ in calls)
    assert connector._parts(rows[0])["expiry"] == "2026-10-30T12:00:00+00:00"
    assert option_parts(rows[0]["instrument_name"])["strike"] == .1


def test_delta_india_catalogue_follows_cursor_and_rejects_cycle(monkeypatch):
    connector = DeltaConnector({})
    calls = []
    def response(path, params):
        calls.append(params.get("after"))
        return {"result": [{"symbol": str(len(calls)), "contract_type": "call_options"}],
                "meta": {"after": "next" if len(calls) == 1 else None}}
    monkeypatch.setattr(connector, "_response", response)
    assert len(connector._products()) == 2
    assert calls == [None, "next"]
    monkeypatch.setattr(connector, "_response", lambda *args: {
        "result": [{"symbol": "x", "contract_type": "call_options"}], "meta": {"after": "loop"}})
    with pytest.raises(ConnectorError, match="did not advance"):
        connector._products()


def test_okx_uses_standard_tls_port_and_decimal_parser_preserves_legacy():
    assert ":8443" not in OKXConnector.ws_url
    for name in ("ADA-20261030-0_1-C", "ADA-20261030-0.1-C", "ADA_USDC-30OCT26-0d1-C"):
        assert option_parts(name)["strike"] == .1


@pytest.mark.parametrize("currency", ["USD", "USDT", "USDC"])
def test_stable_trade_parity_never_requires_a_market_fx_quote(currency):
    frame = pd.DataFrame([{"exchange": "delta_global", "instrument": "C-BTC-100-301029",
                           "timestamp": pd.Timestamp("2026-10-20T00:00:00Z"),
                           "price": 100., "size": 2., "price_currency": currency,
                           "contract_multiplier": .1, "quote_usd_rate": float("nan")}])
    row = enrich_trade_notional(frame).iloc[0]
    assert row.price_usd == 100 and row.premium_usd == 20
    frame["contract_multiplier"] = float("nan")
    assert math.isnan(enrich_trade_notional(frame).iloc[0].premium_usd)


def test_okx_mark_is_not_substituted_by_last(monkeypatch):
    connector = OKXConnector({})
    name = "BTC-USD-291030-100-C"
    monkeypatch.setattr(connector, "_option_underlyings", lambda _: ["BTC-USD"])
    def public(path, params):
        if path.endswith("tickers"):
            return [{"instId": name, "last": "99", "ts": "1792454400000"}]
        if path.endswith("mark-price"):
            return [{"instId": name, "markPx": "50", "ts": "1792454400000"}]
        return []
    monkeypatch.setattr(connector, "_public", public)
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.mark == 50 and row['last'] == 99
    monkeypatch.setattr(connector, "_public", lambda path, params: public(path, params) if not path.endswith("mark-price") else [])
    row = connector.get_option_chain("BTC").iloc[0]
    assert math.isnan(row.mark) and row['last'] == 99


def test_delta_zero_oi_and_unknown_multiplier_are_not_replaced(monkeypatch):
    connector = DeltaConnector({})
    product = {"symbol": "C-BTC-100-301029", "contract_type": "call_options",
               "underlying_asset": {"symbol": "BTC"}, "settlement_time": "2029-10-30T12:00:00Z",
               "strike_price": 100}
    monkeypatch.setattr(connector, "_products", lambda: [product])
    monkeypatch.setattr(connector, "_public", lambda *args: [{**product, "oi_contracts": 0, "oi": 42, "volume": 3,
        'quotes': {'bid_iv': .4, 'ask_iv': .5}, 'greeks': {'gamma': .01}}])
    row = connector.get_option_chain("BTC").iloc[0]
    assert row.open_interest == 0
    assert row.bid_iv == 40 and row.ask_iv == 50 and row.native_gamma == .01
    assert math.isnan(row.contract_multiplier) and math.isnan(row.volume_24h)
    monkeypatch.setattr(connector, "_public", lambda *args: [
        {"id": 123, "price": 10, "size": 2, "buyer_role": "taker", "timestamp": "2026-10-20T00:00:00Z"},
        {"id": 124, "price": 10, "size": 2, "buyer_role": "maker", "timestamp": "2026-10-20T00:00:00Z"}])
    trades = connector.get_trades("BTC")
    assert trades.trade_id.tolist() == ["123", "124"] and trades.side.tolist() == ["BUY", "SELL"]
    assert trades.contract_multiplier.isna().all() and trades.attrs['coverage_complete'] is False


@pytest.mark.parametrize('venue,command,reply', [
    ('bybit', {'op': 'subscribe', 'args': ['publicTrade.BTC']}, {'op': 'subscribe', 'success': True}),
    ('bybit', {'op': 'subscribe', 'args': ['publicTrade.BTC']},
     {'type': 'COMMAND_RESP', 'success': True, 'data': {'successTopics': ['publicTrade.BTC'], 'failTopics': []}}),
    ('bullish', {'id': '1', 'method': 'subscribe'}, {'id': '1', 'result': {'responseCode': '200'}}),
    ('okx', {'op': 'subscribe', 'args': [{'channel': 'trades', 'instId': 'BTC-C'}]},
     {'event': 'subscribe', 'arg': {'channel': 'trades', 'instId': 'BTC-C'}}),
])
def test_ack_requires_a_real_subscription_response(venue, command, reply):
    connector = OKXConnector({})
    connector.exchange = venue
    socket = object()
    state = {'messages': {json.dumps(command, sort_keys=True): command}, 'acks': set(), 'channels': set(), 'confirmed': False}
    connector._ws_subscription_states[socket] = state
    connector._ws_acknowledge(socket, {'op': 'pong'})
    assert state['confirmed'] is False
    connector._ws_acknowledge(socket, reply)
    assert state['confirmed'] is True
    assert BaseConnector._ws_protocol_error({'op': 'subscribe', 'success': False, 'ret_msg': 'denied'}) == 'denied'
    assert BaseConnector._ws_protocol_error({'result': {'responseCode': '200'}}) is None
    assert BaseConnector._ws_protocol_error({'type': 'COMMAND_RESP', 'success': True, 'data': {'failTopics': ['publicTrade.ETH']}}) is not None


def test_reconciliation_cannot_ack_a_new_connection_or_partial_scope(monkeypatch):
    status = {'total_connections': 2, 'connected_at': '2026-10-20T10:01:00Z', 'last_disconnect_at': '2026-10-20T10:00:00Z'}
    class Connector:
        def websocket_status(self):
            return status
    monkeypatch.setattr('app.services.live_options.CONNECTORS.public', lambda _: Connector())
    hub = PublicOptionTradeHub()
    hub._subscribed['deribit'] = {'BTC', 'ETH', 'USDC'}
    hub._sequence_incomplete_venues.add('deribit')
    proof = {'venue': 'deribit', 'underlying': 'BTC', 'complete': True, 'generation': 1,
             'gap_revision': 0, 'since': 1792483200000, 'until': 1792494000000}
    hub.acknowledge_reconciliation([proof, {**proof, 'underlying': 'ETH'}])
    assert not hub._reconciled_connections
    proof['generation'] = 2
    hub.acknowledge_reconciliation([proof])
    assert not hub._reconciled_connections  # ETH is still missing.
    hub.acknowledge_reconciliation([proof, {**proof, 'underlying': 'ETH'}])
    assert hub._reconciled_connections == {'deribit': 2}
    assert not hub._sequence_incomplete_venues
    hub._gap_revision['deribit'] = 1
    hub.acknowledge_reconciliation([{**proof, 'generation': 3}, {**proof, 'underlying': 'ETH', 'generation': 3}])
    assert hub._reconciled_connections == {'deribit': 2}


@pytest.mark.parametrize('venue', ['okx', 'paradex'])
def test_new_same_root_contract_updates_shard_without_another_socket(monkeypatch, venue):
    prefix = 'BTC-USD' if venue == 'okx' else 'BTC'
    instruments = [f'{prefix}-291030-100-C', f'{prefix}-291030-110-C']
    opened, changed = [], []
    class Connector:
        ws_url = 'wss://example.invalid'
        def _websocket(self, _url, messages, _callback, **kwargs):
            opened.append(messages)
        def update_websocket_subscriptions(self, messages, desired):
            changed.append((list(messages), list(desired)))
            messages[:] = desired
    connector = Connector()
    monkeypatch.setattr('app.services.live_options.CONNECTORS.public', lambda _: connector)
    monkeypatch.setattr(PublicOptionTradeHub, '_cached_instruments', staticmethod(lambda *args: list(instruments)))
    hub = PublicOptionTradeHub()
    hub._subscribe(venue, ['BTC'])
    instruments[:] = [f'{prefix}-291030-110-C', f'{prefix}-291030-120-C']
    hub._subscribe(venue, ['BTC'])
    if venue == 'okx':
        assert len(opened) == 1 and not changed
        assert opened[0][0]['args'] == [{'channel': 'option-trades', 'instType': 'OPTION', 'instFamily': 'BTC-USD'}]
        instruments.append('BTC-USDC-291030-120-C')
        hub._subscribe(venue, ['BTC'])
        assert len(opened) == 1 and len(changed) == 1
        assert 'BTC-USDC' in json.dumps(opened)
        return
    assert len(opened) == 1 and changed
    assert '120-C' in json.dumps(opened) and '100-C' not in json.dumps(opened)


def test_derive_new_roots_reuse_the_single_v3_socket(monkeypatch):
    opened = []
    class Connector:
        ws_url = 'wss://example.invalid'
        def _websocket(self, _url, messages, _callback, **kwargs):
            opened.append(messages)
        def update_websocket_subscriptions(self, messages, desired):
            messages[:] = desired
    monkeypatch.setattr('app.services.live_options.CONNECTORS.public', lambda _: Connector())
    hub = PublicOptionTradeHub()
    hub._subscribe('derive', ['BTC', 'ETH'])
    hub._subscribe('derive', ['BTC', 'ETH', 'SOL', 'ADA', 'AVAX'])
    assert len(opened) == 1 and len(opened[0]) == 5


def test_binance_reusing_payload_does_not_refresh_its_receipt_time(monkeypatch):
    connector = BinanceConnector({})
    native = {'symbol': 'BTC-291030-100-C', 'bidPrice': '1', 'askPrice': '2', 'volume': '3'}
    def market(path):
        if path.endswith('ticker'):
            return [native]
        if path.endswith('mark'):
            return [{'symbol': native['symbol'], 'markPrice': '1.5'}]
        return {'optionSymbols': [{'symbol': native['symbol'], 'unit': '1'}]}
    monkeypatch.setattr(connector, '_market', market)
    monkeypatch.setattr(connector, 'open_interest_snapshot', lambda *args: {})
    first = connector.get_option_chain('BTC').iloc[0]
    connector._market_backoff_until['/eapi/v1/ticker'] = float('inf')
    cached_at, payload = connector._market_cache['/eapi/v1/ticker']
    connector._market_cache['/eapi/v1/ticker'] = (cached_at - 1000, payload)
    second = connector.get_option_chain('BTC').iloc[0]
    assert first.timestamp == second.timestamp == first.received_timestamp
    assert first.price_currency == 'USDT' and first.timestamp_source == 'LOCAL_RECEIVED_TIME'
    assert '_received_at' not in native
    connector.close()


def test_gate_native_id_and_millisecond_precision_match_rest_and_socket(monkeypatch):
    connector = GateConnector({})
    event = {'contract': 'BTC_USDT-20291030-100-C', 'id': 123, 'create_time': 1792454400,
             'create_time_ms': 1792454400123, 'price': '10', 'size': 2}
    monkeypatch.setattr(connector, '_underlying', lambda _: 'BTC_USDT')
    monkeypatch.setattr(connector, '_public', lambda *args: [event])
    rest = connector.get_trades('BTC').iloc[0]
    socket = parse_gate_option_trades({'channel': 'options.trades', 'event': 'update', 'result': [event]}).iloc[0]
    assert rest.trade_id == socket.trade_id == '123'
    assert rest.timestamp == socket.timestamp == pd.Timestamp('2026-10-20T00:00:00.123Z')


def test_http_budget_stops_next_page_and_retains_received_raw(monkeypatch):
    connector = OKXConnector({})
    clock, requests = [9.], []
    monkeypatch.setattr('app.data.connectors.base_connector.monotonic', lambda: clock[0])
    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {'data': []}
    def get(*args, **kwargs):
        requests.append(kwargs['timeout'])
        return Response()
    monkeypatch.setattr(connector.session, 'get', get)
    with connector.request_deadline(10.):
        connector._get('https://example.invalid/public')
        clock[0] = 11.
        with pytest.raises(ConnectorError, match='budget expired'):
            connector._get('https://example.invalid/next')
    assert requests == [1.] and len(connector.raw_events) == 1
    assert connector._request_timeout() > 1.


def test_okx_aggregated_message_remains_identified_as_such():
    row = parse_okx_option_trades({'arg': {'channel': 'trades', 'instId': 'BTC-USD-291030-100-C'},
        'data': [{'tradeId': '123', 'count': '3', 'seqId': 456, 'px': '1', 'sz': '2', 'ts': '1792454400000'}]}).iloc[0]
    assert row.native_match_count == 3 and row.native_aggregate_sequence == 456
    assert row.trade_event_kind == 'AGGREGATED_MATCHES'


def test_okx_execution_channel_matches_rest_identity_without_expanding_matches(monkeypatch):
    from app.data.schemas import deduplicate_trade_events
    connector = OKXConnector({})
    event = {'instId': 'BTC-USD-291030-100-C', 'tradeId': '123', 'px': '1', 'sz': '2',
             'side': 'buy', 'fillVol': '.5', 'idxPx': '100', 'ts': '1792454400000'}
    monkeypatch.setattr(connector, '_option_underlyings', lambda _: ['BTC-USD'])
    monkeypatch.setattr(connector, '_public', lambda *_args, **_kwargs: [event])
    rest = connector.get_trades('BTC')
    socket = parse_okx_option_trades({'arg': {'channel': 'option-trades', 'instType': 'OPTION',
        'instFamily': 'BTC-USD'}, 'data': [event]})
    merged = deduplicate_trade_events(pd.concat([rest, socket], ignore_index=True))
    assert len(merged) == 1 and merged.iloc[0]['size'] == 2
    assert merged.iloc[0].trade_event_kind == 'PUBLIC_TRADE'
    assert merged.iloc[0].timestamp == rest.iloc[0].timestamp  # Cached replay never becomes fresh.
    captured = []
    monkeypatch.setattr(connector, '_websocket', lambda *args, **kwargs: captured.append((args, kwargs)))
    connector.subscribe_trades(event['instId'], lambda _: None)
    assert captured[0][0][1]['args'] == [{'channel': 'option-trades', 'instType': 'OPTION', 'instId': event['instId']}]
    assert captured[0][1]['heartbeat'] == 'ping'


def test_bybit_catalogue_cursor_cycle_is_not_a_complete_result(monkeypatch):
    connector = BybitConnector({})
    monkeypatch.setattr(connector, '_get', lambda *args, **kwargs: {'retCode': 0,
        'result': {'list': [{'symbol': 'BTC-C'}], 'nextPageCursor': 'same'}})
    with pytest.raises(ConnectorError, match='partial catalogue'):
        connector._instrument_pages('BTC')


def test_market_packet_cannot_clear_a_rejected_subscription(monkeypatch):
    connector = BybitConnector({})
    observations = []
    class Socket:
        def __init__(self, _url, **callbacks):
            self.callbacks, self.sock, self.connected = callbacks, self, True
        def send(self, _payload):
            pass
        def run_forever(self, **kwargs):
            self.callbacks['on_open'](self)
            for payload in [
                {'success': True, 'op': 'subscribe'},
                {'success': False, 'op': 'subscribe', 'ret_msg': 'denied'},
                {'topic': 'publicTrade.BTC', 'data': [{'i': '1'}]},
            ]:
                self.callbacks['on_message'](self, json.dumps(payload))
                observations.append(connector.websocket_status())
            connector.request_stop()
        def close(self, **kwargs):
            self.connected = False
    monkeypatch.setattr('app.data.connectors.base_connector.websocket.WebSocketApp', Socket)
    connector._websocket('wss://example.invalid', {'op': 'subscribe', 'args': ['publicTrade.BTC']}, lambda _: None).join(1)
    assert [item['subscriptions_confirmed'] for item in observations] == [True, False, False]
    assert observations[-1]['last_error'] == 'protocol: denied'


def test_partial_pagination_error_preserves_already_received_raw(monkeypatch):
    from app.services import market
    saved = []
    class Connector:
        raw_events = []
        def get_trades(self, _symbol):
            self.raw_events = [{'payload': {'id': 'received-before-budget'}}]
            raise ConnectorError('budget expired')
    class Repository:
        def write_raw(self, venue, dataset, payload):
            saved.extend(payload)
        def latest_frame(self, *args):
            return pd.DataFrame()
    monkeypatch.setattr(market, '_public_connector', lambda _: Connector())
    monkeypatch.setattr(market, 'MarketRepository', Repository)
    monkeypatch.setattr(market, '_latest_persisted_trades', lambda *args: pd.DataFrame())
    with pytest.raises(RuntimeError, match='No configured exchange returned trades'):
        market._refresh_trades_uncached('BTC', ['okx'], 'test',
            chain=pd.DataFrame({'exchange': ['okx']}), hydrate_history=False)
    assert saved == [{'payload': {'id': 'received-before-budget'}}]
