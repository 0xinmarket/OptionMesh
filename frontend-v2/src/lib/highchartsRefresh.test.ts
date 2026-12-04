// @vitest-environment jsdom
import { expect, test, vi } from 'vitest'
import Highcharts, { refreshHighcharts } from './highcharts'

test.each([1, 1.25, 1.5])('tooltip stays in the visible chart at scale %s without changing its point', (scale) => {
  const host = document.createElement('div')
  document.body.append(host)
  const chart = Highcharts.chart(host, {
    chart: { width: 600, height: 820, animation: false },
    accessibility: { enabled: false }, title: { text: undefined },
    tooltip: { outside: false }, series: [{ type: 'line', data: [-1] }],
  })
  try {
    vi.spyOn(chart.container, 'getBoundingClientRect').mockReturnValue({ x: 100, y: 430, top: 430, left: 100,
      width: 600 * scale, height: 820 * scale, right: 100 + 600 * scale, bottom: 430 + 820 * scale, toJSON() {} })
    // jsdom has no SVG text layout; use the measured multi-pane geometry.
    chart.plotLeft = 60; chart.plotTop = 20; chart.plotWidth = 480; chart.plotHeight = 760
    const point = chart.series[0].points[0]
    point.plotX = chart.plotWidth - 10
    point.plotY = (window.innerHeight - 430) / scale - chart.plotTop - 12
    Object.assign(point, { negative: true })
    const position = chart.tooltip.getPosition(180, 150, point)
    expect(430 + (position.y + 150) * scale).toBeLessThanOrEqual(window.innerHeight)
    expect(100 + (position.x + 180) * scale).toBeLessThanOrEqual(window.innerWidth)
    expect(position.x).toBeGreaterThanOrEqual(0)
    expect(position.y).toBeGreaterThanOrEqual(0)
    expect(point.y).toBe(-1)
  } finally { chart.destroy(); host.remove(); vi.restoreAllMocks() }
})

test('real Highcharts refresh keeps axes, navigation range, hidden series and new data', () => {
  const host = document.createElement('div')
  document.body.append(host)
  const options = (end: number): Highcharts.Options => ({
    chart: { animation: false, width: 600, height: 300, allowMutatingData: false },
    accessibility: { enabled: false }, title: { text: undefined },
    xAxis: { min: end - 10, max: end },
    series: [{ id: 'observed', name: 'Observed', type: 'line', data: [[end - 10, 1], [end, 2]] }],
  })
  const chart = Highcharts.chart(host, options(10))
  try {
    const axis = chart.xAxis[0]
    refreshHighcharts(chart, options(11))
    expect(chart.xAxis[0]).toBe(axis)
    expect(axis.getExtremes()).toMatchObject({ min: 1, max: 11 })
    axis.setExtremes(2, 8, false, false)
    chart.series[0].setVisible(false, false)
    for (let end = 12; end <= 21; end++) refreshHighcharts(chart, options(end))
    expect(chart.xAxis[0]).toBe(axis)
    expect(axis.getExtremes()).toMatchObject({ userMin: 2, userMax: 8 })
    expect(chart.series[0].visible).toBe(false)
    expect((chart.series[0].options as Highcharts.SeriesLineOptions).data).toEqual([[11, 1], [21, 2]])
  } finally { chart.destroy(); host.remove() }
})
