import { afterEach, describe, expect, test, vi } from 'vitest'
import { preloadStartupModules, type StartupPreloadTask } from './startupPreload'

function deferred() {
  let resolve: () => void = () => undefined
  let reject: () => void = () => undefined
  const promise = new Promise<void>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

async function flushMicrotasks() {
  await Promise.resolve()
  await Promise.resolve()
  await Promise.resolve()
  await Promise.resolve()
}

function flushMacrotask() {
  return new Promise((resolve) => {
    globalThis.setTimeout(resolve, 0)
  })
}

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('startup module preload queue', () => {
  test('preloads modules with bounded concurrency and keeps non-critical failures non-blocking', async () => {
    const gates = {
      gex: deferred(),
      charting: deferred(),
      overview: deferred(),
    }
    const started: string[] = []
    let active = 0
    let maxActive = 0
    const tasks: StartupPreloadTask[] = [
      { id: 'gex', label: 'GEX', critical: true, preload: () => { started.push('gex'); active += 1; maxActive = Math.max(maxActive, active); return gates.gex.promise.finally(() => { active -= 1 }) } },
      { id: 'charting', label: 'CHARTING', preload: () => { started.push('charting'); active += 1; maxActive = Math.max(maxActive, active); return gates.charting.promise.finally(() => { active -= 1 }) } },
      { id: 'overview', label: 'OVERVIEW', preload: () => { started.push('overview'); active += 1; maxActive = Math.max(maxActive, active); return gates.overview.promise.finally(() => { active -= 1 }) } },
    ]

    const resultPromise = preloadStartupModules(tasks, { concurrency: 2, timeoutMs: Number.POSITIVE_INFINITY })
    await flushMicrotasks()
    expect(started).toEqual(['gex', 'charting'])
    expect(maxActive).toBe(2)

    gates.gex.resolve()
    await flushMicrotasks()
    await flushMacrotask()
    expect(started).toEqual(['gex', 'charting', 'overview'])

    gates.charting.reject()
    gates.overview.resolve()
    const result = await resultPromise

    expect(result.completed).toEqual(['gex', 'overview'])
    expect(result.failed).toEqual(['charting'])
    expect(result.criticalFailed).toEqual([])
    expect(result.criticalPending).toEqual([])
    expect(result.timedOut).toBe(false)
  })

  test('returns on timeout without starting more work and reports a pending critical module separately from failure', async () => {
    vi.useFakeTimers()
    const gates = {
      gex: deferred(),
      charting: deferred(),
    }
    const started: string[] = []
    const tasks: StartupPreloadTask[] = [
      { id: 'gex', label: 'GEX', critical: true, preload: () => { started.push('gex'); return gates.gex.promise } },
      { id: 'charting', label: 'CHARTING', preload: () => { started.push('charting'); return gates.charting.promise } },
    ]

    const resultPromise = preloadStartupModules(tasks, { concurrency: 1, timeoutMs: 100, minDurationMs: 0 })
    await flushMicrotasks()
    await vi.advanceTimersByTimeAsync(100)
    const result = await resultPromise

    expect(started).toEqual(['gex'])
    expect(result.timedOut).toBe(true)
    expect(result.criticalFailed).toEqual([])
    expect(result.criticalPending).toEqual(['gex'])

    gates.gex.resolve()
    gates.charting.resolve()
  })

  test('reports a real critical preload failure', async () => {
    const result = await preloadStartupModules([
      { id: 'gex', label: 'GEX', critical: true, preload: async () => { throw new Error('Chunk failed') } },
    ], { timeoutMs: Number.POSITIVE_INFINITY })

    expect(result.failed).toEqual(['gex'])
    expect(result.criticalFailed).toEqual(['gex'])
    expect(result.criticalPending).toEqual([])
  })

  test('contains synchronous preload exceptions without blocking later optional modules', async () => {
    const result = await preloadStartupModules([
      { id: 'charting', label: 'CHARTING', preload: () => { throw new Error('Synchronous loader failure') } },
      { id: 'overview', label: 'OVERVIEW', preload: async () => undefined },
    ], { concurrency: 1, timeoutMs: Number.POSITIVE_INFINITY })

    expect(result.completed).toEqual(['overview'])
    expect(result.failed).toEqual(['charting'])
  })

  test('holds the launch screen for the configured minimum only after preload work finishes', async () => {
    const waits: number[] = []
    let currentTime = 1_000
    const result = await preloadStartupModules([
      { id: 'gex', label: 'GEX', critical: true, preload: async () => { currentTime = 1_240 } },
    ], {
      timeoutMs: Number.POSITIVE_INFINITY,
      minDurationMs: 600,
      now: () => currentTime,
      wait: async (delayMs) => { waits.push(delayMs); currentTime += delayMs },
    })

    expect(result.criticalFailed).toEqual([])
    expect(result.criticalPending).toEqual([])
    expect(waits).toEqual([360])
  })
})
