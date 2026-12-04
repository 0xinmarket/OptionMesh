import { useEffect, useRef, useState } from 'react'
import { type LiveFlowRecord } from './api'
import { openMarketUpdateStream, type OptionMeshSocket } from './socketTransport'

export const MARKET_UPDATE_EVENT = 'optionmesh:market-update'
const DEFAULT_REFRESH_EVENT_TYPES: ReadonlyArray<MarketUpdateMessage['type']> = ['market_snapshot']

export type MarketUpdateMessage = {
  type: 'market_snapshot' | 'market_delta' | 'heartbeat'
  source: 'option_websocket' | 'collector' | 'local_service' | string
  state: string
  observed_at?: string | null
  published_at?: string | null
  last_cycle_at?: string | null
  sequence?: number | null
  published_rows?: number | null
  delta_rows?: number | null
  delta_truncated?: boolean | null
  delta?: LiveFlowRecord[]
  publish_seconds?: number | null
  venues?: string[]
  quotes?: Record<string, number | null>
  quotes_updated_at?: string | null
  [key: string]: unknown
}

export type MarketUpdateSocketState = 'IDLE' | 'CONNECTING' | 'OPEN' | 'RECONNECTING' | 'CLOSED'

function dispatchMarketUpdate(message: MarketUpdateMessage) {
  window.dispatchEvent(new CustomEvent<MarketUpdateMessage>(MARKET_UPDATE_EVENT, { detail: message }))
}

export function useMarketUpdateStream(sessionId: string | null | undefined, enabled = true) {
  const [socketState, setSocketState] = useState<MarketUpdateSocketState>(enabled && sessionId ? 'CONNECTING' : 'IDLE')
  const [lastMessage, setLastMessage] = useState<MarketUpdateMessage | null>(null)
  const [lastSnapshot, setLastSnapshot] = useState<MarketUpdateMessage | null>(null)

  useEffect(() => {
    if (!enabled || !sessionId) {
      setSocketState('IDLE')
      return undefined
    }

    let stopped = false
    let socket: OptionMeshSocket | null = null
    let reconnectTimer: number | null = null
    let attempts = 0

    const connect = () => {
      if (stopped) return
      setSocketState(attempts ? 'RECONNECTING' : 'CONNECTING')
      const currentSocket = openMarketUpdateStream(sessionId)
      socket = currentSocket

      currentSocket.addEventListener('open', () => {
        if (stopped || socket !== currentSocket) return
        attempts = 0
        setSocketState('OPEN')
      })
      currentSocket.addEventListener('message', (event) => {
        if (stopped || socket !== currentSocket) return
        try {
          const message = JSON.parse(String(event.data)) as MarketUpdateMessage
          if (!message || (message.type !== 'market_snapshot' && message.type !== 'market_delta' && message.type !== 'heartbeat')) return
          setLastMessage(message)
          if (message.type === 'market_snapshot') setLastSnapshot(message)
          dispatchMarketUpdate(message)
        } catch {
          // Ignore malformed frames; a later valid heartbeat keeps the stream usable.
        }
      })
      currentSocket.addEventListener('close', () => {
        if (stopped || socket !== currentSocket) return
        socket = null
        attempts += 1
        setSocketState('RECONNECTING')
        const delay = Math.min(10_000, 500 * (2 ** Math.min(attempts - 1, 5)))
        reconnectTimer = window.setTimeout(connect, delay)
      })
      currentSocket.addEventListener('error', () => {
        if (!stopped && socket === currentSocket) currentSocket.close()
      })
    }

    connect()
    return () => {
      stopped = true
      if (reconnectTimer != null) window.clearTimeout(reconnectTimer)
      socket?.close()
    }
  }, [enabled, sessionId])

  return { socketState, lastMessage, lastSnapshot }
}

/** Revalidate a mounted data view when the backend commits a fresh snapshot.
 * The timeout coalesces bursts from multiple venues into one REST read. Long
 * polling remains a safety net for browsers or proxies that block WebSockets.
 */
export function useMarketUpdateRefresh(
  refresh: () => void | Promise<unknown>,
  minimumIntervalMs = 1_000,
  eventTypes: ReadonlyArray<MarketUpdateMessage['type']> = DEFAULT_REFRESH_EVENT_TYPES,
  fallbackIntervalMs = 15_000,
  views?: ReadonlyArray<string>,
  publicationOnly = false,
) {
  const refreshRef = useRef(refresh)
  const lastRefreshRef = useRef(0)
  refreshRef.current = refresh

  useEffect(() => {
    let timer: number | null = null
    let inFlight = false
    let pending = false
    let stopped = false
    const scheduleRefresh = () => {
      if (stopped) return
      if (inFlight) { pending = true; return }
      if (timer != null) return
      const elapsed = Date.now() - lastRefreshRef.current
      const delay = Math.max(0, minimumIntervalMs - elapsed)
      timer = window.setTimeout(() => {
        timer = null
        lastRefreshRef.current = Date.now()
        inFlight = true
        const finished = () => {
          inFlight = false
          if (pending) { pending = false; scheduleRefresh() }
        }
        try {
          const result = refreshRef.current()
          if (result && typeof result.then === 'function') void result.then(finished, finished)
          else finished()
        } catch { finished() }
      }, delay)
    }
    const onUpdate = (event: Event) => {
      const message = (event as CustomEvent<MarketUpdateMessage>).detail
      if (message && eventTypes.includes(message.type)) {
        if (publicationOnly && message.source !== 'read_model') return
        if (message.source === 'read_model' && views && !views.includes(String(message.view))) return
        scheduleRefresh()
      }
    }
    const onVisibility = () => {
      if (document.visibilityState === 'visible') scheduleRefresh()
    }
    const fallback = fallbackIntervalMs > 0
      ? window.setInterval(scheduleRefresh, fallbackIntervalMs)
      : null
    window.addEventListener(MARKET_UPDATE_EVENT, onUpdate)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      stopped = true
      window.removeEventListener(MARKET_UPDATE_EVENT, onUpdate)
      document.removeEventListener('visibilitychange', onVisibility)
      if (timer != null) window.clearTimeout(timer)
      if (fallback != null) window.clearInterval(fallback)
    }
  }, [eventTypes, minimumIntervalMs, fallbackIntervalMs, views, publicationOnly])
}
