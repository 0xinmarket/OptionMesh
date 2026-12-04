// @vitest-environment jsdom
import { act, useLayoutEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import type { LiveFlowSnapshot } from '../lib/api'
import { FlowModule } from './FlowModule'

let current: LiveFlowSnapshot | null = null
vi.mock('../lib/terminalStore', async (original) => ({ ...await original<typeof import('../lib/terminalStore')>(), useTerminalResource: () => ({ value: current, loading: !current, refreshing: false, error: null, refresh: async () => current }) }))
vi.mock('../lib/useMarketUpdates', () => ({ MARKET_UPDATE_EVENT: 'test-flow-update', useMarketUpdateRefresh: () => undefined }))
const snapshot = (instrument: string, minute: number): LiveFlowSnapshot => ({ symbol: 'ALL', scope: 'RAW', venues: ['deribit'], updated_at: `2026-10-13T12:${minute}:00Z`,
  window: { complete: true } as never, summary: { prints: 1, size: 5, premium_usd: 50 },
  trades: [{ event_id: instrument, exchange: 'deribit', instrument, underlying: 'BTC', option_type: 'C', strike: 100_000, timestamp: `2026-10-13T12:${minute}:00Z`, size: 5, price_usd: 10 }] })
afterEach(() => { current = null; vi.useRealTimers(); vi.unstubAllGlobals() })

test('paints an existing factual resource in the first commit before passive effects', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div'), root = createRoot(host)
  current = snapshot('CACHED-CONTRACT', 10)
  let firstCommit = ''
  function Probe({ venues }: { venues: string[] }) {
    useLayoutEffect(() => { firstCommit = host.querySelector('tbody')?.textContent ?? '' }, [venues])
    return <FlowModule sessionId="test" rawVenues={venues} />
  }
  try {
    await act(() => root.render(<Probe venues={[]} />))
    expect(firstCommit).toContain('CACHED-CONTRACT')
    current = snapshot('OTHER-SOURCE', 11)
    await act(() => root.render(<Probe venues={['bybit']} />))
    expect(firstCommit).toContain('OTHER-SOURCE')
    expect(firstCommit).not.toContain('CACHED-CONTRACT')
  } finally { await act(() => root.unmount()) }
})

test('retains native numeric and clock formatting without rebuilding formatters per row', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div'), root = createRoot(host)
  const values = [0, .00001, 1.235, 999.999, 1000, 1_000_000]
  current = snapshot('FORMATTED', 10)
  current.trades = values.map((size, index) => ({ ...current!.trades[0], instrument: `FORMATTED-${index}`, event_id: `format-${index}`, size, price_usd: size }))
  const expectedTime = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(current.updated_at!))
  const expected = values.map(value => ({ size: value.toLocaleString('en-US', { maximumFractionDigits: 2 }), fill: `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` }))
  const NativeDateTimeFormat = Intl.DateTimeFormat
  const dates = vi.spyOn(Intl, 'DateTimeFormat').mockImplementation(function (locales, options) { return new NativeDateTimeFormat(locales, options) })
  const numbers = vi.spyOn(Number.prototype, 'toLocaleString')
  try {
    await act(() => root.render(<FlowModule sessionId="test" rawVenues={[]} />))
    for (const row of host.querySelectorAll('tbody tr')) {
      const index = Number(row.querySelector('.flow-contract')!.textContent!.split('-').at(-1))
      const cells = row.querySelectorAll('td')
      expect(cells[0].textContent).toBe(expectedTime)
      expect(cells[9].textContent).toBe(expected[index].fill)
      expect(cells[11].textContent).toBe(expected[index].size)
    }
    expect(dates.mock.calls.length).toBeLessThanOrEqual(1)
    expect(numbers.mock.calls.length).toBeLessThanOrEqual(3)
  } finally { await act(() => root.unmount()); dates.mockRestore(); numbers.mockRestore() }
})

test('pause freezes rows, totals and timestamp while receiving deltas; resume shows the latest state', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); vi.useFakeTimers()
  const host = document.createElement('div'), root = createRoot(host)
  current = snapshot('FIRST-CONTRACT', 10)
  try {
    await act(() => root.render(<FlowModule sessionId="test" rawVenues={[]} />))
    const pause = host.querySelector<HTMLButtonElement>('.flow-pause')!
    await act(() => pause.click())
    const frozenTable = host.querySelector('tbody')!.textContent
    const frozenTotals = host.querySelector('.flow-tape-status')!.textContent
    expect(host.textContent).toContain('PAUSED')
    await act(() => {
      window.dispatchEvent(new CustomEvent('test-flow-update', { detail: { type: 'market_delta', delta: snapshot('NEW-CONTRACT', 11).trades } }))
      vi.advanceTimersByTime(80)
    })
    current = { ...snapshot('LATEST-CONTRACT', 12), summary: { prints: 3, size: 15, premium_usd: 150 } }
    await act(() => root.render(<FlowModule sessionId="test" rawVenues={[]} />))
    expect(host.querySelector('tbody')!.textContent).toBe(frozenTable)
    expect(host.querySelector('.flow-tape-status')!.textContent).toBe(frozenTotals)
    await act(() => pause.click())
    expect(host.querySelector('tbody')!.textContent).toContain('LATEST-CONTRACT')
    expect(host.querySelector('.flow-tape-status')!.textContent).toContain('150')
    expect(pause.textContent).toBe('Pause display')
    await act(() => pause.click())
    current = snapshot('OTHER-SOURCE', 13)
    await act(() => root.render(<FlowModule sessionId="test" rawVenues={['bybit']} />))
    expect(host.querySelector('.flow-pause')!.textContent).toBe('Pause display')
    expect(host.querySelector('tbody')!.textContent).toContain('OTHER-SOURCE')
  } finally { await act(() => root.unmount()) }
  expect(vi.getTimerCount()).toBe(0)
})

test('cannot pause an empty initial table', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div'), root = createRoot(host)
  try {
    await act(() => root.render(<FlowModule sessionId="test" rawVenues={[]} />))
    expect(host.querySelector<HTMLButtonElement>('.flow-pause')!.disabled).toBe(true)
  } finally { await act(() => root.unmount()) }
})
