import type { Candle, Candles } from './api'

export type CandleStreamState = 'CONNECTING' | 'CONNECTED' | 'LIVE' | 'RECONNECTING' | 'WAITING' | 'CLOSED'

export type CandleStreamMessage = {
  type: 'status' | 'heartbeat' | 'candle'
  state: CandleStreamState
  provider?: string | null
  symbol: string
  interval: string
  observed_at: string
  last_trade_at?: string | null
  record?: Candle
}

const INTERVAL_SECONDS: Record<string, number> = {
  '1m': 60,
  '3m': 180,
  '5m': 300,
  '15m': 900,
  '30m': 1_800,
  '1h': 3_600,
  '2h': 7_200,
  '4h': 14_400,
  '6h': 21_600,
  '12h': 43_200,
  '1d': 86_400,
  '1w': 604_800,
}

function epoch(value: string): number {
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) ? parsed : -1
}

function bucketEpoch(value: string, interval?: string): number {
  const parsed = epoch(value)
  const step = interval ? INTERVAL_SECONDS[interval] : undefined
  if (parsed < 0 || !step) return parsed
  const seconds = Math.floor(parsed / 1000)
  if (interval === '1w') {
    const date = new Date(parsed)
    const utcMidnight = Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate())
    const day = new Date(utcMidnight).getUTCDay()
    const mondayOffset = (day + 6) % 7
    return utcMidnight - mondayOffset * 86_400_000
  }
  return Math.floor(seconds / step) * step * 1000
}

function normalize(records: Candle[], limit: number, interval?: string): Candle[] {
  const byTimestamp = new Map<number, Candle>()
  records.forEach((record) => {
    const timestamp = bucketEpoch(record.timestamp, interval)
    const values = [record.open, record.high, record.low, record.close, record.volume]
    if (timestamp < 0 || !values.every(Number.isFinite)) return
    if (record.open <= 0 || record.high <= 0 || record.low <= 0 || record.close <= 0 || record.volume < 0) return
    if (record.high < Math.max(record.open, record.close) || record.low > Math.min(record.open, record.close) || record.low > record.high) return
    byTimestamp.set(timestamp, { ...record, timestamp: new Date(timestamp).toISOString() })
  })
  return [...byTimestamp.values()].sort((left, right) => epoch(left.timestamp) - epoch(right.timestamp)).slice(-Math.max(50, limit))
}

export function mergeCandleHistory(previous: Candles | null, incoming: Candles, limit: number): Candles {
  if (!previous || previous.symbol !== incoming.symbol || previous.interval !== incoming.interval) return { ...incoming, records: normalize(incoming.records, limit, incoming.interval) }
  const latestIncoming = Math.max(-1, ...incoming.records.map((record) => epoch(record.timestamp)))
  const realtimeTail = previous.records.filter((record) => epoch(record.timestamp) >= latestIncoming)
  const retained = incoming.state === 'SYNCHRONIZING' ? previous.records : []
  return { ...incoming, records: normalize([...retained, ...incoming.records, ...realtimeTail], Math.max(limit, retained.length), incoming.interval) }
}

export function mergeRealtimeCandle(previous: Candles | null, message: CandleStreamMessage, limit: number): Candles | null {
  if (message.type !== 'candle' || !message.record) return previous
  if (!previous) return previous
  const base = previous?.symbol === message.symbol
    ? previous
    : { symbol: message.symbol, interval: message.interval, source: message.provider ?? 'PUBLIC WS', records: [] }
  if (base.interval && base.interval !== message.interval) return previous
  const timestamp = bucketEpoch(message.record.timestamp, message.interval)
  return {
    ...base,
    interval: message.interval,
    records: normalize([...base.records.filter((record) => bucketEpoch(record.timestamp, message.interval) !== timestamp), message.record], limit, message.interval),
  }
}

export function candleCoverageDiagnostics(records: Candle[], interval?: string) {
  const timestamps = records.map((record) => bucketEpoch(record.timestamp, interval)).filter((value) => value >= 0).sort((a, b) => a - b)
  const unique = new Set(timestamps)
  const step = interval ? INTERVAL_SECONDS[interval] : undefined
  if (!timestamps.length || !step) {
    return { received: unique.size, expected: unique.size, missing: 0, duplicates: Math.max(0, timestamps.length - unique.size), from: null as string | null, to: null as string | null }
  }
  const from = timestamps[0]
  const to = timestamps[timestamps.length - 1]
  const expected = Math.floor((to - from) / (step * 1000)) + 1
  return {
    received: unique.size,
    expected,
    missing: Math.max(0, expected - unique.size),
    duplicates: Math.max(0, timestamps.length - unique.size),
    from: new Date(from).toISOString(),
    to: new Date(to).toISOString(),
  }
}
