import { afterEach, describe, expect, test, vi } from 'vitest'
import { api } from './api'
import marketResourcesSource from './marketResources.ts?raw'
import {
  catalogResource,
  contractLookupContextResource,
  candlesResource,
  exposureTableResource,
  intervalFlowResource,
  liveFlowResource,
  marketChainResource,
  odteFlowResource,
  optionVolumeHistoryResource,
  volatilityChainResource,
  volatilityDisplayResource,
  volatilityIndexResource,
  venueExposureProfileResource,
  venueExposureSummaryResource,
} from './marketResources'
import { loadResource, resetTerminalStoreForTests } from './terminalStore'

afterEach(() => { vi.restoreAllMocks(); resetTerminalStoreForTests() })

describe('market resource identity', () => {
  test('keeps observed same-scope prints during syncing, but accepts confirmed emptiness', async () => {
    const ready = { symbol: 'ALL', scope: 'RAW', venues: ['bybit'], trades: [{ instrument: 'OBSERVED' }], updated_at: '2026-10-18T12:00:00Z' }
    const syncing = { ...ready, updated_at: '2026-10-18T13:00:00Z', trades: [], window: { complete: false }, meta: { data_state: 'PARTIAL' } }
    vi.spyOn(api, 'liveFlow').mockResolvedValueOnce(ready as never).mockResolvedValueOnce(syncing as never).mockResolvedValueOnce(syncing as never).mockResolvedValueOnce({ ...syncing, window: { complete: true }, meta: { data_state: 'NO_DATA' } } as never)
    const resource = liveFlowResource('test', 'ALL', 1, 300, ['bybit'])
    await loadResource(resource)
    const retained = await loadResource(resource, { force: true })
    expect(retained.trades).toEqual(ready.trades)
    expect(retained.updated_at).toBe(ready.updated_at)
    expect((await loadResource(liveFlowResource('test', 'ALL', 1, 300, ['deribit']), { force: true })).trades).toEqual([])
    expect((await loadResource(resource, { force: true })).trades).toEqual([])
  })
  test('isolates OI ticker summaries from contracts and retains them during transient rebuild', async () => {
    const ready = { symbol: 'ALL', scope: 'RAW', records: [], ticker_summaries: [{ underlying: 'BTC' }], updated_at: '2026-10-06T00:00:00Z', state: 'LIVE' }
    const fetch = vi.spyOn(api, 'marketChain').mockResolvedValueOnce(ready as never).mockResolvedValueOnce({ ...ready, ticker_summaries: [], state: 'SYNCHRONIZING' } as never)
    const summary = marketChainResource('RAW', 'test', ['okx'], 'OI', true)
    expect(summary.key).not.toBe(marketChainResource('RAW', 'test', ['okx'], 'OI').key)
    await loadResource(summary, { force: true })
    expect((await loadResource(summary, { force: true })).ticker_summaries).toEqual(ready.ticker_summaries)
    expect(fetch).toHaveBeenCalledWith('RAW', 'test', ['okx'], 'OI', expect.any(AbortSignal), true)
  })
  test('retains only same-scope market records during a cold rebuild, not confirmed absence', async () => {
    const ready = { symbol: 'ALL', scope: 'RAW', venues: ['okx'], records: [{ instrument: 'factual' }], updated_at: '2026-10-02T00:00:00Z', state: 'LIVE' }
    const pending = { ...ready, venues: [], records: [], updated_at: '', state: 'SYNCHRONIZING', updating: true }
    vi.spyOn(api, 'marketChain').mockResolvedValueOnce(ready as never).mockResolvedValueOnce(pending as never).mockResolvedValueOnce({ ...pending, state: 'UNAVAILABLE', updating: false } as never).mockResolvedValueOnce(pending as never)
    const resource = marketChainResource('RAW', 'test', ['okx'], 'OI')
    await loadResource(resource, { force: true })
    const retained = await loadResource(resource, { force: true })
    expect(retained.records).toEqual(ready.records)
    expect(retained.updated_at).toBe(ready.updated_at)
    expect(retained.updating).toBe(true)
    expect((await loadResource(resource, { force: true })).records).toEqual([])
    const otherScope = marketChainResource('RAW', 'test', ['bybit'], 'OI')
    expect((await loadResource(otherScope, { force: true })).records).toEqual([])
    expect(resource.key).not.toBe(otherScope.key)
  })
  test('retains a transient empty volatility response, accepts confirmed no data and isolates scopes', async () => {
    const ready = { symbol: 'BTC', scope: 'RAW', venues: ['OKX'], records: [{ strike: 100 }], updated_at: '2026-09-30T00:00:00Z', state: 'LIVE' }
    const fetch = vi.spyOn(api, 'volatilityChain').mockResolvedValueOnce(ready as never).mockResolvedValueOnce({ ...ready, state: 'SYNCHRONIZING', records: [] } as never).mockResolvedValueOnce({ ...ready, state: 'UNAVAILABLE', records: [] } as never)
    const resource = volatilityDisplayResource('RAW', 'test', ['OKX'], 'BTC')
    await loadResource(resource, { force: true })
    expect((await loadResource(resource, { force: true })).records).toEqual(ready.records)
    expect((await loadResource(resource, { force: true })).records).toEqual([])
    expect(fetch).toHaveBeenCalledWith('BTC', 'RAW', 'test', ['OKX'], expect.any(AbortSignal), false, 30, 'recorded')
    expect(resource.key).not.toBe(volatilityDisplayResource('RAW', 'test', ['DERIBIT'], 'BTC').key)
    expect(resource.key).not.toBe(volatilityDisplayResource('RAW', 'test', ['OKX'], 'ETH').key)
    expect(resource.key).not.toBe(volatilityDisplayResource('RAW', 'test', ['OKX'], 'BTC', true).key)
    expect(resource.key).not.toBe(volatilityDisplayResource('RAW', 'test', ['OKX'], 'BTC', false, 365).key)
    expect(volatilityDisplayResource('RAW', 'test', ['OKX'], 'BTC', true).persist).toBe(false)
  })
  test('isolates volatility reconstruction and does not persist research history', async () => {
    const recorded = volatilityDisplayResource('RAW', 'test', ['OKX'], 'BTC')
    const reconstructed = volatilityDisplayResource('RAW', 'test', ['OKX'], 'BTC', false, 30, 'okx_reconstructed')
    expect(recorded.key).not.toBe(reconstructed.key)
    expect(reconstructed.persist).toBe(false)
    const fetch = vi.spyOn(api, 'volatilityChain').mockResolvedValue({ volatility_history_source: 'recorded' } as never)
    await expect(reconstructed.fetch(new AbortController().signal)).rejects.toThrow('different history source')
    expect(fetch).toHaveBeenCalledWith('BTC', 'RAW', 'test', ['OKX'], expect.any(AbortSignal), false, 30, 'okx_reconstructed')
  })
  test('isolates Delta and accepts a historical publication without changing the market clock', async () => {
    const resource = volatilityDisplayResource('RAW', 'test', ['DELTA'], 'BTC', false, 30, 'delta_mark')
    expect(resource.key).not.toBe(volatilityDisplayResource('RAW', 'test', ['DELTA'], 'BTC', false, 30, 'okx_reconstructed').key)
    expect(resource.persist).toBe(false)
    const first = { symbol: 'BTC', records: [{ strike: 100 }], generation_id: 'current', updated_at: '2026-10-01T12:00:00Z', volatility_history_source: 'delta_mark', volatility_history: { published_at: '2026-10-01T10:00:00Z', series: { iv_atm: [1] } } }
    const next = { ...first, records: [{ strike: 99 }], generation_id: 'older', updated_at: '2026-10-01T11:00:00Z', volatility_history: { published_at: '2026-10-01T13:00:00Z', series: { iv_atm: [1, 2] } } }
    vi.spyOn(api, 'volatilityChain').mockResolvedValueOnce(first as never).mockResolvedValueOnce(next as never).mockResolvedValueOnce(first as never)
    await loadResource(resource, { force: true })
    const updated = await loadResource(resource, { force: true })
    expect(updated.generation_id).toBe('current')
    expect(updated.updated_at).toBe(first.updated_at)
    expect(updated.volatility_history).toEqual(next.volatility_history)
    expect((await loadResource(resource, { force: true })).volatility_history).toEqual(next.volatility_history)
  })
  test('isolates VI history scopes and never persists research archive responses', async () => {
    const fetch = vi.spyOn(api, 'volatilityIndex').mockResolvedValue({ history_scope: 'okx_reconstructed' } as never)
    const signal = new AbortController().signal
    const recorded = volatilityIndexResource('RAW', 'test', ['OKX'], 'BTC', 30)
    const archive = volatilityIndexResource('RAW', 'test', ['OKX'], 'BTC', 30, 'okx_reconstructed')
    const aggregated = volatilityIndexResource('AGGREGATED', 'test', ['DERIBIT'], 'BTC', 30, 'okx_reconstructed')
    expect(recorded.key).not.toBe(archive.key)
    expect(archive.persist).toBe(false)
    await archive.fetch(signal)
    await aggregated.fetch(signal)
    expect(fetch).toHaveBeenNthCalledWith(1, 'BTC', 30, 'RAW', 'test', ['OKX'], signal, 'okx_reconstructed', undefined)
    expect(fetch).toHaveBeenNthCalledWith(2, 'BTC', 30, 'AGGREGATED', 'test', undefined, signal, 'okx_reconstructed', undefined)
    fetch.mockResolvedValue({ history_scope: 'recorded' } as never)
    await expect(archive.fetch(signal)).rejects.toThrow('different history scope')
  })
  test('does not fragment public persisted cache keys by transport session', () => {
    const sessions = ['session-a', 'session-b'] as const
    const keysFor = (sessionId: string) => [
      catalogResource(sessionId).key,
      marketChainResource('AGGREGATED', sessionId, [], 'OI').key,
      contractLookupContextResource(sessionId, 'BTC', ['DERIBIT']).key,
      optionVolumeHistoryResource(sessionId, 'BTC', 1, 5, ['OKX', 'DERIBIT']).key,
      exposureTableResource('RAW', sessionId, ['DERIBIT'], 'BTC', { greek: 'gamma', dteMin: 0, dteMax: 30 }).key,
      volatilityIndexResource('AGGREGATED', sessionId, [], 'BTC', 30).key,
    ]

    expect(keysFor(sessions[0])).toEqual(keysFor(sessions[1]))
    expect(keysFor(sessions[0]).every((key) => key.startsWith('market-v2::'))).toBe(true)
  })

  test('invalidates pre-fix persisted OI snapshots without invalidating screener data', () => {
    expect(marketChainResource('AGGREGATED', 'session-a', [], 'OI').key).toContain('oi-history-v15-side-totals')
    const screenerKey = marketChainResource('AGGREGATED', 'session-a', [], 'SCREENER').key
    expect(screenerKey).not.toContain('oi-history-v15-side-totals')
    expect(screenerKey).toContain('screener-source-v3')
    expect(marketChainResource('AGGREGATED', 'session-a', [], 'SCREENER').staleMs).toBe(30 * 60_000)
    expect(marketChainResource('AGGREGATED', 'session-a', [], 'OI').staleMs).toBe(2 * 60_000)
  })

  test('gives each RAW OI venue selection its own request and cache key', async () => {
    const fetch = vi.spyOn(api, 'marketChain').mockResolvedValue({} as Awaited<ReturnType<typeof api.marketChain>>)
    const all = marketChainResource('RAW', 'session-a', [], 'OI')
    const selected = marketChainResource('RAW', 'session-a', ['deribit', 'bybit'], 'OI')
    expect(all.key).not.toBe(selected.key)
    await selected.fetch(new AbortController().signal)
    expect(fetch).toHaveBeenCalledWith('RAW', 'session-a', ['deribit', 'bybit'], 'OI', expect.any(AbortSignal), false)
  })

  test('keys option volume history by factual scope and sorted venues', () => {
    const base = optionVolumeHistoryResource('session-a', 'btc', 1, 5, ['OKX', 'DERIBIT'])
    const sameMarket = optionVolumeHistoryResource('session-b', 'BTC', 1, 5, ['DERIBIT', 'OKX'])
    const differentDays = optionVolumeHistoryResource('session-a', 'BTC', 7, 5, ['DERIBIT', 'OKX'])
    const differentInterval = optionVolumeHistoryResource('session-a', 'BTC', 1, 15, ['DERIBIT', 'OKX'])
    const differentTicker = optionVolumeHistoryResource('session-a', 'ETH', 1, 5, ['DERIBIT', 'OKX'])

    expect(base.key).toEqual(sameMarket.key)
    expect(base.key).toContain('option-volume-history')
    expect(base.key).toContain('BTC')
    expect(base.key).toContain('DERIBIT|OKX')
    expect(base.key).not.toContain('session-a')
    expect(new Set([base.key, differentDays.key, differentInterval.key, differentTicker.key]).size).toBe(4)
    expect(base.persist).toBe(true)
  })

  test('does not replace a complete retained window with a partial refresh', async () => {
    const complete = { window: { complete: true }, records: [{ timestamp: '2026-09-23T00:00:00Z' }] }
    const partial = { window: { complete: false }, records: [] }
    vi.spyOn(api, 'optionVolumeHistory').mockResolvedValueOnce(complete as never).mockResolvedValueOnce(partial as never)
    const descriptor = optionVolumeHistoryResource('session-a', 'BTC', 7, 60, ['DERIBIT'])

    await loadResource(descriptor, { force: true })
    expect(await loadResource(descriptor, { force: true })).toBe(complete)
  })

  test('accepts retained journal plus fresh hot prints while the journal refreshes', async () => {
    const complete = { window: { complete: true }, records: [{ timestamp: '2026-09-23T00:00:00Z' }] }
    const updated = { window: { complete: false, completeness_scope: 'stale_retained_event_journal_plus_hot_tape' }, records: [...complete.records, { timestamp: '2026-09-23T00:01:00Z' }] }
    vi.spyOn(api, 'optionVolumeHistory').mockResolvedValueOnce(complete as never).mockResolvedValueOnce(updated as never)
    const descriptor = optionVolumeHistoryResource('session-a', 'BTC', 7, 60, ['DERIBIT'])
    await loadResource(descriptor, { force: true })
    expect(await loadResource(descriptor, { force: true })).toBe(updated)
  })

  test('keys Market Tide constituent resources without an atomic workspace dependency', () => {
    const raw = liveFlowResource('session-a', 'btc', 7, 8_000, ['OKX', 'DERIBIT'])
    const rawSorted = liveFlowResource('session-b', 'BTC', 7, 8_000, ['DERIBIT', 'OKX'])
    const rawDifferentVenue = liveFlowResource('session-a', 'BTC', 7, 8_000, ['DERIBIT'])
    const aggregated = liveFlowResource('session-a', 'BTC', 7, 8_000, [])
    const aggregatedOtherSelection = liveFlowResource('session-b', 'btc', 7, 8_000, [])

    expect(raw.key).toEqual(rawSorted.key)
    expect(raw.key).toContain('live-flow')
    expect(raw.key).toContain('BTC')
    expect(raw.key).toContain('DERIBIT|OKX')
    expect(raw.key).not.toContain('session-a')
    expect(rawDifferentVenue.key).not.toEqual(raw.key)
    expect(aggregated.key).toEqual(aggregatedOtherSelection.key)
    expect(aggregated.key).toContain('all')
    expect(aggregated.key).not.toContain('DERIBIT')
    expect(aggregated.key).not.toContain('OKX')
  })

  test('keys Interval Flow by mode, selected date, and effective venue scope', () => {
    const raw = intervalFlowResource('RAW', 'session-a', 'btc', 24, 1_000, ['OKX', 'DERIBIT'], '2026-09-12')
    const rawSorted = intervalFlowResource('RAW', 'session-b', 'BTC', 24, 1_000, ['DERIBIT', 'OKX'], '2026-09-12')
    const aggregate = intervalFlowResource('AGGREGATED', 'session-a', 'BTC', 24, 1_000, ['DERIBIT'], '2026-09-12')
    const otherDate = intervalFlowResource('RAW', 'session-a', 'BTC', 24, 1_000, ['DERIBIT', 'OKX'], '2026-09-11')

    expect(raw.key).toEqual(rawSorted.key)
    expect(raw.key).toContain('RAW')
    expect(raw.key).toContain('2026-09-12')
    expect(raw.key).toContain('DERIBIT|OKX')
    expect(aggregate.key).toContain('AGGREGATED')
    expect(aggregate.key).toContain('all')
    expect(aggregate.key).not.toContain('DERIBIT')
    expect(otherDate.key).not.toEqual(raw.key)
  })

  test('forwards Venue Exposure mode and only RAW venue selections', async () => {
    const summary = vi.spyOn(api, 'venueExposure').mockResolvedValue({} as never)
    const profile = vi.spyOn(api, 'venueExposureProfile').mockResolvedValue({} as never)
    const signal = new AbortController().signal
    const filters = { greek: 'gamma' as const, dteMax: 30, display: 'absolute' as const, lookback: 0 as const }
    const rawSummary = venueExposureSummaryResource('RAW', 'session-a', ['DERIBIT'], 'BTC')
    const aggregateSummary = venueExposureSummaryResource('AGGREGATED', 'session-a', ['DERIBIT'], 'BTC')
    const rawProfile = venueExposureProfileResource('RAW', 'session-a', ['DERIBIT'], 'BTC', filters)
    const aggregateProfile = venueExposureProfileResource('AGGREGATED', 'session-a', ['DERIBIT'], 'BTC', filters)

    await Promise.all([rawSummary.fetch(signal), aggregateSummary.fetch(signal), rawProfile.fetch(signal), aggregateProfile.fetch(signal)])

    expect(rawSummary.key).not.toEqual(aggregateSummary.key)
    expect(rawProfile.key).not.toEqual(aggregateProfile.key)
    expect(summary).toHaveBeenNthCalledWith(1, 'BTC', 'RAW', 'session-a', ['DERIBIT'], signal)
    expect(summary).toHaveBeenNthCalledWith(2, 'BTC', 'AGGREGATED', 'session-a', undefined, signal)
    expect(profile).toHaveBeenNthCalledWith(1, 'BTC', 'RAW', 'session-a', ['DERIBIT'], filters, signal)
    expect(profile).toHaveBeenNthCalledWith(2, 'BTC', 'AGGREGATED', 'session-a', undefined, filters, signal)
  })

  test('keys and persists 0DTE flow by normalized ticker and sorted venues', () => {
    const base = odteFlowResource('session-a', 'btc', ['OKX', 'DERIBIT'])
    const same = odteFlowResource('session-b', 'BTC', ['DERIBIT', 'OKX'])
    const otherTicker = odteFlowResource('session-a', 'ETH', ['DERIBIT', 'OKX'])

    expect(base.key).toEqual(same.key)
    expect(base.key).toContain('odte-flow')
    expect(base.key).toContain('BTC')
    expect(base.key).toContain('DERIBIT|OKX')
    expect(base.key).not.toContain('session-a')
    expect(base.key).not.toEqual(otherTicker.key)
    expect(base.persist).toBe(true)
  })

  test('preloads GEX as module-managed catalog, chain and candle resources', () => {
    expect(catalogResource('session-a').key).toMatch(/^market-v2::/)
    expect(volatilityChainResource('RAW', 'session-b', ['OKX', 'DERIBIT'], 'BTC').key).toContain('DERIBIT|OKX')
    expect(candlesResource('BTC', '1d', 365).key).toContain('candles')
    expect(marketResourcesSource).toContain("case 'gex':")
    expect(marketResourcesSource).toContain("volatilityChainResource(mode, sessionId, rawVenues, 'BTC')")
    expect(marketResourcesSource).toContain("candlesResource('BTC', '1d', 365)")
    expect(marketResourcesSource).not.toContain("case 'gex':\n      descriptors.push(catalogResource(sessionId), exposureTableResource")
  })
})
