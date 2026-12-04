import { describe, expect, test } from 'vitest'
import exposureSource from './ExposureTableModule.tsx?raw'
import { toggleExposureTableSource } from './ExposureTableModule'
import deltaFlowSource from './DeltaFlowModule.tsx?raw'
import { spotSeries, toggleDeltaFlowSource } from './DeltaFlowModule'

describe('Exposure and delta-flow state contracts', () => {
  test('exposure table renders absent numeric evidence as unavailable with reasons', () => {
    expect(exposureSource).toContain("import { evidenceState, exposureRecovery, responseMissingExplanation }")
    expect(exposureSource).toContain("responseMissingExplanation(snapshot, 'DTE')")
    expect(exposureSource).toContain("spot == null ? '—' : money(spot)")
    expect(exposureSource).toContain("signedCompact(minimum?.value ?? null)")
    expect(exposureSource).toContain("value == null ? 'is-missing'")
    expect(exposureSource).toContain('evidenceState(snapshot, loading)')
    expect(exposureSource).not.toContain('numeric(dte).toFixed(0)')
    expect(exposureSource).not.toContain('?? cells.length}/{snapshot?.coverage?.expected_cells ?? cells.length')
  })

  test('exposure table keeps RAW source selection meaningful and refreshes retained matrices', () => {
    expect(toggleExposureTableSource([], ['deribit', 'okx', 'bybit'], 'okx')).toEqual(['deribit', 'bybit'])
    expect(toggleExposureTableSource(['deribit', 'okx'], ['deribit', 'okx', 'bybit'], 'bybit')).toEqual([])
    expect(exposureSource).toContain('availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void')
    expect(exposureSource).toContain('aria-label="Exposure table raw sources"')
    expect(exposureSource).toContain('useTerminalResource(descriptor, { forceOnMount: true })')
    expect(exposureSource).toContain('useMarketUpdateRefresh(refresh, 1_000, undefined, 15_000)')
    expect(exposureSource).toContain('snapshot?.meta?.generated_at ?? snapshot?.published_at ?? snapshot?.updated_at')
    expect(exposureSource).toContain('Market data observed')
    expect(exposureSource).toContain('const visibleCells = useMemo')
    expect(exposureSource).toContain('matrixExtent(visibleCells)')
    expect(exposureSource).toContain('exposureTableCoverage(snapshot)')
    expect(exposureSource).toContain('SOURCES CONTRIBUTING')
    expect(exposureSource).not.toContain("const coverageText = exposureCoverageSentence(snapshot)")
    expect(exposureSource).toContain("event.key === 'ArrowDown'")
    expect(exposureSource).toContain("event.key === 'Escape'")
    expect(exposureSource).toContain('SELECTED EXPOSURE BUCKET')
  })

  test('delta flow skips rows without causal signed delta and keeps retained-state recovery', () => {
    expect(deltaFlowSource).toContain("import { deltaFlowRecovery, deltaFlowState }")
    expect(deltaFlowSource).toContain('if (signedDelta == null) continue')
    expect(deltaFlowSource).toContain("point.putPremium == null ? null : -point.putPremium")
    expect(deltaFlowSource).toContain('deltaFlowRecovery(snapshot, loading, symbol, error)')
    expect(deltaFlowSource).toContain('deltaFlowState(snapshot, loading)')
    expect(deltaFlowSource).not.toContain('function number(value: unknown, fallback = 0)')
    expect(deltaFlowSource).not.toContain('number(row.spot_price, current.spot ?? 0)')
  })

  test('delta flow exposes true mode and source controls without mixing premium and delta scales', () => {
    expect(toggleDeltaFlowSource([], ['deribit', 'okx', 'bybit'], 'okx')).toEqual(['deribit', 'bybit'])
    expect(toggleDeltaFlowSource(['deribit', 'okx'], ['deribit', 'okx', 'bybit'], 'bybit')).toEqual([])
    expect(deltaFlowSource).toContain('mode: DataMode; sessionId: string; rawVenues: string[]; availableVenues: string[]')
    expect(deltaFlowSource).toContain('aria-label="Delta Flow raw sources"')
    expect(deltaFlowSource).toContain("api.deltaFlow(symbol, sessionId, days, interval, mode")
    expect(deltaFlowSource).toContain("type: 'datetime'")
    expect(deltaFlowSource).toContain("time: { timezone: clientTimeZone() }")
    expect(deltaFlowSource).toContain('snapshot?.meta?.generated_at ?? snapshot?.published_at ?? snapshot?.updated_at')
    expect(deltaFlowSource).toContain('useMarketUpdateRefresh(refresh, 1_000)')
    expect(deltaFlowSource).not.toContain('window.setInterval(() => void refresh()')
    expect(deltaFlowSource).toContain("title: { text: 'PREMIUM USD'")
    expect(deltaFlowSource).toContain("yAxis: 3, stack: 'premium-components'")
    expect(deltaFlowSource).toContain('connectNulls: false')
    expect(deltaFlowSource).not.toContain("title: { text: 'COMPONENTS'")
    expect(deltaFlowSource).toContain("['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED', 'PARTIAL']")
  })

  test('delta flow price uses continuous factual candles instead of sparse option-flow buckets', () => {
    const flow = [
      { time: 1_000, spot: 100 },
      { time: 3_000, spot: 102 },
    ] as Parameters<typeof spotSeries>[0]
    const candles = { records: [
      { timestamp: new Date(1_000).toISOString(), close: 100 },
      { timestamp: new Date(2_000).toISOString(), close: 101 },
      { timestamp: new Date(3_000).toISOString(), close: 102 },
    ] } as Parameters<typeof spotSeries>[1]
    expect(spotSeries(flow, candles)).toEqual([[1_000, 100], [2_000, 101], [3_000, 102]])
    expect(spotSeries(flow, null)).toEqual([[1_000, 100], [3_000, 102]])
  })
})
