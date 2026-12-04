// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import Highcharts, { refreshHighcharts } from '../lib/highcharts'
import { HighTide, TideChart, type Point } from './ZeroDteFlowModule'
import { clearUiSession, UiSessionBoundary } from '../lib/uiSession'

vi.mock('../lib/highcharts', () => ({ default: { chart: vi.fn(), numberFormat: (v: number) => String(v) }, refreshHighcharts: vi.fn() }))
vi.mock('../lib/useNearViewport', () => ({ useNearViewport: () => ({ ref: { current: null }, near: true }) }))
vi.mock('../lib/highchartsYAxisScale', async importOriginal => ({ ...await importOriginal<typeof import('../lib/highchartsYAxisScale')>(), bindHighchartsAxisNavigation: () => vi.fn(), resetHighchartsAxes: vi.fn() }))
afterEach(() => { vi.restoreAllMocks(); vi.clearAllMocks(); vi.unstubAllGlobals() })

function retainedChart(scale = 1) {
  const coordinate = () => 50
  const series = ['SPOT', 'PRINT SIZE', 'NPP', 'NCP'].map((name, index) => {
    const point = { x: 1000, y: [209, 3, -2, 1][index], isInside: true, setState: vi.fn() }
    return { name, visible: true, options: {}, points: [point], searchPoint: vi.fn(() => point), xAxis: { toPixels: coordinate }, yAxis: { toPixels: coordinate } }
  })
  return { series, container: { getBoundingClientRect: () => ({ left: 0, top: 0, width: 100 * scale, height: 100 * scale }) }, chartWidth: 100, chartHeight: 100,
    xAxis: [{ hideCrosshair: vi.fn(), drawCrosshair: vi.fn(), getExtremes: () => ({ min: 0, max: 2000 }) }],
    pointer: { normalize: () => ({ chartX: -100, chartY: -100 }) }, plotLeft: 0, plotTop: 0, isInsidePlot: () => true, destroy: vi.fn() }
}

test.each([1, 1.25, 1.5])('first weekly pointer move at scale %s uses rendered points before the asynchronous index', async scale => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.useFakeTimers()
  const chart = retainedChart(scale)
  chart.series.forEach(series => series.searchPoint.mockReturnValue(undefined as never))
  vi.mocked(Highcharts.chart).mockReturnValue(chart as never)
  const host = document.createElement('div'), root = createRoot(host), hover = vi.fn()
  const point: Point = { time: 1000, spot: 209, calls: 1, puts: -2, contracts: 3, bucket: 3, record: null, measured: 3, missing: 0, reasons: [], partial: false }
  try {
    await act(() => root.render(<HighTide points={[point]} candles={[]} onHover={hover} onContract={vi.fn()} />))
    const target = host.querySelector('.zero-highchart')!
    act(() => target.dispatchEvent(new MouseEvent('mousemove', { clientX: 50 * scale, clientY: 50 * scale })))
    expect(hover).toHaveBeenLastCalledWith(point)
    expect(host.querySelector('[role="tooltip"]')?.textContent).toContain('$209')
    expect(vi.getTimerCount()).toBe(0)
    act(() => target.dispatchEvent(new MouseEvent('mouseleave')))
    expect(host.querySelector('[role="tooltip"]')).toBeNull()
    expect(vi.getTimerCount()).toBe(0)
    chart.series.forEach(series => { series.points.length = 0 })
    act(() => target.dispatchEvent(new MouseEvent('mousemove', { clientX: 50 * scale, clientY: 50 * scale })))
    expect(hover).toHaveBeenLastCalledWith(null)
    expect(host.querySelector('[role="tooltip"]')).toBeNull()
    expect(vi.getTimerCount()).toBe(0)
  } finally { await act(() => root.unmount()); vi.useRealTimers() }
})

test('each tide panel restores its own expiry and moneyness without overwriting Weekly', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div'), root = createRoot(host)
  const view = <UiSessionBoundary scope="zero-dte"><TideChart title="Same day" rows={[]} candles={[]} candleState={null} defaultScope="zero" onContract={vi.fn()} /><TideChart title="Weekly" rows={[]} candles={[]} candleState={null} defaultScope="weekly" onContract={vi.fn()} /></UiSessionBoundary>
  try {
    await act(() => root.render(view))
    await act(() => root.render(null))
    await act(() => root.render(view))
    const triggers = [...host.querySelectorAll('.zero-select-trigger')].map(element => element.textContent)
    expect(triggers).toEqual(['Same-day 0DTE', 'All moneyness', 'Weekly ≤ 7D', 'All moneyness'])
  } finally { await act(() => root.unmount()); clearUiSession() }
})

test('0DTE keeps its chart over ten refreshes and pointer callbacks read the latest exact bucket', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const chart = retainedChart(), destroy = chart.destroy
  vi.mocked(Highcharts.chart).mockReturnValue(chart as never)
  const host = document.createElement('div')
  const root = createRoot(host)
  const hover = vi.fn()
  const point = (spot: number): Point => ({ time: 1000, spot, calls: 1, puts: -2, contracts: 3, bucket: 3,
    record: null, measured: 3, missing: 0, reasons: [], partial: false })
  try {
    for (let i = 0; i < 10; i++) {
      await act(async () => { root.render(<HighTide points={[point(200 + i)]} candles={[]} onHover={hover} onContract={vi.fn()} />) })
    }
    expect(Highcharts.chart).toHaveBeenCalledOnce()
    expect(refreshHighcharts).toHaveBeenCalledTimes(10)
    expect(destroy).not.toHaveBeenCalled()
    act(() => host.querySelector('.zero-highchart')!.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 50, clientY: 50 })))
    expect(hover).toHaveBeenLastCalledWith(point(209))
    expect(host.querySelector('[role="tooltip"]')?.textContent).toContain('$209')
  } finally { await act(() => root.unmount()) }
  expect(destroy).toHaveBeenCalledOnce()
})

test.each([1, 1.25, 1.5])('0DTE spot hover at scale %s never substitutes a neighboring flow bucket', async scale => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const chart = retainedChart(scale)
  chart.series[0].points[0].x = 30_000
  chart.series[0].points[0].y = 270
  for (const series of chart.series.slice(1)) series.yAxis.toPixels = () => 90
  vi.mocked(Highcharts.chart).mockReturnValue(chart as never)
  const host = document.createElement('div'), root = createRoot(host), hover = vi.fn()
  const bucket: Point = { time: 1000, spot: 200, calls: 1, puts: -2, contracts: 3, bucket: 3, record: null, measured: 3, missing: 0, reasons: [], partial: false }
  try {
    await act(() => root.render(<HighTide points={[bucket]} candles={[]} onHover={hover} onContract={vi.fn()} />))
    const target = host.querySelector('.zero-highchart')!
    act(() => target.dispatchEvent(new MouseEvent('mousemove', { clientX: 50 * scale, clientY: 50 * scale })))
    expect(hover).toHaveBeenLastCalledWith(expect.objectContaining({ time: 30_000, spot: 270, calls: null, puts: null, contracts: null, record: null }))
    expect(chart.series[0].searchPoint).toHaveBeenCalledWith(expect.objectContaining({ chartX: 50, chartY: 50 }), true)
    expect([...host.querySelectorAll('[role="tooltip"] strong')].map(e => e.textContent)).toEqual(['$270', '—', '—', '—', '3'])
    expect(chart.xAxis[0].drawCrosshair).toHaveBeenLastCalledWith(expect.anything(), chart.series[0].points[0])
    act(() => target.dispatchEvent(new MouseEvent('mouseleave')))
    expect(host.querySelector('[role="tooltip"]')).toBeNull()
    expect(hover).toHaveBeenLastCalledWith(null)
    act(() => target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true })))
    expect(hover).toHaveBeenLastCalledWith(expect.objectContaining({ time: 1000, spot: null, calls: 1, puts: -2 }))
  } finally { await act(() => root.unmount()) }
  expect(chart.destroy).toHaveBeenCalledOnce()
})
