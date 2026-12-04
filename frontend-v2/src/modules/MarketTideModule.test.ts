import { describe, expect, it } from 'vitest'
import type { ChainRecord, OptionVolumeBucket } from '../lib/api'
import marketTideSource from './MarketTideModule.tsx?raw'
import { marketTideCandleState, marketTideChainBalance, marketTideMoney, marketTideOptionSide, marketTideStateLabel, marketTideStrikeTicks, marketTideTimeline } from './MarketTideModule'

describe('MarketTideModule factual contracts', () => {
  it('uses complete bucketed history and scoped terminal resources without a raw-print page cap', () => {
    expect(marketTideSource).toContain("mode === 'RAW' ? selectedRawVenues : []")
    expect(marketTideSource).toContain('optionVolumeHistoryResource(sessionId, symbol, range, 5, scopedVenues)')
    expect(marketTideSource).toContain("candlesResource(symbol, '5m', range === 1 ? 500 : 2_500)")
    expect(marketTideSource).toContain('volatilityChainResource(mode, sessionId, selectedRawVenues, symbol)')
    expect(marketTideSource).toContain('useTerminalResource(historyDescriptor)')
    expect(marketTideSource).toContain('useTerminalResource(candleDescriptor)')
    expect(marketTideSource).toContain('useTerminalResource(chainDescriptor)')
    expect(marketTideSource).toContain("history?.window?.complete ? 'READY'")
    expect(marketTideSource).toContain('window.setInterval(() => { void historyResource.refresh() }, 3_000)')
    expect(marketTideSource).not.toContain('api.chain(')
    expect(marketTideSource).not.toContain('marketTideWorkspaceResource')
    expect(marketTideSource).not.toContain('function TideTimeline(')
  })

  it('parses only explicit call and put types', () => {
    expect(marketTideOptionSide({ option_type: 'C' })).toBe('call')
    expect(marketTideOptionSide({ option_type: 'CALL' })).toBe('call')
    expect(marketTideOptionSide({ option_type: 'P' })).toBe('put')
    expect(marketTideOptionSide({ option_type: 'PUT' })).toBe('put')
    expect(marketTideOptionSide({ option_type: '' })).toBeNull()
    expect(marketTideOptionSide({ option_type: 'future' })).toBeNull()
    expect(marketTideOptionSide({})).toBeNull()
  })

  it('builds the full-period timeline from factual five-minute buckets', () => {
    const buckets: OptionVolumeBucket[] = [
      { timestamp: '2026-09-11T08:00:00Z', call_volume: 2, put_volume: 3, net_premium_usd: 100, call_net_premium_usd: 100, put_net_premium_usd: 0, call_net_premium_usd_measured: 1, put_net_premium_usd_measured: 0, call_volume_measured: 1, put_volume_measured: 1, prints: 2, underlying_price: 2000 },
      { timestamp: '2026-09-11T08:05:00Z', call_volume: null, put_volume: 4, net_premium_usd: -50, call_net_premium_usd: null, put_net_premium_usd: -50, call_net_premium_usd_missing: 1, call_volume_missing: 1, put_net_premium_usd_measured: 1, put_volume_measured: 1, prints: 2, underlying_price: 2020 },
      { timestamp: 'invalid', call_volume: 999, put_volume: 999, net_premium_usd: 1998, call_net_premium_usd: 999, put_net_premium_usd: 999, prints: 2 },
    ]
    const points = marketTideTimeline(buckets, [
      { timestamp: '2026-09-11T08:00:00Z', open: 1, high: 1, low: 1, close: 2100, volume: 1 },
      { timestamp: '2026-09-11T08:15:00Z', open: 1, high: 1, low: 1, close: 2400, volume: 1 },
    ])

    expect(points).toHaveLength(2)
    expect(points[0]).toMatchObject({ call: 100, put: null, net: 100, volume: 5, bucketVolume: 5, spot: 2100 })
    expect(points[1]).toMatchObject({ call: 100, put: -50, net: 50, volume: 9, bucketVolume: 4, spot: 2020 })
    expect(points[1].missing).toBeGreaterThan(points[0].missing)
    expect(points.some((point) => point.spot === 2400)).toBe(false)
  })

  it('renders the shared raw venue selector and never permits an empty selection', () => {
    expect(marketTideSource).toContain('aria-label="Market Tide raw sources"')
    expect(marketTideSource).toContain('aria-pressed={selectedRawVenues.includes(venue)}')
    expect(marketTideSource).toContain('onRawVenuesChange(next.length ? next : [venue])')
  })

  it('aggregates chain balance only from homogeneous underlying units and counts unknown option types as missing', () => {
    const rows = [
      { option_type: 'C', volume_underlying: 10, volume_24h: 999, open_interest_underlying: 20, open_interest: 999 },
      { option_type: 'P', volume_underlying: 0, open_interest_underlying: 5 },
      { option_type: 'future', volume_underlying: 0, open_interest_underlying: 0 },
      { option_type: 'CALL', volume_24h: 7, open_interest: 8 },
    ] as ChainRecord[]

    expect(marketTideChainBalance(rows, 'volume')).toMatchObject({ call: 10, put: 0, missing: 2 })
    expect(marketTideChainBalance(rows, 'oi')).toMatchObject({ call: 20, put: 5, missing: 2 })
  })

  it('labels retained refresh failures and does not present them as READY', () => {
    expect(marketTideStateLabel('READY', false, false, 'timeout', true)).toBe('LAST AVAILABLE · UPDATE FAILED')
    expect(marketTideStateLabel('PARTIAL', false, false, 'timeout', true)).toBe('LAST AVAILABLE · UPDATE FAILED')
    expect(marketTideStateLabel('READY', true, false, null, false)).toBe('UPDATING')
  })

  it('distinguishes empty candles from ready candles and retained refresh failures', () => {
    expect(marketTideCandleState(false, false, null, true, 0)).toBe('NO DATA')
    expect(marketTideCandleState(false, false, null, true, 3)).toBe('LIVE')
    expect(marketTideCandleState(false, false, 'timeout', true, 3)).toBe('LAST AVAILABLE · UPDATE FAILED')
    expect(marketTideCandleState(true, false, null, false, 0)).toBe('UPDATING')
    expect(marketTideCandleState(false, false, 'timeout', false, 0)).toBe('TEMPORARILY UNAVAILABLE')
  })

  it('treats rejected candle payloads as explicit candle errors instead of synchronizing forever', () => {
    expect(marketTideSource).toContain('const candleValidationError = candle && !candleAccepted')
    expect(marketTideSource).toContain('?? candleValidationError')
    expect(marketTideSource).toContain('candleResource.error ?? candleValidationError')
  })

  it('formats negative USD values with the sign before the currency symbol', () => {
    expect(marketTideMoney(100)).toBe('$100')
    expect(marketTideMoney(-100)).toBe('-$100')
  })

  it('keeps null states visible in source rather than fabricating zero fills', () => {
    expect(marketTideSource).toContain('emptyLabel={emptyTimelineLabel}')
    expect(marketTideSource).toContain('tide-visx-hitbox')
    expect(marketTideSource).toContain('role="slider"')
    expect(marketTideSource).toContain('Home')
    expect(marketTideSource).toContain('LIMITED DATA')
    expect(marketTideSource).toContain('LIMITED CHAIN DATA')
    expect(marketTideSource).toContain('factually zero underlying volume')
    expect(marketTideSource).toContain('CUMULATIVE PRINT SIZE')
    expect(marketTideSource).toContain('fields unavailable')
    expect(marketTideSource).toContain('defined={(point) => point.spot != null}')
    expect(marketTideSource).not.toContain('premium_usd ?? trade.premium')
    expect(marketTideSource).not.toContain('volume_underlying ?? row.volume_24h')
    expect(marketTideSource).not.toContain('Math.max(1, callVol + putVol)')
  })

  it('zooms the visible strike categories and keeps cumulative print size green', () => {
    expect(marketTideSource).toContain('bindHighchartsAxisNavigation(chart, chart.xAxis)')
    expect(marketTideSource).toContain('zooming: { type: undefined, mouseWheel: false }')
    expect(marketTideSource).toContain('bindHighchartsYAxisScaling(chart, chart.xAxis, false)')
    expect(marketTideSource).toContain('class="om-spot-axis-tag"')
    expect(marketTideSource).toContain('width={currentSpotLabelWidth}')
    expect(marketTideSource).not.toContain('width={margin.left - 6}')
    const ticks = marketTideStrikeTicks(-20, 140, 100, 50)
    expect(ticks).toContain(50)
    expect(ticks.length).toBeLessThanOrEqual(13)
    expect(ticks.every((tick) => tick >= 0 && tick < 100)).toBe(true)
    expect(marketTideSource).toContain('curve={curveStepAfter} fill={signalColors.call}')
    expect(marketTideSource).toContain('curve={curveStepAfter} stroke={signalColors.call}')
  })
})
