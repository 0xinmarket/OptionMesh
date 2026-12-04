import { desktopBridge, type PreferenceNamespace } from './desktopBridge'

type MigratedLocalStorageKey = {
  localStorageKey: string
  namespace: PreferenceNamespace
  key: string
  maxChars: number
}

const migrationPrefix = 'optionmesh.desktop-preferences-migrated.'
const pendingWrites = new Set<Promise<boolean>>()
const failedWrites = new Set<string>()

export const desktopMigratedLocalStorageKeys: readonly MigratedLocalStorageKey[] = [
  { localStorageKey: 'optionmesh.sidebar-collapsed', namespace: 'ui', key: 'sidebar-collapsed', maxChars: 16 },
  { localStorageKey: 'optionmesh.training.v1', namespace: 'training', key: 'state-v1', maxChars: 250_000 },
  { localStorageKey: 'optionmesh.contract-bookmarks', namespace: 'contracts', key: 'bookmarks', maxChars: 20_000 },
  { localStorageKey: 'optionmesh.charting.lightweight-layout.v1', namespace: 'charting', key: 'lightweight-layout-v1', maxChars: 300_000 },
]

function migrationMarker(localStorageKey: string) {
  return `${migrationPrefix}${localStorageKey}`
}

function safeLocalStorageGet(key: string): string | null {
  try { return window.localStorage.getItem(key) } catch { return null }
}

function safeLocalStorageSet(key: string, value: string): boolean {
  try {
    window.localStorage.setItem(key, value)
    return true
  } catch {
    return false
  }
}

function safeLocalStorageRemove(key: string): void {
  try { window.localStorage.removeItem(key) } catch { /* Storage can be unavailable. */ }
}

function byLocalStorageKey(localStorageKey: string) {
  return desktopMigratedLocalStorageKeys.find((entry) => entry.localStorageKey === localStorageKey)
}

async function writeDesktopBackedLocalStorage(localStorageKey: string, value: string): Promise<boolean> {
  const entry = byLocalStorageKey(localStorageKey)
  if (entry && value.length > entry.maxChars) return false
  const localSaved = safeLocalStorageSet(localStorageKey, value)
  const bridge = desktopBridge()
  if (!entry || !bridge) return localSaved
  try {
    const receipt = await bridge.preferences.set({ namespace: entry.namespace, key: entry.key, value })
    return localSaved && receipt.ok === true && receipt.value === value
  } catch {
    return false
  }
}

export function setDesktopBackedLocalStorage(localStorageKey: string, value: string): Promise<boolean> {
  const write = writeDesktopBackedLocalStorage(localStorageKey, value).then((saved) => {
    if (saved) failedWrites.delete(localStorageKey); else failedWrites.add(localStorageKey)
    return saved
  }).finally(() => pendingWrites.delete(write))
  pendingWrites.add(write)
  return write
}

export async function flushDesktopPreferences(): Promise<void> {
  while (pendingWrites.size) await Promise.all(pendingWrites)
  if (failedWrites.size) throw new Error('Some preferences have not been saved')
}

export async function synchronizeDesktopPreferences(): Promise<void> {
  const bridge = desktopBridge()
  if (!bridge) return
  for (const entry of desktopMigratedLocalStorageKeys) {
    const marker = migrationMarker(entry.localStorageKey)
    const raw = safeLocalStorageGet(entry.localStorageKey)
    const migrated = safeLocalStorageGet(marker) === '1'
    if (raw !== null && !migrated) {
      if (raw.length > entry.maxChars) continue
      await bridge.preferences.set({ namespace: entry.namespace, key: entry.key, value: raw })
      const verified = await bridge.preferences.get({ namespace: entry.namespace, key: entry.key })
      if (verified.value === raw) {
        safeLocalStorageSet(marker, '1')
        safeLocalStorageRemove(entry.localStorageKey)
      }
    }
    const stored = await bridge.preferences.get({ namespace: entry.namespace, key: entry.key })
    if (typeof stored.value === 'string' && stored.value.length <= entry.maxChars && safeLocalStorageGet(entry.localStorageKey) === null) {
      safeLocalStorageSet(entry.localStorageKey, stored.value)
    }
  }
}

export const desktopPreferencesInternals = { migrationMarker }
