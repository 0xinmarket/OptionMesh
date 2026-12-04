import { randomUUID } from 'node:crypto'
import type { IpcMain, WebContents } from 'electron'
import type {
  ApiBridgeRequest,
  ApiBridgeResponse,
  DesktopWebSocketEvent,
  DesktopWebSocketOpenRequest,
  EngineStatus
} from '../shared/contracts.js'
import type { EngineSupervisor } from './engineSupervisor.js'
import { requireTrustedIpcEvent } from './security.js'

const DESKTOP_SECRET_HEADER = 'X-OptionMesh-Desktop-Secret'
const MAX_HEADER_BYTES = 8_192
const MAX_QUERY_BYTES = 8_192
const MAX_BODY_BYTES = 1_000_000
// A real RAW BTC chain is currently ~14 MiB. The bridge remains bounded, but
// must not reject valid local API payloads that the browser build accepts.
const MAX_RESPONSE_BYTES = 32 * 1024 ** 2
const MAX_TIMEOUT_MS = 120_000
const REQUEST_ID_PATTERN = /^[A-Za-z0-9_-]{8,128}$/
const SOCKET_ID_PATTERN = /^[A-Za-z0-9_-]{8,128}$/
const ALLOWED_METHODS = new Set(['GET', 'POST'])
const FORBIDDEN_RENDERER_HEADERS = new Set([
  'authorization',
  'origin',
  'referer',
  'proxy-authorization',
  'proxy-authenticate',
  'upgrade',
  'keep-alive',
  'te',
  'trailer',
  DESKTOP_SECRET_HEADER.toLowerCase(),
  'host',
  'connection',
  'transfer-encoding'
])

const ALLOWED_HTTP_PREFIXES = [
  '/api/v1/bootstrap',
  '/api/v1/health',
  '/api/v1/catalog',
  '/api/v1/candles',
  '/api/v1/chain',
  '/api/v1/quotes',
  '/api/v1/market-chain',
  '/api/v1/live-flow',
  '/api/v1/interval-flow',
  '/api/v1/option-volume-history',
  '/api/v1/contract-print-history',
  '/api/v1/odte-flow',
  '/api/v1/flow-alerts',
  '/api/v1/venue-summary',
  '/api/v1/venue-exposure/profile',
  '/api/v1/exposure-table',
  '/api/v1/delta-flow',
  '/api/v1/volatility-index'
] as const

const ALLOWED_WS_PATHS = new Set(['/api/v1/ws/candles', '/api/v1/ws/market-updates'])
const SESSION_ID_PATTERN = /^[A-Za-z0-9_-]{24,256}$/

function isAllowedPath(pathname: string): boolean {
  return ALLOWED_HTTP_PREFIXES.some((prefix) => pathname === prefix)
}

function appendQuery(url: URL, query: ApiBridgeRequest['query']): void {
  if (!query) return
  let total = 0
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined) continue
    if (!/^[A-Za-z0-9_.-]+$/.test(key)) throw new Error(`Invalid query key: ${key}`)
    const values = Array.isArray(value) ? value : [value]
    for (const item of values) {
      const rendered = String(item)
      total += key.length + rendered.length
      if (total > MAX_QUERY_BYTES) throw new Error('Query is too large')
      url.searchParams.append(key, rendered)
    }
  }
}

function sanitizeHeaders(headers: Record<string, string> | undefined): Headers {
  const result = new Headers()
  if (!headers) return result
  let total = 0
  for (const [rawName, rawValue] of Object.entries(headers)) {
    const name = rawName.trim()
    const lower = name.toLowerCase()
    if (FORBIDDEN_RENDERER_HEADERS.has(lower)) {
      throw new Error(`Header is not allowed: ${name}`)
    }
    if (!/^[A-Za-z0-9-]+$/.test(name)) throw new Error(`Invalid header name: ${name}`)
    const value = String(rawValue)
    total += name.length + value.length
    if (total > MAX_HEADER_BYTES) throw new Error('Headers are too large')
    result.set(name, value)
  }
  return result
}


async function readBoundedResponse(response: Response): Promise<string> {
  const length = Number(response.headers.get('content-length') ?? '0')
  if (length > MAX_RESPONSE_BYTES) throw new Error('Response is too large')
  if (!response.body) return await response.text()
  const reader = response.body.getReader()
  const chunks: Uint8Array[] = []
  let total = 0
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    if (value) {
      total += value.byteLength
      if (total > MAX_RESPONSE_BYTES) {
        await reader.cancel().catch(() => undefined)
        throw new Error('Response is too large')
      }
      chunks.push(value)
    }
  }
  const merged = new Uint8Array(total)
  let offset = 0
  for (const chunk of chunks) {
    merged.set(chunk, offset)
    offset += chunk.byteLength
  }
  return new TextDecoder().decode(merged)
}
function bodyFor(request: ApiBridgeRequest, headers: Headers): string | undefined {
  if (request.body === undefined || request.body === null) return undefined
  const encoded = JSON.stringify(request.body)
  if (encoded.length > MAX_BODY_BYTES) throw new Error('Body is too large')
  if (!headers.has('content-type')) headers.set('content-type', 'application/json')
  return encoded
}

export class ApiBridge {
  private stopping = false
  private readonly sockets = new Map<string, WebSocket>()
  private readonly controllers = new Map<string, AbortController>()
  private readonly senderBindings = new Map<Pick<WebContents, 'once' | 'removeListener'>, {
    requestIds: Set<string>
    socketIds: Set<string>
    onDestroyed: () => void
    onNavigation: (details: { isSameDocument: boolean; isMainFrame: boolean }) => void
  }>()
  private readonly requestSenders = new Map<string, Pick<WebContents, 'once' | 'removeListener'>>()
  private readonly socketSenders = new Map<string, Pick<WebContents, 'once' | 'removeListener'>>()

  constructor(
    private readonly engine: Pick<EngineSupervisor, 'baseUrl' | 'desktopHeaders' | 'websocketProtocol' | 'status' | 'retry'>,
    private readonly fetchImpl: typeof fetch = fetch,
    private readonly frontendBuild?: EngineStatus['frontendBuild']
  ) {}

  private requireRunning(): void {
    if (this.stopping) throw new Error('Local runtime is stopping')
  }

  private bindingFor(sender: Pick<WebContents, 'once' | 'removeListener'>): {
    requestIds: Set<string>
    socketIds: Set<string>
    onDestroyed: () => void
    onNavigation: (details: { isSameDocument: boolean; isMainFrame: boolean }) => void
  } {
    const existing = this.senderBindings.get(sender)
    if (existing) return existing
    const binding = {
      requestIds: new Set<string>(),
      socketIds: new Set<string>(),
      onDestroyed: () => {
        const current = this.senderBindings.get(sender)
        if (!current) return
        sender.removeListener('destroyed', current.onDestroyed)
        sender.removeListener('did-start-navigation', current.onNavigation)
        this.senderBindings.delete(sender)
        for (const requestId of current.requestIds) {
          this.requestSenders.delete(requestId)
          this.cancelRequest(requestId)
        }
        for (const socketId of current.socketIds) {
          this.socketSenders.delete(socketId)
          this.closeSocket(socketId)
        }
      },
      onNavigation: (details: { isSameDocument: boolean; isMainFrame: boolean }) => {
        if (details.isMainFrame && !details.isSameDocument) {
          binding.onDestroyed()
        } else if (this.senderBindings.get(sender) === binding) {
          sender.once('did-start-navigation', binding.onNavigation)
        }
      }
    }
    this.senderBindings.set(sender, binding)
    sender.once('destroyed', binding.onDestroyed)
    sender.once('did-start-navigation', binding.onNavigation)
    return binding
  }

  private releaseBinding(sender: Pick<WebContents, 'once' | 'removeListener'>): void {
    const binding = this.senderBindings.get(sender)
    if (!binding || binding.requestIds.size || binding.socketIds.size) return
    sender.removeListener('destroyed', binding.onDestroyed)
    sender.removeListener('did-start-navigation', binding.onNavigation)
    this.senderBindings.delete(sender)
  }

  private trackRequest(sender: Pick<WebContents, 'once' | 'removeListener'>, requestId: string): void {
    this.bindingFor(sender).requestIds.add(requestId)
    this.requestSenders.set(requestId, sender)
  }

  private untrackRequest(requestId: string): void {
    const sender = this.requestSenders.get(requestId)
    if (!sender) return
    this.requestSenders.delete(requestId)
    this.senderBindings.get(sender)?.requestIds.delete(requestId)
    this.releaseBinding(sender)
  }

  private trackSocket(sender: Pick<WebContents, 'once' | 'removeListener'>, socketId: string): void {
    this.bindingFor(sender).socketIds.add(socketId)
    this.socketSenders.set(socketId, sender)
  }

  private untrackSocket(socketId: string): void {
    const sender = this.socketSenders.get(socketId)
    if (!sender) return
    this.socketSenders.delete(socketId)
    this.senderBindings.get(sender)?.socketIds.delete(socketId)
    this.releaseBinding(sender)
  }

  register(ipcMain: Pick<IpcMain, 'handle'>): void {
    ipcMain.handle('optionmesh:api:request', async (event, request: ApiBridgeRequest) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return await this.request(request, event.sender)
    })
    ipcMain.handle('optionmesh:api:cancel', (event, requestId: string) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return this.cancelRequest(requestId)
    })
    ipcMain.handle('optionmesh:engine:status', (event) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return this.status()
    })
    ipcMain.handle('optionmesh:engine:retry', async (event) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return await this.engine.retry()
    })
    ipcMain.handle('optionmesh:ws:open', (event, request: DesktopWebSocketOpenRequest) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return this.openSocket(event.sender, request)
    })
    ipcMain.handle('optionmesh:ws:send', (event, id: string, payload: unknown) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return this.sendSocket(id, payload)
    })
    ipcMain.handle('optionmesh:ws:close', (event, id: string) => {
      requireTrustedIpcEvent(event)
      this.requireRunning()
      return this.closeSocket(id)
    })
  }

  status(): EngineStatus {
    return { ...this.engine.status(), ...(this.frontendBuild ? { frontendBuild: this.frontendBuild } : {}) }
  }

  invalidate(): void {
    for (const requestId of [...this.controllers.keys()]) this.cancelRequest(requestId)
    for (const socketId of [...this.sockets.keys()]) this.closeSocket(socketId)
  }

  setStopping(value: boolean): void {
    this.stopping = value
    if (value) this.invalidate()
  }

  async request<T = unknown>(request: ApiBridgeRequest, sender?: Pick<WebContents, 'once' | 'removeListener'>): Promise<ApiBridgeResponse<T>> {
    request = { ...request, requestId: request.requestId ?? randomUUID() }
    let timeout: ReturnType<typeof setTimeout> | undefined
    let abortController: AbortController | undefined
    try {
      const method = request.method ?? 'GET'
      if (request.responseFormat !== undefined && request.responseFormat !== 'json-text') throw new Error('Invalid response format')
      if (!ALLOWED_METHODS.has(method)) throw new Error(`Method is not allowed: ${method}`)
      if (request.requestId !== undefined && !REQUEST_ID_PATTERN.test(request.requestId)) throw new Error('Invalid request id')
      const baseUrl = this.engine.baseUrl()
      const url = new URL(request.path, baseUrl)
      if (url.origin !== baseUrl) throw new Error('Absolute API URLs are not allowed')
      if (url.pathname.length + url.search.length > MAX_QUERY_BYTES) throw new Error('API path is too large')
      if (!isAllowedPath(url.pathname)) throw new Error(`API path is not allowlisted: ${url.pathname}`)
      appendQuery(url, request.query)
      const headers = sanitizeHeaders(request.headers)
      // Loopback transfers do not need gzip's backend CPU and temporary buffers.
      headers.set('Accept-Encoding', 'identity')
      for (const [name, value] of Object.entries(this.engine.desktopHeaders())) headers.set(name, value)
      if (method === 'GET' && request.body !== undefined) throw new Error('GET requests cannot include a body')
      const body = bodyFor(request, headers)
      abortController = new AbortController()
      if (request.requestId) {
        if (this.controllers.has(request.requestId)) throw new Error('Request id is already in flight')
        this.controllers.set(request.requestId, abortController)
      }
      const timeoutMs = Math.max(1, Math.min(request.timeoutMs ?? 30_000, MAX_TIMEOUT_MS))
      timeout = setTimeout(() => abortController?.abort(), timeoutMs)
      if (sender && request.requestId) {
        this.trackRequest(sender, request.requestId)
      }
      const init: RequestInit = {
        method,
        headers,
        signal: abortController.signal
      }
      if (body !== undefined) init.body = body
      const response = await this.fetchImpl(url.toString(), init)
      const contentType = response.headers.get('content-type') ?? ''
      const text = await readBoundedResponse(response)
      abortController.signal.throwIfAborted()
      // Cross IPC/contextBridge as bounded text; decode once in the consumer
      // rather than cloning thousands of decoded contract objects twice.
      if (request.responseFormat === 'json-text' && contentType.includes('application/json')) {
        return { ok: response.ok, status: response.status, jsonBody: text }
      }
      const data = contentType.includes('application/json') ? (JSON.parse(text) as T) : (text as T)
      return { ok: response.ok, status: response.status, data }
    } catch (error) {
      return { ok: false, status: 0, error: error instanceof Error ? error.message : String(error) }
    } finally {
      if (timeout) clearTimeout(timeout)
      if (request.requestId && this.controllers.get(request.requestId) === abortController) {
        this.controllers.delete(request.requestId)
        this.untrackRequest(request.requestId)
      }
    }
  }

  cancelRequest(requestId: string): { ok: boolean } {
    if (!REQUEST_ID_PATTERN.test(requestId)) return { ok: false }
    const controller = this.controllers.get(requestId)
    if (!controller) return { ok: false }
    controller.abort()
    this.controllers.delete(requestId)
    this.untrackRequest(requestId)
    return { ok: true }
  }

  openSocket(sender: Pick<WebContents, 'send' | 'once' | 'removeListener' | 'isDestroyed'>, request: DesktopWebSocketOpenRequest): { id: string } {
    const pathname = request.path
    if (!ALLOWED_WS_PATHS.has(pathname)) throw new Error(`WebSocket path is not allowlisted: ${pathname}`)
    if (!SESSION_ID_PATTERN.test(request.sessionId)) throw new Error('Invalid WebSocket session id')
    if (request.socketId !== undefined && !SOCKET_ID_PATTERN.test(request.socketId)) throw new Error('Invalid WebSocket socket id')
    const url = new URL(pathname, this.engine.baseUrl())
    appendQuery(url, request.query)
    url.protocol = 'ws:'
    const id = request.socketId ?? randomUUID()
    if (this.sockets.has(id)) throw new Error('WebSocket socket id already exists')
    const socket = new WebSocket(url.toString(), [
      this.engine.websocketProtocol(),
      'optionmesh.v1',
      `optionmesh.session.${request.sessionId}`
    ])
    this.sockets.set(id, socket)
    this.trackSocket(sender, id)
    const emit = (event: Omit<DesktopWebSocketEvent, 'id'>): void => {
      if (this.sockets.get(id) !== socket) return
      if (this.stopping) {
        this.closeSocket(id)
        return
      }
      if (sender.isDestroyed()) return
      sender.send('optionmesh:ws:event', { id, ...event })
    }
    socket.addEventListener('open', () => emit({ type: 'open' }))
    socket.addEventListener('message', (event) => {
      const text = String(event.data)
      try {
        emit({ type: 'message', data: JSON.parse(text) })
      } catch {
        emit({ type: 'message', data: text })
      }
    })
    socket.addEventListener('error', () => emit({ type: 'error', reason: 'WebSocket error' }))
    socket.addEventListener('close', (event) => {
      if (this.sockets.get(id) !== socket) return
      emit({ type: 'close', code: event.code, reason: event.reason })
      this.sockets.delete(id)
      this.untrackSocket(id)
    })
    return { id }
  }

  sendSocket(id: string, payload: unknown): { ok: boolean; error?: string } {
    const socket = this.sockets.get(id)
    if (!socket || socket.readyState !== WebSocket.OPEN) return { ok: false, error: 'WebSocket is not open' }
    const encoded = typeof payload === 'string' ? payload : JSON.stringify(payload)
    if (encoded.length > MAX_BODY_BYTES) return { ok: false, error: 'WebSocket message is too large' }
    socket.send(encoded)
    return { ok: true }
  }

  closeSocket(id: string): { ok: boolean } {
    const socket = this.sockets.get(id)
    if (socket) {
      this.sockets.delete(id)
      this.untrackSocket(id)
      socket.close()
    }
    return { ok: true }
  }
}

export const apiBridgeInternals = { ALLOWED_HTTP_PREFIXES, ALLOWED_WS_PATHS, sanitizeHeaders }
