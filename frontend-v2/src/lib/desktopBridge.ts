export type DesktopEngineStateName = 'STARTING' | 'READY' | 'DEGRADED' | 'RESTARTING' | 'FAILED' | 'STOPPED'

export interface DesktopEngineStatus {
  frontendBuild?: { state: 'CURRENT' | 'STALE' | 'UNVERIFIED'; compiledAt?: string; sourceSha256?: string; assets?: string[] }
  state: DesktopEngineStateName
  ready: boolean
  degraded: boolean
  restartCount: number
  lastError?: string
  pid?: number
}

export interface DesktopApiBridgeRequest {
  responseFormat?: 'json-text'
  requestId?: string
  method?: 'GET' | 'POST'
  path: string
  query?: Record<string, string | number | boolean | null | undefined | Array<string | number | boolean>>
  body?: unknown
  headers?: Record<string, string>
  timeoutMs?: number
}

export interface DesktopApiBridgeResponse<T = unknown> {
  jsonBody?: string
  ok: boolean
  status: number
  data?: T
  error?: string
}

export interface DesktopWebSocketOpenRequest {
  socketId?: string
  path: '/api/v1/ws/candles' | '/api/v1/ws/market-updates'
  sessionId: string
  query?: Record<string, string | number | boolean | null | undefined>
}

export interface DesktopWebSocketEvent {
  id: string
  type: 'open' | 'message' | 'close' | 'error'
  data?: unknown
  code?: number
  reason?: string
}

export type PreferenceNamespace = 'ui' | 'training' | 'contracts' | 'charting' | 'smoke'

export interface PreferenceExport {
  version: 1
  namespaces: Partial<Record<PreferenceNamespace, Record<string, unknown>>>
}

export interface PreferenceGetRequest {
  namespace: PreferenceNamespace
  key: string
}

export interface PreferenceSetRequest extends PreferenceGetRequest {
  value: unknown
}

export interface CacheStatus {
  bytes: number
  files: number
  softLimitBytes: number
  hardLimitBytes: number
  overSoftLimit: boolean
  overHardLimit: boolean
  clearScopes: Array<'runtime' | 'market' | 'all'>
}

export interface CacheClearRequest {
  scope: 'runtime' | 'market' | 'all'
}

export interface DesktopUpdateState {
  phase: 'disabled' | 'idle' | 'checking' | 'available' | 'downloading' | 'downloaded' | 'installing' | 'error'
  version?: string
  installedVersion?: string
  manualOnGitHub?: true
  notes?: string
  percent?: number
  message?: string
}

export interface OptionMeshDesktopApi {
  updates: {
    status(): Promise<DesktopUpdateState>
    check(): Promise<DesktopUpdateState>
    download(): Promise<DesktopUpdateState>
    install(): Promise<DesktopUpdateState>
    prepared(id: string, ok: boolean): Promise<void>
    onStatus(callback: (state: DesktopUpdateState) => void): () => void
    onPrepare(callback: (id: string, reason: 'quit' | 'update' | 'cancel') => void): () => void
  }
  api: {
    request<T = unknown>(request: DesktopApiBridgeRequest): Promise<DesktopApiBridgeResponse<T>>
    cancel(requestId: string): Promise<{ ok: boolean }>
  }
  engine: {
    status(): Promise<DesktopEngineStatus>
    retry(): Promise<DesktopEngineStatus>
  }
  ws: {
    open(request: DesktopWebSocketOpenRequest): Promise<{ id: string }>
    send(id: string, payload: unknown): Promise<{ ok: boolean; error?: string }>
    close(id: string): Promise<{ ok: boolean }>
    onEvent(callback: (event: DesktopWebSocketEvent) => void): () => void
  }
  preferences: {
    get(request: PreferenceGetRequest): Promise<{ value: unknown }>
    set(request: PreferenceSetRequest): Promise<{ ok: true; value: unknown }>
    export(): Promise<PreferenceExport>
    import(document: PreferenceExport): Promise<{ ok: true; importedNamespaces: number }>
  }
  cache: {
    status(): Promise<CacheStatus>
    usage(): Promise<CacheStatus>
    clear(request: CacheClearRequest): Promise<{ ok: true; removedBytes: number; removedFiles: number; scope: CacheClearRequest['scope'] }>
  }
}

declare global {
  interface Window {
    optionmesh?: OptionMeshDesktopApi
  }
}

export function desktopBridge(): OptionMeshDesktopApi | null {
  return typeof window !== 'undefined' && window.optionmesh ? window.optionmesh : null
}

export function isDesktopRuntime(): boolean {
  return desktopBridge() !== null
}
