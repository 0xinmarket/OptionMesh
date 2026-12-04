import { describe, expect, it } from 'vitest'
import contractDetailSource from './ContractDetail.tsx?raw'
import { contractBalanceParts, contractFlowBucket, contractOptionSide, contractOptionVolumeBucket, contractOptionVolumeStatus, contractStrikeVolumeBuckets, contractTooltipPlacement, contractUnderlyingPanelState, summarizeAverageFillUsd, summarizeContractMetric, summarizeLatestOpenInterest, validContractCandle } from './ContractDetail'

describe('ContractDetail data contract', () => {
  it('uses terminal resources and keeps the modal logo on the shared market treatment', () => {
    expect(contractDetailSource).toContain('candlesResource(ticker, \'1d\', 365)')
    expect(contractDetailSource).toContain('liveFlowResource(sessionId ?? \'\', ticker, 1, 5_000, rawVenues)')
    expect(contractDetailSource).toContain('optionVolumeHistoryResource(sessionId ?? \'\', ticker, 1, 5, rawVenues)')
    expect(contractDetailSource).toContain('volatilityChainResource(mode, sessionId ?? \'\', rawVenues, ticker)')
    expect(contractDetailSource).toContain('contractLookupContractPrintsResource(sessionId ?? \'\', contractPrintIdentity, rawVenues, 30)')
    expect(contractDetailSource).toContain('<TickerLogo symbol={ticker} treatment="market"')
    expect(contractDetailSource).toContain('useTerminalResource(dailyDescriptor')
    expect(contractDetailSource).toContain('useTerminalResource(optionVolumeDescriptor')
    expect(contractDetailSource).not.toContain('api.')
    expect(contractDetailSource).not.toContain('Promise.allSettled')
    expect(contractDetailSource).not.toContain('volumeHistory')
    expect(contractDetailSource).not.toContain('api.optionVolumeHistory')
    expect(contractDetailSource).not.toContain('row.price_usd ?? row.price')
    expect(contractDetailSource).not.toContain('row.bid_usd ?? row.bid')
    expect(contractDetailSource).not.toContain('row.ask_usd ?? row.ask')
    expect(contractDetailSource).not.toContain('leg_count ?? 1')
  })

  it('parses option types strictly instead of classifying unknowns as puts', () => {
    expect(contractOptionSide({ option_type: 'CALL' })).toBe('C')
    expect(contractOptionSide({ option_type: 'p' })).toBe('P')
    expect(contractOptionSide({ option_type: 'straddle' })).toBeNull()
    expect(contractOptionSide({})).toBeNull()
  })

  it('summarizes USD premiums and average fill without missing-to-zero fallbacks', () => {
    expect(summarizeContractMetric([], 'premium_usd', 'premium USD')).toMatchObject({ value: 0, state: 'KNOWN_EMPTY', total: 0 })
    expect(summarizeContractMetric([{ premium_usd: null }, { premium_usd: -10 }], 'premium_usd', 'premium USD')).toMatchObject({ value: null, state: 'UNAVAILABLE', missing: 2 })
    expect(summarizeContractMetric([{ premium_usd: 12 }, { premium_usd: null }], 'premium_usd', 'premium USD')).toMatchObject({ value: 12, state: 'PARTIAL', measured: 1, missing: 1 })
    expect(summarizeAverageFillUsd([{ price_usd: 10, size: 2 }, { price_usd: 20, size: 6 }])).toMatchObject({ value: 17.5, state: 'KNOWN' })
    expect(summarizeAverageFillUsd([{ price_usd: 10, size: 2 }, { price_usd: 50, size: null }])).toMatchObject({ value: 10, state: 'PARTIAL', missing: 1 })
    expect(summarizeAverageFillUsd([{ price_usd: 10, size: -1 }, { price: 20, size: 2 }])).toMatchObject({ value: null, state: 'UNAVAILABLE' })
    expect(summarizeAverageFillUsd([{ price_usd: 10, size: 0 }, { price_usd: 20, size: 2 }])).toMatchObject({ value: 20, state: 'PARTIAL', missing: 1 })
  })

  it('preserves absence vs observed zero for option buckets and balance denominators', () => {
    expect(contractFlowBucket([{ option_type: 'CALL', size: null, premium_usd: null }, { option_type: 'PUT', size: 0, premium_usd: 0, side: 'ASK' }])).toMatchObject({ call: null, put: 0, premium: 0, missing: 2 })
    expect(contractFlowBucket([{ option_type: 'straddle', size: 5, premium_usd: 12, side: '' }])).toMatchObject({ call: null, put: null, premium: null, missing: 2 })
    expect(contractFlowBucket([{ option_type: 'CALL', size: 2, premium_usd: 12, side: 'MID' }])).toMatchObject({ call: 2, put: null, premium: 0, missing: 0 })
    expect(contractBalanceParts({ bid_volume: 10, ask_volume: 10 })).toMatchObject({ state: 'PARTIAL' })
    expect(contractBalanceParts({ bid_volume: 10, ask_volume: 10, neutral_volume: 10 })).toMatchObject({ state: 'KNOWN', bidPct: 33, askPct: 33 })
  })

  it('classifies underlying option-volume panel states without silent empty charts', () => {
    expect(contractOptionVolumeBucket({
      timestamp: '2026-09-12T00:00:00Z',
      call_volume: 2,
      call_volume_missing: 1,
      call_volume_reason: 'one unknown type',
      put_volume: null,
      put_volume_missing: 2,
      put_volume_reason: 'no assignable put volume',
      net_premium_usd: -5,
      net_premium_usd_missing: 1,
      net_premium_usd_reason: 'one side missing',
      prints: 3,
    })).toMatchObject({ call: 2, put: null, premium: -5, missing: 4, reason: expect.stringContaining('one unknown type') })
    expect(contractUnderlyingPanelState('OPTIONS VOL', [null])).toMatchObject({ state: 'NO_BUCKETS' })
    expect(contractUnderlyingPanelState('OPTIONS VOL', [{ call: null, put: null, premium: 0, missing: 2 }])).toMatchObject({ state: 'UNAVAILABLE' })
    expect(contractUnderlyingPanelState('OPTIONS VOL', [{ call: 0, put: 0, premium: 0, missing: 0 }])).toMatchObject({ state: 'KNOWN_ZERO' })
    expect(contractUnderlyingPanelState('OPTIONS VOL', [{ call: 1, put: 0, premium: 0, missing: 0 }])).toMatchObject({ state: 'KNOWN' })
    expect(contractUnderlyingPanelState('NET PREM', [{ call: 1, put: 1, premium: null, missing: 1 }])).toMatchObject({ state: 'UNAVAILABLE' })
    expect(contractUnderlyingPanelState('NET PREM', [{ call: 1, put: 1, premium: 0, missing: 0 }])).toMatchObject({ state: 'KNOWN_ZERO' })
    expect(contractUnderlyingPanelState('NET PREM', [{ call: 1, put: 1, premium: -5, missing: 0 }])).toMatchObject({ state: 'KNOWN' })
  })

  it('labels option-volume resource state from canonical meta only for consuming views', () => {
    const partial = {
      symbol: 'BTC',
      scope: 'RAW',
      venues: ['deribit'],
      updated_at: '2026-09-12T00:00:00Z',
      interval_minutes: 5,
      records: [{ timestamp: '2026-09-12T00:00:00Z', call_volume: 1, put_volume: 0, net_premium_usd: 0, prints: 1 }],
      meta: {
        schema_version: 2 as const,
        data_state: 'PARTIAL' as const,
        observed_at: '2026-09-12T00:00:00Z',
        generated_at: '2026-09-12T00:00:01Z',
        freshness_ms: 1000,
        generation: null,
        scope: 'RAW',
        completeness: { complete: false, received: 1, expected: null, ratio: null, scope: 'option_volume_history' },
        sources: { requested: ['deribit'], succeeded: ['deribit'], failed: [] },
        missing_reasons: ['incomplete_collection'],
      },
    }
    expect(contractOptionVolumeStatus('OPTIONS VOL', partial)).toBe('LIMITED DATA OPTION VOLUME HISTORY · Some market data is not available yet.')
    expect(contractOptionVolumeStatus('AVG VOL', { ...partial, meta: { ...partial.meta, data_state: 'STALE' } }, { refreshing: true })).toBe('UPDATING LAST AVAILABLE DATA OPTION VOLUME HISTORY · Some market data is not available yet.')
    expect(contractOptionVolumeStatus('NET PREM', partial, { error: new Error('boom') })).toBe('LAST AVAILABLE LIMITED DATA OPTION VOLUME HISTORY · UPDATE FAILED · Some market data is not available yet.')
    expect(contractOptionVolumeStatus('STOCK', partial)).toBeNull()
    expect(contractOptionVolumeStatus('STRIKES', partial)).toBeNull()
    expect(contractDetailSource).toContain('metric fields missing')
  })

  it('builds strike buckets with strict option types and unavailable volumes', () => {
    expect(contractStrikeVolumeBuckets([
      { strike: 100, option_type: 'CALL', volume_24h: 12 },
      { strike: 100, option_type: 'PUT', volume_24h: null },
      { strike: 100, option_type: 'straddle', volume_24h: 99 },
      { strike: 110, option_type: 'PUT', volume_24h: -1 },
    ])).toEqual([
      { strike: 100, call: 12, put: null, missing: 1 },
      { strike: 110, call: null, put: null, missing: 1 },
    ])
  })

  it('deduplicates open interest by latest venue+economic contract snapshot', () => {
    const rows = [
      { exchange: 'DERIBIT', instrument: 'BTC-30SEP26-100000-C', timestamp: '2026-09-10T10:00:00Z', open_interest: 100 },
      { exchange: 'DERIBIT', instrument: 'BTC-30SEP26-100000-C', timestamp: '2026-09-10T10:05:00Z', open_interest: 105 },
      { exchange: 'OKX', instrument: 'BTC-30SEP26-100000-C', timestamp: '2026-09-10T10:03:00Z', open_interest: 7 },
      { exchange: 'DERIBIT', instrument: 'BTC-30SEP26-100000-C', timestamp: 'bad', open_interest: 999 },
    ]
    expect(summarizeLatestOpenInterest(rows)).toMatchObject({ value: 112, state: 'PARTIAL', measured: 2, missing: 1 })
  })

  it('rejects invalid candles and clamps chart tooltips inside the panel', () => {
    const candle = { timestamp: '2026-09-12T00:00:00Z', open: 100, high: 105, low: 95, close: 102, volume: 12 }
    expect(validContractCandle(candle)).toEqual(candle)
    expect(validContractCandle({ ...candle, open: 0 })).toBeNull()
    expect(validContractCandle({ ...candle, high: 90 })).toBeNull()
    expect(validContractCandle({ ...candle, low: 103 })).toBeNull()
    expect(validContractCandle({ ...candle, volume: -1 })).toBeNull()
    expect(contractTooltipPlacement(-40, 999)).toEqual({ left: 18, top: 82 })
    expect(contractTooltipPlacement(999, -40)).toEqual({ left: 82, top: 18 })
    expect(contractDetailSource).toContain('className="contract-strike-hit"')
    expect(contractDetailSource).toContain('tabIndex={0}')
    expect(contractDetailSource).toContain('aria-pressed={stockRange === label}')
    expect(contractDetailSource).toContain('contract-stock-implied-focus')
  })
})
