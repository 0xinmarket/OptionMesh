// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, test, vi } from 'vitest'
import type { VolatilityIndexResponse } from '../lib/api'
import { HistoryChart } from './VolatilityIndexModule'

const mock = vi.hoisted(() => {
  const chart = { pointer: { findNearestKDPoint: vi.fn() }, series: Array.from({ length: 3 }, () => ({ setData: vi.fn() })), xAxis: [{ setExtremes: vi.fn() }], yAxis: [{ setExtremes: vi.fn() }, { setExtremes: vi.fn() }], redraw: vi.fn(), destroy: vi.fn() }
  return { chart, stockChart: vi.fn(() => chart), bind: vi.fn(() => () => undefined), axisBind: vi.fn(() => () => undefined) }
})
vi.mock('../lib/highcharts', () => ({ default: { stockChart: mock.stockChart } }))
vi.mock('../lib/highchartsYAxisScale', () => ({ bindHighchartsAxisNavigation: mock.axisBind, bindHighchartsYAxisScaling: mock.bind, resetHighchartsAxes: vi.fn() }))

test('refreshes points without destroying the chart or resetting the selected view', () => {
  const root = createRoot(document.createElement('div'))
  // An older cached response may still contain the removed reference; ignore it.
  const data = { index_name: 'VIB14', target_days: 14, timestamp: '2026-09-27T00:00:00Z', history: [{ timestamp: '2026-09-27T00:00:00Z', vi: 61 }], reference: { updated_at: '2026-09-27T00:00:00Z', history: [{ timestamp: '2026-09-27T00:00:00Z', value: 35, resolution_seconds: 60 }] } } as unknown as VolatilityIndexResponse
  const now = Date.parse(data.timestamp)
  act(() => root.render(<HistoryChart data={data} range={1} now={now} />))
  expect(mock.stockChart).toHaveBeenCalledTimes(1)
  expect(mock.bind).toHaveBeenCalledWith(mock.chart, mock.chart.yAxis, false)
  expect(mock.axisBind).toHaveBeenCalledWith(mock.chart, mock.chart.xAxis)
  const options = mock.stockChart.mock.calls[0] as unknown as [HTMLElement, { series: Array<{ name: string }>; xAxis: { ordinal: boolean }; plotOptions: { series: { marker: { enabled: boolean } } } }]
  expect(options[1].series.map((series) => series.name)).toEqual(['VIB14', 'RV14', 'Drift'])
  expect(options[1].xAxis.ordinal).toBe(false)
  expect(options[1].plotOptions.series.marker.enabled).toBe(true)
  act(() => root.render(<HistoryChart data={{ ...data, history: data.history.map((point) => ({ ...point, vi: 63 })) }} range={7} now={now} />))
  expect(mock.stockChart).toHaveBeenCalledTimes(1)
  expect(mock.chart.destroy).not.toHaveBeenCalled()
  expect(mock.chart.series[0].setData).toHaveBeenLastCalledWith([[Date.parse(data.timestamp), 63]], false, false)
  expect(mock.chart.yAxis[0].setExtremes).toHaveBeenCalledWith(undefined, undefined, false, false)
  act(() => root.unmount())
  expect(mock.chart.destroy).toHaveBeenCalledOnce()
})

test('a dense-series hover marker does not override the nearest exact observation', () => {
  const marker = document.createElementNS('http://www.w3.org/2000/svg', 'circle')
  marker.classList.add('highcharts-point')
  const expected = { x: 1000, y: 35.36 }
  const previous = { x: 2000, y: 35.37, graphic: { element: marker } }
  const series = { points: [expected, previous], searchPoint: vi.fn(() => expected),
    xAxis: { toPixels: (value: number) => value === 1000 ? 100 : 102 }, yAxis: { toPixels: () => 50 } }
  const root = createRoot(document.createElement('div'))
  const data = { index_name: 'VIB30', target_days: 30, timestamp: '2026-09-27T00:00:00Z',
    history: [{ timestamp: '2026-09-27T00:00:00Z', vi: 61 }] } as unknown as VolatilityIndexResponse
  act(() => root.render(<HistoryChart data={data} range={1} now={Date.parse(data.timestamp)} />))
  const pointer = mock.chart.pointer.findNearestKDPoint as unknown as (
    series: unknown[], shared: boolean, event: unknown
  ) => unknown
  expect(pointer([series], true, { target: marker, chartX: 100, chartY: 50 })).toBe(expected)
  series.searchPoint.mockReturnValue(undefined as never)
  expect(pointer([series], true, { target: marker, chartX: 102, chartY: 50 })).toBe(previous)
  act(() => root.unmount())
})
