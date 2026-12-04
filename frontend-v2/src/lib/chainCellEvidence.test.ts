import { describe, expect, test } from 'vitest'
import { coverageSentence, dataStateRecovery, deltaFlowCoverageSentence, deltaFlowRecovery, deltaFlowState, evidenceState, exposureCoverageSentence, exposureRecovery, intervalMissingCellExplanation, missingCellExplanation, optionChainRecovery, responseMissingExplanation } from './chainCellEvidence'
import type { ChainSnapshot, ContractDataState, ContractMeta } from './api'

function snapshot(state: ContractDataState, extra: Partial<ChainSnapshot> = {}): ChainSnapshot {
  return {
    symbol: 'SOL',
    scope: 'RAW deribit, okx',
    venues: ['deribit'],
    state,
    sync_state: state,
    updated_at: '2026-09-10T12:00:00Z',
    source_count: 1,
    expected_source_count: 2,
    sources_complete: false,
    missing_reasons: ['okx_timeout'],
    records: [],
    ...extra,
  }
}

describe('chain cell evidence helpers', () => {
  test('coverage sentence keeps requested source completeness separate from records', () => {
    expect(coverageSentence(snapshot('PARTIAL'), 'venues')).toBe('LIMITED DATA · 1/2 venues · some unavailable · Okx is temporarily unavailable.')
    expect(coverageSentence(snapshot('READY', { expected_source_count: null, sources_complete: null }), 'venues')).toBe('LIVE · 1 venues · availability updating · Okx is temporarily unavailable.')
  })

  test('OI recovery copy distinguishes every contract data state without implying BTC/ETH-only support', () => {
    expect(dataStateRecovery(undefined, true).heading).toBe('Updating option data')
    expect(dataStateRecovery(snapshot('NO_DATA'), false).heading).toBe('No public records for this selection')
    expect(dataStateRecovery(snapshot('NOT_SUPPORTED'), false).heading).toBe('Open interest not supported for this scope')
    expect(dataStateRecovery(snapshot('PARTIAL'), false).heading).toBe('Some market data is unavailable')
    expect(dataStateRecovery(snapshot('STALE'), false).heading).toBe('Showing last available data')
    expect(dataStateRecovery(snapshot('ERROR'), false).heading).toBe('Market data is temporarily unavailable')
    expect(dataStateRecovery(snapshot('READY'), false, 'boom').heading).toBe('Market data is temporarily unavailable')
  })

  test('missing cell explanations are built from field and response metadata', () => {
    const subject = snapshot('PARTIAL', {
      field_quality: {
        oi_notional: { missing: 2, total: 3, missing_reasons: { missing_multiplier: 2 } },
      },
    })

    expect(missingCellExplanation(subject, 'oi_notional')).toBe('OI notional is unavailable. Multiplier (2) is not supplied by the source. · LIMITED DATA')
  })

  test('option chain recovery never labels synchronization as no public chain', () => {
    const syncing = optionChainRecovery(snapshot('SYNCHRONIZING'), true, 'SOL')
    const noData = optionChainRecovery(snapshot('NO_DATA'), false, 'SOL')
    const unsupported = optionChainRecovery(snapshot('NOT_SUPPORTED'), false, 'SOL')

    expect(syncing.heading).toBe('Updating SOL option chain')
    expect(syncing.body).toContain('latest available quotes remain visible')
    expect(noData.heading).toBe('No SOL option data available')
    expect(unsupported.heading).toBe('SOL option chain not supported in this scope')
  })

  test('interval flow missing cells use flow meta without fabricating field quality', () => {
    expect(intervalMissingCellExplanation({
      symbol: 'ALL',
      scope: 'RAW',
      venues: ['deribit'],
      updated_at: null,
      meta: {
        schema_version: 2,
        data_state: 'PARTIAL',
        observed_at: null,
        generated_at: '2026-09-10T12:00:00Z',
        freshness_ms: null,
        generation: null,
        scope: 'RAW',
        completeness: { complete: false, received: 10, expected: null, ratio: null, scope: 'interval-flow' },
        sources: { requested: ['deribit', 'okx'], succeeded: ['deribit'], failed: ['okx'] },
        missing_reasons: ['okx_timeout'],
      },
      rows: [],
    }, 'DTE')).toBe('DTE is unavailable. Okx is temporarily unavailable. · LIMITED DATA')
  })

  test('exposure helpers keep missing numeric fields unavailable instead of zero-filled', () => {
    const exposure = {
      symbol: 'ETH',
      scope: 'AGGREGATED',
      venues: ['deribit'],
      state: 'PARTIAL',
      updated_at: '2026-09-10T12:00:00Z',
      missing_reasons: ['missing_dte', 'missing_spot'],
      coverage: { observed_cells: 4, expected_cells: null, coverage_ratio: null, missing_cells: 2 },
      cells: [{ strike: 3000, expiry: '2026-09-25', dte: null, value: null, call: null, put: null, contracts: null, venues: 'deribit' }],
    }

    expect(responseMissingExplanation(exposure, 'DTE')).toBe('DTE is unavailable. Dte is not supplied by the source. · LIMITED DATA')
    expect(exposureCoverageSentence(exposure)).toBe('LIMITED DATA · 4 values available · availability updating · Dte is not supplied by the source.')
    expect(exposureRecovery(exposure, false, 'ETH').heading).toBe('ETH exposure: limited data')
    expect(exposureRecovery(undefined, true, 'ETH').body).toContain('latest available values remain visible')
  })

  test('uses factual discovered coverage while accepting legacy cell aliases', () => {
    expect(exposureCoverageSentence({
      state: 'READY',
      coverage: { discovered_cells: 3, usable_cells: 2, missing_value_cells: 1, expected_cells: 99, observed_cells: 99, coverage_ratio: 2 / 3 },
      cells: [],
    })).toBe('LIMITED DATA · 2/3 values available; 1 unavailable · 66.7% available')
  })

  test('delta-flow helpers expose retained causal coverage and missing reasons', () => {
    const flow = {
      symbol: 'SOL',
      scope: 'RAW',
      venues: ['deribit'],
      state: 'STALE',
      updated_at: '2026-09-10T12:00:00Z',
      rows: [{ bucket: '2026-09-10T12:00:00Z', option_type: 'C', signed_delta_usd: null, premium_usd: null, spot_price: null }],
      coverage: { received_trades: 8, eligible_trades: 5, excluded_trades: 3, coverage_ratio: 0.625, missing_reasons: { missing_signed_delta: 2, missing_spot: 1 } },
    }

    expect(deltaFlowCoverageSentence(flow)).toBe('LAST AVAILABLE DATA · 5/8 observations usable · 62.5% available · 3 unavailable · Signed delta (2) is not supplied by the source.')
    expect(deltaFlowRecovery(flow, false, 'SOL').heading).toBe('SOL Delta Flow: last available data')
    expect(deltaFlowRecovery(flow, false, 'SOL', 'timeout').body).toContain('temporarily unavailable')
  })

  test('contract metadata wins over legacy state and causal exclusions remain partial', () => {
    expect(evidenceState({ state: 'LIVE', meta: { data_state: 'STALE' } as ContractMeta })).toBe('STALE')
    expect(deltaFlowState({ state: 'LIVE', meta: { data_state: 'READY' } as ContractMeta, rows: [{}], coverage: { received_trades: 8, eligible_trades: 5, excluded_trades: 3, coverage_ratio: 0.625 } })).toBe('PARTIAL')
    expect(deltaFlowState({ state: 'LIVE', meta: { data_state: 'READY' } as ContractMeta, rows: [], coverage: { received_trades: 0, eligible_trades: 0, excluded_trades: 0, coverage_ratio: null } })).toBe('NO_DATA')
  })

  test('fresh Delta Flow stays live while factual source exclusions remain visible as coverage', () => {
    const flow = { state: 'PARTIAL_HISTORY', freshness: 'LIVE', meta: { data_state: 'PARTIAL' } as ContractMeta, rows: [{}], coverage: { received_trades: 100, eligible_trades: 92, excluded_trades: 8, coverage_ratio: 0.92 } }
    expect(deltaFlowState(flow)).toBe('READY')
    expect(deltaFlowCoverageSentence(flow)).toBe('LIVE · 92/100 observations usable · 92.0% available · 8 unavailable')
  })
})
