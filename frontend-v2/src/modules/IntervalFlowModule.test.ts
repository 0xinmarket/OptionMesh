import { describe, expect, it } from 'vitest'
import resourceSource from '../lib/marketResources.ts?raw'
import intervalSource from './IntervalFlowModule.tsx?raw'
import { intervalFlowRecovery, intervalRows, intervalShouldShowStateNote, nextIntervalDate, numeric, previousIntervalDate } from './IntervalFlowModule'
import type { IntervalFlowRecord, IntervalFlowSnapshot } from '../lib/api'

function snapshot(sync_state: string): IntervalFlowSnapshot {
  return {
    symbol: 'ALL',
    scope: 'RAW · MULTI-TICKER',
    venues: ['deribit'],
    sync_state,
    state: sync_state,
    updated_at: '2026-09-11T08:00:00Z',
    rows: [],
  } as IntervalFlowSnapshot
}

describe('IntervalFlowModule factual contracts', () => {
  it('uses a persisted terminal resource rather than overlapping direct interval-flow requests', () => {
    expect(resourceSource).toContain('export function intervalFlowResource')
    expect(resourceSource).toContain("resourceKey([RESOURCE_KEY_SCHEMA, 'interval-flow', mode, underlying, hours, limit, date ?? '-', venuesPart(venues)])")
    expect(resourceSource).toContain('persist: true')
    expect(intervalSource).toContain("intervalFlowResource(mode, sessionId, 'ALL', 24, 1_000, rawVenues, selectedDate)")
    expect(intervalSource).toContain('type="date"')
    expect(intervalSource).toContain('className="interval-date"')
    expect(intervalSource).toContain('snapshot?.previous_date')
    expect(intervalSource).toContain('snapshot?.next_date')
    expect(intervalSource).toContain('useTerminalResource(descriptor, { enabled: Boolean(sessionId) })')
    expect(intervalSource).toContain('await resource.refresh().catch(() => undefined)')
    expect(intervalSource).not.toContain('api.intervalFlow(')
    expect(intervalSource).not.toContain('window.setInterval')
  })

  it('keeps null numeric fields unavailable instead of synthesizing zero', () => {
    expect(numeric(null)).toBeNull()
    expect(numeric(undefined)).toBeNull()
    expect(numeric('')).toBeNull()
    expect(numeric('0')).toBe(0)

    const [row] = intervalRows([{
      bucket: '2026-09-11T08:00:00Z',
      exchange: 'deribit',
      underlying: 'BTC',
      instrument: 'BTC-C',
      option_type: 'C',
      volume: null,
      premium_usd: null,
      net_premium_usd: null,
      ask_volume: null,
      bid_volume: null,
      neutral_volume: null,
      avg_fill: null,
      price: 0.12,
    } as IntervalFlowRecord])

    expect(row.intervalVolume).toBeNull()
    expect(row.totalPremium).toBeNull()
    expect(row.netPremium).toBeNull()
    expect(row.askVolume).toBeNull()
    expect(row.bidVolume).toBeNull()
    expect(row.neutralVolume).toBeNull()
    expect(row.avgFill).toBeNull()
  })

  it('uses backend side-volume percentages including neutral instead of renormalizing ask and bid', () => {
    const [row] = intervalRows([{
      bucket: '2026-09-11T08:00:00Z',
      exchange: 'deribit',
      underlying: 'BTC',
      instrument: 'BTC-C',
      option_type: 'C',
      volume: 10,
      ask_volume: 4,
      bid_volume: 3,
      neutral_volume: 3,
      ask_volume_pct: 0.4,
      bid_volume_pct: 0.3,
      neutral_volume_pct: 0.3,
      total_vol_oi: 2,
      interval_vol_oi: 1,
    } as IntervalFlowRecord])

    expect(row.askPct).toBe(0.4)
    expect(row.bidPct).toBe(0.3)
    expect(row.neutralPct).toBe(0.3)
    expect(row.totalVolOi).toBe(2)
    expect(row.intervalVolOi).toBe(1)
    expect(intervalSource).toContain('neutralPct')
    expect(intervalSource).toContain('row.totalVolOi')
    expect(intervalSource).toContain('row.intervalVolOi')
    expect(intervalSource).not.toContain('100 - askPct')
    expect(intervalSource).not.toContain('ratio(row.totalVolume, row.oi)')
    expect(intervalSource).not.toContain('ratio(row.intervalVolume, row.oi)')
  })

  it('renders factual aggregate venue and contract identities', () => {
    const [row] = intervalRows([{
      bucket: '2026-09-11T08:00:00Z',
      venues: ['deribit', 'okx'],
      underlying: 'BTC',
      expiry: '2026-10-01',
      strike: 70_000,
      option_type: 'C',
    } as IntervalFlowRecord])

    expect(row.venue).toBe('DERIBIT + OKX')
    expect(row.contract).toBe('BTC-2026-10-01-70000-C')
  })

  it('excludes missing interval volume from above-average calculations', () => {
    const rows = intervalRows([
      { bucket: '2026-09-11T08:00:00Z', exchange: 'deribit', underlying: 'BTC', instrument: 'BTC-C', option_type: 'C', volume: null } as IntervalFlowRecord,
      { bucket: '2026-09-11T08:05:00Z', exchange: 'deribit', underlying: 'BTC', instrument: 'BTC-C', option_type: 'C', volume: 10 } as IntervalFlowRecord,
      { bucket: '2026-09-11T08:10:00Z', exchange: 'deribit', underlying: 'BTC', instrument: 'BTC-C', option_type: 'C', volume: 20 } as IntervalFlowRecord,
    ])

    const newest = rows.find((row) => row.intervalVolume === 20)
    const middle = rows.find((row) => row.intervalVolume === 10)
    const missing = rows.find((row) => row.intervalVolume == null)
    expect(newest?.isAboveAverage).toBe(true)
    expect(middle?.isAboveAverage).toBe(false)
    expect(missing?.isAboveAverage).toBe(false)
  })

  it('uses interval-specific recovery copy and hides it for ready retained rows', () => {
    expect(intervalFlowRecovery(null, true).heading).toBe('Updating Interval Flow')
    expect(intervalFlowRecovery(snapshot('NOT_SUPPORTED'), false).heading).toBe('Interval Flow not supported for this scope')
    expect(intervalFlowRecovery(snapshot('PARTIAL'), false).heading).toBe('Interval Flow: limited data')
    expect(intervalFlowRecovery(snapshot('STALE'), false).heading).toBe('Showing last available Interval Flow')
    expect(intervalFlowRecovery(snapshot('ERROR'), false).heading).toBe('Interval Flow is temporarily unavailable')
    expect(intervalFlowRecovery(snapshot('NO_DATA'), false).heading).toBe('No Interval Flow data available')
    expect(intervalShouldShowStateNote({ loading: false, error: null, state: 'READY', retainedRows: 2 })).toBe(false)
    expect(intervalShouldShowStateNote({ loading: false, error: null, state: 'READY', retainedRows: 0 })).toBe(true)
    expect(intervalShouldShowStateNote({ loading: false, error: 'timeout', state: 'READY', retainedRows: 2 })).toBe(true)
  })

  it('moves only to strictly adjacent factual dates and disables next at the latest date', () => {
    expect(previousIntervalDate('2026-09-12', '2026-09-11')).toBe('2026-09-11')
    expect(previousIntervalDate('2026-09-12', '2026-09-12')).toBeNull()
    expect(nextIntervalDate('2026-09-11', '2026-09-12')).toBe('2026-09-12')
    expect(nextIntervalDate('2026-09-12', null)).toBeNull()
  })
})
