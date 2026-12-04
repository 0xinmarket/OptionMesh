import * as echartsCore from 'echarts/core'
import { BarChart, HeatmapChart } from 'echarts/charts'
import {
  DataZoomInsideComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapContinuousComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsCoreOption, EChartsType } from 'echarts/core'

echartsCore.use([
  BarChart,
  HeatmapChart,
  CanvasRenderer,
  GridComponent,
  TooltipComponent,
  GraphicComponent,
  LegendComponent,
  DataZoomInsideComponent,
  VisualMapContinuousComponent,
  MarkLineComponent,
])

export const init = echartsCore.init
export type EChartsOption = EChartsCoreOption
export type { EChartsType }
