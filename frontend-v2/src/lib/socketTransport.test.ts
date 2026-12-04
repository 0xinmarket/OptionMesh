import { afterEach, describe, expect, test, vi } from 'vitest'
import { openCandleStream, openMarketUpdateStream } from './socketTransport'

const sessionId = 'issued-session-abcdef1234567890'
type BridgeEvent = { id: string; type: 'open' | 'message' | 'close'; data?: unknown; code?: number; reason?: string }
type BridgeEventCallback = (event: BridgeEvent) => void

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('adaptive WebSocket transport', () => {
  test('keeps browser WebSockets native with application and session protocols', () => {
    const sockets: Array<{ url: string; protocols: string[] }> = []
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5174' } })
    vi.stubGlobal('WebSocket', class {
      onopen = null
      onmessage = null
      onerror = null
      onclose = null
      constructor(readonly url: string, readonly protocols: string[]) {
        sockets.push({ url, protocols })
      }
      addEventListener() { return undefined }
      removeEventListener() { return undefined }
      send() { return undefined }
      close() { return undefined }
    })

    openMarketUpdateStream(sessionId)

    expect(sockets[0]).toEqual({
      url: 'ws://127.0.0.1:5174/api/v1/ws/market-updates',
      protocols: ['optionmesh.v1', `optionmesh.session.${sessionId}`],
    })
  })

  test('opens desktop candles through the bridge and cleans up listeners on close', async () => {
    let bridgeEvent: BridgeEventCallback = () => undefined
    const remove = vi.fn()
    const open = vi.fn(async (request: { socketId: string }) => ({ id: request.socketId }))
    const close = vi.fn(async () => ({ ok: true }))
    vi.stubGlobal('window', {
      location: { origin: 'app://optionmesh' },
      optionmesh: {
        api: { request: vi.fn(), cancel: vi.fn() },
        engine: { status: vi.fn(), retry: vi.fn() },
        ws: {
          open,
          send: vi.fn(),
          close,
          onEvent: vi.fn((callback: BridgeEventCallback) => {
            bridgeEvent = callback
            return remove
          }),
        },
      },
    })

    const socket = openCandleStream('BTC', '1m', sessionId)
    const messages: unknown[] = []
    socket.addEventListener('message', (event) => messages.push(event.data))
    await vi.waitFor(() => expect(open).toHaveBeenCalled())

    expect(open).toHaveBeenCalledWith(expect.objectContaining({
      path: '/api/v1/ws/candles',
      sessionId,
      query: { symbol: 'BTC', interval: '1m' },
      socketId: expect.any(String),
    }))
    const socketId = open.mock.calls[0]?.[0].socketId as string
    bridgeEvent?.({ id: socketId, type: 'message', data: { type: 'heartbeat' } })
    expect(messages).toEqual([JSON.stringify({ type: 'heartbeat' })])

    socket.close()
    expect(close).toHaveBeenCalledWith(socketId)
    expect(remove).toHaveBeenCalled()
  })

  test('ignores desktop WebSocket events for other sockets', async () => {
    let bridgeEvent: BridgeEventCallback = () => undefined
    vi.stubGlobal('window', {
      location: { origin: 'app://optionmesh' },
      optionmesh: {
        api: { request: vi.fn(), cancel: vi.fn() },
        engine: { status: vi.fn(), retry: vi.fn() },
        ws: {
          open: vi.fn(async () => ({ id: 'socket-1' })),
          send: vi.fn(),
          close: vi.fn(async () => ({ ok: true })),
          onEvent: vi.fn((callback: BridgeEventCallback) => {
            bridgeEvent = callback
            return vi.fn()
          }),
        },
      },
    })
    const socket = openCandleStream('ETH', '5m', sessionId)
    const messages: unknown[] = []
    socket.addEventListener('message', (event) => messages.push(event.data))
    await Promise.resolve()

    bridgeEvent?.({ id: 'socket-2', type: 'message', data: { symbol: 'ETH' } })

    expect(messages).toEqual([])
  })

  test('does not lose an immediate desktop open event emitted before open resolves', async () => {
    let observedOpen = false
    let bridgeEvent: BridgeEventCallback = () => undefined
    let socketId = ''
    let resolveOpen: (value: { id: string }) => void = () => undefined
    vi.stubGlobal('window', {
      location: { origin: 'app://optionmesh' },
      optionmesh: {
        api: { request: vi.fn(), cancel: vi.fn() },
        engine: { status: vi.fn(), retry: vi.fn() },
        ws: {
          open: vi.fn((request: { socketId: string }) => {
            socketId = request.socketId
            return new Promise<{ id: string }>((resolve) => { resolveOpen = resolve })
          }),
          send: vi.fn(),
          close: vi.fn(async () => ({ ok: true })),
          onEvent: vi.fn((callback: BridgeEventCallback) => {
            bridgeEvent = callback
            return vi.fn()
          }),
        },
      },
    })
    const socket = openMarketUpdateStream(sessionId)
    socket.addEventListener('open', () => { observedOpen = true })
    await vi.waitFor(() => expect(socketId).not.toBe(''))
    bridgeEvent?.({ id: socketId, type: 'open' })
    resolveOpen?.({ id: socketId })
    await Promise.resolve()

    expect(observedOpen).toBe(true)
  })
})
