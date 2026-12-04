import { afterEach, describe, expect, test, vi } from 'vitest'
import {
  getResourceSnapshot,
  loadResource,
  preloadResource,
  resetTerminalStoreForTests,
  retainResourceValue,
  subscribeResource,
  type ResourceDescriptor,
} from './terminalStore'

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  resetTerminalStoreForTests()
})

function descriptor<T>(key: string, fetch: ResourceDescriptor<T>['fetch'], ttlMs = 1_000): ResourceDescriptor<T> {
  return { key, ttlMs, staleMs: 10_000, fetch }
}

describe('terminal resource store', () => {
  test('retains observed rows without changing REST age, status, scope or cancelling its request', async () => {
    let release!: (value: string[]) => void
    const resource = descriptor('retained', () => new Promise<string[]>(resolve => { release = resolve }))
    const request = loadResource(resource)
    const before = getResourceSnapshot('retained')
    retainResourceValue<string[]>('retained', () => ['observed'])
    expect(getResourceSnapshot('retained')).toEqual({ ...before, value: ['observed'] })
    expect(getResourceSnapshot('other').value).toBeNull()
    release(['rest'])
    await request
    expect(getResourceSnapshot('retained').value).toEqual(['rest'])
  })
  test('releases expired inactive snapshots without evicting stale, subscribed or fetching resources', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(0)
    await loadResource(descriptor('expired-inactive', async () => ({ records: [1, 2, 3] }), 100))
    await loadResource(descriptor('still-stale', async () => 'warm', 20_000))
    const unsubscribe = subscribeResource('visible-expired', () => undefined)
    await loadResource(descriptor('visible-expired', async () => 'last available', 100))
    let release!: (value: string) => void
    const fetching = loadResource(descriptor('fetching', () => new Promise<string>((resolve) => { release = resolve })))
    vi.setSystemTime(10_101)

    await loadResource(descriptor('publication', async () => 'new generation'))

    expect(getResourceSnapshot('expired-inactive').value).toBeNull()
    expect(getResourceSnapshot('still-stale').value).toBe('warm')
    expect(getResourceSnapshot('visible-expired').value).toBe('last available')
    expect(getResourceSnapshot('fetching').status).toBe('loading')
    release('completed')
    await expect(fetching).resolves.toBe('completed')
    unsubscribe()
  })

  test('keeps the visible expired snapshot when its refresh fails', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(0)
    const unsubscribe = subscribeResource('offline-visible', () => undefined)
    const resource = descriptor('offline-visible', vi.fn().mockResolvedValueOnce('saved').mockRejectedValueOnce(new Error('offline')), 100)
    await loadResource(resource)
    vi.setSystemTime(10_101)
    await expect(loadResource(resource)).rejects.toThrow('offline')
    expect(getResourceSnapshot('offline-visible').value).toBe('saved')
    expect(getResourceSnapshot('offline-visible').error).toBe('offline')
    unsubscribe()
  })

  test('returns the same idle snapshot until the resource changes', () => {
    const first = getResourceSnapshot('idle-stability')
    const second = getResourceSnapshot('idle-stability')

    expect(second).toBe(first)
    expect(first.status).toBe('idle')
  })

  test('deduplicates concurrent visible loads and publishes a stable snapshot', async () => {
    const fetcher = vi.fn(async () => ({ version: 1 }))
    const resource = descriptor('dedupe', fetcher)
    const first = loadResource(resource)
    const second = loadResource(resource)

    await expect(Promise.all([first, second])).resolves.toEqual([{ version: 1 }, { version: 1 }])
    const snapshot = getResourceSnapshot<{ version: number }>('dedupe')

    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(snapshot.status).toBe('ready')
    expect(snapshot.value).toEqual({ version: 1 })
    expect(getResourceSnapshot('dedupe')).toBe(snapshot)
  })

  test('serves stale data immediately while refreshing in the background', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-08-27T10:00:00Z'))
    let version = 0
    const fetcher = vi.fn(async () => ({ version: ++version }))
    const resource = descriptor('stale', fetcher, 100)

    const first = await loadResource(resource)
    vi.setSystemTime(new Date('2026-08-27T10:00:00.200Z'))
    const retained = await loadResource(resource)
    await Promise.resolve()

    expect(first.version).toBe(1)
    expect(retained.version).toBe(1)
    expect(fetcher).toHaveBeenCalledTimes(2)
    expect(getResourceSnapshot<{ version: number }>('stale').value?.version).toBe(2)
  })

  test('loads normally when IndexedDB is unavailable', async () => {
    const resource: ResourceDescriptor<{ ok: true }> = {
      ...descriptor('no-idb', async () => ({ ok: true })),
      persist: true,
    }

    await expect(loadResource(resource)).resolves.toEqual({ ok: true })
    expect(getResourceSnapshot<{ ok: true }>('no-idb').source).toBe('network')
  })

  test('cancelling a queued preload does not abort a shared visible request', async () => {
    let release!: (value: string) => void
    let aborted = false
    const resource = descriptor('shared-visible', (signal) => {
      signal.addEventListener('abort', () => { aborted = true })
      return new Promise<string>((resolve) => { release = resolve })
    })

    const visible = preloadResource(resource, { priority: 'visible' })
    const idle = preloadResource(resource, { priority: 'idle' })
    void idle.promise.catch(() => undefined)
    idle.cancel()
    release('visible')

    await expect(visible.promise).resolves.toBe('visible')
    expect(aborted).toBe(false)
  })

  test('settles a cancelled queued preload', async () => {
    vi.useFakeTimers()
    const queued = preloadResource(descriptor('cancelled-idle', async () => 'unused'), { priority: 'idle' })

    queued.cancel()

    await expect(queued.promise).rejects.toMatchObject({ name: 'AbortError' })
  })

  test('notifies only subscribers for the changed key', async () => {
    const alphaListener = vi.fn()
    const betaListener = vi.fn()
    const unsubscribeAlpha = subscribeResource('alpha', alphaListener)
    const unsubscribeBeta = subscribeResource('beta', betaListener)

    await loadResource(descriptor('alpha', async () => 'value'))

    expect(alphaListener).toHaveBeenCalled()
    expect(betaListener).not.toHaveBeenCalled()
    unsubscribeAlpha()
    unsubscribeBeta()
  })

  test('runs interaction preloads before idle work that has not started', async () => {
    vi.useFakeTimers()
    const order: string[] = []
    const idle = preloadResource(descriptor('idle', async () => { order.push('idle'); return 'idle' }), { priority: 'idle' })
    const visible = preloadResource(descriptor('visible', async () => { order.push('visible'); return 'visible' }), { priority: 'visible' })

    await visible.promise
    await vi.advanceTimersByTimeAsync(200)
    await idle.promise

    expect(order).toEqual(['visible', 'idle'])
  })
})
