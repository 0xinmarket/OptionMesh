import { EventEmitter } from 'node:events'
import { describe, expect, it, vi } from 'vitest'
import { ApiBridge } from '../src/main/apiBridge.js'

const sessionId = 'A'.repeat(24)

function engine() {
  return {
    baseUrl: () => 'http://127.0.0.1:4567',
    desktopHeaders: () => ({ 'X-OptionMesh-Desktop-Secret': 'S'.repeat(43) }),
    websocketProtocol: () => `optionmesh.desktop.${'S'.repeat(43)}`,
    status: () => ({ state: 'READY' as const, ready: true, degraded: false, restartCount: 0 }),
    retry: vi.fn(async () => ({ state: 'READY' as const, ready: true, degraded: false, restartCount: 0 }))
  }
}

class FakeWebSocket extends EventEmitter {
  static OPEN = 1
  readyState = 1
  sent: string[] = []
  closed = false
  constructor(readonly url: string, readonly protocols: string[]) {
    super()
  }
  addEventListener(event: string, listener: (...args: unknown[]) => void): void {
    this.on(event, listener)
  }
  send(payload: string): void {
    this.sent.push(payload)
  }
  close(): void {
    this.closed = true
    this.emit('close', { code: 1000, reason: '' })
  }
}

function sender() {
  return {
    send: vi.fn(),
    once: vi.fn(),
    removeListener: vi.fn(),
    isDestroyed: vi.fn(() => false)
  }
}

describe('ApiBridge', () => {
  it('rejects new IPC work during shutdown and restores access after a refused drain', async () => {
    const handlers = new Map<string, (...args: unknown[]) => unknown>()
    const fetchImpl = vi.fn(async () => new Response('{"ok":true}', { status: 200 }))
    const bridge = new ApiBridge(engine(), fetchImpl as unknown as typeof fetch)
    bridge.register({ handle: (channel: string, handler: (...args: unknown[]) => unknown) => handlers.set(channel, handler) } as never)
    const event = { senderFrame: { url: 'app://optionmesh/index.html' }, sender: sender() }
    bridge.setStopping(true)
    await expect(Promise.resolve().then(() => handlers.get('optionmesh:api:request')?.(event, { path: '/api/v1/bootstrap' }))).rejects.toThrow('Local runtime is stopping')
    expect(fetchImpl).not.toHaveBeenCalled()
    bridge.setStopping(false)
    const result = await handlers.get('optionmesh:api:request')?.(event, { path: '/api/v1/bootstrap' })
    expect(result).toMatchObject({ ok: true })
  })

  it('requests uncompressed loopback JSON without changing authentication or values', async () => {
    const fetchImpl = vi.fn(async (_url: string, init: RequestInit) => {
      const headers = new Headers(init.headers)
      expect(headers.get('Accept-Encoding')).toBe('identity')
      expect(headers.get('X-OptionMesh-Desktop-Secret')).toBe('S'.repeat(43))
      expect(headers.get('X-Terminal-Session')).toBe(sessionId)
      return new Response('{"iv":null,"volume":0}', {headers: {'content-type': 'application/json'}})
    }) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)
    await expect(bridge.request({path: '/api/v1/chain', headers: {'Accept-Encoding': 'gzip', 'X-Terminal-Session': sessionId}}))
      .resolves.toEqual({ok: true, status: 200, data: {iv: null, volume: 0}})
    expect(fetchImpl).toHaveBeenCalledOnce()
  })

  it('transfers requested JSON text unchanged without a decoded object copy', async () => {
    const jsonBody = '{"records":[{"iv":null,"volume":0,"label":"échéance"}],"generation":"g1"}'
    const fetchImpl = vi.fn(async () => new Response(jsonBody, {
      status: 503, headers: { 'content-type': 'application/json' }
    })) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)
    await expect(bridge.request({ path: '/api/v1/chain', responseFormat: 'json-text' }))
      .resolves.toEqual({ ok: false, status: 503, jsonBody })
    await expect(bridge.request({ path: '/api/v1/chain' }))
      .resolves.toEqual({ ok: false, status: 503, data: JSON.parse(jsonBody) })
  })

  it('rejects every privileged IPC operation from an untrusted document', async () => {
    const handlers = new Map<string, (...args: unknown[]) => unknown>()
    const ipcMain = { handle: (channel: string, handler: (...args: unknown[]) => unknown) => handlers.set(channel, handler) }
    const bridge = new ApiBridge(engine(), vi.fn() as unknown as typeof fetch)
    bridge.register(ipcMain as never)
    const event = { senderFrame: { url: 'https://example.test/' }, sender: sender() }

    for (const channel of [
      'optionmesh:api:request',
      'optionmesh:api:cancel',
      'optionmesh:engine:status',
      'optionmesh:engine:retry',
      'optionmesh:ws:open',
      'optionmesh:ws:send',
      'optionmesh:ws:close'
    ]) {
      await expect(Promise.resolve().then(() => handlers.get(channel)?.(event, {}))).rejects.toThrow(/untrusted/i)
    }
  })

  it('injects the desktop capability and forwards only allowlisted HTTP requests', async () => {
    const fetchImpl = vi.fn(async (_url: string, init?: RequestInit) => {
      const headers = init?.headers as Headers
      expect(headers.get('X-OptionMesh-Desktop-Secret')).toHaveLength(43)
      expect(headers.get('x-terminal-session')).toBe('session-1')
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' }
      })
    }) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)

    const response = await bridge.request({
      path: '/api/v1/catalog',
      headers: { 'x-terminal-session': 'session-1' },
      query: { symbol: 'BTC', venues: ['deribit', 'okx'] }
    })

    expect(response).toEqual({ ok: true, status: 200, data: { ok: true } })
    expect(fetchImpl).toHaveBeenCalledWith(
      'http://127.0.0.1:4567/api/v1/catalog?symbol=BTC&venues=deribit&venues=okx',
      expect.objectContaining({ method: 'GET' })
    )
  })

  it('rejects the removed VPIN endpoints before contacting the engine', async () => {
    const fetchImpl = vi.fn(async () => new Response('{}', {
      headers: { 'content-type': 'application/json' }
    })) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)

    for (const prefix of ['/api', '/api/v1']) {
      for (const suffix of ['', '/history', '/backfill/retry']) {
        await expect(bridge.request({
          method: suffix === '/backfill/retry' ? 'POST' : 'GET',
          path: `${prefix}/vpin-radar${suffix}`,
          query: { symbol: 'BTC' }
        })).resolves.toMatchObject({ ok: false, error: expect.stringContaining('not allowlisted') })
      }
    }
    expect(fetchImpl).not.toHaveBeenCalled()
  })

  it('rejects arbitrary URLs, renderer-supplied auth/origin headers, oversized query, and GET bodies', async () => {
    const bridge = new ApiBridge(engine(), vi.fn() as unknown as typeof fetch)

    await expect(bridge.request({ path: 'https://example.com/api/v1/catalog' })).resolves.toMatchObject({
      ok: false,
      error: expect.stringContaining('Absolute API URLs')
    })
    await expect(bridge.request({ path: '/api/v1/catalog', headers: { Authorization: 'Bearer x' } })).resolves.toMatchObject({
      ok: false,
      error: expect.stringContaining('Header is not allowed')
    })
    await expect(bridge.request({ path: '/api/v1/catalog', headers: { Origin: 'app://optionmesh' } })).resolves.toMatchObject({
      ok: false,
      error: expect.stringContaining('Header is not allowed')
    })
    await expect(bridge.request({ path: '/api/v1/catalog', query: { q: 'x'.repeat(9_000) } })).resolves.toMatchObject({
      ok: false,
      error: expect.stringContaining('Query is too large')
    })
    await expect(bridge.request({ path: '/api/v1/catalog', body: { unexpected: true } })).resolves.toMatchObject({
      ok: false,
      error: expect.stringContaining('GET requests cannot include a body')
    })
  })

  it('aborts an in-flight HTTP request by bounded renderer request id', async () => {
    let signal: AbortSignal | undefined
    const fetchImpl = vi.fn((_url: string, init?: RequestInit) => {
      signal = init?.signal ?? undefined
      return new Promise<Response>((_resolve, reject) => {
        signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
      })
    }) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)

    const pending = bridge.request({ path: '/api/v1/catalog', requestId: 'request_12345678', timeoutMs: 10_000 })
    await vi.waitFor(() => expect(signal).toBeDefined())

    expect(bridge.cancelRequest('request_12345678')).toEqual({ ok: true })
    await expect(pending).resolves.toMatchObject({ ok: false, status: 0, error: expect.stringContaining('aborted') })
    expect(signal?.aborted).toBe(true)
    expect(bridge.cancelRequest('request_12345678')).toEqual({ ok: false })
    expect(bridge.cancelRequest('../bad')).toEqual({ ok: false })
  })

  it('removes the renderer destroyed cancellation listener after an HTTP request settles', async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { 'content-type': 'application/json' }
    })) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)
    const sender = { once: vi.fn(), removeListener: vi.fn() }

    await bridge.request({ path: '/api/v1/catalog', requestId: 'request_cleanup_1' }, sender)

    expect(sender.once).toHaveBeenCalledWith('destroyed', expect.any(Function))
    expect(sender.removeListener).toHaveBeenCalledWith('destroyed', sender.once.mock.calls[0]?.[1])
  })

  it('uses one destroyed listener for concurrent requests from the same renderer', async () => {
    let release!: () => void
    const pendingResponse = new Promise<void>((resolve) => { release = resolve })
    const fetchImpl = vi.fn(async () => {
      await pendingResponse
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' }
      })
    }) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)
    const target = { once: vi.fn(), removeListener: vi.fn() }

    const requests = Array.from({ length: 20 }, (_, index) => bridge.request({
      path: '/api/v1/catalog',
      requestId: 'request_concurrent_' + index
    }, target))
    await vi.waitFor(() => expect(fetchImpl).toHaveBeenCalledTimes(20))

    expect(target.once.mock.calls.map(([event]) => String(event))).toEqual(['destroyed', 'did-start-navigation'])
    release()
    await Promise.all(requests)
    expect(target.removeListener.mock.calls.map(([event]) => String(event))).toEqual(['destroyed', 'did-start-navigation'])
  })

  it.each([undefined, 'json-text'] as const)('cancels an oversized response for format %s', async (responseFormat) => {
    let cancelled = false
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new Uint8Array(32 * 1024 ** 2 + 1))
      },
      cancel() {
        cancelled = true
      }
    })
    const fetchImpl = vi.fn(async () => new Response(body, {
      status: 200,
      headers: { 'content-type': 'application/json' }
    })) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)

    await expect(bridge.request({ path: '/api/v1/catalog', ...(responseFormat ? { responseFormat } : {}) })).resolves.toMatchObject({
      ok: false,
      error: expect.stringContaining('Response is too large')
    })
    expect(cancelled).toBe(true)
  })

  it('accepts a valid local API payload above the former 5 MB ceiling', async () => {
    const payload = { rows: ['x'.repeat(6_000_000)] }
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    })) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)

    await expect(bridge.request({ path: '/api/v1/chain' })).resolves.toMatchObject({
      ok: true,
      status: 200,
      data: payload,
    })
  })

  it('opens WebSockets only with exact path, bounded session id, and all backend subprotocols', () => {
    const original = globalThis.WebSocket
    const sockets: FakeWebSocket[] = []
    globalThis.WebSocket = class extends FakeWebSocket {
      constructor(url: string, protocols: string[]) {
        super(url, protocols)
        sockets.push(this)
      }
    } as unknown as typeof WebSocket
    try {
      const bridge = new ApiBridge(engine())
      const target = sender()
      const { id } = bridge.openSocket(target, { socketId: 'socket_candles_1', path: '/api/v1/ws/candles', sessionId, query: { symbol: 'BTC' } })

      expect(id).toBe('socket_candles_1')
      expect(sockets[0]?.url).toBe('ws://127.0.0.1:4567/api/v1/ws/candles?symbol=BTC')
      expect(sockets[0]?.protocols).toEqual([
        `optionmesh.desktop.${'S'.repeat(43)}`,
        'optionmesh.v1',
        `optionmesh.session.${sessionId}`
      ])
      expect(target.once).toHaveBeenCalledWith('destroyed', expect.any(Function))
      const onDestroyed = target.once.mock.calls[0]?.[1] as () => void
      onDestroyed()
      expect(sockets[0]?.closed).toBe(true)
      expect(target.removeListener).toHaveBeenCalledWith('destroyed', onDestroyed)
    } finally {
      globalThis.WebSocket = original
    }
  })

  it('rejects duplicate renderer WebSocket ids and preserves raw string sends', () => {
    const original = globalThis.WebSocket
    const sockets: FakeWebSocket[] = []
    globalThis.WebSocket = class extends FakeWebSocket {
      constructor(url: string, protocols: string[]) {
        super(url, protocols)
        sockets.push(this)
      }
    } as unknown as typeof WebSocket
    try {
      const bridge = new ApiBridge(engine())
      const target = sender()
      bridge.openSocket(target, { socketId: 'socket_unique_1', path: '/api/v1/ws/candles', sessionId })
      expect(() => bridge.openSocket(target, { socketId: 'socket_unique_1', path: '/api/v1/ws/candles', sessionId })).toThrow('WebSocket socket id already exists')

      expect(bridge.sendSocket('socket_unique_1', 'ping')).toEqual({ ok: true })
      expect(sockets[0]?.sent).toEqual(['ping'])
    } finally {
      globalThis.WebSocket = original
    }
  })

  it('invalidates all in-flight requests and established WebSockets', async () => {
    const original = globalThis.WebSocket
    const sockets: FakeWebSocket[] = []
    globalThis.WebSocket = class extends FakeWebSocket {
      constructor(url: string, protocols: string[]) {
        super(url, protocols)
        sockets.push(this)
      }
    } as unknown as typeof WebSocket
    let signal: AbortSignal | undefined
    const fetchImpl = vi.fn((_url: string, init?: RequestInit) => {
      signal = init?.signal ?? undefined
      return new Promise<Response>((_resolve, reject) => {
        signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
      })
    }) as unknown as typeof fetch
    try {
      const bridge = new ApiBridge(engine(), fetchImpl)
      const pending = bridge.request({ path: '/api/v1/catalog', requestId: 'request_invalidate_1' })
      bridge.openSocket(sender(), { socketId: 'socket_invalidate_1', path: '/api/v1/ws/candles', sessionId })
      await vi.waitFor(() => expect(signal).toBeDefined())

      bridge.invalidate()

      expect(signal?.aborted).toBe(true)
      expect(sockets[0]?.closed).toBe(true)
      await expect(pending).resolves.toMatchObject({ ok: false, status: 0 })
    } finally {
      globalThis.WebSocket = original
    }
  })

  it('removes destroyed listeners on normal WebSocket close and does not emit to destroyed senders', () => {
    const original = globalThis.WebSocket
    const sockets: FakeWebSocket[] = []
    globalThis.WebSocket = class extends FakeWebSocket {
      constructor(url: string, protocols: string[]) {
        super(url, protocols)
        sockets.push(this)
      }
    } as unknown as typeof WebSocket
    try {
      const bridge = new ApiBridge(engine())
      const target = sender()
      target.isDestroyed.mockReturnValue(true)
      bridge.openSocket(target, { socketId: 'socket_cleanup_1', path: '/api/v1/ws/candles', sessionId })
      const onDestroyed = target.once.mock.calls[0]?.[1] as () => void

      sockets[0]?.emit('close', { code: 1000, reason: 'done' })

      expect(target.removeListener).toHaveBeenCalledWith('destroyed', onDestroyed)
      expect(target.send).not.toHaveBeenCalled()
    } finally {
      globalThis.WebSocket = original
    }
  })

  it('keeps SPA sockets but releases the old document on each main-frame reload', () => {
    const original = globalThis.WebSocket
    const sockets: FakeWebSocket[] = []
    globalThis.WebSocket = class extends FakeWebSocket {
      constructor(url: string, protocols: string[]) {
        super(url, protocols)
        sockets.push(this)
      }
    } as unknown as typeof WebSocket
    const target = Object.assign(new EventEmitter(), { send: vi.fn(), isDestroyed: () => false })
    try {
      const bridge = new ApiBridge(engine())
      for (let index = 0; index < 10; index++) {
        bridge.openSocket(target as never, { socketId: 'socket_reload_1', path: '/api/v1/ws/candles', sessionId })
        const socket = sockets[index]!
        if (index > 0) {
          const previous = sockets[index - 1]!
          target.send.mockClear()
          previous.emit('close', { code: 1000, reason: 'late old close' })
          previous.emit('message', { data: '{"oldDocument":true}' })
          expect(target.send).not.toHaveBeenCalled()
          expect(bridge.sendSocket('socket_reload_1', 'still current')).toEqual({ ok: true })
          expect(socket.sent).toEqual(['still current'])
        }
        target.emit('did-start-navigation', { isSameDocument: true, isMainFrame: true })
        target.emit('did-start-navigation', { isSameDocument: false, isMainFrame: false })
        expect(socket.closed).toBe(false)
        target.emit('did-start-navigation', { isSameDocument: false, isMainFrame: true })
        expect(socket.closed).toBe(true)
        target.send.mockClear()
        socket.emit('message', { data: '{"oldDocument":true}' })
        expect(target.send).not.toHaveBeenCalled()
      }
      expect(target.listenerCount('destroyed')).toBe(0)
      expect(target.listenerCount('did-start-navigation')).toBe(0)
    } finally {
      globalThis.WebSocket = original
    }
  })

  it('aborts old document requests without allowing their late completion to cancel reused ids', async () => {
    const pending: { resolve: (response: Response) => void; signal: AbortSignal }[] = []
    const fetchImpl = vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((resolve) => {
      pending.push({ resolve, signal: init!.signal as AbortSignal })
    })) as unknown as typeof fetch
    const target = new EventEmitter()
    const bridge = new ApiBridge(engine(), fetchImpl)
    const request = { path: '/api/v1/catalog', requestId: 'request_reloaded_1' }
    const old = bridge.request(request, target as never)
    target.emit('did-start-navigation', { isSameDocument: false, isMainFrame: true })
    expect(pending[0]!.signal.aborted).toBe(true)
    const current = bridge.request(request, target as never)
    pending[0]!.resolve(new Response('{"old":true}', { headers: { 'content-type': 'application/json' } }))
    await expect(old).resolves.toMatchObject({ ok: false, status: 0 })
    expect(bridge.cancelRequest(request.requestId)).toEqual({ ok: true })
    expect(pending[1]!.signal.aborted).toBe(true)
    pending[1]!.resolve(new Response('{}'))
    await expect(current).resolves.toMatchObject({ ok: false, status: 0 })
    expect(target.listenerCount('destroyed')).toBe(0)
    expect(target.listenerCount('did-start-navigation')).toBe(0)
  })

  it('rejects a duplicate request without removing the original cancellation handle', async () => {
    let signal!: AbortSignal
    const fetchImpl = vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      signal = init!.signal as AbortSignal
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    })) as unknown as typeof fetch
    const bridge = new ApiBridge(engine(), fetchImpl)
    const request = { path: '/api/v1/catalog', requestId: 'request_duplicate_1' }
    const original = bridge.request(request)
    await expect(bridge.request(request)).resolves.toMatchObject({ ok: false, error: 'Request id is already in flight' })
    expect(bridge.cancelRequest(request.requestId)).toEqual({ ok: true })
    await expect(original).resolves.toMatchObject({ ok: false, status: 0 })
  })

  it('also cancels document requests whose caller did not supply a cancellation id', async () => {
    let signal!: AbortSignal
    const fetchImpl = vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      signal = init!.signal as AbortSignal
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    })) as unknown as typeof fetch
    const target = new EventEmitter()
    const bridge = new ApiBridge(engine(), fetchImpl)
    const pending = bridge.request({ path: '/api/v1/catalog' }, target as never)
    target.emit('did-start-navigation', { isSameDocument: false, isMainFrame: true })
    expect(signal.aborted).toBe(true)
    await expect(pending).resolves.toMatchObject({ ok: false, status: 0 })
    expect(target.listenerCount('destroyed')).toBe(0)
    expect(target.listenerCount('did-start-navigation')).toBe(0)
  })

  it('rejects non-allowlisted WebSocket routes and malformed sessions', () => {
    const bridge = new ApiBridge(engine())

    expect(() =>
      bridge.openSocket(sender(), { path: '/api/v1/ws/candles'.replace('candles', 'other') as '/api/v1/ws/candles', sessionId })
    ).toThrow('WebSocket path is not allowlisted')
    expect(() => bridge.openSocket(sender(), { path: '/api/v1/ws/candles', sessionId: 'short' })).toThrow('Invalid WebSocket session id')
  })
})
