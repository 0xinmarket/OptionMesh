import { describe, expect, test } from 'vitest'
import { candleCoverageDiagnostics, mergeCandleHistory, mergeRealtimeCandle, type CandleStreamMessage } from './realtimeCandles'
import type { Candles } from './api'
import realtimeHookSource from './useRealtimeCandles.ts?raw'

const snapshot = (records: Candles['records'], interval = '5m'): Candles => ({
  symbol: 'BTC',
  interval,
  source: 'REST',
  records,
})

const candle = (timestamp: string, close: number, volume = 1) => ({
  timestamp,
  open: close - 1,
  high: close + 1,
  low: close - 2,
  close,
  volume,
})

const message = (timestamp: string, close: number, interval = '5m'): CandleStreamMessage => ({
  type: 'candle',
  state: 'LIVE',
  provider: 'BINANCE',
  symbol: 'BTC',
  interval,
  observed_at: timestamp,
  record: candle(timestamp, close),
})

describe('realtime candle merging', () => {
  test('does not reset the live transport when only the REST snapshot changes', () => {
    expect(realtimeHookSource).toContain('}, [enabled, interval, symbol])')
    expect(realtimeHookSource).toContain('}, [initialData, interval, limit, symbol])')
  })

  test('does not create a one-candle series before a REST snapshot exists', () => {
    expect(mergeRealtimeCandle(null, message('2026-08-26T10:04:30Z', 102), 720)).toBeNull()
  })

  test('floors realtime updates to the timeframe bucket and replaces the in-progress candle', () => {
    const base = snapshot([
      candle('2026-08-26T10:00:00Z', 100),
      candle('2026-08-26T10:05:00Z', 105),
    ])

    const first = mergeRealtimeCandle(base, message('2026-08-26T10:09:40Z', 108), 720)
    const second = mergeRealtimeCandle(first, message('2026-08-26T10:08:15Z', 109), 720)

    expect(second?.records.map((row) => row.timestamp)).toEqual([
      '2026-08-26T10:00:00.000Z',
      '2026-08-26T10:05:00.000Z',
    ])
    expect(second?.records.at(-1)?.close).toBe(109)
  })

  test('merges buffered live candles after history without creating synthetic gap fills', () => {
    const merged = mergeCandleHistory(null, snapshot([
      candle('2026-08-26T10:00:00Z', 100),
      candle('2026-08-26T10:10:00Z', 110),
    ]), 720)
    const withLive = mergeRealtimeCandle(merged, message('2026-08-26T10:15:20Z', 115), 720)
    const coverage = candleCoverageDiagnostics(withLive?.records ?? [], '5m')

    expect(withLive?.records).toHaveLength(3)
    expect(coverage).toMatchObject({ received: 3, expected: 4, missing: 1 })
  })

  test('keeps retained candles visible while history is synchronizing', () => {
    const previous = snapshot([candle('2026-08-26T10:00:00Z', 100), candle('2026-08-26T10:05:00Z', 105)])
    const syncing = { ...snapshot([candle('2026-08-26T10:05:00Z', 106)]), state: 'SYNCHRONIZING' }

    expect(mergeCandleHistory(previous, syncing, 50).records).toHaveLength(2)
    expect(realtimeHookSource).toContain("data?.state === 'SYNCHRONIZING' || data?.state === 'PARTIAL_HISTORY'")
    expect(realtimeHookSource).toContain('normalized.records.length > 0 || snapshotReady.current')
  })
})
