import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { fillMeterPosition, FlowModule, liveFlowMarkIvPercent, liveFlowObservationMillis, liveFlowOptionType, liveFlowPrintCount, liveFlowPrintFreshness, liveFlowRecovery, liveFlowState, maxTradeObservationIso, premiumUnavailable, quoteBalance, shouldAcceptRestSnapshot } from './FlowModule'
import flowSource from './FlowModule.tsx?raw'
import flowCss from './flow-module.css?raw'
import marketResourcesSource from '../lib/marketResources.ts?raw'

describe('Live Flow table contract', () => {
  it('separates complete history with missing fields from loading history', () => {
    const value = { symbol: 'ALL', scope: 'RAW', venues: [], updated_at: null, trades: [], window: { complete: true }, meta: { data_state: 'PARTIAL' } as never }
    expect(liveFlowRecovery(value, false).heading).toBe('Live Flow: limited field coverage')
    expect(liveFlowRecovery(value, false).body).not.toContain('history loads')
    expect(premiumUnavailable({ pricing_basis: 'FORWARD_PREMIUM' })).toContain('no upfront paid premium')
    expect(premiumUnavailable({ price_currency: null })).toContain('currency is not verified')
    expect(premiumUnavailable({ price_currency: 'USD', contract_multiplier: null })).toContain('quantity conversion')
  })

  it('new factual WS prints clear a stale tape warning without claiming completed totals', () => {
    const value = { symbol: 'ALL', scope: 'RAW', venues: [], trades: [], updated_at: '2026-10-18T15:41:13Z', meta: { data_state: 'STALE', observed_at: '2026-10-18T15:00:00Z' } as never }
    expect(liveFlowState(value, false, Date.parse('2026-10-18T15:41:14Z'))).toBe('PARTIAL')
    expect(liveFlowState(value, false, Date.parse('2026-10-18T15:50:00Z'))).toBe('STALE')
    expect(liveFlowState(value, false, Date.parse('2026-10-18T15:41:12Z'))).toBe('STALE')
    expect(liveFlowPrintFreshness(value, Date.parse('2026-10-18T15:41:14Z'))).toBe('LIVE')
    expect(liveFlowPrintFreshness(value, Date.parse('2026-10-18T15:45:00Z'))).toBe('DELAYED')
    expect(liveFlowPrintFreshness(value, Date.parse('2026-10-18T16:00:00Z'))).toBe('LAST AVAILABLE')
  })

  it('does not announce COMPLETE before a history snapshot has arrived', () => {
    const html = renderToStaticMarkup(createElement(FlowModule, { sessionId: '', rawVenues: [] }))
    expect(html).toContain('HISTORY <b>LOADING</b>')
    expect(html).not.toContain('HISTORY <b>COMPLETE</b>')
  })

  it('requires explicit window completeness without hiding failure or stale states', () => {
    const snapshot = { symbol: 'ALL', scope: 'RAW', venues: [], updated_at: null, trades: [], meta: { data_state: 'READY', completeness: { complete: null } } as never }
    expect(liveFlowRecovery(snapshot, false)).toMatchObject({ state: 'PARTIAL', heading: 'Live Flow is updating' })
    expect(liveFlowRecovery({ ...snapshot, meta: { data_state: 'STALE', completeness: { complete: null } } as never }, false).heading).toBe('Showing last available Live Flow data')
    expect(liveFlowRecovery({ ...snapshot, meta: { data_state: 'ERROR', completeness: { complete: null } } as never }, false).heading).toBe('Live Flow is temporarily unavailable')
    expect(liveFlowRecovery({ ...snapshot, window: { complete: true } }, false).heading).toBe('No observed public prints available')
  })

  it('uses the persisted shared resource instead of direct overlapping requests', () => {
    expect(marketResourcesSource).toContain('export function liveFlowResource')
    expect(marketResourcesSource).toContain("resourceKey([RESOURCE_KEY_SCHEMA, 'live-flow', underlying, days, limit, venuesPart(rawVenues)])")
    expect(marketResourcesSource).toContain('persist: true')
    expect(marketResourcesSource).toContain("case 'live-flow':")
    expect(flowSource).toContain("liveFlowResource(sessionId, underlying, 1, 300, rawVenues)")
    expect(flowSource).toContain('useTerminalResource(descriptor, { enabled: Boolean(sessionId) })')
    expect(flowSource).toContain('}, [resource.refresh])')
    expect(flowSource).not.toContain('api.liveFlow')
    expect(flowSource).not.toContain('setInterval')
  })

  it('loads the selected discovered underlying instead of filtering a truncated ALL page', () => {
    expect(flowSource).toContain("const [availableUnderlyings, setAvailableUnderlyings] = useState<string[]>([])")
    expect(flowSource).toContain("if (next.symbol === 'ALL')")
    expect(flowSource).toContain("liveFlowResource(sessionId, underlying, 1, 300, rawVenues)")
    expect(flowSource).toContain("setUnderlying('ALL')")
  })

  it('keeps USD price fields strict in table and fill meter', () => {
    expect(fillMeterPosition({ bid_usd: 90, ask_usd: 110, price_usd: 100 })).toBe(50)
    expect(fillMeterPosition({ bid: 90, ask: 110, price: 100 })).toBeNull()
    expect(flowSource).toContain('price(row.bid_usd)')
    expect(flowSource).toContain('price(row.ask_usd)')
    expect(flowSource).toContain('price(row.price_usd)')
    expect(flowSource).not.toContain('row.bid_usd ?? row.bid')
    expect(flowSource).not.toContain('row.ask_usd ?? row.ask')
    expect(flowSource).not.toContain('row.price_usd ?? row.price')
  })

  it('parses option type strictly and avoids neutral bias for unknowns', () => {
    expect(liveFlowOptionType({ option_type: 'CALL' })).toBe('C')
    expect(liveFlowOptionType({ option_type: 'put' })).toBe('P')
    expect(liveFlowOptionType({ option_type: 'unknown' })).toBeNull()
    expect(flowSource).toContain('flow-bias unknown')
    expect(flowSource).not.toContain("'NEUTRAL'")
  })

  it('uses observed side volumes only and preserves neutral in denominator', () => {
    expect(quoteBalance({ bid_size: 5, ask_size: 5 })).toBeNull()
    expect(quoteBalance({ bid_volume: 5, ask_volume: 5, neutral_volume: 10 })).toMatchObject({ bidPct: 25, askPct: 25, neutralPct: 50 })
    expect(quoteBalance({ bid_volume: -1, ask_volume: 5 })).toBeNull()
    expect(quoteBalance({ bid_volume: 1, ask_volume: 5, neutral_volume: -1 })).toBeNull()
    expect(quoteBalance({ bid_volume: 1, ask_volume: 5 })).toMatchObject({ bidPct: 17, askPct: 83, neutralPct: 0 })
    expect(flowCss).not.toContain('flow-balance em')
  })

  it('normalizes decimal mark IV without changing percent inputs', () => {
    expect(liveFlowMarkIvPercent(0.48)).toBe(48)
    expect(liveFlowMarkIvPercent(48)).toBe(48)
    expect(liveFlowMarkIvPercent(-0.12)).toBeNull()
    expect(liveFlowMarkIvPercent(null)).toBeNull()
  })

  it('uses Live Flow-specific recovery copy', () => {
    const recovery = liveFlowRecovery({
      symbol: 'ALL',
      scope: 'RAW',
      venues: [],
      updated_at: null,
      meta: {
        schema_version: 2,
        data_state: 'NOT_SUPPORTED',
        observed_at: null,
        generated_at: '2026-09-11T00:00:00Z',
        freshness_ms: null,
        generation: null,
        scope: 'RAW',
        completeness: { complete: null, received: null, expected: null, ratio: null, scope: null },
        sources: { requested: null, succeeded: [], failed: [] },
        missing_reasons: ['source_not_supported'],
      },
      trades: [],
    }, false, null)
    expect(recovery.heading).toBe('Live Flow not supported for this scope')
  })

  it('opens stock detail directly from the clicked row and keeps summary sourced from the snapshot', () => {
    expect(flowSource).toContain('setActiveStock(row)')
    expect(flowSource).not.toContain('onClickCapture')
    expect(flowSource).toContain('const summary = snapshot?.summary ?? {}')
    expect(flowSource).not.toContain('trades.reduce')
    expect(flowSource).toContain('summaryPrintLabel')
  })

  it('orders websocket deltas and REST snapshots by observed trade timestamps, not publication time', () => {
    const deltaObservedAt = maxTradeObservationIso([
      { timestamp: '2026-09-11T10:00:00Z', event_id: 'delta-old' },
      { timestamp: 'invalid', event_id: 'delta-invalid' },
    ])
    expect(deltaObservedAt).toBe('2026-09-11T10:00:00.000Z')
    expect(maxTradeObservationIso([{ event_id: 'missing-timestamp' }])).toBeNull()

    const deltaSnapshot = {
      symbol: 'ALL',
      scope: 'RAW LIVE DELTA',
      venues: ['deribit'],
      updated_at: deltaObservedAt,
      trades: [],
    }
    const newerObservedHttpSnapshot = {
      ...deltaSnapshot,
      scope: 'RAW',
      updated_at: '2026-09-11T10:00:01Z',
    }
    expect(liveFlowObservationMillis(newerObservedHttpSnapshot)).toBeGreaterThan(liveFlowObservationMillis(deltaSnapshot))
    expect(flowSource).not.toContain('message.published_at ??')
    expect(flowSource).toContain('updated_at: newestIso(meta?.observedAt, previous?.updated_at)')
    expect(shouldAcceptRestSnapshot(Date.parse('2026-09-11T10:00:00Z'), newerObservedHttpSnapshot)).toBe(true)
    expect(shouldAcceptRestSnapshot(Date.parse('2026-09-11T10:00:01Z'), deltaSnapshot)).toBe(false)
    expect(flowSource).toContain('latestAcceptedSnapshotObservation')
    expect(flowSource).not.toContain('latestAcceptedSnapshotObservation.current = Math.max')
    expect(flowSource).toContain('setLiveSnapshot({ ...next, trades: deltaStore.current.reconcile(next.trades) })')
  })

  it('marks consolidated totals as partial while live deltas await the next snapshot', () => {
    expect(flowSource).toContain('delta_pending_consolidation')
    expect(flowSource).toContain('UPDATING TOTALS')
    expect(flowSource).toContain('Totals are updating as new prints arrive')
    expect(flowSource).toContain("const LIVE_FLOW_REFRESH_EVENTS = ['market_snapshot', 'market_delta'] as const")
    expect(flowSource).toContain('useMarketUpdateRefresh(refresh, 2_000, LIVE_FLOW_REFRESH_EVENTS)')
    expect(flowSource).toContain('TOTALS AS OF')
    expect(flowSource).toContain('MEASURED /')
    expect(flowSource).toContain('PRINTING VENUES')
  })

  it('never turns a limited page into a global print total', () => {
    expect(liveFlowPrintCount({ symbol: 'ALL', scope: 'RAW', venues: [], updated_at: null, has_more: true, trades: [{ event_id: 'only-page-row' }] })).toBeNull()
    expect(liveFlowPrintCount({ symbol: 'ALL', scope: 'RAW', venues: [], updated_at: null, summary: { prints: 9 }, has_more: true, trades: [] })).toBe(9)
    expect(liveFlowPrintCount({ symbol: 'ALL', scope: 'RAW', venues: [], updated_at: null, meta: { record_count: 7 } as never, trades: [] })).toBe(7)
    expect(liveFlowPrintCount({ symbol: 'ALL', scope: 'RAW', venues: [], updated_at: null, window: { complete: true }, trades: [{}, {}] })).toBe(2)
  })
})
