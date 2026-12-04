// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { api, type ChainSnapshot } from '../lib/api'
import { getResourceSnapshot, resetTerminalStoreForTests } from '../lib/terminalStore'
import { screenerPageResource } from '../lib/marketResources'
import { clearUiSession, UiSessionBoundary } from '../lib/uiSession'
import { OptionsScreenerModule } from './OptionsScreenerModule'

const props = { mode: 'RAW' as const, sessionId: 'test', rawVenues: [], availableVenues: ['deribit'], onRawVenuesChange: () => undefined }
const value = (instrument: string): ChainSnapshot => ({ state: 'LIVE', symbol: 'ALL', scope: 'RAW', venues: ['deribit'], updated_at: '2026-10-14T12:00:00Z',
  records: [{ instrument, underlying: 'BTC', option_type: 'C', strike: 100, volume_underlying: 5 }],
  pagination: { page: 0, page_size: 100, total: 1, catalog_count: 1 } } as ChainSnapshot)
afterEach(() => { resetTerminalStoreForTests(); clearUiSession(); vi.restoreAllMocks(); vi.useRealTimers(); vi.unstubAllGlobals() })

test.each(['blur', 'Enter'])('final %s search starts before unmount, deduplicates on return and never reports previous rows as ready', async (trigger) => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); vi.useFakeTimers()
  let resolve: (value: ChainSnapshot) => void = () => undefined
  let signal: AbortSignal | undefined
  const fetch = vi.spyOn(api, 'screenerPage').mockImplementation(async (_mode, _session, _venues, options, nextSignal) => {
    if (!options.search) return value('PREVIOUS')
    signal = nextSignal
    return await new Promise<ChainSnapshot>((done) => { resolve = done })
  })
  const host = document.createElement('div'), root = createRoot(host)
  const screen = <UiSessionBoundary scope="test-screener"><OptionsScreenerModule {...props} /></UiSessionBoundary>
  const typeQuery = (query: string) => {
    const input = host.querySelector<HTMLInputElement>('.screener-search input')!
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, query)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }
  try {
    await act(() => root.render(screen))
    await act(() => typeQuery('BTC'))
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(host.querySelector('.screener-table-edge')!.getAttribute('data-ui-ready')).toBe('false')
    expect(host.textContent).toContain('Previous results')
    await act(() => {
      const input = host.querySelector('input')!
      input.dispatchEvent(trigger === 'blur' ? new FocusEvent('focusout', { bubbles: true }) : new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    })
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch.mock.calls[1][3]).toMatchObject({ search: 'BTC', page: 0 })
    await act(() => root.render(null))
    expect(signal?.aborted).toBe(false)
    await act(() => root.render(screen))
    expect(fetch).toHaveBeenCalledTimes(2)
    await act(() => resolve(value('CURRENT-BTC')))
    const descriptor = screenerPageResource('RAW', 'test', [], { page: 0, search: 'BTC', optionType: 'ALL', minimumVolume: 0, sortBy: 'volume', direction: 'desc' })
    expect(getResourceSnapshot<ChainSnapshot>(descriptor.key).value?.records[0].instrument).toBe('CURRENT-BTC')
    expect(host.textContent).toContain('CURRENT-BTC')
    expect(host.querySelector('.screener-table-edge')!.getAttribute('data-ui-ready')).toBe('true')
  } finally { await act(() => root.unmount()) }
  // The shared store's existing idle persistence outlives a mounted screen.
  await act(() => vi.advanceTimersByTimeAsync(180))
  expect(vi.getTimerCount()).toBe(0)
})
