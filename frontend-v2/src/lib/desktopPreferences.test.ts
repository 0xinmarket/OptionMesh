import { afterEach, describe, expect, test, vi } from 'vitest'
import { desktopPreferencesInternals, setDesktopBackedLocalStorage, synchronizeDesktopPreferences } from './desktopPreferences'

function localStorageMock(initial: Record<string, string> = {}) {
  const values = new Map(Object.entries(initial))
  return {
    getItem: vi.fn((key: string) => values.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => { values.set(key, value) }),
    removeItem: vi.fn((key: string) => { values.delete(key) }),
    values,
  }
}

function installBridge() {
  const preferences = new Map<string, string>()
  const bridge = {
    api: { request: vi.fn(), cancel: vi.fn() },
    engine: { status: vi.fn(), retry: vi.fn() },
    ws: { open: vi.fn(), send: vi.fn(), close: vi.fn(), onEvent: vi.fn(() => () => undefined) },
    preferences: {
      get: vi.fn(async ({ namespace, key }: { namespace: string; key: string }) => ({ value: preferences.get(`${namespace}:${key}`) ?? null })),
      set: vi.fn(async ({ namespace, key, value }: { namespace: string; key: string; value: unknown }) => {
        preferences.set(`${namespace}:${key}`, String(value))
        return { ok: true as const, value }
      }),
      export: vi.fn(async () => ({ version: 1 as const, namespaces: {} })),
      import: vi.fn(async () => ({ ok: true as const, importedNamespaces: 0 })),
    },
    cache: { status: vi.fn(), usage: vi.fn(), clear: vi.fn() },
  }
  Object.defineProperty(window, 'optionmesh', { configurable: true, value: bridge })
  return { bridge, preferences }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('desktop preference migration', () => {
  test('migrates known app:// localStorage keys only after write and readback verification', async () => {
    const storage = localStorageMock({ 'optionmesh.sidebar-collapsed': 'true' })
    vi.stubGlobal('window', { localStorage: storage, optionmesh: undefined })
    const { bridge } = installBridge()

    await synchronizeDesktopPreferences()

    expect(bridge.preferences.set).toHaveBeenCalledWith({ namespace: 'ui', key: 'sidebar-collapsed', value: 'true' })
    expect(storage.setItem).toHaveBeenCalledWith(desktopPreferencesInternals.migrationMarker('optionmesh.sidebar-collapsed'), '1')
    expect(storage.removeItem).toHaveBeenCalledWith('optionmesh.sidebar-collapsed')
    expect(storage.values.get('optionmesh.sidebar-collapsed')).toBe('true')
  })

  test('does not remove the local value when desktop write/read verification is interrupted', async () => {
    const storage = localStorageMock({ 'optionmesh.contract-bookmarks': '["BTC"]' })
    vi.stubGlobal('window', { localStorage: storage, optionmesh: undefined })
    const { bridge } = installBridge()
    bridge.preferences.get.mockResolvedValue({ value: 'different' })

    await synchronizeDesktopPreferences()

    expect(storage.removeItem).not.toHaveBeenCalledWith('optionmesh.contract-bookmarks')
    expect(storage.values.get('optionmesh.contract-bookmarks')).toBe('["BTC"]')
  })

  test('mirrors writes to desktop store in desktop mode and remains a no-op in browser mode', async () => {
    const storage = localStorageMock()
    vi.stubGlobal('window', { localStorage: storage, optionmesh: undefined })
    const { bridge } = installBridge()

    await setDesktopBackedLocalStorage('optionmesh.training.v1', '{"version":1}')
    expect(bridge.preferences.set).toHaveBeenCalledWith({ namespace: 'training', key: 'state-v1', value: '{"version":1}' })

    delete window.optionmesh
    await setDesktopBackedLocalStorage('optionmesh.training.v1', '{"version":1}')
    expect(bridge.preferences.set).toHaveBeenCalledTimes(1)
  })

  test('skips oversized localStorage payloads instead of sending them to main', async () => {
    const storage = localStorageMock({ 'optionmesh.training.v1': 'x'.repeat(260_000) })
    vi.stubGlobal('window', { localStorage: storage, optionmesh: undefined })
    const { bridge } = installBridge()

    await synchronizeDesktopPreferences()

    expect(bridge.preferences.set).not.toHaveBeenCalled()
    expect(storage.removeItem).not.toHaveBeenCalled()
  })

  test('reports a mismatched desktop receipt and local quota failure without false success', async () => {
    const storage = localStorageMock()
    vi.stubGlobal('window', { localStorage: storage, optionmesh: undefined })
    const { bridge } = installBridge()
    bridge.preferences.set.mockResolvedValue({ ok: true, value: 'older draft' })
    expect(await setDesktopBackedLocalStorage('optionmesh.training.v1', 'new draft')).toBe(false)
    storage.setItem.mockImplementation(() => { throw new DOMException('Full', 'QuotaExceededError') })
    delete window.optionmesh
    expect(await setDesktopBackedLocalStorage('optionmesh.training.v1', 'new draft')).toBe(false)
  })
})
