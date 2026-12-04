import { describe, expect, it } from 'vitest'
import { candlePayloadMatchesReference, latestCandleClose } from './candleSanity'

describe('candle payload sanity', () => {
  it('uses the latest chronological close as the price check value', () => {
    expect(latestCandleClose([
      { timestamp: '2026-08-26T18:20:00Z', close: 2466.32 },
      { timestamp: '2026-08-26T18:15:00Z', close: 2467.21 },
    ])).toBe(2466.32)
  })

  it('rejects an ETH-labelled BTC candle payload against an ETH factual reference', () => {
    expect(candlePayloadMatchesReference([
      { timestamp: '2026-08-26T18:20:00Z', close: 78_992.5 },
    ], 2_460)).toBe(false)
  })

  it('accepts real ETH candle values against the ETH factual reference', () => {
    expect(candlePayloadMatchesReference([
      { timestamp: '2026-08-26T18:20:00Z', close: 2_466.32 },
    ], 2_460)).toBe(true)
  })
})
