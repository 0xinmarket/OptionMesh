import { describe, expect, it } from 'vitest'
import echartsFacadeSource from './echarts.ts?raw'
import volatilityModuleSource from '../modules/VolatilityModule.tsx?raw'
import volatilitySurfaceSource from '../modules/VolatilitySurface3D.tsx?raw'

describe('tree-shakable ECharts facade', () => {
  it('registers only the runtime pieces required by volatility charts before init', () => {
    expect(echartsFacadeSource).toContain("import * as echartsCore from 'echarts/core'")
    expect(echartsFacadeSource).toContain("import { BarChart, HeatmapChart } from 'echarts/charts'")
    expect(echartsFacadeSource).toContain("import { CanvasRenderer } from 'echarts/renderers'")
    for (const component of [
      'DataZoomInsideComponent',
      'GraphicComponent',
      'GridComponent',
      'LegendComponent',
      'MarkLineComponent',
      'TooltipComponent',
      'VisualMapContinuousComponent',
    ]) {
      expect(echartsFacadeSource).toContain(component)
    }
    expect(echartsFacadeSource.indexOf('echartsCore.use([')).toBeLessThan(echartsFacadeSource.indexOf('export const init = echartsCore.init'))
  })

  it('keeps volatility consumers off the full ECharts runtime import', () => {
    for (const source of [volatilityModuleSource, volatilitySurfaceSource]) {
      expect(source).toContain("import * as echarts from '../lib/echarts'")
      expect(source).not.toMatch(/from ['"]echarts['"]/)
    }
    expect(echartsFacadeSource).not.toMatch(/from ['"]echarts['"]/)
  })
})
