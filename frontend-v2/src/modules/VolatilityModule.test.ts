import { describe, expect, it } from 'vitest'
import volatilitySource from './VolatilityModule.tsx?raw'
import {
  chartHasRenderableSeries,
  volatilitySkewMethodLabel,
  volatilityIvPercent,
  volatilityIvDistribution,
  volatilityIvMatrix,
  volatilityDailySummary,
  volatilitySmileSeries,
  volatilityDistributionHistory,
  volatilityOptionSide,
  volatilityPriorSurface,
  volatilityRankLabel,
  volatilityRegimeHistory,
  volatilitySnapshotMatchesScope,
  volatilityStateEvidence,
  volatilityStrikeBuckets,
    volatilitySurfacePoints,
    volatilitySurfaceData,
  volatilityTermRows,
  volatilityTermState,
  volatilityTimestamp,
  volatilityUpdatedLabel,
  volatilityHistoryPoints,
  volatilityFreshnessLabel,
  volatilityAxisLabel,
  volatilityMatchedPrior,
  volatilityCurrentSurface,
  volatilityRollingHistory,
  volatilityRollingProgress,
  volatilitySeriesPoints,
} from './VolatilityModule'
import type { ChainRecord, ChainSnapshot } from '../lib/api'

describe('VolatilityModule factual helpers', () => {
  it('shows clearly identified inputs, never fabricated statistics, while rolling windows are incomplete', () => {
    expect(volatilitySource).toContain("data: hasVov ? vov : ivHistory")
    expect(volatilitySource).toContain("data: hasRegime ? regime : vrpHistory")
    expect(volatilitySource).toContain('Not a Vol-of-Vol estimate')
    expect(volatilitySource).toContain('Not a regime classification')
    expect(chartHasRenderableSeries([{ name: 'Regime', data: [[1, null], [2, 0]], color: '#fff' }])).toBe(true)
    expect(chartHasRenderableSeries([{ name: 'Regime', data: [[1, null], [2, Number.NaN]], color: '#fff' }])).toBe(false)
  })
  it('summarizes actual local-day observations without manufacturing missing days or zeros', () => {
    const start = Date.parse('2026-09-01T10:00:00Z')
    const result = volatilityDailySummary([[start, 2], [start + 900_000, null], [start + 1_800_000, -1], [start + 3 * 86_400_000, 4]])
    expect(result).toHaveLength(2)
    expect(result[0]).toMatchObject({ timestamp: start, count: 2, min: -1, max: 2, median: .5 })
  })
  it('keeps exact expiries and observed Call/Put values in the selected smile', () => {
    const rows: ChainRecord[] = [{ expiry: 'A', strike: 90, mark_iv: 40, option_type: 'C' }, { expiry: 'A', strike: 90, mark_iv: 45, option_type: 'P' }, { expiry: 'B', strike: 90, mark_iv: 60, option_type: 'P' }]
    const result = volatilitySmileSeries(rows, ['A'], 100, true)
    expect(result).toHaveLength(2)
    expect(result[0].data[0][0]).toBeCloseTo(-10)
    expect(result.map((row) => row.data[0][1])).toEqual([40, 45])
    expect(volatilitySmileSeries(rows, ['A'], null, true).every((row) => !row.data.length)).toBe(true)
  })
  it('does not count missing option volumes as zero in the expiry matrix', () => {
    const result = volatilityIvMatrix([{ expiry: 'A', strike: 100, dte: 30, volume_underlying: null }, { expiry: 'B', strike: 100, dte: 60, volume_underlying: 0 }, { expiry: 'B', strike: 100, dte: 60, volume_underlying: 5 }], 'volume')
    expect(result.expiries).toEqual(['B'])
    expect(result.data).toEqual([[0, 0, 5]])
  })
  it('counts real IV samples without counting gaps, zeros or the reference as data', () => {
    const result = volatilityIvDistribution([[1, 40], [2, null], [3, 42], [4, 0], [5, NaN]], 45)
    expect(result.bins.reduce((sum, bin) => sum + bin.count, 0)).toBe(2)
    expect(result.referenceIndex).toBeDefined()
    expect(volatilityIvDistribution([[1, null]], 40).bins).toEqual([])
  })
  it('keeps exact-expiry cells and leaves missing matrix coordinates empty', () => {
    const matrix = volatilityIvMatrix([
      { expiry: '2026-10-30T08:00:00Z', dte: 29, strike: 100, mark_iv: 40 },
      { expiry: '2026-10-30T08:00:00Z', dte: 29, strike: 100, mark_iv: 42 },
      { expiry: '2026-10-30T16:00:00Z', dte: 29.33, strike: 110, mark_iv: 45 },
      { expiry: '2026-10-30T08:00:00Z', dte: 29, strike: 110, mark_iv: null },
    ])
    expect(matrix.expiries).toHaveLength(2)
    expect(matrix.strikes).toEqual([100, 110])
    expect(matrix.data).toEqual([[0, 0, 41], [1, 1, 45]])
  })
  it('does not pool different IV methods in the descriptive distribution', () => {
    const snapshot = { history_scope_id: 'scope', volatility_history: { scope_id: 'scope', coverage: {}, series: { iv_atm: [
      { timestamp: '2026-10-01T00:00:00Z', value: 100, scope_id: 'scope', history_method: 'old' },
      { timestamp: '2026-10-01T00:15:00Z', value: 40, scope_id: 'scope', history_method: 'new' },
    ] } } } as unknown as ChainSnapshot
    expect(volatilityDistributionHistory(snapshot).map(([, value]) => value)).toEqual([40])
  })
  it('uses Delta mark history only when the requested source matches', () => {
    const snapshot = { symbol: 'BTC', records: [], volatility_history_source: 'delta_mark', metric_history: [{ timestamp: '2026-10-01T00:00:00Z', iv_atm: 999 }], volatility_history: { source: 'delta_mark', scope_id: 'delta', series: { iv_atm: [{ timestamp: '2026-10-01T00:00:00Z', value: 40 }] }, coverage: {}, reconstruction: { state: 'COMPLETE' } } } as unknown as ChainSnapshot
    expect(volatilitySeriesPoints(snapshot, 'iv_atm')).toEqual([[Date.parse('2026-10-01T00:00:00Z'), 40]])
    expect(volatilitySeriesPoints(snapshot, 'skew')).toEqual([])
    expect(volatilitySeriesPoints({ ...snapshot, volatility_history: { ...snapshot.volatility_history!, source: 'okx_reconstructed' } }, 'iv_atm')).toEqual([])
  })
  it('never joins OKX reconstructed series with recorded multivenue points', () => {
    const snapshot = { history_scope_id: 'multi', volatility_history_source: 'okx_reconstructed', metric_history: [{ timestamp: '2026-09-01T00:00:00Z', iv_atm: 999 }], volatility_history: { source: 'okx_reconstructed', scope_id: 'okx', coverage: {}, series: { iv_atm: [{ timestamp: '2026-09-01T00:15:00Z', value: 40, scope_id: 'okx' }] } } } as unknown as ChainSnapshot
    expect(volatilitySeriesPoints(snapshot, 'iv_atm').map(([, value]) => value)).toEqual([40])
    expect(volatilitySeriesPoints(snapshot, 'skew')).toEqual([])
    expect(volatilitySeriesPoints({ ...snapshot, volatility_history: undefined }, 'iv_atm')).toEqual([])
  })
  it('requires full windows and restarts after a missing observation', () => {
    const points = Array.from({ length: 20 }, (_, index) => [index, index] as [number, number | null])
    expect(volatilityRollingHistory(points, 20, (values) => values.length).slice(0, 19).every(([, value]) => value == null)).toBe(true)
    expect(volatilityRollingHistory(points, 20, (values) => values.length).at(-1)?.[1]).toBe(20)
    expect(volatilityRollingProgress([...points, [21, null], [22, 1]], 20)).toBe(1)
  })
  it('uses daily cadence for RV, keeps independent nulls and rejects other scopes', () => {
    const snapshot = { history_scope_id: 'scope', metric_history: [], volatility_history: { scope_id: 'scope', coverage: { realized_vol_30d: { cadence_seconds: 86400 } }, series: { realized_vol_30d: [
      { timestamp: '2026-09-01T00:00:00Z', value: 40, scope_id: 'scope' },
      { timestamp: '2026-09-02T00:00:00Z', value: 41, scope_id: 'scope' },
      { timestamp: '2026-09-03T00:00:00Z', value: null, scope_id: 'scope' },
      { timestamp: '2026-09-06T00:00:00Z', value: 42, scope_id: 'scope' },
    ] } } } as unknown as ChainSnapshot
    expect(volatilitySeriesPoints(snapshot, 'realized_vol_30d').map(([, y]) => y)).toEqual([40, 41, null, null, 42])
    expect(volatilitySeriesPoints({ ...snapshot, history_scope_id: 'other' }, 'realized_vol_30d')).toEqual([])
    const changed = { ...snapshot, volatility_history: { ...snapshot.volatility_history!, series: { iv_atm: [
      { timestamp: '2026-09-01T00:00:00Z', value: 40, scope_id: 'scope', history_method: 'old' },
      { timestamp: '2026-09-01T00:15:00Z', value: 41, scope_id: 'scope', history_method: 'new' },
    ] } } }
    expect(volatilitySeriesPoints(changed, 'iv_atm').map(([, value]) => value)).toEqual([40, null, 41])
  })
  it('retains nulls and separates long holes and incompatible skew methods', () => {
    const history = [
      { timestamp: '2026-09-30T00:00:00Z', scope_id: 'raw', skew: 3, skew_method: 'MATCHED_25_DELTA' },
      { timestamp: '2026-09-30T00:15:00Z', scope_id: 'raw', skew: null, skew_method: 'MATCHED_25_DELTA' },
      { timestamp: '2026-09-30T01:00:00Z', scope_id: 'raw', skew: 2, skew_method: 'MATCHED_ATM_STRIKE' },
    ] as never
    expect(volatilityHistoryPoints(history, 'skew').map((point) => point[1])).toEqual([3, null, null, 2])
    expect(chartHasRenderableSeries([{ name: 'Absent', color: '#fff', data: [[1, null]] }])).toBe(false)
  })
  it('accepts partial RAW availability only for the requested selection', () => {
    const snapshot = { symbol: 'BTC', scope: 'RAW', venues: ['okx'], requested_venues: ['okx', 'deribit'] } as ChainSnapshot
    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'RAW', ['DERIBIT', 'OKX'])).toBe(true)
    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'RAW', ['OKX'])).toBe(false)
  })
  it('lets retained data age even during reconstruction', () => {
    const snapshot = { symbol: 'BTC', scope: 'RAW', state: 'LIVE', venues: [], records: [{ strike: 100 }], updated_at: '2026-09-30T00:00:00Z' } as ChainSnapshot
    const observed = Date.parse(snapshot.updated_at!)
    expect(volatilityFreshnessLabel(snapshot, false, null, observed + 120_000)).toBe('LIVE')
    expect(volatilityFreshnessLabel(snapshot, false, null, observed + 121_000)).toBe('DELAYED')
    expect(volatilityFreshnessLabel(snapshot, true, null, observed + 601_000)).toMatch(/^LAST AVAILABLE/)
    expect(volatilityUpdatedLabel(snapshot.updated_at)).toBe('02:00:00')
  })
  it('formats variance ticks distinctly without a negative zero', () => {
    expect(volatilityAxisLabel(-0.000001, 0.01)).not.toContain('-0.000')
    expect(volatilityAxisLabel(0.01, 0.01)).not.toBe(volatilityAxisLabel(0.02, 0.01))
  })
  it('matches surface change by exact expiry and scope, not nearest DTE', () => {
    const current = { timestamp: '2026-09-30T01:00:00Z', scope_id: 'raw', method: 'M', observations: [], points: [{ strike: 100, dte: 29, iv: 42, expiry: 'E' }] }
    const previous = { ...current, timestamp: '2026-09-30T00:00:00Z', points: [{ strike: 100, dte: 30, iv: 40, expiry: 'E' }] }
    expect(volatilityMatchedPrior(current, previous)).toEqual([[100, 29, 40]])
    expect(volatilityMatchedPrior(current, { ...previous, scope_id: 'other' })).toEqual([])
    expect(volatilityMatchedPrior(current, { ...previous, points: [{ strike: 100, dte: 29, iv: 40, expiry: 'OTHER' }] })).toEqual([])
    expect(volatilityMatchedPrior(current, { ...previous, points: undefined })).toEqual([])
  })
  it('uses the same exact-expiry cells for the current mesh and delta matching', () => {
    const rows = [
      { strike: 100, expiry: 'E', dte: 29.001, mark_iv: 40 },
      { strike: 100, expiry: 'E', dte: 29.003, mark_iv: 44 },
      { strike: 100, expiry: 'OTHER', dte: 30, mark_iv: 45 },
      { strike: 10, expiry: 'E', dte: 29, mark_iv: 50 },
    ] as ChainRecord[]
    const surface = volatilityCurrentSurface(rows, 100)
    expect(volatilityCurrentSurface([...rows].reverse(), 100)).toEqual(surface)
    expect(surface.surface_counts).toEqual({ admissible_observations: 3, total_cells: 2, represented_cells: 2 })
    const point = surface.points.find((row) => row.expiry === 'E')!
    expect(surface.observations).toContainEqual([point.strike, point.dte, point.iv])
    const current = { ...surface, timestamp: '2026-10-01T12:00:00Z', scope_id: 'S', method: 'M' }
    const previous = { ...current, timestamp: '2026-10-01T11:00:00Z', points: [{ ...point, dte: 30, iv: 39 }] }
    expect(volatilityMatchedPrior(current, previous)).toEqual([[100, point.dte, 39]])
  })
  it('parses option sides strictly and rejects unknown values', () => {
    expect(volatilityOptionSide('C')).toBe('call')
    expect(volatilityOptionSide('CALL')).toBe('call')
    expect(volatilityOptionSide('P')).toBe('put')
    expect(volatilityOptionSide('PUT')).toBe('put')
    expect(volatilityOptionSide('')).toBeNull()
    expect(volatilityOptionSide('PERP')).toBeNull()
    expect(volatilityOptionSide(null)).toBeNull()
  })

  it('rejects invalid timestamps instead of substituting wall-clock time', () => {
    expect(volatilityTimestamp('2026-09-11T08:00:00Z')).toBe(Date.parse('2026-09-11T08:00:00Z'))
    expect(volatilityTimestamp('not-a-date')).toBeNull()
    expect(volatilityTimestamp(null)).toBeNull()
    expect(volatilityUpdatedLabel('not-a-date')).toBe('WAITING')
  })

  it('parses canonical volatility percent without heuristic unit conversion', () => {
    expect(volatilityIvPercent(2.5)).toBe(2.5)
    expect(volatilityIvPercent('2.5')).toBe(2.5)
    expect(volatilityIvPercent(null)).toBeNull()
    expect(volatilityIvPercent('')).toBeNull()
    expect(volatilityIvPercent(-1)).toBeNull()
    expect(volatilityIvPercent(500)).toBeNull()
    expect(volatilityIvPercent(750)).toBeNull()
  })

  it('does not calculate an IV rank from local history', () => {
    expect(volatilityRegimeHistory([[1, 0.2], [2, 0.2], [3, 0.2]])).toEqual([])
  })

  it('shows backend IV rank warming progress instead of a local percentage', () => {
    expect(volatilityRankLabel({ iv_rank: null, iv_rank_status: 'WARMING', iv_rank_sessions: 17, iv_rank_required_sessions: 252 })).toBe('BUILDING HISTORY · 17/252')
  })

  it('builds strike buckets from comparable underlying units only and preserves missing reasons', () => {
    const rows: ChainRecord[] = [
      { strike: 100, option_type: 'C', open_interest_underlying: 2, open_interest: 20, volume_underlying: 3, volume_notional_usd: 3000 },
      { strike: 100, option_type: 'P', open_interest: 40, volume_notional_usd: 4000 },
      { strike: 100, option_type: 'mystery', open_interest_underlying: 5, volume_underlying: 6 },
    ]

    const oi = volatilityStrikeBuckets(rows, 'oi')[0]
    const volume = volatilityStrikeBuckets(rows, 'volume')[0]

    expect(oi.callOi).toBe(2)
    expect(oi.putOi).toBeNull()
    expect(oi.missing).toBe(2)
    expect([...oi.reasons].sort()).toEqual(['open_interest_underlying_unavailable', 'option_type_unavailable'])
    expect(volume.callVol).toBe(3)
    expect(volume.putVol).toBeNull()
    expect(volume.missing).toBe(2)
    expect([...volume.reasons].sort()).toEqual(['option_type_unavailable', 'volume_underlying_unavailable'])
  })

  it('keeps observed zero distinct from missing strike metrics', () => {
    const rows: ChainRecord[] = [
      { strike: 100, option_type: 'C', open_interest_underlying: 0, volume_underlying: 0 },
      { strike: 100, option_type: 'P', open_interest_underlying: null, volume_underlying: null },
    ]

    expect(volatilityStrikeBuckets(rows, 'oi')[0]).toMatchObject({ callOi: 0, putOi: null, missing: 1 })
    expect(volatilityStrikeBuckets(rows, 'volume')[0]).toMatchObject({ callVol: 0, putVol: null, missing: 1 })
  })

  it('keeps seed snapshots scoped to exact mode and RAW venues', () => {
    const snapshot = { symbol: 'BTC', scope: 'RAW', venues: ['deribit', 'okx'], state: 'LIVE', updated_at: null, records: [] } as ChainSnapshot

    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'RAW', ['OKX', 'DERIBIT'])).toBe(true)
    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'RAW', ['DERIBIT'])).toBe(false)
    expect(volatilitySnapshotMatchesScope(snapshot, 'ETH', 'RAW', ['OKX', 'DERIBIT'])).toBe(false)
    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'AGGREGATED', [])).toBe(false)
  })

  it('expands the default all-source selection before validating current and surface snapshots', () => {
    expect(volatilitySource).toContain('volatilitySnapshotMatchesScope(resource.value, symbol, mode, selectedRawVenues)')
    expect(volatilitySource).toContain('volatilitySnapshotMatchesScope(seedSnapshot, symbol, mode, selectedRawVenues)')
    expect(volatilitySource).toContain('volatilitySnapshotMatchesScope(surfaceResource.value, symbol, mode, selectedRawVenues)')
    const snapshot = { symbol: 'BTC', scope: 'RAW', requested_venues: ['okx', 'deribit'], venues: ['okx'] } as ChainSnapshot
    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'RAW', ['okx', 'deribit'])).toBe(true)
    expect(volatilitySnapshotMatchesScope(snapshot, 'BTC', 'RAW', ['okx'])).toBe(false)
  })

  it('normalizes v2 state evidence and preserves retained partial or stale refresh failures', () => {
    const partial = {
      symbol: 'BTC',
      scope: 'RAW',
      venues: ['deribit'],
      state: 'LIVE',
      updated_at: null,
      records: [{ strike: 100 }],
      meta: {
        schema_version: 2,
        data_state: 'PARTIAL',
        observed_at: null,
        generated_at: '2026-09-11T08:00:00Z',
        freshness_ms: null,
        generation: null,
        scope: 'RAW',
        completeness: { complete: false, received: 1, expected: 2, ratio: 0.5, scope: 'sources' },
        sources: { requested: ['deribit', 'okx'], succeeded: ['deribit'], failed: ['okx'] },
        missing_reasons: ['okx_timeout'],
      },
    } as unknown as ChainSnapshot

    expect(volatilityStateEvidence(partial, false, 'timeout')).toMatchObject({
      state: 'PARTIAL',
      label: 'LAST AVAILABLE DATA · UPDATE FAILED',
      reasons: ['Okx is temporarily unavailable.'],
      show: true,
    })
    expect(volatilityStateEvidence(undefined, true).state).toBe('SYNCHRONIZING')
  })

  it('treats retained volatility evidence beyond rows as useful on refresh failure', () => {
    const snapshot = {
      symbol: 'BTC',
      scope: 'AGGREGATED',
      venues: [],
      state: 'LIVE',
      updated_at: null,
      records: [],
      metric_history: [{ timestamp: '2026-09-11T08:00:00Z', symbol: 'BTC', iv_atm: 42, iv_rank: null, vix_style_30d: null, skew: null, realized_vol_30d: null }],
      volatility_quant: { schema_version: 1, methodology: {}, term_structure: [{ expiry: 'A', dte: 30, iv: 42 }], iv_distribution_moments: [] },
    } as unknown as ChainSnapshot

    expect(volatilityStateEvidence(snapshot, false, 'timeout')).toMatchObject({
      state: 'READY',
      label: 'LAST AVAILABLE DATA · UPDATE FAILED',
      show: true,
    })
  })

  it('parses term structure strictly with canonical percent IV and positive DTE', () => {
    const rows = volatilityTermRows([
      { expiry: 'A', dte: 0, iv: 40 },
      { expiry: 'B', dte: 30, iv: 2.5, call_iv: 2.6, put_iv: 500 },
      { expiry: 'C', dte: 45, iv: 500 },
    ])

    expect(rows).toEqual([{ expiry: 'B', dte: 30, iv: 2.5, callIv: 2.6, putIv: null }])
  })

  it('keeps runtime surface parsing strict for null DTE and IV units', () => {
    expect(volatilitySurfacePoints([[100, null, 30], [100, 0, 2.5], [100, 10, 0]], null)).toEqual([[100, 0, 2.5]])
  })

  it('consolidates all venues before order-invariant surface selection and counts', () => {
    const points = Array.from({ length: 20 }, (_, day) => Array.from({ length: 250 }, (_, strike) => [[strike + 1, day + 1, 40], [strike + 1, day + 1, 42]])).flat(2)
    const first = volatilitySurfaceData(points, null)
    expect(volatilitySurfaceData([...points].reverse(), null)).toEqual(first)
    expect(first.admissibleObservations).toBe(10000)
    expect(first.totalCells).toBe(5000)
    expect(first.points).toHaveLength(4000)
    expect(new Set(first.points.map((point) => point[1])).size).toBe(20)
    expect(first.points.every((point) => point[2] === 41)).toBe(true)
    for (let day = 1; day <= 20; day++) expect(first.points.filter((point) => point[1] === day).map((point) => point[0])).toEqual(expect.arrayContaining([1, 126, 250]))
  })

  it('does not compare the oldest retained surface snapshot to itself', () => {
    const snapshots = [
      { timestamp: '2026-09-11T00:00:00Z', observations: [[100, 30, 40] as [number, number, number]] },
      { timestamp: '2026-09-12T00:00:00Z', observations: [[110, 45, 45] as [number, number, number]] },
    ]

    expect(volatilityPriorSurface(snapshots, '2026-09-11T00:00:00Z', null)).toEqual([])
    expect(volatilityPriorSurface(snapshots, '2026-09-12T00:00:00Z', null)).toEqual([[100, 30, 40]])
  })

  it('labels term structure states exactly', () => {
    expect(volatilityTermState([])).toBe('UNAVAILABLE')
    expect(volatilityTermState([{ iv: 40 }])).toBe('UNAVAILABLE')
    expect(volatilityTermState([{ iv: 40 }, { iv: 50 }])).toBe('CONTANGO')
    expect(volatilityTermState([{ iv: 50 }, { iv: 40 }])).toBe('BACKWARDATION')
    expect(volatilityTermState([{ iv: 50 }, { iv: 50 }])).toBe('FLAT')
  })

  it('detects empty chart series before rendering Highcharts', () => {
    expect(chartHasRenderableSeries([{ name: 'Empty', data: [], color: '#fff' }])).toBe(false)
    expect(chartHasRenderableSeries([{ name: 'Ready', data: [[1, 2]], color: '#fff' }])).toBe(true)
  })
})
it('distinguishes exact, interpolated, nearby and legacy skew selections', () => {
  expect(volatilitySkewMethodLabel('EXACT_25_DELTA')).toBe('Exact 25Δ')
  expect(volatilitySkewMethodLabel('INTERPOLATED_25_DELTA')).toBe('Interpolated 25Δ')
  expect(volatilitySkewMethodLabel('APPROXIMATE_25_DELTA')).toBe('Approximate 25Δ')
  expect(volatilitySkewMethodLabel('MATCHED_25_DELTA')).toBe('Legacy 25Δ selection')
  expect(volatilitySkewMethodLabel(null)).toBe('Unavailable')
})
