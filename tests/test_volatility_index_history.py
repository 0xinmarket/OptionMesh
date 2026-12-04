import numpy as np
import pandas as pd
import pytest

from app.services.volatility_index import realized_volatility
from app.core.quant_conventions import VOLATILITY_INDEX_METHODOLOGY_VERSION
from app.services.volatility_index_history import independent_histories, recorded_raw_vi, replay_vi, rolling_rv
from app.services import market, candle_sources
from app.data import repository as repository_module
from app.services import option_history
from tests.test_volatility_index_performance import _raw_vi_chain


@pytest.mark.parametrize("same_scope", [False, True])
def test_metric_disk_wait_does_not_serialize_unrelated_scopes(monkeypatch, same_scope):
    from threading import Event, Thread

    entered, release, second_done = Event(), Event(), Event()
    writes, errors = [], []
    monkeypatch.setattr(option_history, "_last_write", {})
    monkeypatch.setattr(option_history, "_last_persisted_timestamp", {})
    class Repository:
        def latest_frame(self, *args):
            if args[-1].endswith("busy"):
                entered.set()
                assert release.wait(3)
            return pd.DataFrame()
        def write_frame(self, *args):
            writes.append(args[-2])
    monkeypatch.setattr(option_history, "MarketRepository", Repository)
    row = pd.DataFrame([{"timestamp": pd.Timestamp.now(tz="UTC"), "vi_target_days": 30., "vi_value": 40.}])
    def persist(scope, done=None):
        try:
            option_history.persist_option_metric_snapshot("BTC", row, scope, interval_seconds=300)
        except Exception as exc:
            errors.append(exc)
        finally:
            if done: done.set()
    first = Thread(target=persist, args=("busy",));second = Thread(target=persist, args=("busy" if same_scope else "visible", second_done))
    first.start()
    try:
        assert entered.wait(1)
        second.start()
        completed_while_blocked = second_done.wait(.5)
    finally:
        release.set();first.join(3)
        if second.ident is not None: second.join(3)
    assert not first.is_alive() and not second.is_alive() and not errors
    assert completed_while_blocked is not same_scope
    assert writes.count("option_metrics_btc_busy") == 1


def candles(days=120, cadence=300):
    times = pd.date_range('2026-05-01', periods=days * 86400 // cadence + 1, freq=f'{cadence}s', tz='UTC')
    rng = np.random.default_rng(7)
    return pd.DataFrame({'timestamp': times, 'close': 100 * np.exp(np.cumsum(rng.normal(0, .001, len(times)))), 'source': 'BYBIT'})


@pytest.mark.parametrize('cadence', [300, 86400])
def test_independent_rv_matches_existing_formula_without_lookahead(cadence):
    frame = candles(cadence=cadence)
    now = frame.timestamp.iloc[-1]
    points = rolling_rv(frame, 30, cadence, now=now)
    assert len(points) > 80
    for point in points[::max(1, len(points) // 10)]:
        stamp = pd.Timestamp(point['timestamp'])
        closed = frame.loc[(frame.timestamp + pd.Timedelta(seconds=cadence)).le(stamp)]
        expected = realized_volatility(closed if cadence == 300 else pd.DataFrame(), closed if cadence == 86400 else pd.DataFrame(), 30)[0]
        assert point['value'] == pytest.approx(expected, rel=1e-9)
    assert pd.Timestamp(points[-1]['timestamp']) <= now
    prefix = frame.loc[frame.timestamp < now - pd.Timedelta(days=20)]
    earlier = rolling_rv(prefix, 30, cadence, now=now)
    assert points[:len(earlier)] == earlier


def test_missing_candles_remain_a_gap_and_daily_is_separate():
    frame = candles(100)
    frame = frame.loc[~frame.timestamp.between('2026-07-01', '2026-07-03')]
    points = rolling_rv(frame, 30, 300)
    assert not any(pd.Timestamp('2026-07-04', tz='UTC') < pd.Timestamp(p['timestamp']) < pd.Timestamp('2026-07-25', tz='UTC') for p in points)
    result = independent_histories([], frame, candles(120, 86400), 30)
    assert result['series']['vi'] == result['series']['drift'] == []
    assert result['coverage']['rv']['rows'] > 100
    assert result['coverage']['rv_daily']['rows'] > 80


def test_replay_uses_historical_expiries_and_selected_quotes():
    frame = _raw_vi_chain()
    observed = pd.Timestamp('2026-08-26T08:00:00Z')
    frame['expiry'] = frame.dte.map(lambda dte: (observed + pd.Timedelta(days=dte)).isoformat())
    frame['dte'] = 0.0  # stale current DTE must never be reused
    points = replay_vi([frame], 'BTC', ['deribit'], 30)
    assert len(points) == 1 and 40 < points[0]['value'] < 60
    assert replay_vi([frame], 'BTC', ['aevo'], 30) == []
    future = frame.copy()
    future['timestamp'] = pd.Timestamp.now(tz='UTC') + pd.Timedelta(days=1)
    assert replay_vi([future], 'BTC', ['deribit'], 30) == []


def test_replay_streams_inputs_without_retaining_full_frames(monkeypatch):
    import weakref
    from app.services import volatility_index_history as history
    frame = _raw_vi_chain()
    observed = pd.Timestamp('2026-08-26T08:00:00Z')
    frame['expiry'] = frame.dte.map(lambda days: (observed + pd.Timedelta(days=days)).isoformat())
    expected = replay_vi([frame.assign(timestamp=observed + pd.Timedelta(seconds=11))], 'BTC', ['deribit'], 30)
    references, strips = [], []
    original = history.volatility_index_calculation
    def calculate(rows, *args):
        strips.append(rows)
        assert 'unused_payload' not in rows and 'open_interest' not in rows
        return original(rows, *args)
    monkeypatch.setattr(history, 'volatility_index_calculation', calculate)
    def inputs():
        for index in range(12):
            current = frame.assign(timestamp=observed + pd.Timedelta(seconds=index), unused_payload='not needed for variance')
            if len(references) > 1:
                assert references[-2]() is None, 'A full input frame survived more than one read'
            references.append(weakref.ref(current))
            yield current
    points = replay_vi(inputs(), 'BTC', ['deribit'], 30)
    assert len(points) == 1 and len(strips[0]) == len(frame.loc[frame.exchange.eq('deribit')])
    assert points == expected
    assert all(reference() is None for reference in references)


def test_short_request_cannot_truncate_long_window():
    frame = candles(150)
    result = market._merge_candle_history(frame, frame.tail(100), '5m', 2000)
    assert len(result) == len(frame)


def test_sampled_iterator_reads_one_file_at_a_time_and_preserves_list_api(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    root = tmp_path / 'normalized' / 'venue' / 'option_chain' / 'date=2026-10-14' / 'hour=00'
    root.mkdir(parents=True)
    files = [root / f'{index}.parquet' for index in range(3)]
    for index, path in enumerate(files):
        pd.DataFrame({'value': [index]}).to_parquet(path)
    repository = repository_module.MarketRepository()
    monkeypatch.setattr(repository.manifest, 'files', lambda *_: files)
    reads, original = [], repository._read_parquet_frame
    def read(path):
        reads.append(path)
        return original(path)
    monkeypatch.setattr(repository, '_read_parquet_frame', read)
    iterator = repository.iter_sampled_frames('normalized', 'venue', 'option_chain', 0, every_snapshot=True)
    assert reads == []
    first = next(iterator)
    assert len(reads) == 1
    streamed = [first, *iterator]
    listed = repository.read_sampled_frames('normalized', 'venue', 'option_chain', 0, every_snapshot=True)
    assert [row.value.iloc[0] for row in streamed] == [row.value.iloc[0] for row in listed] == [0, 1, 2]
    assert len(repository.read_sampled_frames('normalized', 'venue', 'option_chain', 0, limit=1, every_snapshot=True)) == 1


def test_restart_reads_more_than_twenty_thousand_candles(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    frame = candles(90)
    frame['symbol'], frame['interval'] = 'BTC', '5m'
    repository_module.MarketRepository().write_frame('normalized', 'all', 'spot_candles_btc_5m', frame)
    restored = repository_module.MarketRepository().latest_frame('normalized', 'all', 'spot_candles_btc_5m')
    assert len(restored) == len(frame) > 20000
    assert rolling_rv(restored, 30, 300) == rolling_rv(frame, 30, 300)


def test_compact_vi_history_survives_restart_and_preserves_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    monkeypatch.setattr(option_history, '_last_write', {})
    monkeypatch.setattr(option_history, '_last_persisted_timestamp', {})
    now = pd.Timestamp.now(tz='UTC').floor('5min')
    for stamp in (now - pd.Timedelta(minutes=5), now):
        row = pd.DataFrame([{'timestamp': stamp, 'symbol': 'BTC', 'scope_id': 'selected', 'vi_value': 40.0, 'vi_target_days': 30}])
        option_history.persist_option_metric_snapshot('BTC', row, 'selected', interval_seconds=0)
    option_history._last_write.clear()
    option_history._last_persisted_timestamp.clear()
    restored = option_history.load_option_metric_history('BTC', resolution='snapshot', scope_id='selected')
    assert len(restored) == 2
    assert option_history.load_option_metric_history('BTC', resolution='snapshot', scope_id='other').empty


def test_rest_pages_are_checkpointed_before_interruption_and_can_resume():
    saved = []
    calls = []
    def request(url, params):
        calls.append(params)
        if len(calls) > 1:
            raise RuntimeError('interrupted')
        return {'retCode': 0, 'result': {'list': [[str(1700000000000 - i * 300000), '100', '101', '99', '100', '1'] for i in range(1000)]}}
    with pytest.raises(RuntimeError, match='interrupted'):
        candle_sources.bybit_candles('BTC', '5m', 2000, request, on_page=saved.append)
    assert len(saved) == 1 and len(saved[0]) == 1000
    boundary = int(pd.to_datetime(saved[0].timestamp, utc=True).min().timestamp() * 1000) - 1
    calls.clear()
    candle_sources.bybit_candles('BTC', '5m', 1000, request, before=boundary)
    assert calls[0]['end'] == str(boundary)


def test_replay_retains_fresh_strip_when_another_venue_is_delayed():
    frame = _raw_vi_chain(('deribit',))
    observed = pd.Timestamp('2026-08-26T08:04:00Z')
    frame['timestamp'] = observed
    frame['expiry'] = frame.dte.map(lambda dte: (observed + pd.Timedelta(days=dte)).isoformat())
    delayed = frame.assign(exchange='okx', timestamp=observed - pd.Timedelta(seconds=180), bid_usd=1e8, ask_usd=2e8)
    expected = replay_vi([frame], 'BTC', ['deribit', 'okx'], 30)
    actual = replay_vi([frame, delayed], 'BTC', ['deribit', 'okx'], 30)
    assert len(actual) == 1
    assert actual == expected


def test_raw_analytics_reuse_requires_identical_scope_schema_and_horizon():
    scope = option_history.history_scope_id('BTC', 'RAW', ['deribit'])
    now = pd.Timestamp.now(tz='UTC').floor('5min')
    row = {'timestamp': now, 'symbol': 'BTC', 'scope_id': scope,
           'vi_methodology_version': VOLATILITY_INDEX_METHODOLOGY_VERSION,
           'metric_schema_version': option_history.METRIC_SCHEMA_VERSION, 'vi30': 40., 'drift_vol_points': 999.}
    rows = pd.DataFrame([row, {**row, 'timestamp': now + pd.Timedelta(days=1)},
                         {**row, 'metric_schema_version': 4}, {**row, 'scope_id': 'legacy_unscoped'}])
    points = recorded_raw_vi(rows, 'BTC', ['deribit'], 30)
    assert len(points) == 1 and points[0]['value'] == 40
    assert 'drift_vol_points' not in points[0]
    assert recorded_raw_vi(rows, 'BTC', ['okx'], 30) == []
    assert recorded_raw_vi(rows, 'BTC', ['deribit'], 14) == []
    assert recorded_raw_vi(rows.drop(columns='vi_methodology_version'), 'BTC', ['deribit'], 30) == []
    assert recorded_raw_vi(rows.assign(vi_methodology_version='VI_MODEL_FREE_V2'), 'BTC', ['deribit'], 30) == []


def test_vi_cadence_uses_market_buckets_not_wall_clock_throttle(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    monkeypatch.setattr(option_history, '_last_write', {})
    monkeypatch.setattr(option_history, '_last_persisted_timestamp', {})
    monkeypatch.setattr(option_history, 'monotonic', lambda: 100.)
    now = pd.Timestamp.now(tz='UTC').floor('h')
    for minutes, seconds in ((4, 59), (5, 1), (5, 10), (10, 1)):
        row = pd.DataFrame([{'timestamp': now + pd.Timedelta(minutes=minutes, seconds=seconds),
                             'symbol': 'BTC', 'scope_id': 'selected', 'vi_value': 40., 'vi_target_days': 30}])
        option_history.persist_option_metric_snapshot('BTC', row, 'selected', interval_seconds=300)
    restored = option_history.load_option_metric_history('BTC', resolution='snapshot', scope_id='selected')
    assert len(restored) == 3


def test_replay_reader_does_not_discard_checkpoints_in_the_same_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(repository_module, 'CACHE_ROOT', tmp_path)
    repository = repository_module.MarketRepository()
    for stamp in ('2026-09-20T10:00:00Z', '2026-09-20T10:05:00Z'):
        repository.write_frame('derived', 'all', 'checkpoints', pd.DataFrame([{'timestamp': stamp, 'value': 40.}]))
    assert len(repository.read_sampled_frames('derived', 'all', 'checkpoints', 0)) == 1
    assert len(repository.read_sampled_frames('derived', 'all', 'checkpoints', 0, every_snapshot=True)) == 2


def test_recorded_raw_vi_matches_current_formula_and_drift_is_recomputed():
    from app.services.volatility import volatility_summary, volatility_index_calculation
    frame = _raw_vi_chain(('deribit',))
    scope = option_history.history_scope_id('BTC', 'RAW', ['deribit'])
    row = option_history.option_metric_row('BTC', frame, volatility_summary(frame), frame.timestamp.iloc[0], scope_id=scope)
    points = recorded_raw_vi(row, 'BTC', ['deribit'], 30)
    assert points[0]['value'] == pytest.approx(volatility_index_calculation(frame, 30, 0, 'BTC').value)
    result = independent_histories([], candles(), candles(150, 86400), 30, points)
    assert len(result['series']['drift']) == 1
    rv = [point for point in result['series']['rv'] if pd.Timestamp(point['timestamp']) <= pd.Timestamp(points[0]['timestamp'])][-1]
    assert result['series']['drift'][0]['value'] == pytest.approx(points[0]['value'] - rv['value'])


def test_autonomous_vi_recording_never_waits_for_rv_or_rest(monkeypatch):
    from app import api
    from app.services.market_models import MarketSnapshot
    frame = _raw_vi_chain()
    snapshot = MarketSnapshot(frame, 'RAW', ('deribit', 'okx'), updated_at=frame.timestamp.iloc[0])
    for name in ('load_chain', 'load_public_candles_cache_first', 'load_option_metric_history'):
        monkeypatch.setattr(api, name, lambda *_args, **_kwargs: pytest.fail('VI recording must only use collected quotes'))
    rows = []
    monkeypatch.setattr(api, 'persist_option_metric_snapshot', lambda _symbol, row, **_kwargs: rows.append(row))
    api._record_volatility_index_chain('BTC', 30, ['deribit', 'okx'], snapshot)
    assert len(rows) == 1 and rows[0].iloc[0].vi_value > 0
    assert rows[0].iloc[0].rv_value is None
