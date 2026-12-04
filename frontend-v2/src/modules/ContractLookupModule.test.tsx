import { afterEach, describe, expect, test, vi } from 'vitest'
import { api, type LiveFlowSnapshot } from '../lib/api'
import { contractLookupContractPrintsResource, type ContractPrintIdentity } from '../lib/marketResources'
import { contractLookupChartPrints, contractLookupChartState, contractLookupExecutionBuckets, contractLookupIdentity, contractLookupMatches, contractLookupRangeRecords, observedDefaultContract } from './ContractLookupModule'

afterEach(() => {
  vi.restoreAllMocks()
})

const btcCall: ContractPrintIdentity = {
  symbol: 'BTC',
  expiry: '2026-09-25',
  strike: 100000,
  optionType: 'C',
}

describe('Contract Look-Up exact print history', () => {
  test('uses contract-print-history identity instead of the truncated general flow for the contract chart', async () => {
    const payload: LiveFlowSnapshot = {
      symbol: 'BTC',
      scope: 'EXACT CONTRACT',
      venues: ['deribit'],
      updated_at: '2026-08-28T10:00:00Z',
      trades: [
        { underlying: 'BTC', instrument: 'BTC-2026-09-25-100000-C', expiry: '2026-09-25', strike: 100000, option_type: 'C', timestamp: '2026-08-28T09:00:00Z', size: 2, price_usd: 1200 },
        { underlying: 'BTC', instrument: 'BTC-2026-09-25-100000-C', expiry: '2026-09-25', strike: 100000, option_type: 'C', timestamp: '2026-08-28T09:05:00Z', size: 3, price_usd: 1210 },
      ],
    }
    const contractHistory = vi.spyOn(api, 'contractPrintHistory').mockResolvedValue(payload)
    const generalFlow = vi.spyOn(api, 'liveFlow')
    const signal = new AbortController().signal

    const descriptor = contractLookupContractPrintsResource('session-1', btcCall, ['deribit'])
    const response = await descriptor.fetch(signal)

    expect(response.trades).toHaveLength(2)
    expect(contractLookupChartPrints(response.trades, btcCall)).toHaveLength(2)
    expect(contractHistory).toHaveBeenCalledWith('session-1', 'BTC', '2026-09-25', 100000, 'C', 30, ['deribit'], signal)
    expect(generalFlow).not.toHaveBeenCalled()
  })

  test('derives API identity from economic contract fields', () => {
    expect(contractLookupIdentity({
      underlying: 'btc-usdt',
      instrument: 'BTC-2026-09-25-100000-C',
      expiry: '2026-09-25',
      strike: '100000',
      option_type: 'CALL',
    }, 'ETH')).toEqual(btcCall)
    expect(contractLookupIdentity({
      underlying: 'HYPE', expiry: '24SEP26', strike: 80, option_type: 'C',
    }, 'BTC')?.expiry).toBe('2026-09-24')
  })

  test('does not reuse the previous contract series after the selected economic identity changes', () => {
    const nextContract: ContractPrintIdentity = {
      symbol: 'BTC',
      expiry: '2026-12-25',
      strike: 120000,
      optionType: 'C',
    }
    const previousTrades = [
      { underlying: 'BTC', expiry: '2026-09-25', strike: 100000, option_type: 'C', timestamp: '2026-08-28T09:00:00Z', size: 2, price_usd: 1200 },
      { underlying: 'BTC', expiry: '2026-09-25', strike: 100000, option_type: 'C', timestamp: '2026-08-28T09:05:00Z', size: 3, price_usd: 1210 },
    ]

    expect(contractLookupChartPrints(previousTrades, nextContract)).toEqual([])
    expect(contractLookupContractPrintsResource('session-1', btcCall, []).key)
      .not.toBe(contractLookupContractPrintsResource('session-1', nextContract, []).key)
  })

  test('searches the full catalogue by underlying and venue without collapsing identical names', () => {
    const contracts = [
      { exchange: 'aevo', underlying: 'HYPE', instrument: 'HYPE-25SEP26-50-C', strike: 50 },
      { exchange: 'bybit', underlying: 'HYPE', instrument: 'HYPE-25SEP26-50-C', strike: 50 },
      { exchange: 'okx', underlying: 'BTC', instrument: 'BTC-25SEP26-100000-C', strike: 100000 },
    ]

    expect(contractLookupMatches(contracts, 'HYPE')).toHaveLength(2)
    expect(contractLookupMatches(contracts, 'BYBIT')).toEqual([contracts[1]])
    expect(contractLookupMatches(contracts, 'HYPE BYBIT')).toEqual([contracts[1]])
  })

  test('filters chart ranges by timestamp instead of array position and sorts oldest first', () => {
    const now = Date.parse('2026-09-23T12:00:00Z')
    const records = [
      { timestamp: '2026-09-23T11:00:00Z', value: 3 },
      { timestamp: '2026-09-21T12:00:00Z', value: 1 },
      { timestamp: '2026-09-22T13:00:00Z', value: 2 },
    ]

    expect(contractLookupRangeRecords(records, '1D', (row) => row.timestamp, now).map((row) => row.value)).toEqual([2, 3])
    expect(contractLookupRangeRecords(records, '7D', (row) => row.timestamp, now).map((row) => row.value)).toEqual([1, 2, 3])
  })

  test('buckets executions by visible range without losing side volume', () => {
    const rows = [
      { timestamp: '2026-09-23T10:01:00Z', side: 'ASK', size: 2, price_usd: 100 },
      { timestamp: '2026-09-23T10:04:00Z', side: 'BUY', size: 3, price_usd: 110 },
      { timestamp: '2026-09-23T10:06:00Z', side: 'BID', size: 4, price_usd: 90 },
    ]
    const buckets = contractLookupExecutionBuckets(rows, '1D')
    expect(buckets).toHaveLength(2)
    expect(buckets[0][1]).toMatchObject({ ask: 5, bid: 0, fillTotal: 210, fillCount: 2 })
    expect(buckets[1][1]).toMatchObject({ ask: 0, bid: 4, fillTotal: 90, fillCount: 1 })
  })

  test('prefers the most recently observed listed contract for the initial chart', () => {
    const contracts = [
      { underlying: 'BTC', instrument: 'BTC-OLD-C', expiry: '2026-09-25', strike: 100000, option_type: 'C', volume_24h: 5000 },
      { underlying: 'BTC', instrument: 'BTC-LIVE-P', expiry: '2026-10-30', strike: 90000, option_type: 'P', volume_24h: 5 },
    ]
    const prints = [
      { underlying: 'BTC', instrument: 'BTC-LIVE-P', expiry: '2026-10-30', strike: 90000, option_type: 'P', timestamp: '2026-09-09T08:00:00Z' },
    ]

    expect(observedDefaultContract(contracts, prints, 'BTC')).toBe(contracts[1])
  })

  test('classifies contract chart states without treating loading as an empty market', () => {
    expect(contractLookupChartState('contract', { valueAvailable: false, loading: true, error: null, pointCount: 0 })).toBe('syncing')
    expect(contractLookupChartState('contract', { valueAvailable: false, loading: false, error: 'timeout', pointCount: 0 })).toBe('error')
    expect(contractLookupChartState('contract', { valueAvailable: true, loading: false, error: null, pointCount: 0 })).toBe('empty')
    expect(contractLookupChartState('contract', { valueAvailable: true, loading: false, error: null, pointCount: 1 })).toBe('single')
    expect(contractLookupChartState('contract', { valueAvailable: true, loading: false, error: null, pointCount: 2 })).toBe('chart')
    expect(contractLookupChartState('contract', { valueAvailable: true, loading: true, error: null, pointCount: 2 })).toBe('chart')
  })

  test('classifies underlying candle states without inventing history', () => {
    expect(contractLookupChartState('underlying', { valueAvailable: false, loading: true, error: null, pointCount: 0 })).toBe('syncing')
    expect(contractLookupChartState('underlying', { valueAvailable: false, loading: false, error: 'candles failed', pointCount: 0 })).toBe('error')
    expect(contractLookupChartState('underlying', { valueAvailable: true, loading: false, error: null, pointCount: 0 })).toBe('empty')
    expect(contractLookupChartState('underlying', { valueAvailable: true, loading: true, error: null, pointCount: 1 })).toBe('chart')
  })
})
