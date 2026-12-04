import asyncio
import gzip
import hashlib
import io
import json
import math
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import pytest

pytestmark = pytest.mark.usefixtures("isolated_vi_view")

from app.services import vi_archive as archive

DAY = pd.Timestamp('2026-09-06', tz='UTC')
START = int(DAY.timestamp() * 1000)
NAME = 'BTC-USD-260925-80000-C'


def event(seconds, action='snapshot', **extra):
    return json.dumps(dict(instId=NAME, ts=START + seconds * 1000, action=action,
                           bids=[['.01', '2']], asks=[['.02', '2']]) | extra)


def batch(day=DAY):
    return dict(status='validated', method=archive.METHOD, day=str(day.date()), sha256='a' * 64,
                points=[dict(timestamp=(day + pd.Timedelta(hours=h)).isoformat(), vi=40., rv=35., drift=5.) for h in range(1, 25)])


def test_legacy_vi_batches_are_preserved_but_not_promoted_to_strict_k0(tmp_path):
    old = batch()
    old['method'] = 'OKX_ARCHIVE_BID_ASK_V1'
    path = tmp_path / 'days' / f'{DAY.date()}.json'
    archive.write_json(path, old)
    before = path.read_bytes()
    assert not archive.valid_batch(old, str(DAY.date()))
    result = archive.published_history(tmp_path, now=DAY + pd.Timedelta(days=4))
    assert result['validated_days'] == 0
    assert result['series']['vi'] == result['series']['drift'] == []
    assert path.read_bytes() == before


def test_book_replay_checkpoint_no_future_gap_and_recovery():
    samples, reasons = archive.sample_book([
        event(3500), event(3550, 'update', bids=[['.01', '0'], ['.015', '2']]),
        event(3601, 'update', bids=[['.019', '2']]),  # too late for 01:00
        event(7100, 'update'),  # lost continuity; recent timestamp isn't enough
        event(7201, 'update'), event(10700), event(10801, 'update'),
    ], NAME, START)
    assert samples[START + 3600000]['bid'] == .015
    assert START + 7200000 not in samples
    assert samples[START + 10800000]['observed_ms'] == START + 10700000
    assert reasons['event_gap_without_sequence']


@pytest.mark.parametrize('bad', [event(3550, asks=[['.001', '2']]), event(3550, bids=[['NaN', '2']]), event(3550, instId='ETH')])
def test_invalid_latest_book_does_not_reuse_older_quote(bad):
    samples, _ = archive.sample_book([event(3500), bad, event(3601, 'update')], NAME, START)
    assert START + 3600000 not in samples


def test_sequence_loss_invalidates_until_snapshot():
    samples, reasons = archive.sample_book([event(3500, seqId=4), event(3550, 'update', prevSeqId=3, seqId=5), event(3601, 'update', prevSeqId=5, seqId=6)], NAME, START)
    assert not samples and reasons['sequence_gap'] == 1


def test_tar_trailer_corruption_and_duplicate_members_rejected(tmp_path):
    def make(duplicates=False):
        target = tmp_path / 'sample.tar.gz'
        with tarfile.open(target, 'w:gz') as tar:
            for _ in range(2 if duplicates else 1):
                raw = (event(3500) + '\n').encode()
                member = tarfile.TarInfo(f'{NAME}-L2orderbook-400lv-2026-09-06.data')
                member.size = len(raw)
                tar.addfile(member, io.BytesIO(raw))
        return target
    target = make()
    assert len(archive.replay_tar(target, DAY)[0]) == 1
    target.write_bytes(target.read_bytes()[:-4])
    with pytest.raises((EOFError, gzip.BadGzipFile, tarfile.TarError)):
        archive.replay_tar(target, DAY)
    with pytest.raises(ValueError, match='Duplicate'):
        archive.replay_tar(make(True), DAY)


def test_variance_formula_historical_dte_conversion_and_drift():
    # Symmetric strip at forward 100: Q(80)=Q(120)=1, Q(100)=5.
    # Integral sum = 20/80² + 100/100² + 20/120², same for both terms.
    checkpoint = START + 3600000
    observed = pd.Timestamp(checkpoint, unit='ms', tz='UTC')
    contracts = []
    for days in (20, 40):
        for strike in (80, 100, 120):
            for kind in ('C', 'P'):
                mid = 5 if strike == 100 else 1 + (max(100 - strike, 0) if kind == 'C' else max(strike - 100, 0))
                contracts.append(dict(expiry=observed + pd.Timedelta(days=days), strike=strike, option_type=kind,
                                      samples={checkpoint: dict(bid=(mid - .01)/100, ask=(mid + .01)/100, observed_ms=checkpoint - 1000)}))
    result = archive.calculate_day(contracts, DAY, {checkpoint: 100}, {checkpoint: 35})[0]
    expected = 100 * math.sqrt(2 * (20/80**2 + 100/100**2 + 20/120**2) / (30/365))
    assert result['vi'] == pytest.approx(expected)
    assert result['drift'] == pytest.approx(expected - 35)
    earlier = archive.calculate_day(contracts, DAY, {checkpoint - 60000: 100, checkpoint + 1: 9999}, {checkpoint: 35})[0]
    assert earlier['vi'] == pytest.approx(expected)
    assert earlier['spot_observed_ms'] == checkpoint - 60000
    for item in contracts:
        item['samples'][checkpoint]['observed_ms'] = checkpoint + 1
    assert archive.calculate_day(contracts, DAY, {checkpoint: 100}, {checkpoint: 35})[0]['vi'] is None
    assert archive.calculate_day([], DAY, {}, {checkpoint: 35})[0]['drift'] is None


def test_atomic_windows_retry_and_permanent_failure_preserve_previous(tmp_path, monkeypatch):
    target = tmp_path / 'day.json'
    archive.write_json(target, {'value': 1})
    original = Path.replace
    attempts = []
    def busy(path, dest):
        if dest != target:
            return original(path, dest)
        attempts.append(1)
        if len(attempts) < 5:
            raise PermissionError('Windows sharing violation')
        return original(path, dest)
    monkeypatch.setattr(Path, 'replace', busy)
    archive.write_json(target, {'value': 2})
    assert len(attempts) == 5 and archive.read_json(target) == {'value': 2}
    def denied(path, dest):
        if dest == target:
            raise PermissionError()
        return original(path, dest)
    monkeypatch.setattr(Path, 'replace', denied)
    with pytest.raises(PermissionError):
        archive.write_json(target, {'value': 3})
    assert archive.read_json(target) == {'value': 2}
    assert not list(tmp_path.glob('*.tmp'))


def test_concurrent_readers_only_observe_whole_snapshots(tmp_path):
    target = tmp_path / 'day.json'
    archive.write_json(target, {'value': 0})
    def writer():
        for value in range(15):
            archive.write_json(target, {'value': value})
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(writer)
        for _ in range(30):
            assert isinstance(archive.read_json(target)['value'], int)
        future.result()


def test_rights_and_raw_scope_gate_even_cached_research(monkeypatch):
    import app.api as api
    from tests.test_read_models import _volatility_payload
    monkeypatch.setenv('OPTIONMESH_VI_ARCHIVE_RESEARCH', '1')
    assert archive.archive_access('BTC', 30, 'RAW', ['okx']) is None
    assert archive.archive_access('BTC', 30, 'RAW', ['deribit']) is not None
    assert archive.archive_access('ETH', 30, 'AGGREGATED', ['okx']) is not None
    with monkeypatch.context() as packaged:
        packaged.setattr(archive.sys, 'frozen', True, raising=False)
        assert 'rights' in archive.archive_access('BTC', 30, 'RAW', ['okx'])
    monkeypatch.delenv('OPTIONMESH_VI_ARCHIVE_RESEARCH')
    monkeypatch.setattr(api, '_require_session', lambda _: ('test', ['okx']))
    monkeypatch.setattr(api, '_read_model_payload', lambda *_: {**_volatility_payload(), 'historical': {'series': {'vi': [{'value': 50}]}}})
    result = asyncio.run(api.volatility_index('BTC', 30, 'RAW', None, ['okx'], 'okx_reconstructed'))
    assert result['historical']['series']['vi'] == []
    assert 'rights' in result['historical']['limitation']


def test_cold_endpoint_is_nonblocking_and_failure_is_not_infinite_updating(monkeypatch):
    import time
    import app.api as api
    from app.api_models import VolatilityIndexResponse
    tasks = []
    monkeypatch.setattr(api, '_require_session', lambda _: ('test', ['okx']))
    monkeypatch.setattr(api, '_read_model_snapshot', lambda _: None)
    monkeypatch.setattr(api, '_schedule_read_model_refresh', lambda *args: tasks.append(args))
    monkeypatch.setattr(api, '_volatility_index_payload', lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError('offline')))
    started = time.perf_counter()
    result = asyncio.run(api.volatility_index('BTC', 30, 'AGGREGATED', None, None))
    assert time.perf_counter() - started < .5
    assert VolatilityIndexResponse(**result).updating
    assert result['timestamp'] == '' and result['current']['vi'] is None
    failed = tasks[0][2]()
    assert failed['current_error'] and not failed['updating']
    previous = {**result, 'timestamp': '2026-09-27T12:00:00Z', 'current': {'vi': 40}}
    retained = api._merge_partial_flow_payload('volatility-index', previous, failed)
    assert retained['timestamp'] == previous['timestamp'] and retained['current']['vi'] == 40
    assert retained['current_error']
    archived = {'scope': 'okx_reconstructed', 'method': archive.METHOD, 'series': {}}
    retained = api._merge_partial_flow_payload('volatility-index', previous, {**failed, 'historical': archived})
    assert retained['timestamp'] == previous['timestamp'] and retained['historical'] == archived


def test_partial_history_keeps_complete_chart_but_accepts_current_generation():
    import app.api as api
    stamp = pd.Timestamp.now(tz='UTC').isoformat()
    historical = {'scope': 'okx_reconstructed', 'method': archive.METHOD, 'series': {'vi': [{'timestamp': stamp, 'value': 40}], 'rv': [], 'drift': []}}
    previous = {'current': {'vi': 40}, 'generation_id': 'old', 'historical': historical}
    candidate = {'current': {'vi': 41}, 'generation_id': 'new', 'historical': {**historical, 'series': {}}}
    retained = api._merge_partial_flow_payload('volatility-index', previous, candidate)
    assert retained['generation_id'] == 'new'
    assert retained['historical']['series']['vi'] == historical['series']['vi']
    gated = {**candidate, 'historical': archive.unavailable_history('rights pending')}
    assert api._merge_partial_flow_payload('volatility-index', previous, gated)['historical']['series']['vi'] == []


def test_recorded_sliding_rv_window_never_freezes_new_vi_or_other_series():
    import app.api as api
    now = pd.Timestamp.now(tz='UTC')
    old, shared, recent = [(now - pd.Timedelta(minutes=minutes)).isoformat() for minutes in (20, 10, 0)]
    point = lambda stamp, value: {'timestamp': stamp, 'value': value, 'resolution_seconds': 300, 'source': 'BYBIT', 'sampling': '5m'}
    baseline = {'history_scope_id': 'same', 'historical': {'series': {'vi': [point(shared, 40)], 'rv': [point(old, 30), point(shared, 31)], 'drift': [point(shared, 9)]}}}
    candidate = {'history_scope_id': 'same', 'generation_id': 'new', 'historical': {'replay_state': 'SCANNED', 'series': {
        'vi': [point(shared, 40), point(recent, 41)], 'rv': [point(shared, 32), point(recent, 33)], 'drift': [point(shared, 8), point(recent, 8)], 'rv_daily': [point(recent, 35)]}}}
    merged = api._merge_partial_flow_payload('volatility-index', baseline, candidate)
    assert merged['historical']['series']['vi'][-1]['timestamp'] == recent
    assert [p['value'] for p in merged['historical']['series']['rv']] == [30, 32, 33]
    assert merged['historical']['series']['drift'][-1]['timestamp'] == recent
    assert merged['historical']['series']['rv_daily'] == candidate['historical']['series']['rv_daily']
    assert merged['historical']['coverage']['rv'] == {'rows': 3, 'from': old, 'to': recent}
    assert baseline['historical']['series']['rv'][1]['value'] == 31
    other = {**candidate, 'history_scope_id': 'other'}
    assert api._merge_partial_flow_payload('volatility-index', baseline, other) == other
    baseline['historical']['series']['vi'].extend([point((now - pd.Timedelta(days=366)).isoformat(), 1), point((now + pd.Timedelta(days=1)).isoformat(), 2)])
    assert api._merge_partial_flow_payload('volatility-index', baseline, candidate)['historical']['series']['vi'] == candidate['historical']['series']['vi']


def test_raw_aggregated_archive_identity_and_market_clock(monkeypatch):
    import app.api as api
    from app.services.market_models import MarketSnapshot
    from app.core.capabilities import DataState
    from tests.test_volatility_index_performance import _raw_vi_chain, _install_common_vi_fakes
    now = pd.Timestamp.now(tz='UTC').isoformat()
    snapshot = MarketSnapshot(_raw_vi_chain(('okx',)).assign(timestamp=now), 'RAW', ('okx',), (), DataState.LIVE, now, generation_id='same-generation')
    _install_common_vi_fakes(monkeypatch, snapshot)
    history = {'scope': 'okx_reconstructed', 'method': archive.METHOD, 'series': {}, 'coverage': {}}
    monkeypatch.setenv('OPTIONMESH_VI_ARCHIVE_RESEARCH', '1')
    monkeypatch.setattr(archive, 'published_history', lambda: history)
    raw = api._volatility_index_payload('BTC', 30, ['okx'], 'RAW', history_scope='okx_reconstructed')
    agg = api._volatility_index_payload('BTC', 30, ['okx'], 'AGGREGATED', history_scope='okx_reconstructed')
    assert raw['historical'] == agg['historical'] == history
    assert raw['current'] == agg['current']
    assert raw['generation_id'] == agg['generation_id'] == 'same-generation'
    assert pd.Timestamp(raw['timestamp']) == pd.Timestamp(now)


def test_targeted_replay_falls_back_to_other_usable_expiries(tmp_path):
    target = tmp_path / 'strips.tar.gz'
    with tarfile.open(target, 'w:gz') as tar:
        for days in (10, 20, 29, 40):
            expiry = DAY + pd.Timedelta(days=days)
            for strike in (80, 100, 120):
                for kind in ('C', 'P'):
                    instrument = f'BTC-USD-{expiry:%y%m%d}-{strike}-{kind}'
                    mid = 5 if strike == 100 else 1 + (max(100-strike, 0) if kind == 'C' else max(strike-100, 0))
                    bid, ask = (.03, .01) if days == 29 else ((mid-.01)/100, (mid+.01)/100)
                    raw = '\n'.join(event(hour*3600-1, instId=instrument, bids=[[str(bid), '1']], asks=[[str(ask), '1']]) for hour in range(1, 25)).encode()
                    member = tarfile.TarInfo(f'{instrument}-L2orderbook-400lv-2026-09-06.data')
                    member.size = len(raw)
                    tar.addfile(member, io.BytesIO(raw))
    spots = {START + h*3600000: 100 for h in range(1, 25)}
    targeted, _ = archive.replay_tar(target, DAY, spots)
    full, _ = archive.replay_tar(target, DAY, spots, all_terms=True)
    assert len(targeted) == len(full) == 24  # fallback, not a false missing day
    assert archive.calculate_day(targeted, DAY, spots, {}) == archive.calculate_day(full, DAY, spots, {})
    assert all(p['vi'] is not None for p in archive.calculate_day(targeted, DAY, spots, {}))


def test_warm_rebuild_reports_updating_without_changing_observation(monkeypatch):
    import app.api as api
    from threading import Event
    from time import time
    payload = {'timestamp': '2026-09-27T12:00:00Z', 'current': {'vi': 40}}
    key = api._read_model_key('volatility-index', 'refresh-test')
    monkeypatch.setattr(api, '_read_model_snapshot', lambda _: (time(), payload))
    monkeypatch.setattr(api, '_read_model_inflight', {key: Event()})
    result = api._read_model_payload('volatility-index', ('refresh-test',), 60, lambda: pytest.fail('warm path'))
    assert result['updating'] and result['timestamp'] == payload['timestamp']
    assert 'updating' not in payload


def test_publication_readers_see_finished_refresh(monkeypatch):
    import app.api as api
    from threading import Event
    from time import time
    key = api._read_model_key('volatility-index', 'completed-refresh')
    event = Event()
    payload = {'current': {'vi': 40}, 'timestamp': '2026-09-27T12:00:00Z'}
    stored = {'payload': {**payload, 'current': {'vi': 39}}}
    monkeypatch.setattr(api, '_read_model_inflight', {key: event})
    monkeypatch.setattr(api, '_read_model_snapshot', lambda _: (time(), stored['payload']))
    monkeypatch.setattr(api, '_write_read_model', lambda _key, _name, candidate: stored.update(payload=candidate))
    observed = []
    monkeypatch.setattr(api, '_mark_read_model_publication', lambda _, _payload=None: observed.append(
        api._read_model_payload('volatility-index', ('completed-refresh',), 60, lambda: pytest.fail('warm path'))))
    api._refresh_read_model(key, 'volatility-index', lambda: payload, lambda _: True, event)
    assert event.is_set() and len(observed) == 1
    assert observed[0]['updating'] is False
    assert observed[0]['current']['vi'] == 40


def test_unchanged_vi_snapshot_finishes_without_false_publication(monkeypatch):
    import app.api as api
    from threading import Event
    from time import time
    key = api._read_model_key('volatility-index', 'unchanged-refresh')
    event = Event()
    payload = {'current': {'vi': 40}, 'timestamp': '2026-09-27T12:00:00Z'}
    monkeypatch.setattr(api, '_read_model_inflight', {key: event})
    monkeypatch.setattr(api, '_read_model_snapshot', lambda _: (time(), payload))
    monkeypatch.setattr(api, '_write_read_model', lambda *_: pytest.fail('unchanged snapshot rewritten'))
    monkeypatch.setattr(api, '_mark_read_model_publication', lambda _: pytest.fail('false publication'))
    api._refresh_read_model(key, 'volatility-index', lambda: payload, lambda _: True, event)
    assert event.is_set() and key not in api._read_model_inflight


def test_imported_history_displays_before_live_builder_finishes(monkeypatch):
    import app.api as api
    from app.api_models import VolatilityIndexResponse
    from time import perf_counter
    monkeypatch.setenv('OPTIONMESH_VI_ARCHIVE_RESEARCH', '1')
    monkeypatch.setattr(api, '_require_session', lambda _: ('test', ['okx']))
    monkeypatch.setattr(api, '_read_model_snapshot', lambda _: None)
    scheduled = []
    monkeypatch.setattr(api, '_schedule_read_model_refresh', lambda *args: scheduled.append(args))
    monkeypatch.setattr(api, '_volatility_index_payload', lambda *_a, **_kw: pytest.fail('live build must stay asynchronous'))
    historical = archive.unavailable_history('test')
    historical.update(replay_state='READY', limitation=None)
    historical['series']['vi'] = [{'timestamp': DAY.isoformat(), 'value': 40, 'resolution_seconds': 3600, 'source': 'OKX', 'method': archive.METHOD, 'sampling': 'hourly'}]
    monkeypatch.setattr(archive, 'published_history', lambda: historical)
    start = perf_counter()
    result = asyncio.run(api.volatility_index('BTC', 30, 'RAW', None, ['okx'], 'okx_reconstructed'))
    assert perf_counter() - start < .5
    assert scheduled and result['timestamp'] == '' and result['updating']
    assert VolatilityIndexResponse(**result).historical.series['vi'][0].value == 40
