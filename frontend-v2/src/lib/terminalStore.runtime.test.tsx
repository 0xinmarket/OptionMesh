// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { getResourceSnapshot, loadResource, resetTerminalStoreForTests, useTerminalResource } from './terminalStore'

afterEach(() => { resetTerminalStoreForTests(); vi.useRealTimers(); vi.unstubAllGlobals() })

test('pending placeholders explain the wait after 15s and reset on scope or success', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  const descriptor = (key: string, state = 'SYNCHRONIZING') => ({ key, ttlMs: 100_000, staleMs: 100_000,
    fetch: async () => ({ meta: { data_state: state }, records: [] }) })
  const root = createRoot(document.createElement('div'))
  let waiting = false
  function View({ scope, state }: { scope: string; state?: string }) {
    waiting = useTerminalResource(descriptor(scope, state)).waitExceeded
    return null
  }
  try {
    await act(async () => { root.render(<View scope="BTC" />) })
    await act(async () => { vi.advanceTimersByTime(14_999) })
    expect(waiting).toBe(false)
    await act(async () => { vi.advanceTimersByTime(1) })
    expect(waiting).toBe(true)
    await act(async () => { root.render(<View scope="ETH" />) })
    expect(waiting).toBe(false)
    await act(async () => { vi.advanceTimersByTime(15_000) })
    expect(waiting).toBe(true)
    await act(async () => { await loadResource(descriptor('ETH', 'READY'), { force: true }) })
    expect(waiting).toBe(false)
  } finally { await act(() => root.unmount()) }
})

test('disabled resources unsubscribe, release expired data and re-enable from the shared cache', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  vi.setSystemTime(0)
  const fetch = vi.fn(async () => ({ records: [1, 2, 3] }))
  const descriptor = { key: 'visible', ttlMs: 100, staleMs: 100, fetch }
  const root = createRoot(document.createElement('div'))
  let observed: ReturnType<typeof useTerminalResource<{ records: number[] }>> | undefined
  function View({ enabled }: { enabled: boolean }) { observed = useTerminalResource(descriptor, { enabled }); return null }
  try {
    await act(async () => { root.render(<View enabled />) })
    expect(fetch).toHaveBeenCalledOnce()
    expect(observed?.value).toBe(getResourceSnapshot(descriptor.key).value)
    await act(async () => { root.render(<View enabled={false} />) })
    expect(observed?.value).toBeNull()
    vi.setSystemTime(201)
    await act(async () => { await loadResource({ ...descriptor, key: 'publication' }) })
    expect(getResourceSnapshot(descriptor.key).value).toBeNull()
    await act(async () => { root.render(<View enabled />) })
    expect(fetch).toHaveBeenCalledTimes(3)
    expect(observed?.value?.records).toEqual([1, 2, 3])
    await act(async () => { root.render(<View enabled={false} />) })
    await act(async () => { root.render(<View enabled />) })
    expect(fetch).toHaveBeenCalledTimes(3)
    expect(observed?.value).toBe(getResourceSnapshot(descriptor.key).value)
  } finally { await act(() => root.unmount()) }
})

test('cold pending snapshots reconcile promptly without a publication and stop after success', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  const fetch = vi.fn().mockResolvedValueOnce({ state: 'SYNCHRONIZING', records: [] })
    .mockResolvedValue({ state: 'READY', records: [1] })
  const descriptor = { key: 'missed-publication', ttlMs: 60000, staleMs: 60000, fetch }
  const root = createRoot(document.createElement('div'))
  let value: { state: string; records: number[] } | null = null
  function View() { value = useTerminalResource<{ state: string; records: number[] }>(descriptor).value; return null }
  try {
    await act(async () => { root.render(<View />) })
    await act(async () => { vi.advanceTimersByTime(1000); await Promise.resolve() })
    expect((value as { records: number[] } | null)?.records).toEqual([1])
    await act(async () => { vi.advanceTimersByTime(30000) })
    expect(fetch).toHaveBeenCalledTimes(2)
  } finally { await act(() => root.unmount()) }
})
