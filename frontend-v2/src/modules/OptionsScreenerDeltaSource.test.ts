import { describe, expect, test } from 'vitest'
import screenerSource from './OptionsScreenerModule.tsx?raw'
import apiSource from '../lib/api.ts?raw'
import { deltaEvidence, formatDelta, missingCellExplanation } from '../lib/chainCellEvidence'
import type { ChainSnapshot } from '../lib/api'

describe('options screener delta provenance contract', () => {
  test('types expose delta source and coverage summary', () => {
    expect(apiSource).toContain("delta_source?: 'VENUE_OBSERVED' | 'AGGREGATED_OBSERVED' | 'BLACK_SCHOLES_SPOT' | 'UNAVAILABLE'")
    expect(apiSource).toContain('delta_coverage?: {')
    expect(apiSource).toContain('modeled: number')
    expect(apiSource).toContain('unavailable: number')
    expect(apiSource).toContain("scope: 'returned_records' | string")
    expect(apiSource).toContain('missing_reasons: Record<string, number>')
  })

  test('delta cell exposes accessible provenance while unavailable remains dashed', () => {
    expect(screenerSource).toContain('deltaEvidence(row.delta_source, delta')
    expect(screenerSource).toContain('screener-delta is-${deltaInfo.quality}')
    expect(screenerSource).toContain('data-tooltip={deltaInfo.title}')
    expect(screenerSource).not.toContain('title={deltaInfo.title}')
    expect(screenerSource).toContain('tabIndex={0}')
    expect(screenerSource).toContain('aria-label={deltaInfo.ariaLabel}')
    expect(screenerSource).toContain("delta == null ? '—' : formatDelta(delta)")
  })

  test('delta evidence distinguishes observed modeled and unavailable values', () => {
    const snapshot: ChainSnapshot = {
      symbol: 'BTC',
      scope: 'SCREENER',
      venues: ['deribit'],
      state: 'PARTIAL_HISTORY',
      sync_state: 'PARTIAL',
      updated_at: '2026-09-10T12:00:00Z',
      missing_reasons: ['okx_timeout'],
      field_quality: { delta: { missing: 1, total: 2, missing_reasons: { missing_delta: 1 } } },
      records: [],
    }

    expect(deltaEvidence('VENUE_OBSERVED', 0.42, snapshot)).toMatchObject({ badge: 'SRC', quality: 'observed', ariaLabel: '0.420, SRC = delta supplied by the venue' })
    expect(deltaEvidence('BLACK_SCHOLES_SPOT', -0.31, snapshot)).toMatchObject({ badge: 'EST', quality: 'modeled', ariaLabel: '-0.310, EST = Black-Scholes estimate from public spot, strike, expiry and implied volatility' })
    expect(deltaEvidence('UNAVAILABLE', null, snapshot)).toMatchObject({ badge: 'N/A', quality: 'unavailable' })
    expect(missingCellExplanation(snapshot, 'delta')).toContain('Delta (1) is not supplied by the source.')
    expect(missingCellExplanation(snapshot, 'delta')).not.toContain('okx_timeout')
  })

  test('small factual deltas do not become a misleading zero through display rounding', () => {
    expect(formatDelta(0.00042)).toBe('0.00042')
    expect(formatDelta(-0.00042)).toBe('-0.00042')
    expect(formatDelta(0.000001)).toBe('1.0e-6')
    expect(formatDelta(0)).toBe('0.000')
  })
})
