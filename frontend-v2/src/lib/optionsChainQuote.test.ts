import { describe, expect, test } from 'vitest'
import { quotePrices } from './optionsChainQuote'

describe('options chain quote prices', () => {
  test('uses factual bid/ask prices and ignores bid/ask sizes', () => {
    expect(quotePrices({ bid_usd: 101.5, ask_usd: 102.25, bid_size: 9000, ask_size: 12000 })).toEqual({
      bid: 101.5,
      ask: 102.25,
    })
  })

  test('falls back to native bid/ask prices without synthesizing missing sides', () => {
    expect(quotePrices({ bid: 0.015, ask_size: 7 })).toEqual({
      bid: 0.015,
      ask: null,
    })
  })
})
