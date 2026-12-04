// @vitest-environment jsdom
import { expect, test, vi } from 'vitest'
import type Highcharts from 'highcharts'
import { bindHighchartsAxisNavigation } from './highchartsYAxisScale'

test('zooms, pans, resets, clamps and removes chart-axis listeners', () => {
  const container = document.createElement('div')
  container.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100, x: 0, y: 0, toJSON: () => ({}) })
  Object.assign(container, { setPointerCapture: vi.fn(), releasePointerCapture: vi.fn() })
  let min = 0
  let max = 100
  const setExtremes = vi.fn((nextMin?: number, nextMax?: number) => {
    min = nextMin ?? 0
    max = nextMax ?? 100
  })
  const axis = {
    horiz: true,
    getExtremes: () => ({ min, max, dataMin: 0, dataMax: 100 }),
    setExtremes,
    toValue: (value: number) => value,
  } as unknown as Highcharts.Axis
  const chart = { container, chartWidth: 100, chartHeight: 100, plotLeft: 0, plotTop: 0, plotWidth: 100, plotHeight: 100, redraw: vi.fn() } as unknown as Highcharts.Chart
  const unbind = bindHighchartsAxisNavigation(chart, [axis])

  container.dispatchEvent(new WheelEvent('wheel', { clientX: 50, clientY: 50, deltaY: -1, cancelable: true }))
  expect([min, max]).toEqual([8, 92])

  const pointer = (type: string, x: number) => {
    const event = new MouseEvent(type, { clientX: x, clientY: 50, button: 0, bubbles: true, cancelable: true })
    Object.defineProperty(event, 'pointerId', { value: 7 })
    container.dispatchEvent(event)
  }
  pointer('pointerdown', 50)
  pointer('pointermove', 60)
  expect([min, max]).toEqual([0, 84])
  pointer('pointerup', 60)

  container.dispatchEvent(new MouseEvent('dblclick', { clientX: 50, clientY: 50, cancelable: true }))
  expect([min, max]).toEqual([0, 100])

  const calls = setExtremes.mock.calls.length
  unbind()
  container.dispatchEvent(new WheelEvent('wheel', { clientX: 50, clientY: 50, deltaY: -1, cancelable: true }))
  expect(setExtremes).toHaveBeenCalledTimes(calls)
})

test.each([1, 1.25, 1.5])('uses chart coordinates for plot navigation at CSS scale %s', (scale) => {
  const container = document.createElement('div')
  container.getBoundingClientRect = () => ({ left: 20, top: 30, width: 100 * scale, height: 100 * scale,
    right: 20 + 100 * scale, bottom: 30 + 100 * scale, x: 20, y: 30, toJSON: () => ({}) })
  const setExtremes = vi.fn()
  const axis = { horiz: true, getExtremes: () => ({ min: 0, max: 100, dataMin: 0, dataMax: 100 }),
    toValue: (pixel: number) => pixel, setExtremes } as unknown as Highcharts.Axis
  const chart = { container, chartWidth: 100, chartHeight: 100, plotLeft: 0, plotTop: 0,
    plotWidth: 100, plotHeight: 100, redraw: vi.fn() } as unknown as Highcharts.Chart
  const unbind = bindHighchartsAxisNavigation(chart, [axis])
  try {
    container.dispatchEvent(new WheelEvent('wheel', { clientX: 20 + 50 * scale,
      clientY: 30 + 50 * scale, deltaY: -1, cancelable: true }))
    expect(setExtremes).toHaveBeenCalledWith(8, 92, false, false, { trigger: 'mousewheel' })
  } finally { unbind() }
})
