import type Highcharts from 'highcharts/esm/highstock'
import optionMeshWordmarkUrl from '../../../branding/logos/svg/optionmesh-wordmark-white.svg?url'

const WORDMARK_RATIO = 598 / 67
const WORDMARK_OPACITY = 0.11
const highchartsWatermarks = new WeakMap<Highcharts.Chart, Highcharts.SVGElement>()
type HighchartsInstance = typeof Highcharts
const installedHighchartsInstances = new WeakSet<HighchartsInstance>()

export { optionMeshWordmarkUrl }

export function optionMeshWatermarkBox(plotLeft: number, plotTop: number, plotWidth: number, plotHeight: number, maxWidth = 260) {
  const width = Math.min(maxWidth, Math.max(112, plotWidth * 0.27), plotWidth * 0.72)
  const height = width / WORDMARK_RATIO
  return {
    x: plotLeft + (plotWidth - width) / 2,
    y: plotTop + (plotHeight - height) / 2,
    width,
    height,
  }
}

type WatermarkSeriesLike = {
  visible?: boolean
  points?: Array<{ isNull?: boolean; y?: unknown; options?: unknown }>
  options?: { data?: unknown; isInternal?: boolean }
}

export function optionMeshSvgWatermark(plotLeft: number, plotTop: number, plotWidth: number, plotHeight: number, maxWidth = 260) {
  return {
    ...optionMeshWatermarkBox(plotLeft, plotTop, plotWidth, plotHeight, maxWidth),
    href: optionMeshWordmarkUrl,
    opacity: WORDMARK_OPACITY,
    preserveAspectRatio: 'xMidYMid meet',
    pointerEvents: 'none',
    className: 'chart-watermark',
    'aria-hidden': true,
  } as const
}

export function highchartsSeriesHasVisibleData(series: WatermarkSeriesLike) {
  if (series.visible === false || series.options?.isInternal) return false
  if (series.points?.some((point) => point.isNull !== true && (point.y != null || point.options != null))) return true
  const data = series.options?.data
  return Array.isArray(data) && data.some((point) => point != null)
}

export function highchartsChartHasVisibleData(chart: { series?: unknown }) {
  const series = Array.isArray(chart.series) ? chart.series as WatermarkSeriesLike[] : []
  return series.some(highchartsSeriesHasVisibleData)
}

export function installOptionMeshHighchartsWatermark(Highcharts: HighchartsInstance) {
  if (installedHighchartsInstances.has(Highcharts)) return
  installedHighchartsInstances.add(Highcharts)

  Highcharts.addEvent(Highcharts.Chart, 'render', function (this: Highcharts.Chart) {
    const box = optionMeshWatermarkBox(this.plotLeft, this.plotTop, this.plotWidth, this.plotHeight)
    let watermark = highchartsWatermarks.get(this)
    if (!watermark) {
      watermark = this.renderer.image(optionMeshWordmarkUrl, box.x, box.y, box.width, box.height)
        .attr({ class: 'optionmesh-chart-watermark', opacity: WORDMARK_OPACITY, zIndex: 1 })
        .css({ pointerEvents: 'none' })
        .add()
      highchartsWatermarks.set(this, watermark)
    }
    const hidden = this.plotWidth < 150 || this.plotHeight < 90 || !highchartsChartHasVisibleData(this)
    watermark.attr({ ...box, visibility: hidden ? 'hidden' : 'visible' })
  })
}

export function optionMeshEchartsWatermark(maxWidth = 220) {
  return {
    type: 'image' as const,
    left: 'center' as const,
    top: 'middle' as const,
    z: -10,
    silent: true,
    bounding: 'raw' as const,
    style: {
      image: optionMeshWordmarkUrl,
      width: maxWidth,
      height: maxWidth / WORDMARK_RATIO,
      opacity: WORDMARK_OPACITY,
    },
  }
}
