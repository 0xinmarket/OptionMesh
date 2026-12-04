import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'

export type SnapshotSource = 'empty' | 'memory' | 'indexeddb' | 'network'
export type SnapshotStatus = 'idle' | 'loading' | 'ready' | 'stale' | 'error'
export type ResourcePriority = 'visible' | 'interaction' | 'idle'

export type ResourceSnapshot<T> = Readonly<{
  key: string
  value: T | null
  status: SnapshotStatus
  source: SnapshotSource
  updatedAt: number | null
  expiresAt: number
  staleUntil: number
  error: string | null
}>

export type ResourceDescriptor<T> = Readonly<{
  key: string
  ttlMs: number
  staleMs: number
  persist?: boolean
  fetch: (signal: AbortSignal) => Promise<T>
}>

type Listener = () => void
type Entry<T> = {
  snapshot: ResourceSnapshot<T>
  listeners: Set<Listener>
  inFlight?: Promise<T>
  abort?: AbortController
  hydrate?: Promise<void>
}

type PersistedSnapshot = {
  key: string
  value: unknown
  updatedAt: number
  expiresAt: number
  staleUntil: number
  savedAt: number
}

type QueueItem<T> = {
  descriptor: ResourceDescriptor<T>
  priority: ResourcePriority
  force: boolean
  cancelled: boolean
  resolve: (value: T) => void
  reject: (reason: unknown) => void
}

const DB_NAME = 'optionmesh-terminal-store'
const DB_VERSION = 2
const STORE_NAME = 'snapshots'
const MAX_PERSISTED_BYTES = 8 * 1024 * 1024
const MAX_MEMORY_ENTRIES = 48
const MAX_CONCURRENT_PRELOADS = 2
const priorities: Record<ResourcePriority, number> = { visible: 0, interaction: 1, idle: 2 }
const idleWindow = typeof window !== 'undefined' && 'requestIdleCallback' in window
  ? (callback: () => void) => (window as Window & { requestIdleCallback: (callback: () => void, options?: { timeout: number }) => number }).requestIdleCallback(callback, { timeout: 1_200 })
  : (callback: () => void) => globalThis.setTimeout(callback, 180)

const emptySnapshot: ResourceSnapshot<unknown> = Object.freeze({
  key: '',
  value: null,
  status: 'idle',
  source: 'empty',
  updatedAt: null,
  expiresAt: 0,
  staleUntil: 0,
  error: null,
})

const entries = new Map<string, Entry<unknown>>()
const queue: QueueItem<unknown>[] = []
const persistedQueue = new Map<string, PersistedSnapshot>()
let activePreloads = 0
let idlePumpScheduled = false
let persistenceScheduled = false
let dbPromise: Promise<IDBDatabase | null> | null = null

function now() {
  return Date.now()
}

function errorMessage(reason: unknown) {
  if (reason instanceof Error) return reason.message
  return 'The local market-data service is unavailable.'
}

function isAbort(reason: unknown) {
  return reason instanceof DOMException && reason.name === 'AbortError'
}

function memoryEntry<T>(key: string): Entry<T> {
  let entry = entries.get(key) as Entry<T> | undefined
  if (!entry) {
    entry = {
      snapshot: { ...(emptySnapshot as ResourceSnapshot<T>), key },
      listeners: new Set(),
    }
    entries.set(key, entry as Entry<unknown>)
  }
  return entry
}

function emit(entry: Entry<unknown>) {
  entry.listeners.forEach((listener) => listener())
}

function publish<T>(key: string, next: ResourceSnapshot<T>) {
  const entry = memoryEntry<T>(key)
  entry.snapshot = next
  entries.delete(key)
  entries.set(key, entry as Entry<unknown>)
  const currentTime = now()
  for (const [cachedKey, cached] of entries) {
    if (cachedKey !== key && !cached.listeners.size && !cached.inFlight && cached.snapshot.staleUntil <= currentTime) {
      entries.delete(cachedKey)
    }
  }
  let protectedEntries = 0
  while (entries.size > MAX_MEMORY_ENTRIES && protectedEntries < entries.size) {
    const oldestKey = entries.keys().next().value
    if (oldestKey == null) break
    const oldest = entries.get(oldestKey)
    if (oldest?.listeners.size || oldest?.inFlight) {
      entries.delete(oldestKey)
      entries.set(oldestKey, oldest)
      protectedEntries += 1
      continue
    }
    entries.delete(oldestKey)
    protectedEntries = 0
  }
  emit(entry as Entry<unknown>)
}

function openDb() {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null)
  if (dbPromise) return dbPromise
  dbPromise = new Promise((resolve) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION)
    request.onupgradeneeded = (event) => {
      const database = request.result
      // v1 keys embedded an ephemeral backend session. Drop only this
      // disposable market snapshot store; preferences live elsewhere.
      if (event.oldVersion > 0 && event.oldVersion < 2 && database.objectStoreNames.contains(STORE_NAME)) {
        database.deleteObjectStore(STORE_NAME)
      }
      if (!database.objectStoreNames.contains(STORE_NAME)) {
        database.createObjectStore(STORE_NAME, { keyPath: 'key' })
      }
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => resolve(null)
    request.onblocked = () => resolve(null)
  })
  return dbPromise
}

async function readPersisted(key: string): Promise<PersistedSnapshot | null> {
  const db = await openDb()
  if (!db) return null
  return new Promise((resolve) => {
    const transaction = db.transaction(STORE_NAME, 'readonly')
    const request = transaction.objectStore(STORE_NAME).get(key)
    request.onsuccess = () => resolve((request.result as PersistedSnapshot | undefined) ?? null)
    request.onerror = () => resolve(null)
  })
}

async function writePersisted(record: PersistedSnapshot) {
  const serialized = JSON.stringify(record)
  if (serialized.length > MAX_PERSISTED_BYTES) return
  const db = await openDb()
  if (!db) return
  await new Promise<void>((resolve) => {
    const transaction = db.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).put(record)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => resolve()
    transaction.onabort = () => resolve()
  })
}

function schedulePersisted(record: PersistedSnapshot) {
  persistedQueue.set(record.key, record)
  if (persistenceScheduled) return
  persistenceScheduled = true
  idleWindow(() => {
    persistenceScheduled = false
    const records = [...persistedQueue.values()].slice(0, 3)
    records.forEach((queued) => persistedQueue.delete(queued.key))
    void Promise.all(records.map(writePersisted)).finally(() => {
      const next = persistedQueue.values().next().value
      if (next) schedulePersisted(next)
    })
  })
}

function hydrate<T>(descriptor: ResourceDescriptor<T>) {
  const entry = memoryEntry<T>(descriptor.key)
  if (!descriptor.persist || entry.snapshot.value != null || entry.hydrate) return
  entry.hydrate = readPersisted(descriptor.key).then((record) => {
    if (!record || record.staleUntil <= now()) return
    const current = memoryEntry<T>(descriptor.key).snapshot
    if (current.value != null && current.source !== 'empty') return
    publish(descriptor.key, {
      key: descriptor.key,
      value: record.value as T,
      status: record.expiresAt > now() ? 'ready' : 'stale',
      source: 'indexeddb',
      updatedAt: record.updatedAt,
      expiresAt: record.expiresAt,
      staleUntil: record.staleUntil,
      error: null,
    })
  })
}

export function resourceKey(parts: Array<string | number | boolean | null | undefined>) {
  return parts.map((part) => part == null ? '-' : String(part).trim()).join('::')
}

export function getResourceSnapshot<T>(key: string): ResourceSnapshot<T> {
  return memoryEntry<T>(key).snapshot
}

export function retainResourceValue<T>(key: string, update: (value: T | null) => T) {
  const entry = memoryEntry<T>(key)
  // Retaining observed data is not a successful REST refresh or a new market timestamp.
  publish(key, { ...entry.snapshot, value: update(entry.snapshot.value) })
}

export function subscribeResource(key: string, listener: Listener) {
  const entry = memoryEntry(key)
  entry.listeners.add(listener)
  return () => {
    entry.listeners.delete(listener)
  }
}

export function loadResource<T>(descriptor: ResourceDescriptor<T>, options: { force?: boolean } = {}): Promise<T> {
  hydrate(descriptor)
  const entry = memoryEntry<T>(descriptor.key)
  const current = entry.snapshot
  const currentTime = now()
  if (!options.force && current.value != null && current.expiresAt > currentTime) return Promise.resolve(current.value)
  if (entry.inFlight) return entry.inFlight as Promise<T>

  if (!options.force && current.value != null && current.staleUntil > currentTime) {
    startFetch(descriptor, current)
    return Promise.resolve(current.value)
  }
  return startFetch(descriptor, current)
}

function startFetch<T>(descriptor: ResourceDescriptor<T>, previous: ResourceSnapshot<T>): Promise<T> {
  const entry = memoryEntry<T>(descriptor.key)
  entry.abort?.abort()
  const controller = new AbortController()
  entry.abort = controller
  publish(descriptor.key, {
    ...previous,
    status: previous.value == null ? 'loading' : 'stale',
    source: previous.source === 'empty' ? 'memory' : previous.source,
    error: null,
  })
  const request = descriptor.fetch(controller.signal)
    .then((value) => {
      const currentTime = now()
      const next: ResourceSnapshot<T> = {
        key: descriptor.key,
        value,
        status: 'ready',
        source: 'network',
        updatedAt: currentTime,
        expiresAt: currentTime + descriptor.ttlMs,
        staleUntil: currentTime + descriptor.ttlMs + descriptor.staleMs,
        error: null,
      }
      publish(descriptor.key, next)
      if (descriptor.persist) {
        schedulePersisted({
          key: descriptor.key,
          value,
          updatedAt: next.updatedAt ?? currentTime,
          expiresAt: next.expiresAt,
          staleUntil: next.staleUntil,
          savedAt: currentTime,
        })
      }
      return value
    })
    .catch((reason) => {
      if (isAbort(reason)) throw reason
      const current = getResourceSnapshot<T>(descriptor.key)
      publish(descriptor.key, {
        ...current,
        status: current.value == null ? 'error' : 'stale',
        error: errorMessage(reason),
      })
      throw reason
    })
    .finally(() => {
      const current = memoryEntry<T>(descriptor.key)
      if (current.inFlight === request) {
        current.inFlight = undefined
        current.abort = undefined
      }
    })
  entry.inFlight = request
  return request
}

export function abortResource(key: string) {
  const entry = entries.get(key)
  entry?.abort?.abort()
}

function pumpQueue() {
  if (activePreloads >= MAX_CONCURRENT_PRELOADS) return
  const index = queue.findIndex((item) => !item.cancelled)
  if (index < 0) {
    queue.length = 0
    return
  }
  const item = queue[index]
  if (idlePumpScheduled && item.priority === 'idle') return

  const runItem = (next: QueueItem<unknown>) => {
    activePreloads += 1
    if (next.cancelled) {
      activePreloads -= 1
      pumpQueue()
      next.reject(new DOMException('Preload cancelled', 'AbortError'))
      return
    }
    const request = loadResource(next.descriptor, { force: next.force })
    pumpQueue()
    request
      .then(next.resolve)
      .catch(next.reject)
      .finally(() => {
        activePreloads -= 1
        pumpQueue()
      })
  }

  if (item.priority === 'idle') {
    idlePumpScheduled = true
    idleWindow(() => {
      idlePumpScheduled = false
      if (activePreloads > 0) {
        pumpQueue()
        return
      }
      const nextIndex = queue.findIndex((queued) => !queued.cancelled)
      if (nextIndex < 0) {
        queue.length = 0
        return
      }
      const next = queue.splice(nextIndex, 1)[0]
      runItem(next)
    })
    return
  }

  queue.splice(index, 1)
  runItem(item)
}

export function preloadResource<T>(descriptor: ResourceDescriptor<T>, options: { priority?: ResourcePriority; force?: boolean } = {}) {
  hydrate(descriptor)
  const current = getResourceSnapshot<T>(descriptor.key)
  if (!options.force && current.value != null && current.expiresAt > now()) {
    return { cancel: () => undefined, promise: Promise.resolve(current.value) }
  }

  let item: QueueItem<unknown>
  const promise = new Promise<T>((resolve, reject) => {
    item = {
      descriptor: descriptor as ResourceDescriptor<unknown>,
      priority: options.priority ?? 'idle',
      force: options.force ?? false,
      cancelled: false,
      resolve: (value) => resolve(value as T),
      reject,
    }
  })
  queue.push(item!)
  queue.sort((left, right) => priorities[left.priority] - priorities[right.priority])
  pumpQueue()
  return {
    cancel: () => {
      if (item!.cancelled) return
      item!.cancelled = true
      item!.reject(new DOMException('Preload cancelled', 'AbortError'))
      pumpQueue()
    },
    promise,
  }
}

export function useTerminalResource<T>(descriptor: ResourceDescriptor<T>, options: { enabled?: boolean; forceOnMount?: boolean } = {}) {
  const enabled = options.enabled ?? true
  const subscribe = useCallback((listener: Listener) => enabled ? subscribeResource(descriptor.key, listener) : () => undefined, [descriptor.key, enabled])
  const getSnapshot = useCallback(() => enabled ? getResourceSnapshot<T>(descriptor.key) : emptySnapshot as ResourceSnapshot<T>, [descriptor.key, enabled])
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)
  const valueState = snapshot.value as { state?: string; sync_state?: string; meta?: { data_state?: string } } | null
  const awaitingData = enabled && !snapshot.error && (snapshot.value == null ||
    String(valueState?.meta?.data_state ?? valueState?.sync_state ?? valueState?.state).toUpperCase() === 'SYNCHRONIZING')
  const [waitingKey, setWaitingKey] = useState<string | null>(null)
  useEffect(() => {
    setWaitingKey(null)
    if (!awaitingData) return
    // A missed/coalesced publication must not cost a full 15–60s fallback cycle.
    const poll = window.setInterval(() => { void loadResource(descriptor, { force: true }).catch(() => undefined) }, 1_000)
    const timer = window.setTimeout(() => { window.clearInterval(poll); setWaitingKey(descriptor.key) }, 15_000)
    return () => { window.clearTimeout(timer); window.clearInterval(poll) }
  }, [awaitingData, descriptor.key])
  const waitExceeded = awaitingData && waitingKey === descriptor.key

  useEffect(() => {
    if (!enabled) return undefined
    let live = true
    void loadResource(descriptor, { force: options.forceOnMount }).catch(() => undefined).finally(() => {
      if (!live) return
    })
    return () => { live = false }
  }, [descriptor, enabled, options.forceOnMount])

  const refresh = useCallback(() => loadResource(descriptor, { force: true }), [descriptor])
  const preload = useCallback((priority: ResourcePriority = 'interaction') => preloadResource(descriptor, { priority }), [descriptor])

  return useMemo(() => ({
    snapshot,
    value: snapshot.value,
    loading: snapshot.status === 'loading' && snapshot.value == null,
    refreshing: snapshot.status === 'loading' || snapshot.status === 'stale',
    error: snapshot.error,
    waitExceeded,
    refresh,
    preload,
  }), [preload, refresh, snapshot, waitExceeded])
}

export function resetTerminalStoreForTests() {
  entries.clear()
  queue.length = 0
  persistedQueue.clear()
  activePreloads = 0
  idlePumpScheduled = false
  persistenceScheduled = false
  dbPromise = null
}
