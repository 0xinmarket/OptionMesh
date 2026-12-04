import Highcharts from 'highcharts/esm/highstock'
import 'highcharts/esm/modules/accessibility'
import { installOptionMeshHighchartsWatermark } from './chartWatermark'

installOptionMeshHighchartsWatermark(Highcharts)

const defaultTooltipPosition = Highcharts.Tooltip.prototype.getPosition
Highcharts.Tooltip.prototype.getPosition = function (width, height, point) {
  const position = defaultTooltipPosition.call(this, width, height, point)
  if (this.outside || this.options.fixed || this.options.split) return position
  const { chart } = this
  const box = chart.container.getBoundingClientRect()
  const scaleX = box.width / chart.chartWidth
  const scaleY = box.height / chart.chartHeight
  if (!scaleX || !scaleY) return position
  // Keep the default anchor, within both the panel and its visible viewport.
  const left = Math.max(0, -box.left / scaleX) + 6
  const top = Math.max(0, -box.top / scaleY) + 6
  const right = Math.min(chart.chartWidth, (window.innerWidth - box.left) / scaleX) - width - 6
  const bottom = Math.min(chart.chartHeight, (window.innerHeight - box.top) / scaleY) - height - 6
  position.x = Math.max(left, Math.min(right, position.x))
  position.y = Math.max(top, Math.min(bottom, position.y))
  return position
}

export function refreshHighcharts(chart: Highcharts.Chart, options: Highcharts.Options) {
  const ranges = chart.axes.map((axis) => {
    const { userMin: min, userMax: max } = axis.getExtremes()
    return { min, max, manual: min !== axis.options.min || max !== axis.options.max }
  })
  const visibility = new Map(chart.series.map((series) => [series.options.id ?? series.name, series.visible]))
  chart.update({ ...options, chart: { ...options.chart, allowMutatingData: false } }, false, true, false)
  ranges.forEach((range, index) => {
    if (range.manual) chart.axes[index]?.setExtremes(range.min, range.max, false, false, { trigger: 'optionmesh-refresh' })
  })
  chart.series.forEach((series) => {
    const visible = visibility.get(series.options.id ?? series.name)
    if (visible !== undefined && series.visible !== visible) series.setVisible(visible, false)
  })
  chart.redraw(false)
}

export default Highcharts
