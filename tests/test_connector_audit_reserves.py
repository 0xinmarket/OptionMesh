"""Native field counterexamples from the 28 October audit; no network."""
import json
import math

import pandas as pd
import pytest

from app.data.connectors.paradex import ParadexConnector
from app.data.connectors.gate import GateConnector
from app.data.connectors.derive import DeriveConnector
from app.data.connectors.thalex import ThalexConnector
from app.data.schemas import add_dte, canonicalize_observations, utc_timestamp
from app.services.live_options import parse_gate_option_trades


def test_paradex_native_settlement_survives_catalogue_and_chain(monkeypatch):
    connector = ParadexConnector({})
    native = [{"symbol": f"BTC-25DEC26-{hour}-90000-C", "asset_kind": "OPTION", "option_type":"CALL", "base_currency": "BTC",
               "expiry_at": int(pd.Timestamp(f"2026-12-25T{hour}:00Z").timestamp()*1000)} for hour in (8, 12)]
    monkeypatch.setattr(connector, "_markets", lambda: native)
    monkeypatch.setattr(connector, "_summaries", lambda: [dict(row, underlying_price=90000, created_at="2026-12-25T08:00Z") for row in native])
    for frame in (connector.list_instruments(), connector.get_option_chain("BTC")):
        assert [utc_timestamp(x).hour for x in frame.source_expiry] == [8, 12]
        actual = canonicalize_observations(frame.assign(timestamp=pd.Timestamp("2026-12-25T08:00Z")))
        assert actual.expiry.nunique() == 2
        assert add_dte(actual, now=pd.Timestamp("2026-12-25T08:00Z")).dte.tolist() == [0., pytest.approx(4/24)]


@pytest.mark.parametrize("size,fields,expected", [(2, {}, "BUY"), (-2, {}, "SELL"), (0, {}, ""),
    (None, {}, ""), (-2, {"side":"buy", "role":"maker"}, "BUY")])
def test_gate_same_event_has_same_direction_in_three_transports(monkeypatch, size, fields, expected):
    connector = GateConnector({})
    stamp = int(pd.Timestamp("2026-10-28T12:00Z").timestamp()*1000)
    event = {"id":123,"contract":"BTC_USDT-20261225-90000-C","create_time":stamp/1000,
             "create_time_ms":str(stamp),"price":10,"size":size,**fields}
    monkeypatch.setattr(connector, "_public", lambda *args: [event] if size is not None else [])
    recent = connector.get_trades("BTC")
    replay = connector.get_historical_trades("BTC", stamp-1000, stamp+1000)
    socket = parse_gate_option_trades({"channel":"options.trades","event":"update","result":[event]})
    for frame in ([recent,replay,socket] if size is not None else [socket]):
        assert frame.iloc[0].side == expected
        assert frame.iloc[0].trade_id == "123"
        assert frame.iloc[0].timestamp == pd.Timestamp("2026-10-28T12:00Z")


@pytest.mark.parametrize("stats,expected", [({"contract_volume":0},0), ({"contract_volume":0,"c":7},0),
    ({"c":0},0), ({"contract_volume":None,"c":7},7), ({},None), ({"contract_volume":12},12)])
def test_derive_expanded_volume_preserves_zero(monkeypatch, stats, expected):
    connector = DeriveConnector({})
    instrument={"instrument_name":"BTC-20261225-90000-C","base_currency":"BTC","quote_currency":"USDC",
                "is_active":True,"option_details":{"expiry":1798156800,"strike":"90000","option_type":"C"}}
    monkeypatch.setattr(connector,"_instruments",lambda currency=None:[instrument])
    monkeypatch.setattr(connector,"_rpc",lambda *args:{"tickers":{instrument['instrument_name']:{"stats":stats}}})
    actual=connector.get_option_chain("BTC").iloc[0].volume_24h
    assert math.isnan(actual) if expected is None else actual == expected


@pytest.mark.parametrize("reply,confirmed", [({"id":1,"result":["instruments","ticker.BTC.5000ms"]},True),
    ({"id":1,"result":["instruments"]},False), ({"id":1,"result":[]},False),
    ({"id":2,"result":["instruments","ticker.BTC.5000ms"]},False),
    ({"id":1,"result":["instruments","ticker.BTC.5000ms"],"error":{"code":1}},False)])
def test_thalex_shared_ack_requires_the_full_current_request(reply, confirmed):
    connector=ThalexConnector({});command=connector._command(['BTC'])
    key=json.dumps(command,sort_keys=True)
    def state():return {'messages':{key:command},'acks':set(),'channels':set(),'confirmed':False}
    first=object();connector._ws_subscription_states[first]=state()
    connector._ws_acknowledge(first,reply)
    assert connector._ws_subscription_states[first]['confirmed'] is confirmed
    reconnected=object();connector._ws_subscription_states[reconnected]=state()
    connector._ws_acknowledge(reconnected,{'op':'pong'})
    assert connector._ws_subscription_states[reconnected]['confirmed'] is False
