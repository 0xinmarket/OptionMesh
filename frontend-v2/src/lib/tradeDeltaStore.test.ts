import { describe, expect, test } from 'vitest'
import { TradeDeltaStore, mergeTradeDeltas, mergeTradeRecords, tradeDeltaKey } from './tradeDeltaStore'

describe('tradeDeltaStore', () => {
  test('merges REST event identities with the same native WebSocket trade', () => {
    const trade = { exchange: 'bybit', instrument: 'SOL-19OCT26-103-P-USDT', trade_id: 'native-42', timestamp: '2026-10-18T15:41:13Z', price: 1.71, size: 6 }
    const rest = { ...trade, event_id: 'bybit|SOL-19OCT26-103-P-USDT|trade_id:native-42', premium_usd: 10.26 }
    expect(tradeDeltaKey(trade)).toBe(tradeDeltaKey(rest))
    const rows = mergeTradeDeltas([rest], [{ ...trade, premium_usd: null }])
    expect(rows).toHaveLength(1)
    expect(rows[0].premium_usd).toBe(10.26)
    expect(mergeTradeDeltas([trade], [rest])).toHaveLength(1)
    expect(mergeTradeDeltas([rest], [{ ...trade, instrument: 'SOL-19OCT26-102-P-USDT' }])).toHaveLength(2)
    expect(mergeTradeDeltas([rest], [{ ...trade, trade_id: 'native-43' }])).toHaveLength(2)
    expect(mergeTradeDeltas([{ ...rest, trade_id: undefined }], [trade])).toHaveLength(1)
    expect(mergeTradeDeltas([rest], [{ ...trade, exchange: 'deribit' }])).toHaveLength(2)
  })

  test('dedupes by venue trade id and keeps newest rows first', () => {
    const rows = mergeTradeDeltas(
      [{ exchange: 'okx', trade_id: '1', timestamp: '2026-08-26T08:00:00Z', price: 100, size: 1 }],
      [
        { exchange: 'okx', trade_id: '2', timestamp: '2026-08-26T08:00:02Z', price: 102, size: 1 },
        { exchange: 'okx', trade_id: '1', timestamp: '2026-08-26T08:00:00Z', price: 101, size: 1, premium_usd: 101 },
      ],
    )

    expect(rows).toHaveLength(2)
    expect(rows.map((row) => row.trade_id)).toEqual(['2', '1'])
    expect(rows[1].price).toBe(101)
    expect(rows[1].premium_usd).toBe(101)
  })

  test('falls back to a stable composite key when trade id is absent', () => {
    const first = { exchange: 'deribit', instrument: 'BTC-26AUG26-68000-C', timestamp: '2026-08-26T08:00:00Z', price: 100, size: 2 }
    const second = { ...first, premium_usd: 200 }

    expect(tradeDeltaKey(first)).toBe(tradeDeltaKey(second))
    expect(mergeTradeDeltas([first], [second])).toHaveLength(1)
  })

  test('bounds the shared store size', () => {
    const store = new TradeDeltaStore(3)
    const rows = store.add([
      { exchange: 'okx', trade_id: '1', timestamp: '2026-08-26T08:00:01Z' },
      { exchange: 'okx', trade_id: '2', timestamp: '2026-08-26T08:00:02Z' },
      { exchange: 'okx', trade_id: '3', timestamp: '2026-08-26T08:00:03Z' },
      { exchange: 'okx', trade_id: '4', timestamp: '2026-08-26T08:00:04Z' },
    ])

    expect(rows.map((row) => row.trade_id)).toEqual(['4', '3', '2'])
    expect(store.snapshot()).toHaveLength(3)
  })

  test('coalesces duplicate updates without replacing good fields with missing values', () => {
    const row = mergeTradeRecords(
      { exchange: 'okx', trade_id: '1', bid: 100, ask: 110, dte: 12, underlying_price: 68000, side: 'ASK' },
      { exchange: 'okx', trade_id: '1', bid: null, ask: undefined, dte: '', underlying_price: Number.NaN, volume_24h: 42 },
    )

    expect(row.bid).toBe(100)
    expect(row.ask).toBe(110)
    expect(row.dte).toBe(12)
    expect(row.underlying_price).toBe(68000)
    expect(row.volume_24h).toBe(42)
  })

  test('does not retain an old paid premium after forward valuation is confirmed', () => {
    const row = mergeTradeRecords({ premium_usd: 100, premium_notional_usd: 200 },
      { pricing_basis: 'FORWARD_PREMIUM', premium_usd: null, forward_value_usd: 100 })
    expect(row.premium_usd).toBeNull()
    expect(row.premium_notional_usd).toBeNull()
    expect(row.forward_value_usd).toBe(100)
  })

  test('reconciles REST snapshots without deleting newer WebSocket rows', () => {
    const store = new TradeDeltaStore(10)
    store.reset([{ exchange: 'okx', trade_id: 'rest-old', timestamp: '2026-08-26T08:00:00Z' }])
    store.add([{ exchange: 'okx', trade_id: 'ws-new', timestamp: '2026-08-26T08:00:05Z', dte: 7 }])

    const rows = store.reconcile([
      { exchange: 'okx', trade_id: 'rest-old', timestamp: '2026-08-26T08:00:00Z', dte: 3 },
    ])

    expect(rows.map((row) => row.trade_id)).toEqual(['ws-new', 'rest-old'])
    expect(rows[0].dte).toBe(7)
    expect(rows[1].dte).toBe(3)
  })
})
