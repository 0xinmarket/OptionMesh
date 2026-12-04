// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { MARKET_UPDATE_EVENT, useMarketUpdateRefresh, useMarketUpdateStream } from './useMarketUpdates'
import { openMarketUpdateStream } from './socketTransport'

vi.mock('./socketTransport', () => ({ openMarketUpdateStream: vi.fn() }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

test('refreshes only matching read-model publications and still accepts collector events', () => {
  vi.useFakeTimers()
  const refresh = vi.fn()
  const views = ['chain-quotes']
  const root = createRoot(document.createElement('div'))
  function View() { useMarketUpdateRefresh(refresh, 0, undefined, 0, views); return null }
  act(() => root.render(<View />))
  for (const view of ['volatility-index', 'chain-quotes']) {
    act(() => {
      window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot', source: 'read_model', view } }))
      vi.runOnlyPendingTimers()
    })
  }
  expect(refresh).toHaveBeenCalledOnce()
  act(() => {
    window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot', source: 'collector' } }))
    vi.runOnlyPendingTimers()
  })
  expect(refresh).toHaveBeenCalledTimes(2)
  act(() => root.unmount())
})

test('an autonomous view ignores collector chatter without delaying its committed publication', () => {
  vi.useFakeTimers()
  const refresh = vi.fn(), views = ['volatility-index']
  const root = createRoot(document.createElement('div'))
  function View() { useMarketUpdateRefresh(refresh, 5_000, undefined, 60_000, views, true); return null }
  act(() => root.render(<View />))
  act(() => {
    window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot', source: 'collector' } }))
    vi.advanceTimersByTime(4_000)
  })
  expect(refresh).not.toHaveBeenCalled()
  act(() => {
    window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot', source: 'read_model', view: 'chain' } }))
    window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot', source: 'read_model', view: 'volatility-index' } }))
    vi.advanceTimersByTime(0)
  })
  expect(refresh).toHaveBeenCalledOnce()
  act(() => vi.advanceTimersByTime(56_001))
  expect(refresh).toHaveBeenCalledTimes(2) // The existing fallback still recovers a missed event.
  act(() => root.unmount())
})

test('ignores late frames and closures from disconnected or replaced market sockets', () => {
  vi.useFakeTimers()
  const sockets: (EventTarget & { close: ReturnType<typeof vi.fn> })[] = []
  vi.mocked(openMarketUpdateStream).mockImplementation(() => {
    const socket = Object.assign(new EventTarget(), { close: vi.fn(), send: vi.fn(), onopen: null, onmessage: null, onclose: null, onerror: null })
    sockets.push(socket)
    return socket
  })
  const updates = vi.fn()
  window.addEventListener(MARKET_UPDATE_EVENT, updates)
  const root = createRoot(document.createElement('div'))
  function View({ sessionId }: { sessionId: string }) { useMarketUpdateStream(sessionId); return null }
  try {
    act(() => root.render(<View sessionId="session-one" />))
    act(() => sockets[0]!.dispatchEvent(new Event('close')))
    act(() => vi.advanceTimersByTime(501))
    expect(sockets).toHaveLength(2)
    act(() => {
      sockets[0]!.dispatchEvent(new MessageEvent('message', { data: '{"type":"market_snapshot"}' }))
      sockets[0]!.dispatchEvent(new Event('close'))
      sockets[0]!.dispatchEvent(new Event('error'))
    })
    expect(updates).not.toHaveBeenCalled()
    expect(sockets[1]!.close).not.toHaveBeenCalled()
    act(() => vi.advanceTimersByTime(10_001))
    expect(sockets).toHaveLength(2)
    act(() => sockets[1]!.dispatchEvent(new MessageEvent('message', { data: '{"type":"market_snapshot"}' })))
    expect(updates).toHaveBeenCalledTimes(1)
    act(() => root.render(<View sessionId="session-two" />))
    expect(sockets).toHaveLength(3)
    expect(sockets[1]!.close).toHaveBeenCalledTimes(1)
    act(() => sockets[1]!.dispatchEvent(new MessageEvent('message', { data: '{"type":"market_delta"}' })))
    expect(updates).toHaveBeenCalledTimes(1)
    act(() => root.unmount())
    act(() => sockets[2]!.dispatchEvent(new MessageEvent('message', { data: '{"type":"market_snapshot"}' })))
    expect(updates).toHaveBeenCalledTimes(1)
    act(() => vi.advanceTimersByTime(60_000))
    expect(sockets).toHaveLength(3)
  } finally {
    act(() => root.unmount())
    window.removeEventListener(MARKET_UPDATE_EVENT, updates)
  }
})

test('every mounted module polls by default and coalesces events during a slow request', async () => {
  vi.useFakeTimers()
  let finish!: () => void
  const refresh = vi.fn(() => new Promise<void>((resolve) => { finish = resolve }))
  const root = createRoot(document.createElement('div'))
  function View() { useMarketUpdateRefresh(refresh); return null }
  act(() => root.render(<View />))
  act(() => vi.advanceTimersByTime(15_001))
  expect(refresh).toHaveBeenCalledTimes(1)
  act(() => {
    window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot' } }))
    vi.advanceTimersByTime(30_000)
  })
  expect(refresh).toHaveBeenCalledTimes(1)
  await act(async () => finish())
  act(() => vi.advanceTimersByTime(1))
  expect(refresh).toHaveBeenCalledTimes(2)
  act(() => root.unmount())
  await act(async () => finish())
  act(() => vi.advanceTimersByTime(60_000))
  expect(refresh).toHaveBeenCalledTimes(2)
})

test('continuous market events cannot postpone refresh indefinitely', () => {
  vi.useFakeTimers()
  const refresh = vi.fn()
  const host = document.createElement('div')
  const root = createRoot(host)
  function View() { useMarketUpdateRefresh(refresh, 5_000); return null }
  act(() => root.render(<View />))

  for (let second = 0; second < 20; second += 1) {
    act(() => {
      window.dispatchEvent(new CustomEvent(MARKET_UPDATE_EVENT, { detail: { type: 'market_snapshot' } }))
      vi.advanceTimersByTime(1_000)
    })
  }

  expect(refresh.mock.calls.length).toBeGreaterThanOrEqual(3)
  act(() => root.unmount())
})

test('fallback refresh catches option-chain publications without a socket event', () => {
  vi.useFakeTimers()
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  const refresh = vi.fn()
  const host = document.createElement('div')
  const root = createRoot(host)
  function View() { useMarketUpdateRefresh(refresh, 5_000, undefined, 15_000); return null }
  act(() => root.render(<View />))

  act(() => vi.advanceTimersByTime(30_001))
  expect(refresh).toHaveBeenCalledTimes(2)
  act(() => root.unmount())
})

test('returning to the app refreshes immediately', () => {
  vi.useFakeTimers()
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  const refresh = vi.fn()
  const host = document.createElement('div')
  const root = createRoot(host)
  function View() { useMarketUpdateRefresh(refresh, 1_000, undefined, 30_000); return null }
  act(() => root.render(<View />))

  act(() => document.dispatchEvent(new Event('visibilitychange')))
  act(() => vi.runOnlyPendingTimers())
  expect(refresh).toHaveBeenCalledTimes(1)
  act(() => root.unmount())
})

test('fallback refresh continues while the app is hidden', () => {
  vi.useFakeTimers()
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
  const refresh = vi.fn()
  const host = document.createElement('div')
  const root = createRoot(host)
  function View() { useMarketUpdateRefresh(refresh, 1_000, undefined, 15_000); return null }
  act(() => root.render(<View />))

  act(() => vi.advanceTimersByTime(30_001))
  expect(refresh).toHaveBeenCalledTimes(2)
  act(() => root.unmount())
})
