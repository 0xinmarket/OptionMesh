// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

const state = vi.hoisted(() => ({ charts: [] as Array<Record<string, any>>, destroyed: vi.fn(), unbind: vi.fn() }))
vi.mock('../lib/highchartsYAxisScale', () => ({ bindHighchartsAxisNavigation: () => state.unbind, bindHighchartsYAxisScaling: () => state.unbind, resetHighchartsAxes: vi.fn() }))
vi.mock('../lib/highcharts', () => ({ default: {
  numberFormat: (value: number, digits: number) => value.toFixed(digits),
  chart: (_host: unknown, options: unknown) => {
    const axis = { setCategories: vi.fn(), userMin: 10, userMax: 20 }
    const chart = { options, series: [] as Array<Record<string, any>>, xAxis: [axis], yAxis: [], redraw: vi.fn(), destroy: state.destroyed, setSize: vi.fn(), addSeries: (item: Record<string, any>) => { const series = { ...item, data: item.data, visible: true, setData: vi.fn((data) => { series.data = data }), remove: vi.fn() }; chart.series.push(series) } }
    state.charts.push(chart)
    return chart
  },
} }))
import { Chart } from './VolatilityModule'

afterEach(() => { state.charts.length = 0; vi.clearAllMocks(); vi.unstubAllGlobals() })
describe('Volatility chart lifetime', () => {
  it('defers offscreen charts, then keeps the first visible instance across scrolling and updates', async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    let intersect!: (entries: Array<{ isIntersecting: boolean }>) => void
    const disconnect = vi.fn()
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback: typeof intersect) { intersect = callback }
      observe() {}
      disconnect = disconnect
    })
    const host = document.createElement('div'), root = createRoot(host)
    document.body.append(host)
    const render = (value: number) => root.render(<Chart series={[{ name: 'IV', color: '#fff', data: [[1, value]] }]} />)
    try {
      await act(() => render(40))
      await act(() => render(41))
      expect(state.charts).toHaveLength(0)
      await act(() => intersect([{ isIntersecting: true }]))
      expect(state.charts).toHaveLength(1)
      const chart = state.charts[0]
      expect(chart.series[0].data[0].y).toBe(41)
      chart.series[0].visible = false
      await act(() => intersect([{ isIntersecting: false }]))
      await act(() => render(42))
      expect(state.charts).toHaveLength(1)
      expect(chart.series[0].visible).toBe(false)
      expect(chart.series[0].data[0].y).toBe(42)
    } finally { await act(() => root.unmount()); host.remove() }
    expect(disconnect).toHaveBeenCalledOnce()
    expect(state.destroyed).toHaveBeenCalledOnce()
  })
  it('updates ten publications without reconstructing charts or losing the hidden series and zoom', async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    const render = (value: number) => root.render(<Chart series={[{ name: 'IV', color: '#fff', data: [[1, value]] }]} />)
    await act(() => render(40))
    const chart = state.charts[0]
    chart.series[0].visible = false
    for (let index = 0; index < 10; index++) await act(() => render(41 + index))
    expect(state.charts).toHaveLength(1)
    expect(chart.series[0].setData).toHaveBeenCalledTimes(10)
    expect(chart.series[0].data[0]).toMatchObject({ x: 1, y: 50, marker: { enabled: true } })
    expect(chart.series[0].visible).toBe(false)
    expect(chart.xAxis[0]).toMatchObject({ userMin: 10, userMax: 20 })
    await act(() => root.unmount())
    expect(state.destroyed).toHaveBeenCalledTimes(1)
    expect(state.unbind).toHaveBeenCalledTimes(2)
    host.remove()
  })
})
