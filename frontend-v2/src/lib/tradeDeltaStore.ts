import type { LiveFlowRecord } from './api'

export const DEFAULT_TRADE_DELTA_LIMIT = 500

const text = (value: unknown) => typeof value === 'string' ? value.trim() : ''
const numeric = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : typeof value === 'string' && value.trim() && Number.isFinite(Number(value)) ? Number(value) : null

export function tradeDeltaKey(row: LiveFlowRecord): string {
  const exchange = text(row.exchange).toLowerCase()
  const tradeId = text(row.trade_id)
  const instrument = text(row.instrument ?? row.contract_id).toUpperCase()
  if (exchange && instrument && tradeId) return `${exchange}|${instrument}|trade_id:${tradeId}`
  const eventId = text(row.event_id)
  if (eventId) return eventId.startsWith(`${exchange}|${instrument}|`) ? eventId : `${exchange}|${instrument}|event_id:${eventId}`
  if (exchange && tradeId) return `${exchange}|trade:${tradeId}`
  return [
    exchange,
    instrument,
    text(row.timestamp),
    String(numeric(row.price_usd ?? row.price) ?? ''),
    String(numeric(row.size) ?? ''),
    text(row.side).toUpperCase(),
  ].join('|')
}

function observedTime(row: LiveFlowRecord): number {
  const timestamp = Date.parse(text(row.timestamp))
  return Number.isFinite(timestamp) ? timestamp : 0
}

function hasValue(value: unknown): boolean {
  if (value == null) return false
  if (typeof value === 'number') return Number.isFinite(value)
  if (typeof value === 'string') return value.trim().length > 0
  return true
}

export function mergeTradeRecords(previous: LiveFlowRecord, next: LiveFlowRecord): LiveFlowRecord {
  const merged = { ...previous }
  Object.entries(next).forEach(([key, value]) => {
    if (hasValue(value) || !hasValue(merged[key])) merged[key] = value
  })
  if (merged.pricing_basis === 'FORWARD_PREMIUM') {
    merged.premium_usd = null
    merged.premium_notional_usd = null
  }
  return merged
}

export function mergeTradeDeltas(existing: LiveFlowRecord[], delta: LiveFlowRecord[], maxSize = DEFAULT_TRADE_DELTA_LIMIT): LiveFlowRecord[] {
  const keyed = new Map<string, { row: LiveFlowRecord; order: number }>()
  let order = 0
  const put = (row: LiveFlowRecord) => {
    const key = tradeDeltaKey(row)
    const previous = keyed.get(key)
    keyed.set(key, { row: previous ? mergeTradeRecords(previous.row, row) : row, order: previous?.order ?? order++ })
  }
  existing.forEach(put)
  delta.forEach(put)
  return [...keyed.values()]
    .sort((left, right) => {
      const byTime = observedTime(right.row) - observedTime(left.row)
      return byTime || right.order - left.order
    })
    .slice(0, Math.max(0, maxSize))
    .map((entry) => entry.row)
}

export class TradeDeltaStore {
  private rows: LiveFlowRecord[] = []
  constructor(private readonly maxSize = DEFAULT_TRADE_DELTA_LIMIT) {}

  reset(rows: LiveFlowRecord[]) {
    this.rows = mergeTradeDeltas([], rows, this.maxSize)
    return this.snapshot()
  }

  reconcile(rows: LiveFlowRecord[]) {
    this.rows = mergeTradeDeltas(this.rows, rows, this.maxSize)
    return this.snapshot()
  }

  add(delta: LiveFlowRecord[]) {
    this.rows = mergeTradeDeltas(this.rows, delta, this.maxSize)
    return this.snapshot()
  }

  snapshot() {
    return [...this.rows]
  }
}
