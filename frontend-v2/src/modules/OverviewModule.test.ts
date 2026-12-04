import { describe, expect, test } from 'vitest'
import type { Candles, ChainSnapshot } from '../lib/api'
import overviewSource from './OverviewModule.tsx?raw'
import { callVolumeShare, nullableNumber, overviewChartState, overviewExpiries, overviewQuantityGaps, overviewSeriesPoints, overviewSnapshotMatchesScope, overviewStats, sameUnderlyingValue } from './OverviewModule'

function snapshot(partial: Partial<ChainSnapshot> = {}): ChainSnapshot {
  return {
    symbol: 'BTC',
    scope: 'RAW',
    venues: ['deribit'],
    state: 'LIVE',
    updated_at: '2026-09-11T10:00:00Z',
    records: [],
    ...partial,
  } as ChainSnapshot
}

function candles(symbol: string, records: Candles['records']): Candles {
  return { symbol, source: 'fixture', interval: '1d', records }
}

describe('Overview data evidence', () => {
  test('attributes quantity gaps to each source without counting real zeros as missing', () => {
    expect(overviewQuantityGaps([
      { exchange: 'coincall', option_type: 'C', open_interest_underlying: 0, volume_underlying: null },
      { exchange: 'derive', option_type: 'P', open_interest: 8, volume_24h: 0 },
      { exchange: 'deribit', option_type: 'C', quantity_unit: 'UNDERLYING', open_interest: 2, volume_24h: 3 },
    ])).toEqual([['coincall', { oi: 0, volume: 1 }], ['derive', { oi: 1, volume: 0 }]])
  })
  test('uses terminal resources instead of direct chain/candle fetches', () => {
    expect(overviewSource).toContain('useTerminalResource')
    expect(overviewSource).toContain('volatilityChainResource')
    expect(overviewSource).toContain('candlesResource')
    expect(overviewSource).toContain('useMarketUpdateRefresh(refreshChain, 5_000, undefined, 30_000)')
    expect(overviewSource).not.toContain('api.chain(')
    expect(overviewSource).not.toContain('api.candles(')
    expect(overviewSource).toContain('aria-label="Overview raw sources"')
    expect(overviewSource).toContain('aria-pressed={selectedRawVenues.includes(venue)}')
  })

  test('never reuses a snapshot from another mode or raw venue scope', () => {
    const raw = snapshot({ scope: 'RAW · LIVE', venues: ['deribit', 'okx'] })
    expect(overviewSnapshotMatchesScope(raw, 'BTC', 'RAW', ['OKX', 'DERIBIT'])).toBe(true)
    expect(overviewSnapshotMatchesScope(raw, 'BTC', 'RAW', ['DERIBIT'])).toBe(false)
    expect(overviewSnapshotMatchesScope(raw, 'BTC', 'AGGREGATED', [])).toBe(false)
    expect(overviewSnapshotMatchesScope(snapshot({ scope: 'AGGREGATED · LIVE' }), 'BTC', 'AGGREGATED', [])).toBe(true)
  })

  test('keeps partial RAW data only for its requested source scope', () => {
    const partial = snapshot({ scope: 'RAW · DELAYED', venues: ['deribit'], requested_venues: ['deribit', 'okx'] })
    expect(overviewSnapshotMatchesScope(partial, 'BTC', 'RAW', ['OKX', 'DERIBIT'])).toBe(true)
    expect(overviewSnapshotMatchesScope(partial, 'BTC', 'RAW', ['DERIBIT'])).toBe(false)
  })

  test('treats nullish numeric values as unavailable rather than zero', () => {
    expect(nullableNumber(null)).toBeNull()
    expect(nullableNumber(undefined)).toBeNull()
    expect(nullableNumber('')).toBeNull()
    expect(nullableNumber(0)).toBe(0)

    const stats = overviewStats([
      { option_type: 'C', volume_underlying: null, open_interest: null },
      { option_type: 'P', volume_underlying: 5, open_interest: 0 },
      { option_type: '', volume_underlying: 99, open_interest: 99 },
      { option_type: 'UNKNOWN', volume_underlying: 88, open_interest: 88 },
    ])
    expect(stats.callVolume).toBeNull()
    expect(stats.putVolume).toBe(5)
    expect(stats.callOi).toBeNull()
    expect(stats.putOi).toBe(0)
    expect(callVolumeShare(stats)).toBeNull()
    expect(callVolumeShare({ callVolume: 0, putVolume: 0 })).toBeNull()
  })

  test('keeps metric timestamps attached to values after sparse history gaps', () => {
    const chain = snapshot({
      metric_history: [
        { timestamp: '2026-09-11T10:00:00Z', iv_atm: null, total_open_interest: 100 },
        { timestamp: '2026-09-11T10:05:00Z', iv_atm: 42, total_open_interest: null },
        { timestamp: '2026-09-11T10:10:00Z', iv_atm: null, total_open_interest: 125 },
        { timestamp: '2026-09-11T10:15:00Z', iv_atm: 45, total_open_interest: 130 },
      ] as ChainSnapshot['metric_history'],
    })
    expect(overviewSeriesPoints('volatility', chain, null)).toEqual([
      { timestamp: '2026-09-11T10:05:00Z', value: 42 },
      { timestamp: '2026-09-11T10:15:00Z', value: 45 },
    ])
    expect(overviewSeriesPoints('structure', chain, null)).toEqual([
      { timestamp: '2026-09-11T10:00:00Z', value: 100 },
      { timestamp: '2026-09-11T10:10:00Z', value: 125 },
      { timestamp: '2026-09-11T10:15:00Z', value: 130 },
    ])
  })

  test('keeps every factual candle and expiry instead of silently truncating the screen', () => {
    const records = Array.from({ length: 365 }, (_, index) => ({ timestamp: new Date(Date.UTC(2025, 0, 365 - index)).toISOString(), open: 1, high: 1, low: 1, close: index + 1, volume: 1 }))
    const points = overviewSeriesPoints('activity', null, candles('BTC', records))
    expect(points).toHaveLength(365)
    expect(Date.parse(points[0].timestamp)).toBeLessThan(Date.parse(points.at(-1)!.timestamp))
    const chainRows = Array.from({ length: 14 }, (_, index) => ({ expiry: `2027-${String(index + 1).padStart(2, '0')}-01`, option_type: 'C', volume_underlying: 1, open_interest_underlying: 1 }))
    expect(overviewExpiries(chainRows)).toHaveLength(14)
  })

  test('does not reuse retained values across ticker changes', () => {
    const btcSnapshot = snapshot({ symbol: 'BTC' })
    const ethSnapshot = snapshot({ symbol: 'ETH' })
    const btcCandles = candles('BTC', [])
    expect(sameUnderlyingValue('ETH', btcSnapshot, btcSnapshot)).toBeNull()
    expect(sameUnderlyingValue('ETH', ethSnapshot, btcSnapshot)).toBe(ethSnapshot)
    expect(sameUnderlyingValue('SOL', null, btcCandles)).toBeNull()
  })

  test('aggregates expiries without fabricating missing side volumes or shares', () => {
    const expiries = overviewExpiries([
      { expiry: '2027-03-31', option_type: 'C', volume_underlying: null, open_interest: null },
      { expiry: '2027-03-31', option_type: 'P', volume_underlying: 30, open_interest: 8, quantity_unit: 'UNDERLYING' },
      { expiry: '2027-03-31', option_type: '', volume_underlying: 100, open_interest: 100 },
      { expiry: '2027-03-31', option_type: 'UNKNOWN', volume_underlying: 200, open_interest: 200 },
      { expiry: '2027-06-30', option_type: 'C', volume_underlying: 10, open_interest: 4, quantity_unit: 'UNDERLYING' },
      { expiry: '2027-06-30', option_type: 'P', volume_underlying: 30, open_interest: 6, quantity_unit: 'UNDERLYING' },
    ])
    expect(expiries[0]).toEqual(['2027-03-31', { contracts: 2, volume: 30, oi: 8, call: null, put: 30, callShare: null }])
    expect(expiries[1]).toEqual(['2027-06-30', { contracts: 2, volume: 40, oi: 10, call: 10, put: 30, callShare: 25 }])
  })

  test('distinguishes empty chart states from loading and backend partial state', () => {
    expect(overviewChartState('activity', [], { loading: true, error: null, hasValue: false })).toBe('syncing')
    expect(overviewChartState('activity', [], { loading: false, error: 'timeout', hasValue: false })).toBe('error')
    expect(overviewChartState('volatility', [], { loading: false, error: null, hasValue: true, snapshot: snapshot({ state: 'PARTIAL' }) })).toBe('partial')
    expect(overviewChartState('volatility', [{ timestamp: 'a', value: 1 }, { timestamp: 'b', value: 2 }], { loading: true, error: 'refresh failed', hasValue: true, snapshot: snapshot({ state: 'STALE' }) })).toBe('chart')
  })

  test('excludes unverified native amounts and publishes verified coverage', () => {
    const rows = [
      { expiry: '2027-03-31', option_type: 'C', open_interest_underlying: 1, volume_underlying: 2, open_interest: 10, volume_24h: 20 },
      { expiry: '2027-03-31', option_type: 'C', open_interest: 5, volume_24h: 7 },
      { expiry: '2027-03-31', option_type: 'P', open_interest: 3, volume_24h: 4, quantity_unit: 'CONTRACTS', contract_multiplier: .1 },
      { expiry: '2027-03-31', option_type: 'P', open_interest: 0, volume_24h: 0 },
    ]
    const stats = overviewStats(rows)
    expect(stats.callOi).toBe(1)
    expect(stats.callVolume).toBe(2)
    expect(stats.putOi).toBeCloseTo(.3)
    expect(stats.putVolume).toBeCloseTo(.4)
    expect([stats.oiObserved, stats.volumeObserved, stats.contracts]).toEqual([3, 3, 4])
    const expiry = overviewExpiries(rows)[0][1]
    expect(expiry.oi).toBeCloseTo(1.3)
    expect(expiry.volume).toBeCloseTo(2.4)
    expect(overviewStats([{ option_type: 'C', open_interest: 5, contract_multiplier: 1 }]).callOi).toBeNull()
  })
})
