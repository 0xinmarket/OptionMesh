import { describe, expect, test } from 'vitest'
import { normalizeUnderlying, sameUnderlying, underlyingsFromCatalog } from '../lib/underlyings'

describe('underlying selector catalogue', () => {
  test('normalizes market pairs and prioritizes BTC ETH SOL', () => {
    expect(normalizeUnderlying('eth-usdt')).toBe('ETH')
    const result = underlyingsFromCatalog({
      instruments: [{ underlying: 'AVAX' }, { underlying: 'SOL' }],
      coverage: { 'ETH-USDT': ['okx'], BTC: ['deribit'] },
      quotes: {},
      venues: [],
      failures: [],
      state: 'LIVE',
      updated_at: null,
    })

    expect(result.slice(0, 3)).toEqual(['BTC', 'ETH', 'SOL'])
    expect(result).toContain('AVAX')
  })

  test('matches selected assets to exact venue pair symbols without allowing BTC fallback', () => {
    expect(sameUnderlying('ETH', 'ETHUSDT')).toBe(true)
    expect(sameUnderlying('SOL', 'SOL-USDT')).toBe(true)
    expect(sameUnderlying('ETH', 'BTC')).toBe(false)
    expect(sameUnderlying('SOL', 'BTCUSDT')).toBe(false)
  })
})
