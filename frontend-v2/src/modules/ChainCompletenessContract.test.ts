import { describe, expect, test } from 'vitest'
import { chainCompletenessDetail, chainCompletenessSummary } from '../lib/chainCompleteness'
import apiSource from '../lib/api.ts?raw'
import helperSource from '../lib/chainCompleteness.ts?raw'
import chainSource from './OptionsChainModule.tsx?raw'
import oiSource from './OIExplorerModule.tsx?raw'
import screenerSource from './OptionsScreenerModule.tsx?raw'
import alertsSource from './FlowAlertsModule.tsx?raw'
import intervalSource from './IntervalFlowModule.tsx?raw'
import exposureSource from './ExposureTableModule.tsx?raw'
import deltaSource from './DeltaFlowModule.tsx?raw'
import tideSource from './MarketTideModule.tsx?raw'
import venueSource from './VenueExposureModule.tsx?raw'
import type { ChainSnapshot } from '../lib/api'

describe('chain completeness v2 frontend contract', () => {
  test('keeps the Option Chain RAW source selector beside the ticker', () => {
    expect(chainSource).toContain('className="chain-underlying-bar">{rawSourceSelector}<span className="chain-context-state"')
    expect(chainSource).not.toContain('</UnderlyingContextBar>\n    {rawSourceSelector}')
  })

  test('keeps internal provenance banners out of audited customer modules', () => {
    const audited = [chainSource, oiSource, alertsSource, intervalSource, exposureSource, deltaSource, tideSource, venueSource]
    for (const source of audited) expect(source).not.toMatch(/chain-notice|alerts-provenance|interval-provenance|exposure-provenance|delta-flow-provenance|tide-provenance|periscope-provenance|oi-freshness/)
  })

  test('public types expose stable completion and field quality fields', () => {
    expect(apiSource).toContain('export type ChainCompleteness = {')
    expect(apiSource).toContain('source_count?: number')
    expect(apiSource).toContain('expected_source_count?: number | null')
    expect(apiSource).toContain('sources_complete?: boolean | null')
    expect(apiSource).toContain('source_ratio?: number | null')
    expect(apiSource).toContain('export type ChainFieldUnit = {')
    expect(apiSource).toContain('export type ChainFieldQuality = {')
    expect(apiSource).toContain('sync_state?: ContractDataState | string')
    expect(apiSource).toContain('field_units?: Record<string, ChainFieldUnit>')
    expect(apiSource).toContain('field_quality?: Record<string, ChainFieldQuality>')
  })

  test('summary reports source coverage, sync state and machine-readable missing fields', () => {
    const snapshot: ChainSnapshot = {
      symbol: 'ALL',
      scope: 'RAW',
      venues: ['deribit'],
      state: 'PARTIAL_HISTORY',
      sync_state: 'PARTIAL',
      updated_at: '2026-08-10T12:00:00Z',
      observed_at: '2026-08-10T12:00:00.000Z',
      source_count: 1,
      expected_source_count: 2,
      missing_reasons: ['okx_timeout'],
      sources_complete: false,
      completeness: {
        complete: null,
        received: 1,
        expected: null,
        ratio: null,
        scope: 'RAW',
        source_count: 1,
        expected_source_count: 2,
        sources_complete: false,
        source_ratio: 0.5,
      },
      field_quality: {
        delta: { available: 0, missing: 1, total: 1, ratio: 0, columns: ['delta'], missing_reasons: { missing_delta: 1 } },
        iv: { available: 1, missing: 0, total: 1, ratio: 1, columns: ['mark_iv'], missing_reasons: {} },
      },
      records: [],
    }

    expect(chainCompletenessSummary(snapshot)).toBe('LIMITED DATA · sources 1/2 · some sources unavailable · current venue listings shown · unavailable Delta 1')
  })

  test('distinguishes delayed sources from unavailable sources', () => {
    const snapshot = {
      symbol: 'BTC', scope: 'RAW', venues: ['deribit', 'okx'], state: 'PARTIAL_HISTORY',
      updated_at: '2026-08-10T12:00:00Z', observed_at: '2026-08-10T12:00:00Z',
      source_count: 2, expected_source_count: 2, sources_complete: false,
      completeness: { complete: true, received: 2, expected: 2, ratio: 1, scope: 'RAW', source_count: 2, expected_source_count: 2, sources_complete: false },
      records: [],
    } as ChainSnapshot

    expect(chainCompletenessSummary(snapshot)).toContain('some sources delayed')
  })

  test('keeps full source connectivity separate from retained refreshes and field coverage', () => {
    const snapshot = {
      symbol: 'BTC', scope: 'RAW', venues: ['deribit', 'aevo'], state: 'PARTIAL_HISTORY',
      updated_at: '2026-08-10T12:00:00Z', observed_at: '2026-08-10T12:00:00Z',
      source_count: 2, expected_source_count: 2, sources_complete: false,
      retained_venues: ['aevo'],
      field_quality: {
        delta: { available: 2, missing: 0, total: 2, ratio: 1, columns: ['delta'], missing_reasons: {} },
        iv: { available: 2, missing: 0, total: 2, ratio: 1, columns: ['mark_iv'], missing_reasons: {} },
        volume: { available: 1, missing: 1, total: 2, ratio: .5, columns: ['volume_24h'], missing_reasons: { missing_volume: 1 } },
        open_interest: { available: 1, missing: 1, total: 2, ratio: .5, columns: ['open_interest'], missing_reasons: { missing_open_interest: 1 } },
      },
      records: [],
    } as ChainSnapshot

    expect(chainCompletenessSummary(snapshot)).toBe('CONTRACT COVERAGE · 2/2 SOURCES CONNECTED · 1 SOURCE UPDATING · 2/2 CONTRACTS ANALYTICS READY')
    expect(chainCompletenessDetail(snapshot)).toContain('1 contract without volume · 1 contract without OI')
  })

  test('frames missing contract fields as scoped coverage when every source is connected', () => {
    const snapshot = {
      symbol: 'BTC', scope: 'RAW', venues: Array.from({ length: 9 }, (_, index) => `venue-${index}`), state: 'PARTIAL_HISTORY',
      updated_at: '2026-08-10T12:00:00Z', observed_at: '2026-08-10T12:00:00Z',
      source_count: 9, expected_source_count: 9, sources_complete: true,
      field_quality: {
        delta: { available: 1070, missing: 0, total: 1070, ratio: 1, columns: ['delta'], missing_reasons: {} },
        iv: { available: 1070, missing: 0, total: 1070, ratio: 1, columns: ['mark_iv'], missing_reasons: {} },
        volume: { available: 1, missing: 1069, total: 1070, ratio: 0.001, columns: ['volume_24h'], missing_reasons: { missing_volume: 1069 } },
        open_interest: { available: 132, missing: 938, total: 1070, ratio: 0.123, columns: ['open_interest'], missing_reasons: { missing_open_interest: 938 } },
      },
      records: [],
    } as ChainSnapshot

    expect(chainCompletenessSummary(snapshot)).toBe('CONTRACT COVERAGE · 9/9 SOURCES CONNECTED · 1,070/1,070 CONTRACTS ANALYTICS READY')
    expect(chainCompletenessDetail(snapshot)).toContain('9/9 sources connected')
    expect(chainCompletenessDetail(snapshot)).toContain('1,069 contracts without volume · 938 contracts without OI')
  })

  test('missing snapshot is reported as unavailable rather than field-complete', () => {
    expect(chainCompletenessSummary(undefined)).toBe('UPDATING · sources loading · availability updating · records loading · field availability updating')
    expect(chainCompletenessDetail(null)).toBe('UPDATING · sources loading · availability updating · records loading · update time pending · field availability updating · data loading')
  })

  test('keeps Option Chain diagnostics at cell level while OI exposes its factual coverage detail', () => {
    expect(helperSource).toContain('chainCompletenessSummary')
    expect(helperSource).toContain('chainCompletenessDetail')
    expect(chainSource).not.toContain('chainCompletenessSummary(activeSnapshot)')
    expect(chainSource).not.toContain('chainCompletenessDetail(activeSnapshot)')
    expect(chainSource).toContain("missingCellExplanation(snapshot, field)")
    expect(oiSource).not.toContain('chainCompletenessSummary(snapshot)')
    expect(oiSource).toContain('OI DATA · ${oiVenueCount} venues with contract OI')
    expect(oiSource).toContain('chainCompletenessDetail(snapshot)')
    expect(oiSource).toContain('aria-label={`Open interest coverage: ${coverageDetail}`}')
    expect(screenerSource).not.toContain('chainCompletenessSummary(snapshot as ChainSnapshot | null | undefined)')
    expect(screenerSource).not.toContain('chainCompletenessDetail(snapshot as ChainSnapshot | null | undefined)')
    expect(screenerSource).not.toContain('aria-label={`Screener completeness: ${completenessDetail}`}')
  })
})
