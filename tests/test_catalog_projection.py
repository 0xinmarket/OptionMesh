import json

import pandas as pd

from app import api
from app.services.market_models import InstrumentCatalog
from app.services.view_models import records


def test_catalogue_projection_reuses_only_identical_generation_and_scope(monkeypatch):
    frame = pd.DataFrame([{"exchange":"bybit","instrument":"BTC-é","underlying":"BTC","expiry":"2026-12-25",
                           "source_expiry":"2026-12-25T12:00:00Z","strike":90000.,"native_id":"12345678901234567890",
                           "optional":float('nan')}])
    venues = ["bybit"]
    current = [InstrumentCatalog(frame,{"BTC":90000.},tuple(venues),updated_at="2026-10-28T12:00Z")]
    monkeypatch.setattr(api,"_require_session",lambda _:('test',venues))
    monkeypatch.setattr(api,"load_instrument_catalog",lambda *_:current[0])
    monkeypatch.setattr(api,"_read_model_memory",{})
    calls=[]
    monkeypatch.setattr(api,"records",lambda frame:(calls.append(len(frame)),records(frame))[1])
    first=json.loads(api.instrument_catalog(None).body)
    assert first['instruments']==records(frame) and first['coverage']=={'BTC':['bybit']}
    current[0].quotes['BTC']=91000.
    second=json.loads(api.instrument_catalog(None).body)
    assert len(calls)==1 and second['quotes']=={'BTC':91000.}
    assert second['updated_at']==first['updated_at']
    current[0]=InstrumentCatalog(frame.assign(source_expiry="2026-12-25T08:00:00Z"),{'BTC':92000.},tuple(venues),updated_at=first['updated_at'])
    third=json.loads(api.instrument_catalog(None).body)
    assert len(calls)==2 and third['instruments'][0]['source_expiry'].endswith('08:00:00Z')
    venues.append('deribit')
    api.instrument_catalog(None)
    assert len(calls)==3 and len(api._read_model_memory)==2


def test_catalogue_http_keeps_strict_json_without_recursive_encoding(monkeypatch):
    from fastapi.testclient import TestClient
    import fastapi.routing
    frame=pd.DataFrame([{'exchange':'bybit','instrument':'BTC-C','underlying':'BTC','strike':90000.,'missing':float('nan')}])
    catalog=InstrumentCatalog(frame,{'BTC':None},('bybit',),updated_at='2026-10-28T12:00Z')
    monkeypatch.setattr(api,'_require_session',lambda _:('test',['bybit']))
    monkeypatch.setattr(api,'load_instrument_catalog',lambda *_:catalog)
    monkeypatch.setattr(fastapi.routing,'jsonable_encoder',lambda *a,**k: (_ for _ in ()).throw(AssertionError('Duplicate recursive encoding')))
    client=TestClient(api.app,base_url='http://127.0.0.1:8080')
    try: response=client.get('/api/v1/catalog')
    finally: client.close()
    assert response.status_code==200
    assert response.json()['instruments']==records(frame)
    assert response.json()['updated_at']==catalog.updated_at
