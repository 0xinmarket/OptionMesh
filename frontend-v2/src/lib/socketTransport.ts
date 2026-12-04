import { desktopBridge } from './desktopBridge'
import { candleStreamUrl, marketUpdateStreamUrl, websocketProtocols } from './api'

export type OptionMeshSocketEvent = Event & {
  data?: unknown
  code?: number
  reason?: string
}

export type OptionMeshSocket = {
  onopen: ((event: Event) => void) | null
  onmessage: ((event: MessageEvent) => void) | null
  onerror: ((event: Event) => void) | null
  onclose: ((event: CloseEvent) => void) | null
  addEventListener(type: 'open' | 'message' | 'error' | 'close', listener: (event: OptionMeshSocketEvent) => void): void
  removeEventListener(type: 'open' | 'message' | 'error' | 'close', listener: (event: OptionMeshSocketEvent) => void): void
  send(payload: string): void
  close(): void
}

function desktopSocketId() {
  const random = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`
  return `oms_${random.replace(/[^A-Za-z0-9_-]/g, '')}`
}

type DesktopSocketOpenRequest = Parameters<NonNullable<ReturnType<typeof desktopBridge>>['ws']['open']>[0]

class DesktopEventSocket implements OptionMeshSocket {
  onopen: ((event: Event) => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null

  private readonly target = new EventTarget()
  private readonly removeBridgeListener: () => void
  private id: string | null = null
  private closed = false

  constructor(request: DesktopSocketOpenRequest) {
    const bridge = desktopBridge()
    if (!bridge) throw new Error('OptionMesh desktop bridge is unavailable.')
    this.id = request.socketId ?? desktopSocketId()
    this.removeBridgeListener = bridge.ws.onEvent((event) => {
      if (event.id !== this.id) return
      if (event.type === 'message') {
        this.emit('message', { data: typeof event.data === 'string' ? event.data : JSON.stringify(event.data) })
      } else if (event.type === 'close') {
        this.closed = true
        this.removeBridgeListener()
        this.emit('close', { code: event.code, reason: event.reason })
      } else {
        this.emit(event.type, { reason: event.reason })
      }
    })
    void bridge.ws.open({ ...request, socketId: this.id }).then(({ id }) => {
      if (id !== this.id) {
        this.emit('error', { reason: 'Desktop WebSocket id mismatch' })
        this.close()
        return
      }
      if (this.closed) void bridge.ws.close(id)
    }).catch((reason: unknown) => {
      this.emit('error', { reason: reason instanceof Error ? reason.message : String(reason) })
      this.close()
    })
  }

  addEventListener(type: 'open' | 'message' | 'error' | 'close', listener: (event: OptionMeshSocketEvent) => void): void {
    this.target.addEventListener(type, listener as EventListener)
  }

  removeEventListener(type: 'open' | 'message' | 'error' | 'close', listener: (event: OptionMeshSocketEvent) => void): void {
    this.target.removeEventListener(type, listener as EventListener)
  }

  send(payload: string): void {
    const bridge = desktopBridge()
    if (!bridge || !this.id || this.closed) return
    let decoded: unknown = payload
    try { decoded = JSON.parse(payload) } catch { /* Preserve non-JSON string payloads. */ }
    void bridge.ws.send(this.id, decoded)
  }

  close(): void {
    if (this.closed) return
    this.closed = true
    this.removeBridgeListener()
    const bridge = desktopBridge()
    if (bridge && this.id) void bridge.ws.close(this.id)
    this.emit('close', { code: 1000, reason: 'closed' })
  }

  private emit(type: 'open' | 'message' | 'error' | 'close', fields: { data?: unknown; code?: number; reason?: string } = {}): void {
    const event = new Event(type) as OptionMeshSocketEvent
    Object.assign(event, fields)
    this.target.dispatchEvent(event)
    if (type === 'open') this.onopen?.(event)
    if (type === 'message') this.onmessage?.(event as MessageEvent)
    if (type === 'error') this.onerror?.(event)
    if (type === 'close') this.onclose?.(event as CloseEvent)
  }
}

export function openMarketUpdateStream(sessionId: string): OptionMeshSocket {
  const bridge = desktopBridge()
  if (bridge) return new DesktopEventSocket({ socketId: desktopSocketId(), path: '/api/v1/ws/market-updates', sessionId })
  return new WebSocket(marketUpdateStreamUrl(), websocketProtocols(sessionId))
}

export function openCandleStream(symbol: string, interval: string, sessionId: string): OptionMeshSocket {
  const bridge = desktopBridge()
  if (bridge) return new DesktopEventSocket({ socketId: desktopSocketId(), path: '/api/v1/ws/candles', sessionId, query: { symbol, interval } })
  return new WebSocket(candleStreamUrl(symbol, interval), websocketProtocols(sessionId))
}
