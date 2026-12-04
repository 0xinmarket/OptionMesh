import { describe, expect, test } from 'vitest'
import zeroDteSource from './ZeroDteFlowModule.tsx?raw'
import venueExposureSource from './VenueExposureModule.tsx?raw'
import exposureTableSource from './ExposureTableModule.tsx?raw'
import deltaFlowSource from './DeltaFlowModule.tsx?raw'
import volatilityIndexSource from './VolatilityIndexModule.tsx?raw'
import volatilitySource from './VolatilityModule.tsx?raw'
import marketTideSource from './MarketTideModule.tsx?raw'
import optionsChainSource from './OptionsChainModule.tsx?raw'
import overviewSource from './OverviewModule.tsx?raw'
import stockDetailSource from './StockDetail.tsx?raw'
import lightweightCanvasSource from './LightweightCanvas.tsx?raw'
import flowSource from './FlowModule.tsx?raw'

const modules = [
  ['ZeroDteFlowModule', zeroDteSource],
  ['VenueExposureModule', venueExposureSource],
  ['ExposureTableModule', exposureTableSource],
  ['DeltaFlowModule', deltaFlowSource],
  ['VolatilityIndexModule', volatilityIndexSource],
  ['VolatilityModule', volatilitySource],
  ['MarketTideModule', marketTideSource],
] as const

describe('ticker-selectable modules publish route ticker changes', () => {
  test.each(modules)('%s accepts an initial route symbol and reports user symbol changes', (_name, source) => {
    expect(source).toContain('initialSymbol')
    expect(source).toContain('onSymbolChange')
    expect(source).toContain('appliedInitialSymbol')
    expect(source).toContain('onSymbolChange?.(')
  })

  test('VolatilityIndex avoids updater side effects and waits for catalogue resolution before fallback', () => {
    expect(volatilityIndexSource).toContain('if (catalog.loading) return')
    expect(volatilityIndexSource).toContain('setSymbol(next)')
    expect(volatilityIndexSource).toContain('onSymbolChange?.(next)')
    expect(volatilityIndexSource).not.toContain('setSymbol((currentSymbol)')
  })

  test('OptionsChain keeps RAW identities and fractional DTE visible', () => {
    expect(optionsChainSource).toContain("record.settlement_currency")
    expect(optionsChainSource).toContain('optionFamilyKey(record, mode)')
    expect(optionsChainSource).toContain("keyPart(record.quote_currency)")
    expect(optionsChainSource).toContain("keyPart(record.exercise_type ?? record.exercise_style ?? record.exercise)")
    expect(optionsChainSource).not.toContain("record.instrument, record.settlement_currency, record.expiry, record.strike")
    expect(optionsChainSource).not.toContain("`${rawIdentity}|${side}`")
    expect(optionsChainSource).toContain("IV EXPECTED MOVE")
    expect(optionsChainSource).toContain("Math.max(dte, 1 / 24)")
    expect(optionsChainSource).toContain('aria-label="Option Chain raw sources"')
    expect(optionsChainSource).toContain('onRawVenuesChange(next.length === availableVenues.length')
    expect(optionsChainSource).toContain('useMarketUpdateRefresh(retryChain, 5_000, undefined, 30_000, viewPublications)')
  })

  test('MarketTide and Overview do not convert missing references into factual zeros', () => {
    expect(marketTideSource).toContain('positive(record.underlying_price)')
    expect(marketTideSource).toContain('filter((value): value is number => value != null)')
    expect(marketTideSource).toContain('defined={(point) => point.spot != null}')
    expect(marketTideSource).not.toContain('median(point.spotSamples) ?? lastSpot')
    expect(marketTideSource).toContain("NO CURRENT POSITIVE SPOT REFERENCE IS AVAILABLE")
    expect(overviewSource).not.toContain("mainValues.length > 2 ? mainValues : priceValues")
    expect(overviewSource).toContain("useTerminalResource")
    expect(overviewSource).toContain("overviewChartState")
    expect(overviewSource).toContain("NO PUBLIC PRICE HISTORY AVAILABLE")
    expect(overviewSource).toContain("NO ${subject.toUpperCase()} AVAILABLE")
    expect(overviewSource).toContain("FLOW BALANCE UNAVAILABLE")
    expect(overviewSource).toContain("sameUnderlyingValue")
  })

  test('StockDetail range controls use scoped persistent candle resources', () => {
    expect(stockDetailSource).toContain("candleRangeConfig")
    expect(stockDetailSource).toContain("candlesResource(ticker, config.interval, config.limit)")
    expect(stockDetailSource).toContain("useTerminalResource(candleDescriptor)")
    expect(stockDetailSource).not.toContain("api.candles")
    expect(stockDetailSource).not.toContain("controller.abort()")
  })

  test('LightweightCanvas rejects invalid OHLCV rows before rendering', () => {
    expect(lightweightCanvasSource).toContain("function validCandle")
    expect(lightweightCanvasSource).toContain("high < Math.max(open, close)")
    expect(lightweightCanvasSource).toContain("volume < 0")
  })

  test('Live Flow keeps REST window metadata while applying websocket deltas', () => {
    expect(flowSource).toContain('...previous')
    expect(flowSource).toContain('trades: deltaStore.current.add(delta)')
    expect(flowSource).toContain("snapshot?.window?.complete === true")
    expect(flowSource).toContain('UPDATING · ${snapshot?.returned_count')
  })

  test('ZeroDteFlow does not synthesize option buckets or default unknown contracts to puts', () => {
    expect(zeroDteSource).toContain("export const numeric")
    expect(zeroDteSource).toContain("value.trim() === ''")
    expect(zeroDteSource).toContain("return null")
    expect(zeroDteSource).toContain("const kind = optionKind(record)")
    expect(zeroDteSource).toContain("state.reasons.add('option_type_unavailable')")
    expect(zeroDteSource).not.toContain("const optionKind = (row: LiveFlowRecord) => ['C', 'CALL'].includes(string(row.option_type).toUpperCase()) ? 'call' : 'put'")
    expect(zeroDteSource).not.toContain('contract_multiplier) ?? 1')
    expect(zeroDteSource).not.toContain('for (let time = start; time <= end; time += bucketMs)')
  })
})
