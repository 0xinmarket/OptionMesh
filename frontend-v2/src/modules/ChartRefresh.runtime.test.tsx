// @vitest-environment jsdom
import { act, type ReactElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'

const state = vi.hoisted(() => ({ charts: [] as any[], unbind: vi.fn() }))
vi.mock('../lib/useNearViewport', () => ({ useNearViewport: () => ({ ref: { current: null }, near: true }) }))
vi.mock('../lib/highchartsYAxisScale', () => ({ bindHighchartsAxisNavigation: () => state.unbind, bindHighchartsYAxisScaling: () => state.unbind }))
vi.mock('../lib/highcharts', async (original) => {
  const actual = await original<any>()
  return { ...actual, default: { ...actual.default, chart: (_host: unknown, options: any) => {
    const axis = { options: { min: 0, max: 100 }, userMin: undefined as number | undefined,
      userMax: undefined as number | undefined, getExtremes: () => ({ userMin: axis.userMin, userMax: axis.userMax }),
      setExtremes: vi.fn((min, max) => { axis.userMin = min; axis.userMax = max }) }
    const chart = { options, container: _host, axes: [axis], xAxis: [axis], yAxis: [], series: [] as any[], redraw: vi.fn(), destroy: vi.fn(),
      update: vi.fn((next) => {
        chart.options = next
        chart.series = (next.series ?? []).map((item: any) => ({ name: item.name, options: item, visible: true,
          setVisible(visible: boolean) { this.visible = visible } }))
        axis.userMin = undefined; axis.userMax = undefined
      }) }
    chart.update(options)
    state.charts.push(chart)
    return chart
  } } }
})
import { DeltaChart } from './DeltaFlowModule'
import { Chart } from './VenueExposureModule'
import { ImpactChart } from './MarketTideModule'

afterEach(() => { state.charts.length = 0; vi.clearAllMocks(); vi.unstubAllGlobals() })

test.each(['delta', 'venue', 'tide'] as const)('%s keeps chart, legend and manual zoom through ten publications', async (kind) => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const render = (value: number, scope = 'BTC') => {
    let element: ReactElement
    if (kind === 'delta') element = <DeltaChart key={scope} symbol={scope} candles={null} intervalMinutes={5}
      points={[{ time: 1, call: value, put: 0, callPremium: value, putPremium: 0, net: value, spot: 100, venues: ['bybit'], eligiblePrints: 1 }]} />
    else if (kind === 'venue') element = <Chart key={scope} className="test-chart" navigation="x"
      options={{ series: [{ name: 'Calls', type: 'line', data: [value] }] }} />
    else element = <ImpactChart key={scope} spot={100} records={[{ underlying: scope, strike: 100, option_type: 'C', open_interest_underlying: value } as any]} />
    root.render(element)
  }
  try {
    await act(() => render(1))
    const chart = state.charts[0]
    chart.series[0].visible = false
    chart.xAxis[0].userMin = 20; chart.xAxis[0].userMax = 40
    for (let index = 0; index < 10; index++) await act(() => render(index + 2))
    expect(state.charts).toHaveLength(1)
    expect(chart.destroy).not.toHaveBeenCalled()
    expect(chart.series[0].visible).toBe(false)
    expect(chart.xAxis[0]).toMatchObject({ userMin: 20, userMax: 40 })
    const values = chart.options.series.flatMap((series: any) => series.data)
    if (kind === 'delta') expect(values).toContainEqual(expect.objectContaining({ x: 1, y: 11 }))
    else expect(values).toContain(kind === 'tide' ? -11 : 11)
    await act(() => render(12, 'ETH'))
    expect(state.charts).toHaveLength(2)
    expect(chart.destroy).toHaveBeenCalledTimes(1)
    expect(state.charts[1].series[0].visible).toBe(true)
  } finally { await act(() => root.unmount()); host.remove() }
  expect(state.charts[1].destroy).toHaveBeenCalledTimes(1)
})
