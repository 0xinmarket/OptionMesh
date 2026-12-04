import { describe, expect, it } from 'vitest'
import { alertPage, flowAlertMarkIvPercent, flowAlertNativeVolOi, flowAlertOtm, flowAlertsRecovery, sideBalance, strictFlowOptionType } from './FlowAlertsModule'
import { printingVenues } from '../lib/api'
import flowAlertsSource from './FlowAlertsModule.tsx?raw'
import flowAlertsCss from './flow-alerts.css?raw'
import marketResourcesSource from '../lib/marketResources.ts?raw'
import tableTypographyCss from '../table-typography.css?raw'

describe('Flow Alerts signal column removal', () => {
  it('does not render or style the removed SIGNAL column', () => {
    expect(flowAlertsSource).not.toContain('<th>SIGNAL</th>')
    expect(flowAlertsSource).not.toContain('alerts-signal')
    expect(flowAlertsSource).not.toContain('readableRule')
    expect(flowAlertsSource).not.toContain('ruleKey')
    expect(flowAlertsCss).not.toContain('alerts-signal')
    expect(flowAlertsCss).not.toContain('display: none')
    expect(flowAlertsCss).not.toContain('alerts-balance em')
    expect(tableTypographyCss).not.toContain('alerts-signal')
    expect(tableTypographyCss).not.toContain('alerts-balance em')
  })

  it('keeps factual alert columns in the renderer', () => {
    for (const heading of [
      '<th>SOURCE</th>',
      '<th>BID/ASK<br />USD</th>',
      '<th>PREMIUM</th>',
      '<th>VOLUME</th>',
      '<th>OI</th>',
      '<th>MARK IV</th>',
      '<th>PRINTS</th>',
      '<th>VENUE</th>',
    ]) {
      expect(flowAlertsSource).toContain(heading)
    }
  })

  it('keeps signal and rule fields out of the CSV export contract', () => {
    const headersMatch = flowAlertsSource.match(/const headers = \[(?<headers>[^\]]+)\]/)
    expect(headersMatch?.groups?.headers).toBeTruthy()
    expect(headersMatch?.groups?.headers).not.toMatch(/Signal|Rule/i)
    expect(headersMatch?.groups?.headers).toMatch(/Source/)
    expect(headersMatch?.groups?.headers).toMatch(/Premium/)
  })

  it('uses the persisted Flow Alerts resource instead of direct overlapping polling', () => {
    expect(marketResourcesSource).toContain('export function flowAlertsResource')
    expect(marketResourcesSource).toContain("resourceKey([RESOURCE_KEY_SCHEMA, 'flow-alerts', underlying, limit, venuesPart(rawVenues)])")
    expect(marketResourcesSource).toContain("case 'flow-alerts':")
    expect(flowAlertsSource).toContain("flowAlertsResource(sessionId, 'ALL', 500, rawVenues)")
    expect(flowAlertsSource).toContain('useTerminalResource(descriptor, { enabled: Boolean(sessionId) })')
    expect(flowAlertsSource).not.toContain('api.flowAlerts')
    expect(flowAlertsSource).not.toContain('setInterval')
  })

  it('keeps USD columns strict and never falls back to native prices', () => {
    expect(flowAlertsSource).toContain('price(row.bid_usd)')
    expect(flowAlertsSource).toContain('price(row.ask_usd)')
    expect(flowAlertsSource).toContain('price(row.price_usd)')
    expect(flowAlertsSource).not.toContain('row.bid_usd ?? row.bid')
    expect(flowAlertsSource).not.toContain('row.ask_usd ?? row.ask')
    expect(flowAlertsSource).not.toContain('row.price_usd ?? row.price')
  })

  it('parses option type strictly and does not infer OTM for unknown sides', () => {
    expect(strictFlowOptionType({ option_type: 'CALL' })).toBe('C')
    expect(strictFlowOptionType({ option_type: 'put' })).toBe('P')
    expect(strictFlowOptionType({ option_type: 'UNKNOWN' })).toBeNull()
    expect(flowAlertOtm({ option_type: 'UNKNOWN', strike: 120, underlying_price: 100 })).toBeNull()
    expect(flowAlertOtm({ option_type: 'C', strike: 120, underlying_price: 100 })).toBe(20)
  })

  it('does not convert unavailable balance sides or native ratios into zero', () => {
    expect(sideBalance({ bid_volume: null, ask_volume: 10 }, 'volume')).toBeNull()
    expect(sideBalance({ bid_size: 5, ask_size: 5 }, 'volume')).toBeNull()
    expect(sideBalance({ bid_volume: 5, ask_volume: 5, neutral_volume: 10 }, 'volume')).toMatchObject({ bidPct: 25, askPct: 25, neutralPct: 50 })
    expect(flowAlertNativeVolOi({ volume: 9, open_interest: 3 })).toBeNull()
    expect(flowAlertNativeVolOi({ volume_24h: 9, open_interest: 3 })).toBe(3)
  })

  it('normalizes decimal mark IV for percent display', () => {
    expect(flowAlertMarkIvPercent(0.42)).toBe(42)
    expect(flowAlertMarkIvPercent('0.135')).toBe(13.5)
    expect(flowAlertMarkIvPercent(42)).toBe(42)
    expect(flowAlertMarkIvPercent(null)).toBeNull()
  })

  it('keeps pagination and header counts tied to the retained snapshot', () => {
    expect(flowAlertsSource).toContain('useChangeEffect(() => setPage(0), [query, limit])')
    expect(flowAlertsSource).toContain('if (snapshot) setPage((current) => Math.min(current, totalPages - 1))')
    expect(flowAlertsSource).toContain('{unfilteredAlertCount.toLocaleString')
    expect(flowAlertsSource).toContain('TOTAL RESULTS')
    expect(flowAlertsSource).toContain('VISIBLE')
    expect(flowAlertsSource).toContain('PAGES')
    expect(flowAlertsSource).toContain('<select value={limit}')
    expect(alertPage([1, 2, 3, 4], 1, 2)).toEqual([3, 4])
  })

  it('shows actual publishers, with only factual snapshot venues for old payloads', () => {
    expect(printingVenues({ trade_sources: { publishing: ['okx'] } }, [{ exchange: 'deribit' }])).toEqual(['OKX'])
    expect(printingVenues({ trade_sources: { requested: ['deribit'] } }, [{ exchange: 'okx' }])).toEqual(['OKX'])
    expect(printingVenues({ trade_sources: { requested: ['deribit'] } }, [])).toEqual([])
    expect(flowAlertsSource).toContain('printingVenues(snapshot, snapshot?.alerts ?? [])')
  })

  it('uses Flow Alerts-specific recovery copy for unsupported scopes', () => {
    const recovery = flowAlertsRecovery({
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
      alerts: [],
    }, false, null)
    expect(recovery.heading).toBe('Flow Alerts not supported for this scope')
    expect(recovery.heading).not.toMatch(/Open interest/i)
  })
})
