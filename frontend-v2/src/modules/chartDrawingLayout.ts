import { buildNewDrawing, defaultStyleFor, type DataPoint, type Drawing } from 'lightweight-charts-drawing'

export type DrawingTool = 'cursor' | 'measure' | 'trend' | 'fibonacci' | 'rectangle' | 'brush'

const drawingTypes = {
  trend: 'trend-line',
  fibonacci: 'fib-retracement',
  rectangle: 'rectangle',
  measure: 'date-price-range',
  brush: 'brush',
} as const

export type StoredDrawing = {
  id: string
  type: string
  anchors: DataPoint[]
  style: {
    lineColor: string
    lineWidth: number
    lineDash?: number[]
    fillColor?: string
    fillOpacity?: number
    showLabels?: boolean
    labelFont?: string
    labelColor?: string
  }
  options: {
    visible?: boolean
    locked?: boolean
    zIndex?: number
    extendLeft?: boolean
    extendRight?: boolean
    showAngle?: boolean
    showPriceChange?: boolean
    showPercentChange?: boolean
    showBars?: boolean
    showDays?: boolean
    showPercentage?: boolean
    filled?: boolean
    brushSize?: number
    levels?: number[]
    showPrices?: boolean
    showPercentages?: boolean
    extendLines?: boolean
    reverseDirection?: boolean
  }
}

const fibonacciLevels = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.618, 2.618]

export function createStoredDrawing(tool: Exclude<DrawingTool, 'cursor'>, anchors: DataPoint[], font: string): StoredDrawing {
  return {
    id: `optionmesh-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    type: drawingTypes[tool],
    anchors,
    style: {
      lineColor: tool === 'fibonacci' ? '#b9a1ff' : '#9aa8ff',
      lineWidth: 2,
      lineDash: [],
      fillColor: 'rgba(17,17,132,.2)',
      fillOpacity: .2,
      showLabels: true,
      labelFont: `11px ${font}`,
      labelColor: '#f3f3f0',
    },
    options: {
      visible: true, locked: false, zIndex: 0, extendLeft: false, extendRight: false,
      ...(tool === 'trend' && { showAngle: false, showPriceChange: false, showPercentChange: false, showBars: false }),
    },
  }
}

// Keep the v1 layout as the on-disk contract. The manager's model is only used
// while drawing and editing, so a saved layout remains readable by older builds.
export function toChartDrawing(stored: StoredDrawing): Drawing | null {
  const { id, type, anchors, style, options } = stored
  if (type !== 'trend-line' && type !== 'fib-retracement' && type !== 'rectangle' && type !== 'date-price-range' && type !== 'brush') return null
  if (!Array.isArray(anchors) || anchors.length < 2 || !anchors.every(point => point && point.time != null && Number.isFinite(point.price))) return null
  const kind = type === 'date-price-range' ? 'date-and-price-range' : type
  const drawing = buildNewDrawing(kind, anchors)
  if (!drawing) return null
  const defaults = defaultStyleFor(kind)
  const fontSize = Number.parseFloat(style.labelFont ?? '') || 11
  return {
    ...drawing,
    id,
    hidden: options.visible === false,
    locked: options.locked,
    style: {
      ...defaults,
      color: style.lineColor,
      width: kind === 'brush' ? options.brushSize ?? 3 : style.lineWidth,
      lineStyle: style.lineDash?.length ? (style.lineDash[0] <= 2 ? 'dotted' : 'dashed') : 'solid',
      textColor: style.labelColor,
      fontSize,
      labelFontSize: fontSize,
      fillBackground: style.fillOpacity !== 0,
      backgroundColor: style.fillColor,
      transparency: style.fillOpacity == null ? defaults.transparency : 100 * (1 - style.fillOpacity),
      extendLeft: options.extendLines || options.extendLeft,
      extendRight: options.extendLines || options.extendRight,
      ...(kind === 'rectangle' && {
        fillBackground: options.filled !== false && !!style.fillColor,
        transparency: 0,
      }),
      ...(kind === 'fib-retracement' && {
        levels: (options.levels ?? fibonacciLevels).map(coeff => ({ coeff, color: style.lineColor, visible: true, width: style.lineWidth })),
        reverse: !options.reverseDirection,
        showPrices: style.showLabels !== false && options.showPrices !== false,
        showCoeffs: style.showLabels !== false && options.showPercentages !== false,
        fibLevelsAsPercents: true,
        fillBackground: false,
      }),
      ...(kind === 'date-and-price-range' && {
        fillBackground: options.filled !== false && style.fillOpacity !== 0,
        showPriceRange: style.showLabels !== false && options.showPrices !== false,
        showPercentPriceRange: style.showLabels !== false && options.showPercentage !== false,
        showBarsRange: style.showLabels !== false && options.showBars !== false,
        showDateTimeRange: style.showLabels !== false && options.showDays !== false,
        showPipsPriceRange: false,
        showVolume: false,
      }),
      ...(kind === 'trend-line' && {
        showAngle: options.showAngle,
        showPriceRange: options.showPriceChange,
        showPercentPriceRange: options.showPercentChange,
        showBarsRange: options.showBars,
        showStats: !!(options.showAngle || options.showPriceChange || options.showPercentChange || options.showBars),
      }),
    },
  }
}
