import { describe, expect, it } from 'vitest'
import {
  highchartsChartHasVisibleData,
  highchartsSeriesHasVisibleData,
  installOptionMeshHighchartsWatermark,
  optionMeshEchartsWatermark,
  optionMeshSvgWatermark,
  optionMeshWatermarkBox,
  optionMeshWordmarkUrl,
} from './chartWatermark'
import chartWatermarkSource from './chartWatermark.ts?raw'
import highchartsSource from './highcharts.ts?raw'

describe('chartWatermark', () => {
  it('uses the official white wordmark asset', () => {
    const decodedAsset = decodeURIComponent(optionMeshWordmarkUrl)
    expect(decodedAsset).toContain('OptionMesh wordmark')
    expect(decodedAsset).not.toContain('emblem')
  })

  it('centers the wordmark inside the supplied plot box at low opacity', () => {
    const box = optionMeshWatermarkBox(50, 20, 600, 300)
    expect(box.width).toBe(162)
    expect(box.height).toBeCloseTo(18.15, 2)
    expect(box.x).toBe(269)
    expect(box.y).toBeCloseTo(160.92, 2)

    const svgWatermark = optionMeshSvgWatermark(50, 20, 600, 300)
    expect(svgWatermark.opacity).toBe(0.11)
    expect(svgWatermark.pointerEvents).toBe('none')
    expect(svgWatermark['aria-hidden']).toBe(true)
    expect(svgWatermark.href).toBe(optionMeshWordmarkUrl)
  })

  it('keeps tiny plots readable by scaling below the default minimum width', () => {
    const box = optionMeshWatermarkBox(0, 0, 120, 80)
    expect(box.width).toBeCloseTo(86.4, 5)
    expect(box.x).toBeCloseTo(16.8, 5)
  })

  it('makes ECharts watermarks silent and behind the series layer', () => {
    const watermark = optionMeshEchartsWatermark(236)
    expect(watermark.silent).toBe(true)
    expect(watermark.z).toBeLessThan(0)
    expect(watermark.style.image).toBe(optionMeshWordmarkUrl)
    expect(watermark.style.opacity).toBe(0.11)
    expect(watermark.style.width).toBe(236)
  })

  it('keeps SVG and ECharts helpers independent from the Highcharts runtime import', () => {
    expect(chartWatermarkSource).toContain("import type Highcharts from 'highcharts/esm/highstock'")
    expect(chartWatermarkSource).not.toContain("import Highcharts from './highcharts'")
    expect(chartWatermarkSource).not.toMatch(/^import Highcharts from 'highcharts\/esm\/highstock'/m)
    expect(highchartsSource).toContain('installOptionMeshHighchartsWatermark(Highcharts)')

    expect(optionMeshSvgWatermark(0, 0, 320, 180).href).toBe(optionMeshWordmarkUrl)
    expect(optionMeshEchartsWatermark().style.image).toBe(optionMeshWordmarkUrl)
  })

  it('installs the Highcharts watermark render hook using the provided instance only once', () => {
    class Chart {}
    const events: Array<{ target: unknown; eventName: string; callback: unknown }> = []
    const Highcharts = {
      Chart,
      addEvent: (target: unknown, eventName: string, callback: unknown) => {
        events.push({ target, eventName, callback })
      },
    }

    installOptionMeshHighchartsWatermark(Highcharts as never)
    installOptionMeshHighchartsWatermark(Highcharts as never)

    expect(events).toHaveLength(1)
    expect(events[0]).toMatchObject({ target: Chart, eventName: 'render' })
    expect(typeof events[0]?.callback).toBe('function')
  })

  it('hides Highcharts watermarks for internal, hidden, or empty series', () => {
    expect(highchartsSeriesHasVisibleData({ options: { data: [] } })).toBe(false)
    expect(highchartsSeriesHasVisibleData({ visible: false, options: { data: [1] } })).toBe(false)
    expect(highchartsSeriesHasVisibleData({ options: { isInternal: true, data: [1] } })).toBe(false)
    expect(highchartsSeriesHasVisibleData({ points: [{ isNull: true }] })).toBe(false)
    expect(highchartsChartHasVisibleData({ series: [{ options: { data: [] } }] })).toBe(false)
  })

  it('detects visible Highcharts data from point or option data', () => {
    expect(highchartsSeriesHasVisibleData({ points: [{ y: 12 }] })).toBe(true)
    expect(highchartsSeriesHasVisibleData({ options: { data: [[1, 2], [2, 3]] } })).toBe(true)
    expect(highchartsChartHasVisibleData({ series: [{ options: { data: [] } }, { options: { data: [0] } }] })).toBe(true)
  })
})
