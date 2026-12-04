import { EventEmitter } from 'node:events'
import type { SpawnOptions } from 'node:child_process'
import { PassThrough } from 'node:stream'
import { describe, expect, it, vi } from 'vitest'
import { EngineSupervisor, engineSupervisorInternals } from '../src/main/engineSupervisor.js'
import { MemoryLogger } from '../src/main/logger.js'
import type { DesktopRuntimePaths } from '../src/main/runtimePaths.js'

class FakeChild extends EventEmitter {
  stdout = new PassThrough()
  stderr = new PassThrough()
  pid: number | undefined = undefined
  killed = false
  exitCode: number | null = null
  signalCode: NodeJS.Signals | null = null

  kill(): boolean {
    this.killed = true
    queueMicrotask(() => this.emit('exit', null, 'SIGTERM'))
    return true
  }

  override emit(eventName: string | symbol, ...args: unknown[]): boolean {
    if (eventName === 'exit') {
      this.exitCode = typeof args[0] === 'number' ? args[0] : null
      this.signalCode = typeof args[1] === 'string' ? (args[1] as NodeJS.Signals) : null
    }
    return super.emit(eventName, ...args)
  }
}

class UnkillableChild extends FakeChild {
  override kill(): boolean {
    this.killed = true
    return false
  }
}

const paths: DesktopRuntimePaths = {
  userDataRoot: 'C:/Profiles/OptionMeshTest',
  dataRoot: 'C:/Profiles/OptionMeshTest/data',
  cacheRoot: 'C:/Profiles/OptionMeshTest/cache',
  configRoot: 'C:/Profiles/OptionMeshTest/config',
  logRoot: 'C:/Profiles/OptionMeshTest/logs',
  frontendRoot: 'C:/app/resources/frontend',
  engineExecutable: 'C:/app/resources/engine/optionmesh-engine.exe',
  pythonEntryPoint: 'C:/repo/packaging/python/entrypoint.py',
  appIcon: 'C:/app/resources/icon.png',
  cacheSeedRoot: 'C:/app/resources/cache-seed'
}

function ready(port: number): string {
  return JSON.stringify({ event: 'ENGINE_READY', host: '127.0.0.1', port, pid: 1234, desktop: true })
}

function healthyFetch(): typeof fetch {
  return vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } })) as unknown as typeof fetch
}

describe('EngineSupervisor', () => {
  it('does not spawn an orphan when shutdown interrupts port reservation', async () => {
    let reserved: ((port: number) => void) | undefined
    const spawnProcess = vi.fn()
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true }, paths, logger: new MemoryLogger(), spawnProcess: spawnProcess as never,
      reservePort: () => new Promise(resolve => { reserved = resolve }),
    })
    const starting = supervisor.start()
    await vi.waitFor(() => expect(reserved).toBeTypeOf('function'))
    await supervisor.shutdown()
    reserved!(8123)
    await starting
    expect(spawnProcess).not.toHaveBeenCalled()
    expect(supervisor.status().state).toBe('STOPPED')
  })

  it('waits for the starting engine to listen before requesting durable shutdown', async () => {
    const child = new FakeChild()
    let markSpawned!: () => void
    const spawned = new Promise<void>(resolve => { markSpawned = resolve })
    const fetchImpl = vi.fn(async () => {
      child.emit('exit', 0, null)
      return new Response('{"ok":true}', { status: 200 })
    })
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true }, paths, logger: new MemoryLogger(), fetchImpl,
      reservePort: async () => 8123,
      spawnProcess: (() => { markSpawned(); return child }) as never,
    })

    const starting = supervisor.start()
    await spawned
    const closing = supervisor.shutdown()
    expect(fetchImpl).not.toHaveBeenCalled()
    child.stdout.write(`${ready(8123)}\n`)
    await Promise.all([starting, closing])

    expect(fetchImpl).toHaveBeenCalledExactlyOnceWith(
      'http://127.0.0.1:8123/api/desktop/shutdown',
      expect.objectContaining({ method: 'POST' }),
    )
    expect(child.killed).toBe(false)
    expect(supervisor.status().state).toBe('STOPPED')
  })

  it('signals shutdown before a pending resume health check can restart the engine', async () => {
    const children: FakeChild[] = []
    let finishHealth: ((response: Response) => void) | undefined
    const fetchImpl = vi.fn(async (url: string) => {
      if (url.endsWith('/api/desktop/shutdown')) {
        children[0]?.emit('exit', 0, null)
        finishHealth?.(new Response('{"ok":false}', { status: 503 }))
      } else if (children.length && supervisor.status().state === 'READY') {
        return await new Promise<Response>(resolve => { finishHealth = resolve })
      }
      return new Response('{"ok":true}', { status: 200 })
    }) as unknown as typeof fetch
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true }, paths, logger: new MemoryLogger(), fetchImpl,
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
    })
    await supervisor.start()
    const resume = supervisor.onResumeOrNetworkChange()
    await vi.waitFor(() => expect(finishHealth).toBeTypeOf('function'))
    const closing = supervisor.shutdown()
    // The stop request must not wait behind the unresolved health operation.
    await vi.waitFor(() => expect(fetchImpl).toHaveBeenCalledWith(expect.stringContaining('/api/desktop/shutdown'), expect.anything()), { timeout: 200 })
    await Promise.all([resume, closing])
    expect(children).toHaveLength(1)
    expect(children[0]?.killed).toBe(false)
    expect(supervisor.status().state).toBe('STOPPED')
  })

  it.each([true, false])('rechecks resume/network health without duplicate replacement (healthy=%s)', async (healthy) => {
    const children: FakeChild[] = []
    let failNext = false
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true }, paths, logger: new MemoryLogger(),
      backoffMs: 0, sleep: async () => undefined,
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl: vi.fn(async (url: string) => {
        if (url.endsWith('/api/desktop/shutdown')) children.at(-1)?.emit('exit', 0, null)
        const ok = !failNext
        failNext = false
        return new Response(JSON.stringify({ ok }), { status: ok ? 200 : 503 })
      }) as unknown as typeof fetch,
    })
    await supervisor.start()
    failNext = !healthy
    await Promise.all([supervisor.onResumeOrNetworkChange(), supervisor.onResumeOrNetworkChange()])
    expect(children).toHaveLength(healthy ? 1 : 2)
    expect(children[0]?.killed).toBe(!healthy)
    expect(children.at(-1)?.killed).toBe(false)
    expect(supervisor.status().state).toBe('READY')
    await supervisor.shutdown()
  })

  it.each([false, true])('bounds native BLAS defaults without overriding explicit tuning (packaged=%s)', async (isPackaged) => {
    const names = ['OPENBLAS_NUM_THREADS', 'GOTO_NUM_THREADS', 'OMP_NUM_THREADS'] as const
    const original = names.map(name => process.env[name])
    try {
      for (const [setting, value, expected] of [
        [undefined, undefined, '1'], ['OMP_NUM_THREADS', '3', '3'],
        ['GOTO_NUM_THREADS', '2', '2'], ['OPENBLAS_NUM_THREADS', '4', '4']
      ] as const) {
        names.forEach(name => { delete process.env[name] })
        if (setting) process.env[setting] = value
        const supervisor = new EngineSupervisor({
          app: { isPackaged }, paths, logger: new MemoryLogger(),
          spawnProcess: ((_command: string, _args: string[], options: SpawnOptions) => {
            expect(options.env?.OPENBLAS_NUM_THREADS).toBe(expected)
            const child = new FakeChild()
            queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
            return child
          }) as never,
          reservePort: async () => 8123, fetchImpl: healthyFetch()
        })
        await expect(supervisor.start()).resolves.toMatchObject({ state: 'READY' })
      }
    } finally {
      names.forEach((name, index) => {
        if (original[index] === undefined) delete process.env[name]
        else process.env[name] = original[index]
      })
    }
  })

  it('validates READY payloads strictly and bounds partial output buffers', () => {
    expect(engineSupervisorInternals.parseReadyLine(ready(8123), 8123)).toMatchObject({ event: 'ENGINE_READY', port: 8123 })
    expect(engineSupervisorInternals.parseReadyLine(ready(8123), 8123, 1234)).toMatchObject({ event: 'ENGINE_READY', pid: 1234 })
    expect(engineSupervisorInternals.parseReadyLine(ready(8123), 8123, 4321)).toBeNull()
    expect(engineSupervisorInternals.parseReadyLine(JSON.stringify({ event: 'ENGINE_READY', host: '127.0.0.1', port: 8123, pid: 5678, launcher_pid: 4321, desktop: true }), 8123, 4321)).toMatchObject({ pid: 5678, launcher_pid: 4321 })
    expect(engineSupervisorInternals.parseReadyLine(JSON.stringify({ event: 'ENGINE_READY', host: '127.0.0.1', port: 8123, pid: 5678, launcher_pid: 1111, desktop: true }), 8123, 4321)).toBeNull()
    expect(engineSupervisorInternals.parseReadyLine(JSON.stringify({ event: 'ENGINE_READY', host: '127.0.0.1', port: 8123, pid: 0, desktop: true }), 8123)).toBeNull()
    expect(engineSupervisorInternals.parseReadyLine('{bad json', 8123)).toBeNull()
    expect(engineSupervisorInternals.parseReadyLine(ready(8124), 8123)).toBeNull()
    expect(engineSupervisorInternals.normalizeLineBuffer('', Buffer.from('x'.repeat(10)), 4)).toMatchObject({ rest: 'xxxx', truncated: true })
  })

  it('spawns without shell, keeps the secret out of args, neutralizes packaged Python env, and reaches READY', async () => {
    const children: FakeChild[] = []
    const spawnProcess = vi.fn((command, args, options) => {
      const child = new FakeChild()
      children.push(child)
      expect(command).toBe(paths.engineExecutable)
      expect(options.shell).toBe(false)
      expect(options.windowsHide).toBe(true)
      expect(args.join(' ')).not.toContain('OPTIONMESH_DESKTOP_SECRET')
      expect(args).not.toContain('--secret')
      expect(String(options.env?.OPTIONMESH_DESKTOP_SECRET)).toHaveLength(43)
      expect(options.env?.PYTHONHOME).toBeUndefined()
      expect(options.env?.PYTHONPATH).toBeUndefined()
      queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
      return child
    })
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      expect(url).toBe('http://127.0.0.1:8123/api/desktop/health')
      expect((init?.headers as Record<string, string>)['X-OptionMesh-Desktop-Secret']).toHaveLength(43)
      return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } })
    }) as unknown as typeof fetch
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      spawnProcess: spawnProcess as never,
      reservePort: async () => 8123,
      fetchImpl
    })

    await expect(supervisor.start()).resolves.toMatchObject({ state: 'READY', ready: true })
    expect(children).toHaveLength(1)
  })

  it('kills the child after invalid READY and fails when restart budget is exhausted', async () => {
    const children: FakeChild[] = []
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      maxRestarts: 0,
      readyTimeoutMs: 50,
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write('{"event":"ENGINE_READY","host":"0.0.0.0","port":8123,"pid":1,"desktop":true}\n'))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl: vi.fn() as unknown as typeof fetch
    })

    await expect(supervisor.start()).resolves.toMatchObject({ state: 'FAILED', ready: false })
    expect(children[0]?.killed).toBe(true)
  })

  it('does not retry repeatedly after the restart budget is exhausted', async () => {
    const spawnProcess = vi.fn(() => {
      const child = new FakeChild()
      queueMicrotask(() => child.stdout.write('{"event":"ENGINE_READY","host":"0.0.0.0","port":8123,"pid":1,"desktop":true}\n'))
      return child
    })
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      maxRestarts: 0,
      readyTimeoutMs: 50,
      spawnProcess: spawnProcess as never,
      reservePort: async () => 8123,
      fetchImpl: vi.fn() as unknown as typeof fetch
    })

    await supervisor.start()
    await supervisor.onResumeOrNetworkChange()
    await supervisor.onResumeOrNetworkChange()

    expect(spawnProcess).toHaveBeenCalledTimes(1)
    expect(supervisor.status()).toMatchObject({ state: 'FAILED' })
  })

  it('kills the child after health failure before retrying or failing', async () => {
    const children: FakeChild[] = []
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      maxRestarts: 0,
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl: vi.fn(async () => new Response(JSON.stringify({ ok: false }), { status: 503 })) as unknown as typeof fetch
    })

    await expect(supervisor.start()).resolves.toMatchObject({ state: 'FAILED', ready: false })
    expect(children[0]?.killed).toBe(true)
  })

  it('serializes concurrent starts to a single spawn', async () => {
    const spawnProcess = vi.fn(() => {
      const child = new FakeChild()
      setTimeout(() => child.stdout.write(`${ready(8123)}\n`), 5)
      return child
    })
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      spawnProcess: spawnProcess as never,
      reservePort: async () => 8123,
      fetchImpl: healthyFetch()
    })

    await Promise.all([supervisor.start(), supervisor.start()])

    expect(spawnProcess).toHaveBeenCalledTimes(1)
    expect(supervisor.status()).toMatchObject({ state: 'READY' })
  })

  it('bounds repeated READY crash restarts and finishes FAILED after the budget is exhausted', async () => {
    const children: FakeChild[] = []
    const spawnProcess = vi.fn(() => {
      const child = new FakeChild()
      children.push(child)
      queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
      return child
    })
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      maxRestarts: 2,
      backoffMs: 0,
      sleep: async () => undefined,
      spawnProcess: spawnProcess as never,
      reservePort: async () => 8123,
      fetchImpl: healthyFetch()
    })

    await supervisor.start()
    children[0]?.emit('exit', 1, null)
    await new Promise((resolve) => setTimeout(resolve, 0))
    children[1]?.emit('exit', 1, null)
    await new Promise((resolve) => setTimeout(resolve, 0))
    children[2]?.emit('exit', 1, null)
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(spawnProcess).toHaveBeenCalledTimes(3)
    expect(supervisor.status()).toMatchObject({
      state: 'FAILED',
      restartCount: 2,
      lastError: 'Engine restart budget exhausted'
    })
  })

  it('uses authenticated graceful shutdown and only kills after timeout', async () => {
    const children: FakeChild[] = []
    const fetchImpl = vi.fn(async (url: string) => {
      if (url.endsWith('/api/desktop/shutdown')) setTimeout(() => children[0]?.emit('exit', 0, null), 0)
      return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } })
    }) as unknown as typeof fetch
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl
    })

    await supervisor.start()
    await supervisor.shutdown()

    expect(fetchImpl).toHaveBeenCalledWith(
      'http://127.0.0.1:8123/api/desktop/shutdown',
      expect.objectContaining({ method: 'POST' })
    )
    expect(children[0]?.killed).toBe(false)
    expect(supervisor.status()).toMatchObject({ state: 'STOPPED' })
  })

  it.each([6_000, 100_000])('allows request draining and final persistence before graceful exit at %sms', async (exitAfterMs) => {
    vi.useFakeTimers()
    try {
      const child = new FakeChild()
      const fetchImpl = vi.fn(async (url: string) => {
        if (url.endsWith('/api/desktop/shutdown')) setTimeout(() => child.emit('exit', 0, null), exitAfterMs)
        return new Response(JSON.stringify({ ok: true }), { status: 200 })
      }) as unknown as typeof fetch
      const supervisor = new EngineSupervisor({
        app: { isPackaged: true }, paths, logger: new MemoryLogger(),
        spawnProcess: (() => {
          queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
          return child
        }) as never,
        reservePort: async () => 8123, fetchImpl
      })
      await supervisor.start()
      const closing = supervisor.shutdown()
      await vi.advanceTimersByTimeAsync(5_000)
      expect(child.killed).toBe(false)
      await vi.advanceTimersByTimeAsync(exitAfterMs - 5_000)
      await closing
      expect(child.exitCode).toBe(0)
      expect(child.killed).toBe(false)
      expect(supervisor.status()).toMatchObject({ state: 'STOPPED' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('bounds the default graceful wait without abandoning an unresponsive engine', async () => {
    vi.useFakeTimers()
    try {
      const child = new FakeChild()
      const supervisor = new EngineSupervisor({
        app: { isPackaged: true }, paths, logger: new MemoryLogger(),
        spawnProcess: (() => {
          queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
          return child
        }) as never,
        reservePort: async () => 8123, fetchImpl: healthyFetch()
      })
      await supervisor.start()
      const closing = supervisor.shutdown()
      const refused = expect(closing).rejects.toThrow('Shutdown not confirmed')
      await vi.advanceTimersByTimeAsync(109_999)
      expect(child.killed).toBe(false)
      await vi.advanceTimersByTimeAsync(1)
      await refused
      expect(child.killed).toBe(false)
      expect(supervisor.status()).toMatchObject({ state: 'FAILED' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not kill when the child already exited before waitForExit subscribes', async () => {
    const children: FakeChild[] = []
    const fetchImpl = vi.fn(async (url: string) => {
      if (url.endsWith('/api/desktop/shutdown')) children[0]?.emit('exit', 0, null)
      return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } })
    }) as unknown as typeof fetch
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      shutdownTimeoutMs: 1,
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl
    })

    await supervisor.start()
    await supervisor.shutdown()

    expect(children[0]?.killed).toBe(false)
    expect(supervisor.status()).toMatchObject({ state: 'STOPPED' })
  })

  it('retains the child when graceful shutdown times out and prevents destructive retry', async () => {
    const children: FakeChild[] = []
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      shutdownTimeoutMs: 1,
      spawnProcess: (() => {
        const child = new FakeChild()
        children.push(child)
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl: vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } })) as unknown as typeof fetch
    })

    await supervisor.start()
    await expect(supervisor.shutdown()).rejects.toThrow('Shutdown not confirmed')
    await supervisor.retry()

    expect(children[0]?.killed).toBe(false)
    expect(supervisor.status().state).toBe('FAILED')
  })

  it('never reports STOPPED for an unconfirmed durable shutdown', async () => {
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      shutdownTimeoutMs: 1,
      spawnProcess: (() => {
        const child = new UnkillableChild()
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      reservePort: async () => 8123,
      fetchImpl: vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } })) as unknown as typeof fetch
    })

    await supervisor.start()
    await expect(supervisor.shutdown()).rejects.toThrow('Shutdown not confirmed')

    expect(supervisor.status()).toMatchObject({ state: 'FAILED' })
  })

  it.each([503, 200])('preserves a refused drain or a failed engine exit (HTTP %s)', async (status) => {
    const child = new FakeChild()
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true }, paths, logger: new MemoryLogger(),
      reservePort: async () => 8123,
      spawnProcess: (() => {
        queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
        return child
      }) as never,
      fetchImpl: vi.fn(async (url: string) => {
        if (url.endsWith('/api/desktop/shutdown')) {
          if (status === 200) child.emit('exit', 1, null)
          return new Response('{}', { status })
        }
        return new Response('{"ok":true}', { status: 200 })
      }) as unknown as typeof fetch,
    })
    await supervisor.start()
    await expect(supervisor.shutdown()).rejects.toThrow()
    expect(child.killed).toBe(false)
    expect(supervisor.status().state).toBe('FAILED')
    if (status === 200) {
      await supervisor.shutdown()
      expect(supervisor.status().state).toBe('STOPPED')
    }
  })

  it('keeps a healthy replacement alive after an explicit retry', async () => {
    const children: FakeChild[] = []
    const spawnProcess = vi.fn(() => {
      const child = new FakeChild()
      children.push(child)
      queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
      return child
    })
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true }, paths, logger: new MemoryLogger(),
      backoffMs: 0, sleep: async () => undefined,
      spawnProcess: spawnProcess as never, reservePort: async () => 8123,
      fetchImpl: healthyFetch()
    })
    await supervisor.start()
    for (let retry = 1; retry <= 2; retry++) {
      await supervisor.retry()
      await new Promise((resolve) => setTimeout(resolve, 0))
      expect(spawnProcess).toHaveBeenCalledTimes(retry + 1)
      expect(children.at(-1)?.killed).toBe(false)
      expect(supervisor.status()).toMatchObject({ state: 'READY', restartCount: 0 })
    }
  })

  it('allows only an explicit user retry to reset an exhausted restart budget', async () => {
    const children: FakeChild[] = []
    const spawnProcess = vi.fn(() => {
      const child = new FakeChild()
      children.push(child)
      queueMicrotask(() => child.stdout.write(`${ready(8123)}\n`))
      return child
    })
    const supervisor = new EngineSupervisor({
      app: { isPackaged: true },
      paths,
      logger: new MemoryLogger(),
      maxRestarts: 1,
      backoffMs: 0,
      sleep: async () => undefined,
      spawnProcess: spawnProcess as never,
      reservePort: async () => 8123,
      fetchImpl: healthyFetch()
    })

    await supervisor.start()
    children[0]?.emit('exit', 1, null)
    await new Promise((resolve) => setTimeout(resolve, 0))
    children[1]?.emit('exit', 1, null)
    await new Promise((resolve) => setTimeout(resolve, 0))
    await supervisor.onResumeOrNetworkChange()

    expect(spawnProcess).toHaveBeenCalledTimes(2)
    expect(supervisor.status()).toMatchObject({ state: 'FAILED', restartCount: 1 })

    await supervisor.retry()

    expect(spawnProcess).toHaveBeenCalledTimes(3)
    expect(supervisor.status()).toMatchObject({ state: 'READY', restartCount: 0 })
  })
})
