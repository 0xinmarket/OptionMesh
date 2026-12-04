import { describe, expect, it } from 'vitest'
import stockDetailSource from './StockDetail.tsx?raw'
import { premiumBarHeight, premiumBars, stockObservedTrades, stockOptionType, stockTooltipPlacement, summarizeMetric, summarizeTypedPremium, validStockCandle } from './StockDetail'

describe('StockDetail data contract', () => {
  it('uses the persisted candle resource instead of direct requests', () => {
    expect(stockDetailSource).toContain('candlesResource(ticker, config.interval, config.limit)')
    expect(stockDetailSource).toContain('useTerminalResource(candleDescriptor)')
    expect(stockDetailSource).not.toContain('api.candles')
    expect(stockDetailSource).not.toContain('AbortController')
    expect(stockDetailSource).not.toContain('controller.abort()')
  })

  it('parses option types strictly and keeps unknowns out of call/put buckets', () => {
    expect(stockOptionType({ option_type: 'CALL' })).toBe('C')
    expect(stockOptionType({ option_type: 'put' })).toBe('P')
    expect(stockOptionType({ option_type: 'straddle' })).toBeNull()
    expect(stockObservedTrades([{ underlying: 'BTC' }, { symbol: 'ETH' }, { underlying: 'SOL' }], 'eth')).toEqual([{ symbol: 'ETH' }])
  })

  it('summarizes missing metrics as partial or unavailable instead of zero', () => {
    expect(summarizeMetric([], 'premium_usd', 'premium USD')).toMatchObject({ value: 0, state: 'KNOWN_EMPTY', missing: 0, total: 0 })
    expect(summarizeMetric([{ premium_usd: null }, {}], 'premium_usd', 'premium USD')).toMatchObject({ value: null, state: 'UNAVAILABLE', measured: 0, missing: 2, total: 2 })
    expect(summarizeMetric([{ premium_usd: 100 }, { premium_usd: null }], 'premium_usd', 'premium USD')).toMatchObject({ value: 100, state: 'PARTIAL', measured: 1, missing: 1, total: 2 })
    expect(summarizeMetric([{ size: -1 }, { size: 3 }], 'size', 'print size')).toMatchObject({ value: 3, state: 'PARTIAL', measured: 1, missing: 1, total: 2 })
    expect(summarizeMetric([{ premium_usd: -25 }, { premium_usd: 10 }], 'premium_usd', 'premium USD')).toMatchObject({ value: 10, state: 'PARTIAL', measured: 1, missing: 1, total: 2 })
  })

  it('marks call and put premium partial when unknown option types could belong to either side', () => {
    const rows = [{ option_type: 'CALL', premium_usd: 100 }, { option_type: '', premium_usd: 50 }, { option_type: 'PUT', premium_usd: null }]
    expect(summarizeTypedPremium(rows, 'C')).toMatchObject({ value: 100, state: 'PARTIAL', measured: 1, missing: 1, total: 2 })
    expect(summarizeTypedPremium(rows, 'P')).toMatchObject({ value: null, state: 'UNAVAILABLE', measured: 0, missing: 2, total: 2 })
  })

  it('builds premium bars only from observed finite premiums', () => {
    const rows = [{ premium_usd: 0 }, { premium_usd: null }, { premium_usd: 250 }, { premium_usd: -4 }, { premium_usd: 999 }]
    const result = premiumBars(rows, 4)
    expect(result.bars.map((item) => item.value)).toEqual([0, 250])
    expect(result.missing).toBe(2)
    expect(result.total).toBe(4)
    expect(premiumBarHeight(0, 250)).toBe(0)
    expect(premiumBarHeight(-1, 250)).toBe(0)
    expect(premiumBarHeight(1, 250)).toBe(1)
  })

  it('rejects invalid runtime candles before rendering', () => {
    const valid = { timestamp: '2026-09-12T00:00:00Z', open: 100, high: 110, low: 95, close: 105, volume: 12 }
    expect(validStockCandle(valid)).toEqual(valid)
    expect(validStockCandle({ ...valid, timestamp: 'bad' })).toBeNull()
    expect(validStockCandle({ ...valid, open: 0 })).toBeNull()
    expect(validStockCandle({ ...valid, high: 90 })).toBeNull()
    expect(validStockCandle({ ...valid, low: 106 })).toBeNull()
    expect(validStockCandle({ ...valid, volume: -1 })).toBeNull()
  })

  it('clamps chart tooltips and exposes keyboard focus hooks', () => {
    expect(stockTooltipPlacement(-50, 5)).toMatchObject({ left: 18, placement: 'below' })
    expect(stockTooltipPlacement(900, 240)).toMatchObject({ left: 82, placement: 'above' })
    expect(stockDetailSource).toContain('tabIndex={0}')
    expect(stockDetailSource).toContain('aria-label={`${dateLabel(candle.timestamp)} spot')
    expect(stockDetailSource).toContain('volume ${quantity(candle.volume)}`}')
    expect(stockDetailSource).toContain('onFocus={() => setHover(index)}')
    expect(stockDetailSource).toContain('stock-chart-tooltip is-${tooltip.placement}')
    expect(stockDetailSource).toContain('onRefresh={() => { void candleResource.refresh().catch(() => undefined) }}')
    expect(stockDetailSource).toContain('LAST AVAILABLE · UPDATE FAILED')
    expect(stockDetailSource).not.toContain('.slice(-180)')
  })
})
