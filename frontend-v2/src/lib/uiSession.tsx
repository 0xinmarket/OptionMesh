import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react'

const Scope = createContext<string | null>(null)
const entries = new Map<string, Map<string, string>>()
const MAX_ENTRIES = 64, MAX_BYTES = 1024 * 1024, MAX_VALUE_BYTES = 16 * 1024
const bytes = (value: string) => new TextEncoder().encode(value).length

export function uiSessionKey(page: string, mode: string, ticker: string, venues: readonly string[]) {
  return JSON.stringify([page, mode, ticker, mode === 'RAW' ? [...new Set(venues)].sort() : []])
}

export function clearUiSession() { entries.clear() }
export function validUiExpiry(value: string, available: readonly string[], fallback: string) {
  if (value === fallback || available.includes(value)) return value
  if (!available.length) return fallback
  const target = Date.parse(value)
  if (!Number.isFinite(target)) return available[0]
  return available.reduce((best, item) => Math.abs(Date.parse(item) - target) < Math.abs(Date.parse(best) - target) ? item : best, available[0])
}
export function hasUiSettings(scope: string) { return [...(entries.get(scope)?.keys() ?? [])].some((name) => name !== '$scroll') }
export function uiSessionSize() {
  let size = 0
  for (const [scope, values] of entries) {
    size += bytes(scope)
    for (const [name, value] of values) size += bytes(name) + bytes(value)
  }
  return { entries: entries.size, bytes: size }
}

export function saveUiSetting(scope: string, name: string, value: unknown) {
  let encoded: string
  try {
    encoded = JSON.stringify(value, (_key, item) => {
      if (typeof item === 'function' || typeof item === 'symbol') throw new Error('Not a UI setting')
      if (item instanceof Set) return { $uiSet: [...item] }
      if (item && typeof item === 'object' && !Array.isArray(item) && Object.getPrototypeOf(item) !== Object.prototype) throw new Error('Not a plain UI setting')
      return item
    })
    if (encoded === undefined || bytes(encoded) > MAX_VALUE_BYTES) return false
  } catch { return false }
  const values = entries.get(scope) ?? new Map<string, string>()
  values.set(name, encoded)
  entries.delete(scope)
  entries.set(scope, values)
  while (entries.size > MAX_ENTRIES || uiSessionSize().bytes > MAX_BYTES) entries.delete(entries.keys().next().value!)
  return true
}

export function readUiSetting<T>(scope: string, name: string): T | undefined {
  const values = entries.get(scope), encoded = values?.get(name)
  if (encoded === undefined) return undefined
  entries.delete(scope); entries.set(scope, values!)
  return JSON.parse(encoded, (_key, item) => item && typeof item === 'object' && Array.isArray(item.$uiSet) ? new Set(item.$uiSet) : item) as T
}

export function useUiState<T>(name: string, initial: T | (() => T), explicitScope?: string): [T, Dispatch<SetStateAction<T>>] {
  const inheritedScope = useContext(Scope)
  const scope = explicitScope ?? inheritedScope
  const restore = () => {
    const saved = scope ? readUiSetting<T>(scope, name) : undefined
    return saved !== undefined ? saved : typeof initial === 'function' ? (initial as () => T)() : initial
  }
  const [value, setValue] = useState<T>(restore)
  const [previous, setPrevious] = useState({ scope, name })
  // Restore before commit so a previous underlying's choice is never written into the next one.
  if (previous.scope !== scope || previous.name !== name) {
    setPrevious({ scope, name })
    setValue(() => restore())
  }
  useLayoutEffect(() => { if (scope) saveUiSetting(scope, name, value) }, [name, scope, value])
  return [value, setValue]
}

export function useChangeEffect(effect: () => void, dependencies: readonly unknown[]) {
  const previous = useRef(dependencies)
  useEffect(() => {
    if (dependencies.some((item, index) => !Object.is(item, previous.current[index]))) { previous.current = dependencies; effect() }
  }, dependencies)
}

export function useDebouncedSearch(value: string, delay = 200) {
  const [debounced, setDebounced] = useState(value)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const cancel = useCallback(() => { if (timer.current != null) window.clearTimeout(timer.current); timer.current = null }, [])
  useEffect(() => {
    if (debounced === value) return
    timer.current = window.setTimeout(() => { timer.current = null; setDebounced(value) }, delay)
    return cancel
  }, [cancel, debounced, delay, value])
  const flush = useCallback(() => { cancel(); setDebounced(value) }, [cancel, value])
  return { search: debounced, flush }
}

type ScrollPositions = Record<string, { top: number; left: number }>
function ScrollMemory() {
  const scope = useContext(Scope)!
  useLayoutEffect(() => {
    const shell = document.querySelector<HTMLElement>('.terminal-shell')
    if (!shell) return
    const saved = readUiSetting<ScrollPositions>(scope, '$scroll') ?? {}
    const positions: ScrollPositions = { ...saved }
    let cancelled = false, timer: ReturnType<typeof setTimeout> | undefined
    const page = (document.scrollingElement as HTMLElement | null) ?? document.documentElement
    const targets = () => [page, ...Array.from(shell.querySelectorAll<HTMLElement>(':scope > main, [data-ui-scroll-key]'))]
    const keyOf = (element: HTMLElement) => element === page ? '$page' : element.dataset.uiScrollKey ?? 'main'
    const save = (event: Event) => {
      const target = event.target === document ? page : event.target
      if (target instanceof HTMLElement && (target === page || shell.contains(target) && (target.tagName === 'MAIN' && target.parentElement === shell || target.dataset.uiScrollKey))) {
        positions[keyOf(target)] = { top: target.scrollTop, left: target.scrollLeft }
      }
    }
    const cancel = () => { cancelled = true; if (timer) clearTimeout(timer) }
    const deadline = Date.now() + 15_000
    const restore = () => {
      if (cancelled) return
      const available = targets()
      let pending = !available.length || Object.keys(saved).some((key) => !available.some((target) => keyOf(target) === key))
      for (const target of available) {
        const position = saved[keyOf(target)] ?? (target === page ? { top: 0, left: 0 } : undefined)
        if (!position) continue
        target.scrollTop = position.top; target.scrollLeft = position.left
        if (Math.abs(target.scrollTop - position.top) > 1 || Math.abs(target.scrollLeft - position.left) > 1) pending = true
      }
      if (pending && Date.now() < deadline) timer = setTimeout(restore, 100)
    }
    restore()
    document.addEventListener('scroll', save, true)
    shell.addEventListener('wheel', cancel, { passive: true })
    shell.addEventListener('pointerdown', cancel)
    shell.addEventListener('keydown', cancel)
    return () => {
      cancel()
      for (const target of targets()) positions[keyOf(target)] = { top: target.scrollTop, left: target.scrollLeft }
      saveUiSetting(scope, '$scroll', positions)
      document.removeEventListener('scroll', save, true)
      shell.removeEventListener('wheel', cancel)
      shell.removeEventListener('pointerdown', cancel)
      shell.removeEventListener('keydown', cancel)
    }
  }, [scope])
  return null
}

export function UiSessionBoundary({ scope, children }: { scope: string; children: ReactNode }) {
  return <Scope.Provider value={scope}>{children}<ScrollMemory /></Scope.Provider>
}
