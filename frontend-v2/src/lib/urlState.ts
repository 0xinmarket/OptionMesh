import type { DataMode } from './api'

export const terminalPages = [
  'gex',
  'options-chain',
  'overview',
  'options-screener',
  'live-flow',
  'flow-alerts',
  'interval-flow',
  'odte-flow',
  'oi-explorer',
  'contract-lookup',
  'market-tide',
  'periscope',
  'exposures',
  'delta-flow',
  'charting',
  'volatility-index',
  'volatility',
  'training',
] as const

export type TerminalPage = typeof terminalPages[number]
export type TerminalUrlState = { page: TerminalPage; mode: DataMode; ticker: string }
export type HistoryWriteMode = 'push' | 'replace'

export const defaultTerminalUrlState: TerminalUrlState = { page: 'gex', mode: 'RAW', ticker: 'BTC' }

const terminalPageSet = new Set<string>(terminalPages)

export function normalizeUrlTicker(value: unknown, fallback = defaultTerminalUrlState.ticker): string {
  const ticker = String(value ?? '').trim().toUpperCase()
  if (!ticker || ticker.length > 24) return fallback
  if (![...ticker].every((character) => /[A-Z0-9_-]/.test(character))) return fallback
  return ticker
}

export function normalizeTerminalUrlState(value: Partial<TerminalUrlState>): TerminalUrlState {
  const page = terminalPageSet.has(String(value.page)) ? value.page as TerminalPage : defaultTerminalUrlState.page
  const rawMode = String(value.mode ?? '').toUpperCase()
  const mode: DataMode = rawMode === 'AGGREGATED' ? 'AGGREGATED' : rawMode === 'RAW' ? 'RAW' : defaultTerminalUrlState.mode
  return {
    page,
    mode,
    ticker: normalizeUrlTicker(value.ticker),
  }
}

export function parseTerminalUrlState(input: string | URL): TerminalUrlState {
  const url = typeof input === 'string' ? new URL(input, 'http://local.invalid') : input
  return normalizeTerminalUrlState({
    page: (url.searchParams.get('page') as TerminalPage | null) ?? undefined,
    mode: (url.searchParams.get('mode') as DataMode | null) ?? undefined,
    ticker: url.searchParams.get('ticker') ?? undefined,
  })
}

export function terminalUrlSearch(state: Partial<TerminalUrlState>, currentSearch = ''): string {
  const next = normalizeTerminalUrlState(state)
  const params = new URLSearchParams(currentSearch)
  params.set('page', next.page)
  params.set('mode', next.mode)
  params.set('ticker', next.ticker)
  return params.toString()
}

export function terminalUrlHref(state: Partial<TerminalUrlState>, href: string): string {
  const url = new URL(href, 'http://local.invalid')
  url.search = terminalUrlSearch(state, url.search)
  url.hash = ''
  return `${url.pathname}${url.search ? `?${url.searchParams.toString()}` : ''}`
}

export function writeTerminalUrlState(
  state: Partial<TerminalUrlState>,
  mode: HistoryWriteMode,
  history: Pick<History, 'pushState' | 'replaceState'> = window.history,
  location: Pick<Location, 'href'> = window.location,
) {
  const href = terminalUrlHref(state, location.href)
  if (mode === 'replace') history.replaceState(null, '', href)
  else history.pushState(null, '', href)
}
