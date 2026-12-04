// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { api, type Candles } from './api'
import { candlesResource } from './marketResources'
import { loadResource, resetTerminalStoreForTests } from './terminalStore'
import { useRealtimeCandles } from './useRealtimeCandles'

vi.mock('./socketTransport', () => ({ openCandleStream: () => ({ close() {} }) }))
afterEach(() => { vi.restoreAllMocks(); resetTerminalStoreForTests(); vi.unstubAllGlobals() })

test('a remounted chart paints compatible cached bars while its REST flight is pending', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const history: Candles = { symbol: 'BTC', interval: '5m', source: 'PUBLIC', records: [
    { timestamp: '2026-10-13T12:00:00Z', open: 100, high: 102, low: 99, close: 101, volume: 1 },
  ] }
  vi.spyOn(api, 'candles').mockResolvedValueOnce(history).mockImplementation(() => new Promise(() => {}))
  await loadResource(candlesResource('BTC', '5m', 1440))
  const root = createRoot(document.createElement('div'))
  let observed: Candles | null = null
  function View({ symbol }: { symbol: string }) {
    observed = useRealtimeCandles({ symbol, interval: '5m', limit: 1440, sessionId: 'test' }).data
    return null
  }
  try {
    await act(async () => { root.render(<View symbol="BTC" />) })
    expect((observed as Candles | null)?.records).toHaveLength(1)
    await act(async () => { root.render(<View symbol="ETH" />) })
    expect(observed).toBeNull()
  } finally { await act(() => root.unmount()) }
})
