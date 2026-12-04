import { expect, test, vi } from 'vitest'
import { candleRangeLimit, readChartUrlState } from './chartingState'
import { api } from './api'
import { preloadPageData, candlesResource } from './marketResources'
import { getResourceSnapshot, resetTerminalStoreForTests } from './terminalStore'

test('chart defaults and invalid URL parameters preserve the existing 5D/5m request', () => {
  expect(readChartUrlState('?chartInterval=bad&chartRange=bad&chartStyle=bad')).toEqual({ interval: '5m', range: '5D', style: 'candles' })
  expect(candleRangeLimit('5D', '5m')).toBe(1440)
  expect(candleRangeLimit('All', '1m')).toBe(20000)
})

test('chart navigation preloads the exact symbol, URL interval and range in the shared resource', async () => {
  resetTerminalStoreForTests()
  vi.stubGlobal('window', { location: { search: '?chartInterval=1h&chartRange=1M' } })
  const data = { symbol: 'ETH', interval: '1h', records: [{ close: 1 }] }
  const fetch = vi.spyOn(api, 'candles').mockResolvedValue(data as never)
  try {
    const handles = preloadPageData('charting', { mode: 'RAW', sessionId: 'test', rawVenues: ['okx'], symbol: 'ETH' }, 'visible')
    await Promise.all(handles.map(handle => handle.promise))
    expect(fetch).toHaveBeenCalledExactlyOnceWith('ETH', '1h', 720, expect.any(AbortSignal))
    expect(getResourceSnapshot(candlesResource('ETH', '1h', 720).key).value).toBe(data)
  } finally { vi.restoreAllMocks(); vi.unstubAllGlobals(); resetTerminalStoreForTests() }
})
