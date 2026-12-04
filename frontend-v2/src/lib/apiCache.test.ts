import { afterEach, describe, expect, test, vi } from 'vitest'
import { api } from './api'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('API response coordination', () => {
  test('requests surface history only from the explicit Volatility 3D path', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ records: [] }), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)

    await api.chain('SURFACE_LEAN_RAW', 'RAW', 'surface-session', ['okx'])
    await api.volatilityChain('SURFACE_FULL_RAW', 'RAW', 'surface-session', ['okx'], undefined, true)
    const requests = fetchMock.mock.calls as unknown as Array<[string]>
    expect(requests[0]?.[0]).toContain('include_surface_history=false')
    expect(requests[0]?.[0]).toContain('venues=okx')
    expect(requests[1]?.[0]).toContain('include_surface_history=true')
    expect(requests[1]?.[0]).toContain('view=volatility')
  })

  test('deduplicates concurrent requests and reuses a fresh candle response', async () => {
    const payload = {
      symbol: 'CACHE_TEST',
      interval: '5m',
      source: 'TEST',
      records: [],
    }
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)

    const [first, second] = await Promise.all([
      api.candles('CACHE_TEST', '5m', 2500),
      api.candles('CACHE_TEST', '5m', 2500),
    ])
    const third = await api.candles('CACHE_TEST', '5m', 2500)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(first).toEqual(payload)
    expect(second).toBe(first)
    expect(third).toBe(first)
  })

  test('serves retained data immediately while refreshing an expired live response', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-08-26T20:00:00Z'))
    let version = 0
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ rows: [], version: ++version }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)

    const first = await api.liveFlow('swr-session', 'SWR_TEST', 1, 300)
    vi.setSystemTime(new Date('2026-08-26T20:00:03Z'))
    const retained = await api.liveFlow('swr-session', 'SWR_TEST', 1, 300)
    await Promise.resolve()
    await Promise.resolve()

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect((first as unknown as { version: number }).version).toBe(1)
    expect((retained as unknown as { version: number }).version).toBe(1)
  })

  test('sends venue exposure mode and never sends aggregate venue filters', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ rows: [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)

    await api.venueExposure('SCOPE_TEST_RAW', 'RAW', 'scope-session', ['deribit'])
    await api.venueExposureProfile('SCOPE_TEST_AGG', 'AGGREGATED', 'scope-session', undefined, { greek: 'gamma', dteMax: 30 })

    const requests = fetchMock.mock.calls as unknown as Array<[string]>
    expect(requests[0]?.[0]).toContain('/api/v1/venue-summary?symbol=SCOPE_TEST_RAW&mode=RAW&venues=deribit')
    expect(requests[1]?.[0]).toContain('/api/v1/venue-exposure/profile?symbol=SCOPE_TEST_AGG&mode=AGGREGATED&greek=gamma')
    expect(requests[1]?.[0]).not.toContain('venues=')
  })
})
