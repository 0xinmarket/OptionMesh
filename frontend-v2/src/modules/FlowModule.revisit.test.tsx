// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { api, type LiveFlowSnapshot } from '../lib/api'
import { getResourceSnapshot, resetTerminalStoreForTests } from '../lib/terminalStore'
import { liveFlowResource } from '../lib/marketResources'
import { FlowModule } from './FlowModule'

vi.mock('../lib/useMarketUpdates', () => ({ MARKET_UPDATE_EVENT: 'test-flow-update', useMarketUpdateRefresh: () => undefined }))
afterEach(() => { resetTerminalStoreForTests(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

test('a received WS tape survives leaving while REST still returns an empty syncing window', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  const host = document.createElement('div'), root = createRoot(host)
  const empty: LiveFlowSnapshot = { symbol: 'ALL', scope: 'RAW', venues: ['bybit'], trades: [], updated_at: '2026-10-18T12:00:00Z', meta: { data_state: 'SYNCHRONIZING' } as never }
  vi.spyOn(api, 'liveFlow').mockResolvedValue(empty)
  const key = liveFlowResource('test', 'ALL', 1, 300, ['bybit']).key
  const trade = { event_id: 'ws-print', exchange: 'bybit', instrument: 'OBSERVED-WS', underlying: 'BTC', option_type: 'C', timestamp: '2026-10-18T12:01:00Z', size: 1, price_usd: 10 }
  const render = (index: number, venues = ['bybit']) => root.render(<FlowModule key={index} sessionId="test" rawVenues={venues} />)
  try {
    await act(() => render(0))
    await act(() => {
      window.dispatchEvent(new CustomEvent('test-flow-update', { detail: { type: 'market_delta', delta: [trade] } }))
      vi.advanceTimersByTime(80)
    })
    expect(host.querySelector('tbody')!.textContent).toContain('OBSERVED-WS')
    const cacheTime = getResourceSnapshot(key).updatedAt
    for (let index = 1; index <= 5; index++) {
      await act(() => root.render(<div>Other module</div>))
      await act(() => render(index))
      expect(host.querySelector('tbody')!.textContent).toContain('OBSERVED-WS')
      expect(host.querySelectorAll('tbody tr')).toHaveLength(1)
    }
    expect(getResourceSnapshot(key).updatedAt).toBe(cacheTime)
    expect(getResourceSnapshot<LiveFlowSnapshot>(key).value?.updated_at).toBe(empty.updated_at)
    await act(() => render(6, ['deribit']))
    expect(host.querySelector('tbody')?.textContent ?? '').not.toContain('OBSERVED-WS')
  } finally { await act(() => root.unmount()) }
})
