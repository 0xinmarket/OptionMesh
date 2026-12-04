import { describe, expect, test } from 'vitest'
import { buildSpotSeries, buildTimeline, candleStatus, filterExpiryRows, filterMoneynessRows, numeric, optionKind, selectNearestExpiryRows, zeroDteStatus } from './ZeroDteFlowModule'
import type { Candle, LiveFlowRecord } from '../lib/api'

const record = (overrides: Partial<LiveFlowRecord>): LiveFlowRecord => ({
  timestamp: '2026-09-12T10:00:03Z',
  underlying: 'BTC',
  instrument: 'BTC-12SEP26-70000-C',
  option_type: 'CALL',
  side: 'ASK',
  premium_usd: 100,
  size: 2,
  underlying_price: 70_000,
  ...overrides,
})

const candle = (overrides: Partial<Candle>): Candle => ({
  timestamp: '2026-09-12T10:00:00Z',
  open: 70_000,
  high: 70_010,
  low: 69_990,
  close: 70_005,
  volume: 1,
  ...overrides,
})

describe('0DTE flow timeline math', () => {
  test('keeps null and blank inputs unavailable instead of zero', () => {
    expect(numeric(null)).toBeNull()
    expect(numeric(undefined)).toBeNull()
    expect(numeric('')).toBeNull()
    expect(numeric('  ')).toBeNull()
    expect(numeric('0')).toBe(0)
  })

  test('parses option type strictly instead of defaulting unknown types to put', () => {
    expect(optionKind(record({ option_type: 'C' }))).toBe('call')
    expect(optionKind(record({ option_type: 'PUT' }))).toBe('put')
    expect(optionKind(record({ option_type: '' }))).toBeNull()
    expect(optionKind(record({ option_type: 'RISK_REVERSAL' }))).toBeNull()
  })

  test('creates buckets only from prints and never from candles alone', () => {
    const points = buildTimeline([], [candle({ timestamp: '2026-09-12T10:00:00Z' })])
    expect(points).toEqual([])
  })

  test('tracks missing metric fields instead of fabricating zero observations', () => {
    const points = buildTimeline([
      record({ option_type: '', side: '', premium_usd: null, size: null, underlying_price: null }),
    ], [candle({ close: 70_010 })])

    expect(points).toHaveLength(1)
    expect(points[0].calls).toBeNull()
    expect(points[0].puts).toBeNull()
    expect(points[0].contracts).toBeNull()
    expect(points[0].spot).toBe(70_010)
    expect(points[0].partial).toBe(true)
    expect(points[0].reasons).toEqual(expect.arrayContaining(['premium_usd_unavailable', 'print_size_unavailable', 'spot_unavailable']))
  })

  test('uses the latest prior factual candle within five minutes without extrapolating farther', () => {
    const points = buildTimeline([
      record({ timestamp: '2026-09-12T10:04:40Z', underlying_price: null }),
      record({ timestamp: '2026-09-12T10:05:31Z', underlying_price: null }),
    ], [candle({ timestamp: '2026-09-12T10:00:00Z', close: 70_010 })])

    expect(points.map((point) => point.spot)).toEqual([70_010, null])
  })

  test('plots the factual candle series instead of discontinuous per-print venue quotes', () => {
    const candles = [
      candle({ timestamp: '2026-09-12T10:00:00Z', close: 70_000 }),
      candle({ timestamp: '2026-09-12T10:05:00Z', close: 70_100 }),
      candle({ timestamp: '2026-09-12T10:10:00Z', close: 70_200 }),
    ]
    const points = buildTimeline([
      record({ timestamp: '2026-09-12T10:00:03Z', underlying_price: 90_000 }),
      record({ timestamp: '2026-09-12T10:10:03Z', underlying_price: 50_000 }),
    ], candles)

    expect(points.map((point) => point.spot)).toEqual([70_000, 70_200])
    expect(buildSpotSeries(points, candles)).toEqual([
      [Date.parse('2026-09-12T10:00:00Z'), 70_000],
      [Date.parse('2026-09-12T10:05:00Z'), 70_100],
      [Date.parse('2026-09-12T10:10:00Z'), 70_200],
    ])
  })

  test('carries missing reasons cumulatively across cumulative series points', () => {
    const points = buildTimeline([
      record({ timestamp: '2026-09-12T10:00:03Z', premium_usd: null, size: 1 }),
      record({ timestamp: '2026-09-12T10:00:40Z', option_type: 'PUT', side: 'BID', premium_usd: 25, size: 1 }),
    ], [])

    expect(points).toHaveLength(2)
    expect(points[0].partial).toBe(true)
    expect(points[0].missing).toBeGreaterThan(0)
    expect(points[0].reasons).toContain('premium_usd_unavailable')
    expect(points[1].partial).toBe(true)
    expect(points[1].missing).toBeGreaterThanOrEqual(points[0].missing)
    expect(points[1].reasons).toContain('premium_usd_unavailable')
  })

  test('uses signed premium and print size from observed fields only', () => {
    const points = buildTimeline([
      record({ timestamp: '2026-09-12T10:00:03Z', option_type: 'CALL', side: 'ASK', premium_usd: 100, size: 2, contract_multiplier: 100 }),
      record({ timestamp: '2026-09-12T10:00:10Z', option_type: 'PUT', side: 'BID', premium_usd: 50, size: 1 }),
      record({ timestamp: '2026-09-12T10:00:40Z', option_type: 'CALL', side: 'ASK', premium_usd: 25, size: -1 }),
    ], [])

    expect(points).toHaveLength(2)
    expect(points[0].calls).toBe(100)
    expect(points[0].puts).toBe(-50)
    expect(points[0].contracts).toBe(1)
    expect(points[0].bucket).toBe(1)
    expect(points[1].calls).toBe(125)
    expect(points[1].contracts).toBe(1)
    expect(points[1].missing).toBeGreaterThan(0)
    expect(points[1].reasons).toContain('print_size_unavailable')
  })

  test('requires measurable spot before applying moneyness filters', () => {
    const rows = [
      record({ strike: 69_000, option_type: 'CALL' }),
      record({ strike: 71_000, option_type: 'PUT' }),
    ]

    expect(filterMoneynessRows(rows, 'all', undefined, null)).toHaveLength(2)
    expect(filterMoneynessRows(rows, 'itm', undefined, null)).toEqual([])
    expect(filterMoneynessRows(rows, 'itm', undefined, 70_000).map((row) => row.option_type)).toEqual(['CALL', 'PUT'])
  })

  test('selects nearest expiry by exact expiry identity instead of fuzzy DTE equality', () => {
    const rows = [
      record({ instrument: 'BTC-A-C', expiry: '2026-09-20', dte: 2.00001 }),
      record({ instrument: 'BTC-B-P', expiry: '2026-09-21', dte: 2.00002, option_type: 'PUT' }),
      record({ instrument: 'BTC-A-P', expiry: '2026-09-20', dte: 2.5, option_type: 'PUT' }),
    ]

    const result = selectNearestExpiryRows(rows)

    expect(result.nearestExpiry).toBe('2026-09-20')
    expect(result.nearestScope.map((row) => row.instrument)).toEqual(['BTC-A-C', 'BTC-A-P'])
  })

  test('keeps exact zero expiry rows together even when their DTE values differ', () => {
    const rows = [
      record({ instrument: 'BTC-A-C', expiry: '2026-09-20', dte: 2.00001 }),
      record({ instrument: 'BTC-A-P', expiry: '2026-09-20', dte: 2.4, option_type: 'PUT' }),
      record({ instrument: 'BTC-B-C', expiry: '2026-09-21', dte: 2.00002 }),
    ]
    const result = selectNearestExpiryRows(rows)

    expect(result.zeroExpiry).toBe('2026-09-20')
    expect(filterExpiryRows(rows, 'zero', result.zeroExpiry).map((row) => row.instrument)).toEqual(['BTC-A-C', 'BTC-A-P'])
  })

  test('surfaces retained candle refresh failures without hiding valid flow snapshots', () => {
    const retained = candleStatus([candle({})], false, false, 'timeout')
    expect(retained).toEqual({ label: 'LAST AVAILABLE PRICE · UPDATE FAILED', tone: 'error' })
    expect(zeroDteStatus('BTC', { meta: { data_state: 'READY' }, trades: [record({})] }, false, false, null, retained)).toBe('SHOWING LAST AVAILABLE DATA · LAST AVAILABLE PRICE · UPDATE FAILED')
    expect(candleStatus([], false, false, 'timeout')).toEqual({ label: 'PRICE CANDLES UNAVAILABLE', tone: 'error' })
  })

  test('presents retained-history synchronization in customer language', () => {
    expect(zeroDteStatus('BTC', { meta: { data_state: 'PARTIAL', missing_reasons: ['complete_flow_snapshot_pending'] }, trades: Array(100) }, false, false, null, null)).toBe('LOADING EARLIER HISTORY · 100 PRINTS')
    expect(zeroDteStatus('BTC', { meta: { data_state: 'PARTIAL', missing_reasons: ['complete_flow_snapshot_refreshing'] }, trades: Array(20_000) }, false, false, null, null)).toBe('20,000 RECENT PRINTS · HISTORY UPDATING')
    expect(zeroDteStatus('BTC', { meta: { data_state: 'READY' }, trades: Array(20_000) }, false, true, null, null)).toBe('20,000 RECENT PRINTS · UPDATING')
  })
})
