import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { type Candles } from './api'
import { candlesResource } from './marketResources'
import { loadResource, useTerminalResource } from './terminalStore'
import { mergeCandleHistory, mergeRealtimeCandle, type CandleStreamMessage, type CandleStreamState } from './realtimeCandles'
import { openCandleStream, type OptionMeshSocket } from './socketTransport'

type RealtimeCandleOptions = {
  symbol: string
  interval: string
  limit: number
  sessionId: string
  initialData?: Candles | null
  enabled?: boolean
}

function matches(data: Candles | null | undefined, symbol: string, interval: string) {
  return data?.symbol === symbol && (data.interval ?? interval) === interval
}

function initialCandles(data: Candles | null | undefined, symbol: string, interval: string): Candles | null {
  return matches(data, symbol, interval) && data ? { ...data, interval } : null
}

export function useRealtimeCandles({ symbol, interval, limit, sessionId, initialData = null, enabled = true }: RealtimeCandleOptions) {
  const descriptor = useMemo(() => candlesResource(symbol, interval, limit), [symbol, interval, limit])
  const retained = useTerminalResource(descriptor, { enabled })
  initialData = initialData ?? retained.value
  const [data, setData] = useState<Candles | null>(() => initialCandles(initialData, symbol, interval))
  const [loading, setLoading] = useState(enabled)
  const [error, setError] = useState<string | null>(null)
  const [streamState, setStreamState] = useState<CandleStreamState>('CONNECTING')
  const [streamProvider, setStreamProvider] = useState<string | null>(null)
  const [lastTickAt, setLastTickAt] = useState<number | null>(null)
  const loadRequest = useRef(0)
  const generation = useRef(0)
  const snapshotReady = useRef(Boolean(initialCandles(initialData, symbol, interval)?.records.length))
  const bufferedRealtime = useRef<CandleStreamMessage[]>([])
  const abort = useRef<AbortController | null>(null)

  useEffect(() => {
    generation.current += 1
    abort.current?.abort()
    abort.current = null
    bufferedRealtime.current = []
    snapshotReady.current = Boolean(initialCandles(initialData, symbol, interval)?.records.length)
    loadRequest.current += 1
    setData(initialCandles(initialData, symbol, interval))
    setError(null)
    setStreamProvider(null)
    setLastTickAt(null)
    setStreamState(enabled ? 'CONNECTING' : 'CLOSED')
    setLoading(enabled)
  }, [enabled, interval, symbol])

  useEffect(() => {
    const incoming = initialCandles(initialData, symbol, interval)
    if (!incoming?.records.length) return
    snapshotReady.current = true
    setData((current) => mergeCandleHistory(current, incoming, limit))
  }, [initialData, interval, limit, symbol])

  useEffect(() => () => abort.current?.abort(), [])

  const load = useCallback(async () => {
    if (!enabled) return
    abort.current?.abort()
    const controller = new AbortController()
    abort.current = controller
    const request = ++loadRequest.current
    const requestedGeneration = generation.current
    const requestedSymbol = symbol
    const requestedInterval = interval
    setLoading(true)
    try {
      // One scope-keyed REST flight shared with other charts and retained on remount.
      const incoming = await loadResource(descriptor, { force: true })
      const normalized = { ...incoming, interval: incoming.interval ?? requestedInterval }
      if (request !== loadRequest.current || requestedGeneration !== generation.current || normalized.symbol !== requestedSymbol || normalized.interval !== requestedInterval) return
      const ready = normalized.records.length > 0 || snapshotReady.current
      const pending = ready ? bufferedRealtime.current.filter((message) => message.symbol === requestedSymbol && message.interval === requestedInterval) : []
      if (ready) bufferedRealtime.current = []
      setData((current) => mergeCandleHistory(current, normalized, limit))
      if (pending.length) {
        setData((current) => pending.reduce((merged, message) => mergeRealtimeCandle(merged, message, limit), current))
      }
      snapshotReady.current = ready
      setError(null)
    } catch (reason) {
      if (controller.signal.aborted) return
      if (request === loadRequest.current && requestedGeneration === generation.current) setError(reason instanceof Error ? reason.message : 'Public candle history is unavailable.')
    } finally {
      if (request === loadRequest.current && requestedGeneration === generation.current) setLoading(false)
      if (abort.current === controller) abort.current = null
    }
  }, [descriptor, enabled, interval, limit, symbol])

  useEffect(() => {
    if (!enabled) return undefined
    void load()
    const reconciling = data?.state === 'SYNCHRONIZING' || data?.state === 'PARTIAL_HISTORY'
    const reconcile = window.setInterval(() => void load(), reconciling ? 5_000 : 60_000)
    return () => window.clearInterval(reconcile)
  }, [data?.state, enabled, load])

  useEffect(() => {
    if (!enabled) return undefined
    let stopped = false
    const streamGeneration = generation.current
    let socket: OptionMeshSocket | null = null
    let retry = 0
    let attempts = 0
    let frame = 0
    let pending: CandleStreamMessage | null = null
    const flush = () => {
      frame = 0
      if (!pending) return
      const message = pending
      pending = null
      if (stopped || streamGeneration !== generation.current) return
      if (!snapshotReady.current) {
        bufferedRealtime.current = [...bufferedRealtime.current.filter((item) => item.record?.timestamp !== message.record?.timestamp), message].slice(-200)
      } else {
        setData((current) => mergeRealtimeCandle(current, message, limit))
      }
      const tickAt = Date.parse(message.last_trade_at ?? message.observed_at)
      setLastTickAt(Number.isFinite(tickAt) ? tickAt : null)
      setError(null)
    }
    const connect = () => {
      if (stopped) return
      setStreamState(attempts ? 'RECONNECTING' : 'CONNECTING')
      try {
        socket = openCandleStream(symbol, interval, sessionId)
      } catch {
        attempts += 1
        retry = window.setTimeout(connect, Math.min(15_000, 750 * 2 ** Math.min(attempts, 4)))
        return
      }
      socket.onopen = () => { attempts = 0; setStreamState('CONNECTED') }
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(String(event.data)) as CandleStreamMessage
          if (stopped || streamGeneration !== generation.current) return
          if (message.symbol !== symbol || message.interval !== interval) return
          setStreamState(message.state)
          if (message.provider) setStreamProvider(message.provider)
          if (message.type === 'candle' && message.record) {
            pending = message
            if (!frame) frame = window.requestAnimationFrame(flush)
          }
        } catch {
          /* Ignore one malformed local event without dropping valid history. */
        }
      }
      socket.onerror = () => socket?.close()
      socket.onclose = () => {
        if (stopped) return
        setStreamState('RECONNECTING')
        attempts += 1
        retry = window.setTimeout(connect, Math.min(15_000, 750 * 2 ** Math.min(attempts, 4)))
      }
    }
    connect()
    return () => {
      stopped = true
      window.clearTimeout(retry)
      if (frame) window.cancelAnimationFrame(frame)
      socket?.close()
    }
  }, [enabled, interval, limit, sessionId, symbol])

  return { data, loading, error, reload: load, streamState, streamProvider, lastTickAt }
}
