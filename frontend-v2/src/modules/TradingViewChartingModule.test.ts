import { describe, expect, test } from 'vitest'
import moduleSource from './TradingViewChartingModule.tsx?raw'
import canvasSource from './LightweightCanvas.tsx?raw'
import { candleRangeLimit } from './TradingViewChartingModule'
import { MACD } from 'lightweight-charts-indicators'

describe('TradingView charting URL ticker wiring', () => {
  test('binds the installed MACD histogram and lines to their actual output identities', () => {
    expect(MACD.plotConfig.map(({ id, title }) => [id, title])).toEqual([
      ['plot0', 'Histogram'], ['plot1', 'MACD'], ['plot2', 'Signal'],
    ])
    expect(canvasSource).toContain('histogram.setData(plotData(result.plots.plot0)')
    expect(canvasSource).toContain('[result.plots.plot1, result.plots.plot2].forEach')
  })
  test('applies initial symbol only when the prop changes and publishes user symbol changes', () => {
    expect(moduleSource).toContain('initialSymbol?: string')
    expect(moduleSource).toContain('onSymbolChange?: (symbol: string) => void')
    expect(moduleSource).toContain('appliedInitialSymbol')
    expect(moduleSource).toContain('onSymbolChange?.(next)')
    expect(moduleSource).not.toContain('[initialSymbol, symbol]')
  })

  test('requests bounded history for each selected range', () => {
    expect(candleRangeLimit('1D', '5m')).toBe(288)
    expect(candleRangeLimit('5Y', '1m')).toBe(20_000)
    expect(candleRangeLimit('All', '1d')).toBe(20_000)
    expect(moduleSource).toContain('setLimit(nextLimit)')
    expect(moduleSource).toContain("historyState")
    expect(moduleSource).toContain("url.searchParams.set('chartInterval', interval)")
    expect(moduleSource).toContain("url.searchParams.set('chartStyle', style)")
    expect(moduleSource).toContain("url.searchParams.set('chartRange', range)")
  })

  test('keeps volume factual and the future drawing extension bounded', () => {
    expect(canvasSource).toContain('HistogramSeries')
    expect(canvasSource).toContain('value: bar.volume')
    expect(canvasSource).toContain('const futureBars = 12')
    expect(moduleSource).toContain('VOLUME {volumeUnit}')
    expect(moduleSource).toContain("'Awaiting live tick'")
    expect(moduleSource).toContain("`PARTIAL · ${missingBuckets} GAPS`")
    expect(moduleSource).toContain("`PARTIAL · ${returnedRecords}/${requestedRecords} BARS`")
    expect(moduleSource).not.toContain('HISTORY PARTIAL_HISTORY')
    expect(canvasSource).toContain('hydratedEarlierHistory')
    expect(canvasSource).toContain('requestedRange.current')
    expect(canvasSource).toContain('data?.meta?.requested_limit')
  })
})
