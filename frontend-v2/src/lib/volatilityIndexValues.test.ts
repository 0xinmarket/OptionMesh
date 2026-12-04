import { describe, expect, test } from 'vitest'
import { independentVolatilitySeries, indexValue, realizedValue, volatilityHistory, volatilityHistoryDisplay, volatilityHourlyCoverage, volatilityIndexState, volatilitySeries } from './volatilityIndexValues'
import type { VolatilityIndexResponse } from './api'

const volatilityIndexFixture = (_symbol: string, _mode: string) => ({
  timestamp: '2026-09-27T00:00:00Z', current: { vi: 61 }, quality: { state: 'LIVE' },
  history: [{ timestamp: '2026-09-27T00:00:00Z', vi: 61 }],
}) as VolatilityIndexResponse

describe('horizon-aware volatility values', () => {
  test('independent daily RV renders without VI and keeps daily cadence across long ranges', () => {
    const point = (timestamp: string, value: number) => ({ timestamp, value, resolution_seconds: 86400, source: 'BYBIT', sampling: '1d' })
    const data = { ...volatilityIndexFixture('BTC', 'RAW'), historical: { coverage: {}, replay_state: 'SCANNED', price_rows: 3, price_rows_required: 120, series: { vi: [], drift: [], drift_daily: [], rv: [], rv_daily: [point('2026-09-20T00:00:00Z', 40), point('2026-09-21T00:00:00Z', 41), point('2026-09-25T00:00:00Z', 42)] } } } satisfies VolatilityIndexResponse
    expect(independentVolatilitySeries(data, 7, Date.parse('2026-09-26T00:00:00Z'))!.rv).toEqual([])
    const result = independentVolatilitySeries(data, 7, Date.parse('2026-09-26T00:00:00Z'), 'daily')!
    expect(result.sampling).toBe('daily')
    expect(result.rv.map((point) => point[1])).toEqual([40, 41, null, 42])
    expect(result.vi).toEqual([])
    expect(result.drift).toEqual([])
    expect(volatilityHourlyCoverage(data, 7, Date.parse('2026-09-26T00:00:00Z'), 'daily')[1]).toEqual({ key: 'rv', available: 3, expected: 7, unit: 'days' })
  })
  test('hourly quote checkpoints connect at their documented cadence, not five minutes', () => {
    const vi = ['2026-09-20T00:00:00Z', '2026-09-20T01:00:00Z', '2026-09-20T05:00:00Z'].map((timestamp) => ({ timestamp, value: 40, resolution_seconds: 3600, sampling: 'observed', source: 'REPLAYED PUBLIC QUOTES (HOURLY ARCHIVE)' }))
    const data = { ...volatilityIndexFixture('BTC', 'RAW'), historical: { coverage: {}, replay_state: 'SCANNED', price_rows: 0, price_rows_required: 120, series: { vi, rv: [], rv_daily: [], drift: [], drift_daily: [] } } }
    expect(independentVolatilitySeries(data, 1, Date.parse('2026-09-20T06:00:00Z'))!.vi.map((point) => point[1])).toEqual([40, 40, null, 40])
  })
  test('reconstructed card cannot use live multivenue values or hide unpublished days', () => {
    const point = (timestamp: string, value: number) => ({ timestamp, value, resolution_seconds: 3600, source: 'OKX', sampling: 'hourly', method: 'okx-1' })
    const timestamp = '2026-09-24T00:00:00Z'
    const data = { ...volatilityIndexFixture('BTC', 'RAW'), history_scope: 'okx_reconstructed' as const, historical: { coverage: {}, replay_state: 'COMPLETE', price_rows: 0, price_rows_required: 0, series: { vi: [point(timestamp, 40)], rv: [point(timestamp, 35)], drift: [point(timestamp, 5)], rv_daily: [], drift_daily: [] } } }
    const shown = volatilityHistoryDisplay(data)
    expect(shown.current.vi).toBe(40)
    expect(shown.current.rv).toBe(35)
    expect(shown.current.drift_vol_points).toBe(5)
    expect(shown.timestamp).toBe(timestamp)
    expect(data.current.vi).toBe(61)
    const now = Date.parse('2026-09-27T00:00:00Z')
    expect(independentVolatilitySeries(shown, 1, now)!.vi).toEqual([])
    expect(volatilityHourlyCoverage(data, 7, now)[0]).toEqual({ key: 'vi', available: 1, expected: 168, unit: 'hours' })
  })
  test('a method change creates a gap even at consecutive checkpoints', () => {
    const rows = [0, 1].map((hour) => ({ timestamp: `2026-09-24T0${hour}:00:00Z`, value: 40, resolution_seconds: 3600, source: 'OKX', sampling: 'hourly', method: `version-${hour}` }))
    const data = { ...volatilityIndexFixture('BTC', 'RAW'), historical: { coverage: {}, replay_state: 'COMPLETE', price_rows: 0, price_rows_required: 0, series: { vi: rows, rv: [], drift: [], rv_daily: [], drift_daily: [] } } }
    expect(independentVolatilitySeries(data, 1, Date.parse('2026-09-24T02:00:00Z'))!.vi.map((p) => p[1])).toEqual([40, null, 40])
  })
  test('reads generic values for non-30-day horizons', () => {
    expect(indexValue({ vi: 51.25, vi30: null })).toBe(51.25)
    expect(realizedValue({ rv: 44.5, rv30: null })).toBe(44.5)
  })

  test('a daily current fallback cannot silently label itself five-minute RV', () => {
    const data = { ...volatilityIndexFixture('BTC', 'RAW'), current: { vi: 40, rv: 35, drift_vol_points: 5 }, methodology: { rv_sampling: '1d/30d' } } as VolatilityIndexResponse
    expect(volatilityHistoryDisplay(data).current.rv).toBeNull()
    expect(volatilityHistoryDisplay(data).current.vi).toBe(40)
  })

  test('retains the legacy 30-day aliases for older snapshots', () => {
    expect(indexValue({ vi30: 61 })).toBe(61)
    expect(realizedValue({ rv30: 48 })).toBe(48)
  })

  test('does not turn unavailable values into zero', () => {
    expect(indexValue({ vi: null, vi30: null })).toBeNull()
    expect(realizedValue({ rv: '', rv30: null })).toBeNull()
  })

  test('freshness is independent from partial venue coverage and ages without another response', () => {
    const data = volatilityIndexFixture('BTC', 'RAW')
    data.quality.state = 'LIMITED_COVERAGE'
    const observed = Date.parse(data.timestamp)
    expect(volatilityIndexState(data, false, null, observed + 30_000)).toBe('LIVE')
    expect(volatilityIndexState(data, true, null, observed + 30_000)).toBe('UPDATING')
    expect(volatilityIndexState(data, false, null, observed + 180_000)).toBe('DELAYED')
    expect(volatilityIndexState(data, false, null, observed + 900_000)).toBe('LAST AVAILABLE')
    expect(volatilityIndexState(data, false, 'offline', observed)).toBe('LAST AVAILABLE')
    expect(volatilityIndexState({ ...data, current_error: true }, false, null, observed)).toBe('LAST AVAILABLE')
    expect(volatilityIndexState({ ...data, updating: true }, false, null, observed)).toBe('UPDATING')
  })

  test('orders and deduplicates history, preserving gaps and missing values', () => {
    const data = volatilityIndexFixture('BTC', 'RAW')
    const point = data.history[0]
    data.history = [
      { ...point, timestamp: '2026-09-27T02:00:00Z', vi: null, vi30: null },
      { ...point, timestamp: '2026-09-27T00:00:00Z', vi: 40 },
      { ...point, timestamp: '2026-09-27T00:00:00Z', vi: 41 },
      { ...point, timestamp: '2026-09-20T00:00:00Z', vi: 50 },
    ]
    const points = volatilityHistory(data, 1)
    expect(points).toHaveLength(2)
    expect(volatilitySeries(points, indexValue)).toEqual([
      [Date.parse('2026-09-27T00:00:00Z'), 41],
      [Date.parse('2026-09-27T00:00:00Z') + 1, null],
      [Date.parse('2026-09-27T02:00:00Z'), null],
    ])
  })
})
