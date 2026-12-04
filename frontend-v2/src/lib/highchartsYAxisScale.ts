import type Highcharts from 'highcharts'

type AxisDrag = {
  axis: Highcharts.Axis
  pointerId: number
  startY: number
  min: number
  max: number
  autoSpan: number
}

type PositionedAxis = Highcharts.Axis & { top: number; height: number; opposite: boolean }

const clamp = (value: number, minimum: number, maximum: number) => Math.min(maximum, Math.max(minimum, value))

function plotPointer(chart: Highcharts.Chart, event: MouseEvent | PointerEvent | WheelEvent) {
  const point = eventPoint(chart, event)
  if (!point) return null
  const { x, y } = point
  if (x < chart.plotLeft || x > chart.plotLeft + chart.plotWidth || y < chart.plotTop || y > chart.plotTop + chart.plotHeight) return null
  return { x, y }
}

function clampAxisExtremes(axis: Highcharts.Axis, nextMin: number, nextMax: number) {
  const { dataMin, dataMax } = axis.getExtremes()
  if (![nextMin, nextMax, dataMin, dataMax].every(Number.isFinite)) return null
  const span = nextMax - nextMin
  const lower = dataMin!
  const upper = dataMax!
  if (span >= upper - lower) return [lower, upper] as const
  return [Math.max(lower, Math.min(nextMin, upper - span)), Math.min(upper, Math.max(nextMax, lower + span))] as const
}

export function bindHighchartsAxisNavigation(chart: Highcharts.Chart, axes: Highcharts.Axis[]) {
  const reset = (event: MouseEvent) => {
    if (!plotPointer(chart, event)) return
    event.preventDefault()
    axes.forEach((axis) => axis.setExtremes(undefined, undefined, false, false, { trigger: 'optionmesh-axis-reset' }))
    chart.redraw(false)
  }
  const onWheel = (event: WheelEvent) => {
    const pointer = plotPointer(chart, event)
    if (!pointer) return
    const scale = event.deltaY < 0 ? .84 : 1.18
    axes.forEach((axis) => {
      const { min, max, dataMin, dataMax } = axis.getExtremes()
      if (![min, max, dataMin, dataMax].every(Number.isFinite) || min === max) return
      const cursor = axis.toValue(axis.horiz ? pointer.x : pointer.y)
      const clamped = clampAxisExtremes(axis, cursor - (cursor - min!) * scale, cursor + (max! - cursor) * scale)
      if (clamped) axis.setExtremes(clamped[0], clamped[1], false, false, { trigger: 'mousewheel' })
    })
    chart.redraw(false)
    event.preventDefault()
  }
  let drag: { pointerId: number; point: { x: number; y: number }; ranges: Array<{ axis: Highcharts.Axis; min: number; max: number }> } | null = null
  const onPointerDown = (event: PointerEvent) => {
    if (event.button !== 0) return
    const point = plotPointer(chart, event)
    if (!point) return
    const ranges = axes.flatMap((axis) => {
      const { min, max } = axis.getExtremes()
      return Number.isFinite(min) && Number.isFinite(max) ? [{ axis, min: min!, max: max! }] : []
    })
    if (!ranges.length) return
    drag = { pointerId: event.pointerId, point, ranges }
    chart.container.setPointerCapture?.(event.pointerId)
    chart.container.style.cursor = 'grabbing'
  }
  const onPointerMove = (event: PointerEvent) => {
    if (!drag || event.pointerId !== drag.pointerId) return
    const point = plotPointer(chart, event)
    if (!point) return
    drag.ranges.forEach(({ axis, min, max }) => {
      const origin = axis.toValue(axis.horiz ? drag!.point.x : drag!.point.y)
      const current = axis.toValue(axis.horiz ? point.x : point.y)
      const clamped = clampAxisExtremes(axis, min - (current - origin), max - (current - origin))
      if (clamped) axis.setExtremes(clamped[0], clamped[1], false, false, { trigger: 'pan' })
    })
    chart.redraw(false)
    event.preventDefault()
  }
  const releasePointer = (event: PointerEvent) => {
    if (!drag || event.pointerId !== drag.pointerId) return
    chart.container.releasePointerCapture?.(event.pointerId)
    chart.container.style.cursor = 'grab'
    drag = null
  }
  chart.container.style.cursor = axes.length ? 'grab' : ''
  chart.container.addEventListener('wheel', onWheel, { passive: false })
  chart.container.addEventListener('pointerdown', onPointerDown)
  chart.container.addEventListener('pointermove', onPointerMove)
  chart.container.addEventListener('pointerup', releasePointer)
  chart.container.addEventListener('pointercancel', releasePointer)
  chart.container.addEventListener('dblclick', reset)
  return () => {
    chart.container.removeEventListener('wheel', onWheel)
    chart.container.removeEventListener('pointerdown', onPointerDown)
    chart.container.removeEventListener('pointermove', onPointerMove)
    chart.container.removeEventListener('pointerup', releasePointer)
    chart.container.removeEventListener('pointercancel', releasePointer)
    chart.container.removeEventListener('dblclick', reset)
    chart.container.style.cursor = ''
  }
}

export function resetHighchartsAxes(chart: Highcharts.Chart | null, axes = chart?.xAxis ?? []) {
  if (!chart) return
  axes.forEach((axis) => axis.setExtremes(undefined, undefined, false, false, { trigger: 'optionmesh-axis-reset' }))
  chart.redraw(false)
}

export function eventPoint(chart: Highcharts.Chart, event: PointerEvent | MouseEvent) {
  const rect = chart.container.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  return {
    x: (event.clientX - rect.left) * chart.chartWidth / rect.width,
    y: (event.clientY - rect.top) * chart.chartHeight / rect.height,
  }
}

function axisAt(chart: Highcharts.Chart, event: PointerEvent | MouseEvent, axes: Highcharts.Axis[]) {
  const point = eventPoint(chart, event)
  if (!point) return null
  return (axes as PositionedAxis[]).find((axis) => {
    if (axis.horiz) return false
    const top = axis.top
    const bottom = top + axis.height
    if (point.y < top || point.y > bottom) return false
    return axis.opposite
      ? point.x >= chart.plotLeft + chart.plotWidth - 5
      : point.x <= chart.plotLeft + 5
  }) ?? null
}

function plotAxisAt(chart: Highcharts.Chart, event: WheelEvent, axes: Highcharts.Axis[]) {
  const point = eventPoint(chart, event)
  if (!point || point.x < chart.plotLeft || point.x > chart.plotLeft + chart.plotWidth) return null
  const candidates = (axes as PositionedAxis[]).filter((axis) => !axis.horiz && point.y >= axis.top && point.y <= axis.top + axis.height)
  return candidates.find((axis) => axis.opposite) ?? candidates[0] ?? null
}

export function bindHighchartsYAxisScaling(chart: Highcharts.Chart, axes: Highcharts.Axis[] = chart.yAxis, wheelOnPlot = true) {
  const container = chart.container
  let drag: AxisDrag | null = null
  let frame = 0

  const resetCursor = () => { if (!drag) container.style.cursor = '' }
  const onPointerMove = (event: PointerEvent) => {
    if (!drag) {
      container.style.cursor = axisAt(chart, event, axes) ? 'ns-resize' : ''
      return
    }
    if (event.pointerId !== drag.pointerId) return
    event.preventDefault()
    event.stopPropagation()
    const startSpan = Math.max(drag.max - drag.min, Number.EPSILON)
    const span = clamp(startSpan * Math.exp((event.clientY - drag.startY) * .009), drag.autoSpan * .055, drag.autoSpan * 12)
    const center = (drag.min + drag.max) / 2
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      if (!drag) return
      const next = drag.axis.categories?.length
        ? clampAxisExtremes(drag.axis, center - span / 2, center + span / 2)
        : [center - span / 2, center + span / 2] as const
      if (next) drag.axis.setExtremes(next[0], next[1], false, false, { trigger: 'optionmesh-y-axis-scale' })
      chart.redraw(false)
    })
  }
  const onPointerDown = (event: PointerEvent) => {
    const axis = axisAt(chart, event, axes)
    if (!axis) return
    const extremes = axis.getExtremes()
    if (!Number.isFinite(extremes.min) || !Number.isFinite(extremes.max)) return
    const dataMin = Number.isFinite(extremes.dataMin) ? extremes.dataMin : extremes.min
    const dataMax = Number.isFinite(extremes.dataMax) ? extremes.dataMax : extremes.max
    const autoSpan = Math.max(Math.abs(dataMax - dataMin), Math.abs(extremes.max - extremes.min), Number.EPSILON)
    event.preventDefault()
    event.stopPropagation()
    container.setPointerCapture(event.pointerId)
    drag = { axis, pointerId: event.pointerId, startY: event.clientY, min: extremes.min, max: extremes.max, autoSpan }
    container.style.cursor = 'ns-resize'
  }
  const release = (event: PointerEvent) => {
    if (!drag || event.pointerId !== drag.pointerId) return
    if (container.hasPointerCapture(event.pointerId)) container.releasePointerCapture(event.pointerId)
    drag = null
    resetCursor()
  }
  const onDoubleClick = (event: MouseEvent) => {
    const axis = axisAt(chart, event, axes)
    if (!axis) return
    event.preventDefault()
    event.stopPropagation()
    axis.setExtremes(undefined, undefined, true, false, { trigger: 'optionmesh-y-axis-reset' })
  }
  const onWheel = (event: WheelEvent) => {
    if (!wheelOnPlot) return
    const axis = plotAxisAt(chart, event, axes)
    if (!axis) return
    const point = eventPoint(chart, event)
    if (!point) return
    const extremes = axis.getExtremes()
    if (!Number.isFinite(extremes.min) || !Number.isFinite(extremes.max)) return
    event.preventDefault()
    event.stopPropagation()
    const dataMin = Number.isFinite(extremes.dataMin) ? extremes.dataMin : extremes.min
    const dataMax = Number.isFinite(extremes.dataMax) ? extremes.dataMax : extremes.max
    const autoSpan = Math.max(Math.abs(dataMax - dataMin), Math.abs(extremes.max - extremes.min), Number.EPSILON)
    const startSpan = Math.max(extremes.max - extremes.min, Number.EPSILON)
    const span = clamp(startSpan * Math.exp(clamp(event.deltaY, -160, 160) * .0027), autoSpan * .055, autoSpan * 12)
    const pivot = axis.toValue(point.y, false)
    const ratio = clamp((pivot - extremes.min) / startSpan, 0, 1)
    axis.setExtremes(pivot - span * ratio, pivot + span * (1 - ratio), true, false, { trigger: 'optionmesh-y-axis-wheel' })
  }

  container.addEventListener('pointerdown', onPointerDown, true)
  container.addEventListener('pointermove', onPointerMove, true)
  container.addEventListener('pointerup', release, true)
  container.addEventListener('pointercancel', release, true)
  container.addEventListener('pointerleave', resetCursor)
  container.addEventListener('dblclick', onDoubleClick, true)
  container.addEventListener('wheel', onWheel, { capture: true, passive: false })

  return () => {
    cancelAnimationFrame(frame)
    container.removeEventListener('pointerdown', onPointerDown, true)
    container.removeEventListener('pointermove', onPointerMove, true)
    container.removeEventListener('pointerup', release, true)
    container.removeEventListener('pointercancel', release, true)
    container.removeEventListener('pointerleave', resetCursor)
    container.removeEventListener('dblclick', onDoubleClick, true)
    container.removeEventListener('wheel', onWheel, true)
    container.style.cursor = ''
  }
}
