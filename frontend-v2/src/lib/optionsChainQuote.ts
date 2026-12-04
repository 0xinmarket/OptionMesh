import type { ChainRecord } from './api'

export type QuotePrice = { bid: number | null; ask: number | null }

function numeric(record: ChainRecord | undefined, ...keys: string[]) {
  if (!record) return null
  for (const key of keys) {
    const raw = record[key]
    if (raw == null || (typeof raw === 'string' && raw.trim() === '')) continue
    const value = Number(raw)
    if (Number.isFinite(value)) return value
  }
  return null
}

export function quotePrices(record: ChainRecord | undefined): QuotePrice {
  return {
    bid: numeric(record, 'bid_usd', 'bid', 'best_bid'),
    ask: numeric(record, 'ask_usd', 'ask', 'best_ask'),
  }
}
