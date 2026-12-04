// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { clearUiSession, readUiSetting, saveUiSetting, UiSessionBoundary, uiSessionKey, uiSessionSize, useDebouncedSearch, useUiState, validUiExpiry } from './uiSession'

afterEach(() => { clearUiSession(); vi.useRealTimers(); vi.unstubAllGlobals() })

test('saves and restores the page scroll without requiring an inner table scrollbar', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const shell = document.createElement('div'); shell.className = 'terminal-shell'; document.body.append(shell)
  const root = createRoot(shell), page = document.scrollingElement ?? document.documentElement
  try {
    await act(() => root.render(<UiSessionBoundary scope="reading"><main>Table</main></UiSessionBoundary>))
    page.scrollTop = 250; document.dispatchEvent(new Event('scroll'))
    await act(() => root.render(<main>Other module</main>))
    expect(readUiSetting('reading', '$scroll')).toMatchObject({ $page: { top: 250 } })
    await act(() => root.render(<UiSessionBoundary key="new" scope="new"><main>New module</main></UiSessionBoundary>))
    expect(page.scrollTop).toBe(0)
    await act(() => root.render(<UiSessionBoundary scope="reading"><main>Table</main></UiSessionBoundary>))
    expect(page.scrollTop).toBe(250)
  } finally { await act(() => root.unmount()); shell.remove(); page.scrollTop = 0 }
})

test('reconciles a removed expiry without conflating settlement hours or changing valid selections', () => {
  const choices = ['2026-10-15T08:00:00Z', '2026-10-15T12:00:00Z']
  expect(validUiExpiry('2026-10-15T11:00:00Z', choices, 'ALL')).toBe(choices[1])
  expect(validUiExpiry(choices[0], choices, 'ALL')).toBe(choices[0])
  expect(validUiExpiry('ALL', choices, 'ALL')).toBe('ALL')
  expect(validUiExpiry('expired', [], '')).toBe('')
})

test('restores settings before rendering, separates scopes, and retains no mounted hidden screen', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div'), root = createRoot(host)
  let dispose = 0, observed = '', set: (value: string) => void = () => undefined
  function Screen() {
    const [value, update] = useUiState('query', '')
    observed = value; set = update
    return <input value={value} onChange={() => undefined} ref={(node) => () => { if (node) dispose++ }} />
  }
  const view = (scope: string) => <UiSessionBoundary key={scope} scope={scope}><Screen /></UiSessionBoundary>
  try {
    await act(() => root.render(view('BTC-RAW')))
    await act(() => set('retained'))
    await act(() => root.render(view('ETH-RAW')))
    expect(observed).toBe(''); expect(dispose).toBeGreaterThan(0)
    await act(() => root.render(view('BTC-RAW')))
    expect(observed).toBe('retained')
    expect(host.querySelectorAll('input')).toHaveLength(1)
    await act(() => root.render(view('BTC-AGG')))
    expect(observed).toBe('')
  } finally { await act(() => root.unmount()) }
})

test('keeps history choice across market scopes but separates underlyings without stale writes', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const root = createRoot(document.createElement('div'))
  let observed = '', query = '', choose: (value: string) => void = () => undefined
  function Screen({ symbol }: { symbol: string }) {
    const [history, update] = useUiState('history', 'recorded', `history:${symbol}`)
    const [search] = useUiState('query', '')
    observed = history; query = search; choose = update
    return <span>{history}</span>
  }
  const view = (scope: string, symbol: string) => <UiSessionBoundary key={scope} scope={scope}><Screen symbol={symbol} /></UiSessionBoundary>
  try {
    saveUiSetting('BTC-RAW', 'query', 'BTC search')
    await act(() => root.render(view('BTC-RAW', 'BTC')))
    await act(() => choose('delta_mark'))
    await act(() => root.render(view('BTC-AGG', 'BTC')))
    expect(observed).toBe('delta_mark'); expect(query).toBe('')
    await act(() => root.render(view('BTC-RAW-other-venues', 'BTC')))
    expect(observed).toBe('delta_mark')
    await act(() => root.render(view('BTC-RAW-other-venues', 'ETH')))
    expect(observed).toBe('recorded')
    expect(readUiSetting('history:BTC', 'history')).toBe('delta_mark')
    await act(() => choose('okx_reconstructed'))
    await act(() => root.render(view('BTC-RAW', 'BTC')))
    expect(observed).toBe('delta_mark'); expect(query).toBe('BTC search')
    expect(readUiSetting('history:ETH', 'history')).toBe('okx_reconstructed')
  } finally { await act(() => root.unmount()) }
})

test('keeps only bounded serializable settings, clones Sets, and resets with the session', () => {
  const value = new Set(['delta', 'iv'])
  expect(saveUiSetting('scope', 'columns', value)).toBe(true)
  value.clear()
  expect(readUiSetting('scope', 'columns')).toEqual(new Set(['delta', 'iv']))
  expect(saveUiSetting('scope', 'too-large', 'x'.repeat(20_000))).toBe(false)
  expect(saveUiSetting('scope', 'dom', document.body)).toBe(false)
  for (let index = 0; index < 100; index++) saveUiSetting(`scope-${index}`, 'query', 'x'.repeat(8_000))
  expect(uiSessionSize().entries).toBeLessThanOrEqual(64)
  expect(uiSessionSize().bytes).toBeLessThanOrEqual(1024 * 1024)
  clearUiSession()
  expect(uiSessionSize()).toEqual({ entries: 0, bytes: 0 })
  expect(uiSessionKey('chain', 'RAW', 'BTC', ['bybit', 'delta'])).toBe(uiSessionKey('chain', 'RAW', 'BTC', ['delta', 'bybit']))
  expect(uiSessionKey('chain', 'AGGREGATED', 'BTC', ['delta'])).toBe(uiSessionKey('chain', 'AGGREGATED', 'BTC', []))
})

test('debounces server search only, starts from restored value and cancels obsolete timers', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); vi.useFakeTimers()
  const root = createRoot(document.createElement('div'))
  let query = ''
  function View({ value }: { value: string }) { query = useDebouncedSearch(value).search; return null }
  try {
    await act(() => root.render(<View value="restored" />)); expect(query).toBe('restored')
    await act(() => root.render(<View value="B" />))
    await act(() => { vi.advanceTimersByTime(100); root.render(<View value="BTC" />) })
    await act(() => vi.advanceTimersByTime(199)); expect(query).toBe('restored')
    await act(() => vi.advanceTimersByTime(1)); expect(query).toBe('BTC')
  } finally { await act(() => root.unmount()) }
  expect(vi.getTimerCount()).toBe(0)
})

test('flushes the latest draft immediately and cancels the obsolete debounce', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); vi.useFakeTimers()
  const root = createRoot(document.createElement('div'))
  let result: ReturnType<typeof useDebouncedSearch> | undefined
  function View({ value }: { value: string }) { result = useDebouncedSearch(value); return null }
  try {
    await act(() => root.render(<View value="" />))
    await act(() => root.render(<View value="B" />))
    await act(() => root.render(<View value="BTC" />))
    expect(result!.search).toBe('')
    await act(() => result!.flush())
    expect(result!.search).toBe('BTC')
    expect(vi.getTimerCount()).toBe(0)
    await act(() => vi.advanceTimersByTime(500))
    expect(result!.search).toBe('BTC')
  } finally { await act(() => root.unmount()) }
})
