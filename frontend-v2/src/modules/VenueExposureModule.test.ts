import { describe, expect, test } from 'vitest'
import type { VenueExposureProfile } from '../lib/api'
import moduleSource from './VenueExposureModule.tsx?raw'
import { heikinAshiRows, nullableNumeric, profileRows, toggleVenueExposureSource, validCandleRows, validPriceRows, venueExposureCoverage, venueExposureHistoryEvidence, venueExposureHistoryRows, venueExposurePanelState, venueExposureReadouts, venueExposureStateLabel } from './VenueExposureModule'

describe('Venue Exposure panel states', () => {
  const baseProfile = (history: VenueExposureProfile['history']): VenueExposureProfile => ({
    symbol: 'BTC',
    scope: 'RAW',
    venues: ['deribit'],
    state: 'READY',
    updated_at: '2026-09-11T10:00:00Z',
    greek: 'gamma',
    display: 'absolute',
    lookback_minutes: 0,
    compared_at: null,
    expiry: null,
    available_expiries: [],
    dte_max: 3650,
    spot: null,
    gamma_flip: null,
    rows: [],
    source_rows: [],
    history,
  })

  test('does not present initial candle loading or failure as an empty chart', () => {
    expect(venueExposurePanelState('price', { pointCount: 0, valueAvailable: false, loading: true, error: null })).toBe('syncing')
    expect(venueExposurePanelState('price', { pointCount: 0, valueAvailable: false, loading: false, error: 'timeout' })).toBe('error')
    expect(venueExposurePanelState('price', { pointCount: 0, valueAvailable: true, loading: false, error: null })).toBe('no-data')
    expect(venueExposurePanelState('price', { pointCount: 3, valueAvailable: true, loading: true, error: 'refresh failed' })).toBe('chart')
  })

  test('uses backend profile state only when no strike rows are available', () => {
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: false, loading: true, error: null, backendState: null })).toBe('syncing')
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: false, loading: false, error: 'profile failed', backendState: null })).toBe('error')
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: true, loading: false, error: null, backendState: 'NO_DATA' })).toBe('no-data')
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: true, loading: false, error: null, backendState: 'NOT_SUPPORTED' })).toBe('not-supported')
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: true, loading: false, error: null, backendState: 'PARTIAL' })).toBe('partial')
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: true, loading: false, error: null, backendState: 'SYNCHRONIZING' })).toBe('syncing')
    expect(venueExposurePanelState('profile', { pointCount: 0, valueAvailable: true, loading: false, error: null, backendState: 'STALE' })).toBe('stale')
    expect(venueExposurePanelState('profile', { pointCount: 2, valueAvailable: true, loading: true, error: null, backendState: 'STALE' })).toBe('chart')
  })

  test('classifies source breakdown state separately from the profile chart', () => {
    expect(venueExposurePanelState('summary', { pointCount: 0, valueAvailable: false, loading: true, error: null, backendState: null })).toBe('syncing')
    expect(venueExposurePanelState('summary', { pointCount: 0, valueAvailable: false, loading: false, error: 'summary failed', backendState: null })).toBe('error')
    expect(venueExposurePanelState('summary', { pointCount: 0, valueAvailable: true, loading: false, error: null, backendState: 'PARTIAL' })).toBe('partial')
    expect(venueExposurePanelState('summary', { pointCount: 1, valueAvailable: true, loading: true, error: 'refresh failed', backendState: 'STALE' })).toBe('chart')
  })

  test('does not fabricate readout zeros before factual resources exist', () => {
    expect(venueExposureReadouts(null, null)).toEqual([
      { label: 'SOURCES CONTRIBUTING', value: '—' },
      { label: 'OBSERVED CONTRACTS', value: '—' },
      { label: 'NET GEX · USD / 1% MOVE', value: '—', tone: 'muted' },
      { label: 'PROFILE STRIKES', value: '—' },
    ])

    expect(venueExposureReadouts({ ...baseProfile([]), state: 'NO_DATA', venues: [] }, 0)).toEqual([
      { label: 'SOURCES CONTRIBUTING', value: '0/0' },
      { label: 'OBSERVED CONTRACTS', value: '0' },
      { label: 'NET GEX · USD / 1% MOVE', value: '—', tone: 'muted' },
      { label: 'PROFILE STRIKES', value: '0' },
    ])
  })

  test('keeps missing numeric fields unavailable instead of coercing them to zero', () => {
    expect(nullableNumeric(null)).toBeNull()
    expect(nullableNumeric(undefined)).toBeNull()
    expect(nullableNumeric('')).toBeNull()
    expect(nullableNumeric('12.5')).toBe(12.5)

    const partialProfile = { ...baseProfile([]), state: 'PARTIAL', source_rows: [{ exchange: 'deribit', contracts: 4, gex: null, dex: null, vanna: null, charm: null, oi_notional_usd: null, volume_notional_usd: null }] }
    expect(venueExposureReadouts(partialProfile, null)).toContainEqual({ label: 'NET GEX · USD / 1% MOVE', value: '—', tone: 'muted' })
  })

  test('merges strike rows without converting entirely missing exposure fields to zero', () => {
    const profile: VenueExposureProfile = {
      symbol: 'BTC',
      scope: 'RAW',
      venues: ['deribit', 'okx'],
      state: 'PARTIAL',
      updated_at: '2026-09-11T10:00:00Z',
      greek: 'gamma',
      display: 'absolute',
      lookback_minutes: 0,
      compared_at: null,
      expiry: null,
      available_expiries: [],
      dte_max: 3650,
      spot: null,
      gamma_flip: null,
      rows: [
        { strike: 100000, expiry: '2026-12-25', value: null, call: null, put: null, previous: null, change: null, contracts: 2, venues: 'deribit' },
        { strike: 100000, expiry: '2026-12-25', value: null, call: null, put: null, previous: null, change: null, contracts: 3, venues: 'okx' },
        { strike: 90000, expiry: '2026-12-25', value: 10, call: null, put: -4, previous: null, change: null, contracts: 1, venues: 'deribit' },
      ],
      source_rows: [],
      history: [],
    }

    expect(profileRows(profile)).toEqual([
      expect.objectContaining({ strike: 100000, value: null, call: null, put: null, previous: null, change: null, contracts: 5, venues: 'deribit, okx' }),
      expect.objectContaining({ strike: 90000, value: 10, call: null, put: -4, contracts: 1 }),
    ])
  })

  test('keeps persisted history panel visible once a profile exists and explains missing series', () => {
    expect(venueExposureHistoryEvidence(null)).toEqual({ visible: false, pointCount: 0, state: null, copy: null })
    expect(venueExposureHistoryEvidence(baseProfile([]))).toEqual({
      visible: true,
      pointCount: 0,
      state: 'empty',
      copy: 'NO EXPOSURE HISTORY AVAILABLE FOR THIS SELECTION',
    })
    expect(venueExposureHistoryEvidence(baseProfile([{ timestamp: '2026-09-11T10:00:00Z', value: 12, spot: 100000 }]))).toEqual({
      visible: true,
      pointCount: 1,
      state: 'one-point',
      copy: 'BUILDING HISTORY 1/2 · ONE MORE POINT REQUIRED',
    })
    expect(venueExposureHistoryEvidence(baseProfile([
      { timestamp: '2026-09-11T10:00:00Z', value: 12, spot: 100000 },
      { timestamp: '2026-09-11T10:05:00Z', value: 14, spot: 100250 },
    ]))).toEqual({ visible: true, pointCount: 2, state: 'chart', copy: null })
  })

  test('maps commercial states from the profile and its retained factual data', () => {
    expect(venueExposureStateLabel('READY', true, false, 'LIVE', 12)).toBe('LIVE')
    expect(venueExposureStateLabel('PARTIAL_HISTORY', true, false, 'LIVE', 12)).toBe('LIVE')
    expect(venueExposureStateLabel('SYNCHRONIZING', true)).toBe('UPDATING')
    expect(venueExposureStateLabel('READY', true, true)).toBe('UPDATING')
    expect(venueExposureStateLabel('READY', true, false, 'DELAYED', 121, '2026-09-11T10:00:00Z', 'STALE')).toBe('DELAYED · 2 MIN')
    expect(venueExposureStateLabel('STALE', true, false, 'CACHE_FALLBACK', 121, '2026-09-11T10:00:00Z')).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2}$/)
    expect(venueExposureStateLabel('ERROR')).toBe('NO DATA')
  })

  test('sorts and deduplicates history and explains source exclusions without backend tokens', () => {
    const profile = baseProfile([
      { timestamp: '2026-09-11T10:05:00Z', value: 14, spot: 100250 },
      { timestamp: '2026-09-11T10:00:00Z', value: 12, spot: 100000 },
      { timestamp: '2026-09-11T10:05:00Z', value: 15, spot: 100300 },
    ])
    expect(venueExposureHistoryRows(profile)).toEqual([
      expect.objectContaining({ timestamp: '2026-09-11T10:00:00Z' }),
      expect.objectContaining({ timestamp: '2026-09-11T10:05:00Z', value: 15 }),
    ])
    expect(venueExposureCoverage({ ...profile,
      venues: ['deribit', 'okx'], source_rows: [],
      meta: { exposure_coverage: { connected_venues: ['deribit', 'okx'], contributor_venues: ['deribit'], total_rows: 2, eligible_rows: 1, excluded_by_venue: { okx: 1 } }, schema_version: 2, data_state: 'READY', observed_at: null, generated_at: '', freshness_ms: null, generation: null, scope: 'RAW', completeness: { complete: true, received: 1, expected: 1, ratio: 1, scope: 'RAW' }, sources: { requested: [], succeeded: [], failed: [] }, missing_reasons: [] },
    })).toEqual({ connected: ['DERIBIT', 'OKX'], contributors: ['DERIBIT'], excluded: ['OKX: 1 row excluded; no eligible contracts with complete public OI, IV, spot and multiplier inputs.'] })
    expect(venueExposureCoverage({ ...profile, venues: ['deribit', 'okx'], source_rows: [], meta: { exposure_coverage: { connected_venues: ['deribit', 'okx'], contributor_venues: ['deribit'], total_rows: 0, eligible_rows: 0 }, schema_version: 2, data_state: 'READY', observed_at: null, generated_at: '', freshness_ms: null, generation: null, scope: 'RAW', completeness: { complete: true, received: 0, expected: 0, ratio: null, scope: 'RAW' }, sources: { requested: [], succeeded: [], failed: [] }, missing_reasons: [] } }).excluded).toEqual(['OKX: no eligible contracts with complete public OI, IV, spot and multiplier inputs.'])
  })

  test('keeps raw source pills and controls keyboard-accessible', () => {
    expect(moduleSource).toContain('aria-label="Venue Exposure raw sources"')
    expect(moduleSource).toContain('role="group"')
    expect(moduleSource).toContain('aria-pressed={selectedRawVenues.includes(venue)}')
    expect(moduleSource).toContain('label="DISPLAY"')
    expect(moduleSource).not.toContain('label="MODE"')
    expect(moduleSource).not.toContain('venueExposureSummaryResource')
    expect(moduleSource).not.toContain('Estimated Exposures Extended')
    expect(moduleSource).toContain("event.key === 'ArrowUp'")
    expect(moduleSource).toContain("event.key === 'Home'")
    expect(moduleSource).toContain('trigger.current?.focus()')
  })

  test('treats an empty raw selection as all sources', () => {
    expect(toggleVenueExposureSource([], ['deribit', 'okx', 'bybit'], 'okx')).toEqual(['deribit', 'bybit'])
    expect(toggleVenueExposureSource(['deribit', 'okx'], ['deribit', 'okx', 'bybit'], 'bybit')).toEqual([])
  })

  test('uses datetime points, gap segmentation, and valid OHLC only', () => {
    expect(moduleSource).toContain("type: 'datetime'")
    expect(moduleSource).not.toContain('categories: timestamps')
    expect(moduleSource).toContain('gapSize: 15 * 60 * 1000')
    expect(moduleSource).toContain('Recorded market observations; gaps indicate unavailable snapshots')
    const rows = validCandleRows([
      { timestamp: '2026-09-11T10:00:00Z', open: 100, high: 110, low: 90, close: 105, volume: 1 },
      { timestamp: 'invalid', open: 100, high: 110, low: 90, close: 105, volume: 1 },
      { timestamp: '2026-09-11T10:05:00Z', open: 100, high: 90, low: 95, close: null as never, volume: 1 },
    ])
    expect(rows).toHaveLength(1)
    expect(heikinAshiRows(rows)).toEqual([[Date.parse('2026-09-11T10:00:00Z'), 102.5, 110, 90, 101.25]])
    expect(validPriceRows([{ timestamp: '2026-09-11T10:05:00Z', open: null as never, high: null as never, low: null as never, close: 102, volume: 1 }])).toHaveLength(1)
  })
})
