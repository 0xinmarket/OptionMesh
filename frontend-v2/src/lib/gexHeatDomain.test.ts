import { describe, expect, test } from 'vitest'
import { gexHeatDatasetKey, gexHeatPriceDomain, relativePricePadding } from './gexHeatDomain'

describe('gex heat domains', () => {
  test('uses relative padding so low-price assets do not inherit BTC-scale padding', () => {
    expect(relativePricePadding(8, 150, .08, .015)).toBeCloseTo(2.25)
    expect(relativePricePadding(4000, 70000, .08, .015)).toBeCloseTo(1050)
  })

  test('dataset key ignores spot-only level movement but changes on ticker or exposure dataset', () => {
    const candles = [{ timestamp: '2026-08-26T00:00:00Z', open: 1, high: 2, low: 1, close: 2, volume: 3 }]
    const levels = [{ name: 'Spot', strike: 100, value: 0, tone: 'spot' }, { name: 'Call Wall', strike: 120, value: 10 }]
    const movedSpot = [{ name: 'Spot', strike: 101, value: 0, tone: 'spot' }, { name: 'Call Wall', strike: 120, value: 10 }]

    expect(gexHeatDatasetKey('ETH', candles, levels)).toBe(gexHeatDatasetKey('ETH', candles, movedSpot))
    expect(gexHeatDatasetKey('SOL', candles, levels)).not.toBe(gexHeatDatasetKey('ETH', candles, levels))
    expect(gexHeatDatasetKey('ETH', candles, [{ name: 'Call Wall', strike: 130, value: 10 }])).not.toBe(gexHeatDatasetKey('ETH', candles, levels))
  })

  test('builds each ticker domain from its own retained prices and exposure levels', () => {
    const ethCandles = [
      { timestamp: '2026-06-01T00:00:00Z', open: 1_650, high: 1_700, low: 1_600, close: 1_675, volume: 3 },
      { timestamp: '2026-08-26T00:00:00Z', open: 2_480, high: 2_530, low: 2_450, close: 2_512, volume: 4 },
    ]
    const domain = gexHeatPriceDomain(ethCandles, [{ name: 'Call Wall', strike: 2_800, value: 10 }])

    expect(domain[0]).toBeLessThan(1_675)
    expect(domain[1]).toBeGreaterThan(2_800)
    expect(domain[1]).toBeLessThan(4_000)
  })
})
