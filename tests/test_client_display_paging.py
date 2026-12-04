import json
from copy import deepcopy
import pytest
import pandas as pd
import numpy as np
from app import api


def decode(payload):
    return [dict(zip(payload['record_columns'], row)) for row in payload['records']]


@pytest.mark.parametrize('compact', [False, True])
def test_screener_filters_and_pages_complete_catalog_with_nulls_last(compact):
    rows = [{'underlying': 'XRP' if i >= 300 else 'BTC', 'instrument': f'OPTION-{i}', 'option_type': 'C' if i % 2 else 'P',
             'strike': i, 'volume_underlying': None if i == 304 else float(i), 'open_interest_underlying': 0} for i in range(350)]
    payload = {'records': rows, 'generation_id': 'g1'}
    if compact:
        payload = api._compact_chain_projection(payload)
    before = deepcopy(payload)
    first = api._screener_page(payload, 0, 100, '', 'ALL', 0, 'volume', 'desc')
    second = api._screener_page(payload, 1, 100, '', 'ALL', 0, 'volume', 'desc')
    assert first['pagination'] == {'page': 0, 'page_size': 100, 'total': 350, 'catalog_count': 350, 'generation_id': 'g1'}
    assert len(decode(first)) == len(decode(second)) == 100
    assert decode(first)[0]['strike'] == 349
    assert not {row['instrument'] for row in decode(first)} & {row['instrument'] for row in decode(second)}
    # Search reaches contracts outside the initial page; no catalogue truncation.
    filtered = api._screener_page(payload, 0, 100, 'xrp', 'C', 310, 'strike', 'asc')
    assert filtered['pagination']['total'] == 20
    assert [row['strike'] for row in decode(filtered)] == list(range(311, 350, 2))
    last = api._screener_page(payload, 9, 100, '', 'ALL', 0, 'volume', 'desc')
    assert last['pagination']['page'] == 3
    assert decode(last)[-1]['volume_underlying'] is None
    assert payload == before


def test_screener_empty_page_and_natural_sort():
    source = {'records': [{'underlying': name, 'option_type': 'C'} for name in ['XRP10', 'XRP2', 'XRP1']]}
    assert [row['underlying'] for row in decode(api._screener_page(source, 0, 100, '', 'ALL', 0, 'ticker', 'asc'))] == ['XRP1', 'XRP2', 'XRP10']
    empty = api._screener_page({'records': []}, 0, 100, '', 'ALL', 0, 'volume', 'desc')
    assert empty['records'] == [] and empty['pagination']['total'] == 0


@pytest.mark.parametrize('compact', [False, True])
@pytest.mark.parametrize('sort_by', ['ticker', 'expiry', 'strike', 'volume', 'oi', 'iv', 'premium'])
@pytest.mark.parametrize('direction', ['asc', 'desc'])
@pytest.mark.parametrize('query', ['', 'btc', 'OPTION-1'])
def test_narrow_paging_matches_complete_frame_and_keeps_every_output_field(compact, sort_by, direction, query):
    import re
    rows = [{'underlying': 'BTC' if i % 3 else 'XRP2', 'instrument': f'OPTION-{i}', 'option_type': 'C' if i % 2 else 'P',
             'expiry': None if i % 7 == 0 else '2026-12-31', 'exchange': 'deribit', 'strike': None if i % 9 == 0 else i,
             'volume_underlying': None if i % 11 == 0 else i % 12, 'open_interest_underlying': -1 if i % 7 == 0 else 0,
             'mark_iv': None if i % 8 == 0 else 40.5, 'premium_notional_usd': 12.3,
             'delta': None if i % 5 == 0 else .3, 'quote_currency': 'USD', 'contract_multiplier': 0.1} for i in range(350)]
    rows[-1]['extra_diagnostic'] = 'must-not-disappear-on-another-page'
    frame = pd.DataFrame(rows)
    mask = frame.option_type.isin(['C', 'P'])
    if query:
        match = pd.Series(False, index=frame.index)
        for field in ['underlying', 'instrument', 'expiry', 'exchange', 'strike']:
            match |= frame[field].fillna('').astype(str).str.lower().str.contains(query.lower(), regex=False)
        mask &= match
    frame = frame.loc[mask]
    column = {'ticker': 'underlying', 'expiry': 'expiry', 'strike': 'strike', 'volume': 'volume_underlying',
              'oi': 'open_interest_underlying', 'iv': 'mark_iv', 'premium': 'premium_notional_usd'}[sort_by]
    if sort_by in ('ticker', 'expiry'):
        scores = frame[column].fillna('').astype(str).map(lambda value: tuple((0, int(part)) if part.isdigit() else (1, part.casefold()) for part in re.split(r'(\d+)', value)))
    else:
        scores = pd.to_numeric(frame[column], errors='coerce')
        scores = scores.where(np.isfinite(scores))
        if sort_by in ('volume', 'oi'):
            scores = scores.where(scores.ge(0))
    indices = scores.sort_values(ascending=direction == 'asc', kind='stable', na_position='last').index
    start = 100 if len(indices) > 100 else 0
    expected = api.records(frame.loc[indices[start:start + 100]])
    payload = {'records': rows, 'generation_id': 'verified-g1', 'venues': ['deribit']}
    if compact:
        payload = api._compact_chain_projection(payload)
    original = deepcopy(payload)
    result = api._screener_page(payload, 1, 100, query, 'ALL', 0., sort_by, direction)
    assert decode(result) == expected
    assert result['pagination']['total'] == len(frame)
    assert result['pagination']['catalog_count'] == len(rows)
    assert result['generation_id'] == payload['generation_id']
    assert payload == original


def test_vi_display_window_preserves_model_and_full_coverage():
    old = {'timestamp': '2026-10-01T12:00:00Z', 'vi': 50., 'rv': None}
    current = {'timestamp': '2026-10-13T12:00:00Z', 'vi': None, 'rv': 45.}
    future = {'timestamp': '2026-10-14T12:00:00Z', 'vi': 1.}
    payload = {'timestamp': current['timestamp'], 'current': {'vi': 51., 'rv': 45.}, 'history': [old, current, future],
               'historical': {'series': {'rv': [old, current, future]}, 'coverage': {'rv': {'rows': 30000}}, 'method': 'verified'}}
    before = deepcopy(payload)
    result = api._volatility_index_display_history(payload, 1)
    assert result['history'] == [current]
    assert result['historical']['series']['rv'] == [current]
    assert result['current'] == payload['current']
    assert result['historical']['coverage'] == payload['historical']['coverage']
    assert payload == before
