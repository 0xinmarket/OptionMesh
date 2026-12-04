import { contextBridge, ipcRenderer } from 'electron'
import type {
  DesktopUpdateState,
  ApiBridgeRequest,
  ApiBridgeResponse,
  CacheClearRequest,
  DesktopWebSocketEvent,
  DesktopWebSocketOpenRequest,
  PreferenceExport,
  PreferenceGetRequest,
  PreferenceSetRequest,
  OptionMeshDesktopApi
} from '../shared/contracts.js'

const api: OptionMeshDesktopApi = {
  updates: {
    status: () => ipcRenderer.invoke('optionmesh:updates:status'),
    check: () => ipcRenderer.invoke('optionmesh:updates:check'),
    download: () => ipcRenderer.invoke('optionmesh:updates:download'),
    install: () => ipcRenderer.invoke('optionmesh:updates:install'),
    prepared: (id: string, ok: boolean) => ipcRenderer.invoke('optionmesh:updates:prepared', id, ok),
    onStatus: (callback: (state: DesktopUpdateState) => void) => {
      const listener = (_event: Electron.IpcRendererEvent, state: DesktopUpdateState): void => callback(state)
      ipcRenderer.on('optionmesh:updates:status', listener)
      return () => ipcRenderer.removeListener('optionmesh:updates:status', listener)
    },
    onPrepare: (callback: (id: string, reason: 'quit' | 'update' | 'cancel') => void) => {
      const listener = (_event: Electron.IpcRendererEvent, id: string, reason: 'quit' | 'update' | 'cancel'): void => callback(id, reason)
      ipcRenderer.on('optionmesh:updates:prepare', listener)
      return () => ipcRenderer.removeListener('optionmesh:updates:prepare', listener)
    }
  },
  api: {
    request: <T,>(request: ApiBridgeRequest) => ipcRenderer.invoke('optionmesh:api:request', request) as Promise<ApiBridgeResponse<T>>,
    cancel: (requestId: string) => ipcRenderer.invoke('optionmesh:api:cancel', requestId)
  },
  engine: {
    status: () => ipcRenderer.invoke('optionmesh:engine:status'),
    retry: () => ipcRenderer.invoke('optionmesh:engine:retry')
  },
  ws: {
    open: (request: DesktopWebSocketOpenRequest) => ipcRenderer.invoke('optionmesh:ws:open', request),
    send: (id: string, payload: unknown) => ipcRenderer.invoke('optionmesh:ws:send', id, payload),
    close: (id: string) => ipcRenderer.invoke('optionmesh:ws:close', id),
    onEvent: (callback: (event: DesktopWebSocketEvent) => void) => {
      const listener = (_event: Electron.IpcRendererEvent, payload: DesktopWebSocketEvent): void => callback(payload)
      ipcRenderer.on('optionmesh:ws:event', listener)
      return () => ipcRenderer.removeListener('optionmesh:ws:event', listener)
    }
  },
  preferences: {
    get: (request: PreferenceGetRequest) => ipcRenderer.invoke('optionmesh:preferences:get', request),
    set: (request: PreferenceSetRequest) => ipcRenderer.invoke('optionmesh:preferences:set', request),
    export: () => ipcRenderer.invoke('optionmesh:preferences:export'),
    import: (document: PreferenceExport) => ipcRenderer.invoke('optionmesh:preferences:import', document)
  },
  cache: {
    status: () => ipcRenderer.invoke('optionmesh:cache:status'),
    usage: () => ipcRenderer.invoke('optionmesh:cache:usage'),
    clear: (request: CacheClearRequest) => ipcRenderer.invoke('optionmesh:cache:clear', request)
  }
}

contextBridge.exposeInMainWorld('optionmesh', api)

window.addEventListener('online', () => ipcRenderer.send('optionmesh:network-changed'))
window.addEventListener('offline', () => ipcRenderer.send('optionmesh:network-changed'))
