import { describe, expect, test } from 'vitest'
import { customerReason, customerStateLabel, moduleCoverageLine, moduleDataState, moduleMissingExplanation, moduleMissingReasons, moduleStateRecovery } from './moduleStateEvidence'

describe('module state evidence helpers', () => {
  test('never exposes backend state codes or reason identifiers to customers', () => {
    expect(customerStateLabel('PARTIAL')).toBe('LIMITED DATA')
    expect(customerStateLabel('STALE')).toBe('LAST AVAILABLE DATA')
    expect(customerStateLabel('LAST_AVAILABLE')).toBe('LAST AVAILABLE DATA')
    expect(customerStateLabel('DELAYED')).toBe('DELAYED')
    expect(customerStateLabel(moduleDataState({ state: 'DELAYED' }))).toBe('DELAYED')
    expect(customerReason('complete_flow_snapshot_pending')).toBe('Full history is still loading.')
    expect(customerReason('okx_timeout')).toBe('Okx is temporarily unavailable.')
    expect(customerReason('missing_contract_multiplier')).toBe('Contract multiplier is not supplied by the source.')
  })

  test('prioritizes canonical meta.data_state over legacy module fields', () => {
    expect(moduleDataState({ meta: { schema_version: 2, data_state: 'STALE', observed_at: null, generated_at: '2026-09-10T12:00:00Z', freshness_ms: null, generation: null, scope: 'test', completeness: { complete: null, received: null, expected: null, ratio: null, scope: null }, sources: { requested: null, succeeded: [], failed: [] }, missing_reasons: ['retained_stale'] }, state: 'LIVE', quality: { state: 'READY' } })).toBe('STALE')
    expect(moduleDataState({ state: 'PARTIAL_HISTORY' })).toBe('PARTIAL')
    expect(moduleDataState({ quality: { state: 'UNAVAILABLE' } })).toBe('NO_DATA')
    expect(moduleDataState({ validation: { state: 'INSUFFICIENT_HISTORY' }, state: 'INSUFFICIENT_HISTORY' })).toBe('PARTIAL')
    expect(moduleDataState({ state: 'WARMUP' })).toBe('SYNCHRONIZING')
    expect(moduleDataState(undefined, true)).toBe('SYNCHRONIZING')
  })

  test('collects machine-readable reasons without inventing coverage', () => {
    const snapshot = {
      state: 'PARTIAL',
      missing_reasons: ['missing_history'],
      quality: { warnings: ['rv_pending'] },
      consolidated: { reason: 'near_term_unavailable', venues: ['deribit'] },
      by_venue: [{ venue: 'okx', reason: 'okx_timeout' }],
      history: [],
    }

    expect(moduleMissingReasons(snapshot)).toEqual(['missing_history', 'rv_pending', 'near_term_unavailable', 'okx_timeout'])
    expect(moduleCoverageLine(snapshot)).toBe('LIMITED DATA · 1 source · 0 historical points · History is not supplied by the source.')
    expect(moduleMissingExplanation(snapshot, 'Near term')).toContain('Near term is unavailable. History is not supplied by the source. · LIMITED DATA')
  })

  test('recovery copy uses customer-facing language through updates and errors', () => {
    expect(moduleStateRecovery({ state: 'LIVE', history: [{}] }, true, 'BTC volatility index').body).toContain('latest available data remains visible')
    expect(moduleStateRecovery({ state: 'LIVE', history: [{}] }, false, 'BTC volatility index', 'timeout').body).toContain('temporarily unavailable')
    expect(moduleStateRecovery({ state: 'NO_DATA', history: [] }, false, 'SOL volatility index').heading).toBe('No SOL volatility index data available')
  })
})
