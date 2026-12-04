import { forwardRef, useEffect, useImperativeHandle, useRef, type PointerEvent as ReactPointerEvent } from 'react'
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  PriceScaleMode,
  createChart,
  createImageWatermark,
  type IChartApi,
  type ISeriesApi,
  type SeriesType,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts'
import type { DrawingManager, DataPoint, Drawing } from 'lightweight-charts-drawing'
import { OptionMeshDrawingManager } from './chartDrawingAppearance'
import { createStoredDrawing, toChartDrawing, type DrawingTool, type StoredDrawing } from './chartDrawingLayout'
import { BollingerBands, EMA, MACD, RSI, SMA } from 'lightweight-charts-indicators'
import type { Bar } from 'oakscriptjs'
import type { Candles } from '../lib/api'
import { setDesktopBackedLocalStorage } from '../lib/desktopPreferences'
import { optionMeshWordmarkUrl } from '../lib/chartWatermark'
import { candleCoverageDiagnostics } from '../lib/realtimeCandles'

type ChartStyle = 'candles' | 'heikin' | 'line'
type IndicatorName = 'MA' | 'EMA' | 'BOLL' | 'RSI' | 'MACD'
type ActiveIndicator = { id: string; name: IndicatorName; period: number }
export type CrosshairBar = { time: Time; open: number; high: number; low: number; close: number }
type CanvasHandle = {
  clear: () => void
  reset: () => void
  range: (bars?: number) => void
  setLogarithmic: (enabled: boolean) => void
  setAutoScale: (enabled: boolean) => void
  cancel: () => void
  undo: () => void
  redo: () => void
  snapshot: () => HTMLCanvasElement | null
}
type Props = {
  data: Candles | null
  symbol: string
  interval?: string
  style: ChartStyle
  indicators: ActiveIndicator[]
  activeTool: DrawingTool
  toolNonce: number
  onCrosshairBar?: (bar: CrosshairBar | null) => void
}

const font = 'Futura, Futura PT, Century Gothic, Trebuchet MS, sans-serif'
const storageKey = 'optionmesh.charting.lightweight-layout.v1'
const flux = '#6f7fff'
const positive = '#35e6a3'
const negative = '#ff5574'
const futureBars = 12
const chartTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
const chartTimeLabel = (time: Time) => {
  const seconds = typeof time === 'number'
    ? time
    : typeof time === 'string'
      ? Date.parse(time) / 1000
      : Date.UTC(time.year, time.month - 1, time.day) / 1000
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: chartTimeZone() }).format(new Date(seconds * 1000))
}

type StoredLayouts = Record<string, StoredDrawing[]>
type DrawingHistory = { past: StoredDrawing[][]; future: StoredDrawing[][] }

function loadLayouts(): StoredLayouts {
  try { return JSON.parse(localStorage.getItem(storageKey) || '{}') as StoredLayouts } catch { return {} }
}

function validCandle(row: { timestamp?: unknown; open?: unknown; high?: unknown; low?: unknown; close?: unknown; volume?: unknown }) {
  const time = Math.floor(Date.parse(String(row.timestamp ?? '')) / 1000)
  const open = Number(row.open)
  const high = Number(row.high)
  const low = Number(row.low)
  const close = Number(row.close)
  const volume = Number(row.volume)
  if (![time, open, high, low, close, volume].every(Number.isFinite)) return null
  if (volume < 0 || high < Math.max(open, close) || low > Math.min(open, close) || low > high) return null
  return { time, open, high, low, close, volume }
}

function intervalSeconds(interval: string) {
  const match = interval.trim().toLowerCase().match(/^(\d+)(m|h|d)$/)
  if (!match) return 300
  const amount = Math.max(1, Number(match[1]))
  return amount * (match[2] === 'd' ? 86_400 : match[2] === 'h' ? 3_600 : 60)
}

function barsFrom(data: Candles | null, style: ChartStyle): Bar[] {
  let previousOpen = 0
  let previousClose = 0
  return (data?.records ?? [])
    .flatMap((row) => validCandle(row) ?? [])
    .map((candle, index) => {
    const { time, open, high, low, close, volume } = candle
    if (style !== 'heikin') return { time, open, high, low, close, volume }
    const heikinClose = (open + high + low + close) / 4
    const heikinOpen = index === 0 ? (open + close) / 2 : (previousOpen + previousClose) / 2
    previousOpen = heikinOpen; previousClose = heikinClose
    return { time, open: heikinOpen, high: Math.max(high, heikinOpen, heikinClose), low: Math.min(low, heikinOpen, heikinClose), close: heikinClose, volume }
  }).filter((bar) => Number.isFinite(bar.time))
}

function plotData(plot: unknown) {
  if (!Array.isArray(plot)) return []
  return plot.flatMap((entry) => {
    const point = entry as { time?: number; value?: number | null }
    return Number.isFinite(point.time) && Number.isFinite(point.value) ? [{ time: point.time as UTCTimestamp, value: Number(point.value) }] : []
  })
}

function focusLatestCandles(chart: IChartApi, bars: Bar[], host?: HTMLElement | null) {
  if (!bars.length) return
  // The chart also carries invisible future whitespace so drawings can extend
  // beyond the latest market print. Reset must therefore work from logical
  // candle indexes, not timestamps, otherwise the future reserve/old viewport
  // can pull the chart away from the latest candle after a timeframe change.
  const width = host?.clientWidth || 960
  const visibleCount = Math.min(bars.length, Math.max(90, Math.min(220, Math.floor(width / 7.8))))
  const rightMargin = Math.max(6, Math.min(14, Math.round(visibleCount * 0.06)))
  const from = Math.max(0, bars.length - visibleCount)
  const to = bars.length - 1 + rightMargin
  const timeScale = chart.timeScale()
  chart.priceScale('right').applyOptions({ autoScale: true })
  timeScale.applyOptions({
    rightOffset: rightMargin,
    barSpacing: Math.max(4.8, Math.min(8.5, width / Math.max(visibleCount + rightMargin, 1))),
  })
  timeScale.setVisibleLogicalRange({ from, to })
}

export const LightweightCanvas = forwardRef<CanvasHandle, Props>(function LightweightCanvas({ data, symbol, interval = '5m', style, indicators, activeTool, toolNonce, onCrosshairBar }, ref) {
  const container = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const seriesRef = useRef<ISeriesApi<SeriesType> | null>(null)
  const futureSeriesRef = useRef<ISeriesApi<'Line'> | null>(null)
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null)
  const managerRef = useRef<DrawingManager | null>(null)
  const layouts = useRef<StoredLayouts>(loadLayouts())
  const history = useRef<Record<string, DrawingHistory>>({})
  const restoring = useRef(false)
  const pending = useRef<StoredDrawing | null>(null)
  const storedDrawings = useRef(new Map<string, StoredDrawing>())
  const barCount = useRef(0)
  const requestedRange = useRef<number | undefined>(undefined)
  const lastBarTime = useRef(0)
  const barStep = useRef(intervalSeconds(interval))
  const barsRef = useRef<Bar[]>([])
  const crosshairCallback = useRef(onCrosshairBar)
  const visibleRangeBars = data?.meta?.requested_limit
  crosshairCallback.current = onCrosshairBar

  const historyFor = () => history.current[symbol] ?? (history.current[symbol] = { past: [], future: [] })
  const snapshot = (previous?: Drawing) => Array.from(storedDrawings.current.values(), stored => {
    const drawing = previous?.id === stored.id ? previous : managerRef.current?.get(stored.id)
    return drawing ? { ...stored, anchors: drawing.points } : stored
  })
  const cancelPending = () => {
    const draft = pending.current
    if (!draft) return
    pending.current = null
    managerRef.current?.remove(draft.id)
  }
  const save = () => {
    if (restoring.current || !managerRef.current) return
    layouts.current[symbol] = snapshot()
    try {
      const serialized = JSON.stringify(layouts.current)
      localStorage.setItem(storageKey, serialized)
      void setDesktopBackedLocalStorage(storageKey, serialized)
    } catch { /* Storage can be unavailable. */ }
  }
  const checkpoint = (drawings = snapshot()) => {
    const stack = historyFor()
    stack.past.push(drawings)
    if (stack.past.length > 60) stack.past.shift()
    stack.future = []
  }
  const loadDrawings = (manager: DrawingManager, drawings: StoredDrawing[]) => {
    restoring.current = true
    try {
      manager.clear()
      storedDrawings.current = new Map(drawings.map(drawing => [drawing.id, drawing]))
      for (const stored of drawings) {
        const drawing = toChartDrawing(stored)
        if (drawing) manager.add(drawing)
      }
    } finally {
      restoring.current = false
    }
  }
  const restore = (drawings: StoredDrawing[]) => {
    const manager = managerRef.current
    if (!manager) return
    cancelPending()
    loadDrawings(manager, drawings)
    save()
  }
  const undo = () => {
    const stack = historyFor(); const previous = stack.past.pop()
    if (!previous) return
    stack.future.push(snapshot()); restore(previous)
  }
  const redo = () => {
    const stack = historyFor(); const next = stack.future.pop()
    if (!next) return
    stack.past.push(snapshot()); restore(next)
  }

  useImperativeHandle(ref, () => ({
    clear: () => {
      if (!storedDrawings.current.size) return
      checkpoint()
      restore([])
    },
    reset: () => {
      const chart = chartRef.current
      if (!chart) return
      focusLatestCandles(chart, barsRef.current, container.current)
    },
    range: (count) => {
      const timeScale = chartRef.current?.timeScale()
      if (!timeScale) return
      requestedRange.current = count
      // Keep the small drawing reserve out of the default "All" view.
      // It remains reachable by panning, but never shrinks the market data.
      if (!count) {
        timeScale.setVisibleLogicalRange({ from: 0, to: barCount.current + 5 })
        return
      }
      timeScale.setVisibleLogicalRange({ from: Math.max(0, barCount.current - count), to: barCount.current + 3 })
    },
    setLogarithmic: (enabled) => chartRef.current?.priceScale('right').applyOptions({ mode: enabled ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal }),
    setAutoScale: (enabled) => chartRef.current?.priceScale('right').applyOptions({ autoScale: enabled }),
    cancel: () => { cancelPending(); managerRef.current?.select([]) },
    undo,
    redo,
    snapshot: () => chartRef.current?.takeScreenshot(true, false) ?? null,
  }), [symbol])

  useEffect(() => {
    const element = container.current
    if (!element || !data?.records.length) return undefined
    const bars = barsFrom(data, style)
    barsRef.current = bars
    barCount.current = bars.length
    lastBarTime.current = Number(bars.at(-1)?.time ?? 0)
    barStep.current = intervalSeconds(interval)
    const chart = createChart(element, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: '#000000' }, textColor: '#aeb4c4', fontFamily: font, fontSize: 11, attributionLogo: false, panes: { separatorColor: 'rgba(255,255,255,.1)', separatorHoverColor: 'rgba(111,127,255,.5)', enableResize: true } },
      grid: { vertLines: { color: 'rgba(255,255,255,.025)', style: LineStyle.Dotted }, horzLines: { color: 'rgba(255,255,255,.065)', style: LineStyle.Dotted } },
      rightPriceScale: { borderColor: 'rgba(187,193,210,.3)', minimumWidth: 76, scaleMargins: { top: .08, bottom: .08 } },
      timeScale: { borderColor: 'rgba(187,193,210,.3)', timeVisible: true, secondsVisible: false, rightOffset: 10, barSpacing: 6.5, minBarSpacing: 2.4, rightBarStaysOnScroll: true, shiftVisibleRangeOnNewBar: false },
      localization: { timeFormatter: chartTimeLabel },
      crosshair: { mode: CrosshairMode.Normal, vertLine: { color: 'rgba(181,193,255,.58)', width: 1, style: LineStyle.Dashed, labelBackgroundColor: '#111184' }, horzLine: { color: 'rgba(181,193,255,.58)', width: 1, style: LineStyle.Dashed, labelBackgroundColor: '#111184' } },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
      kineticScroll: { mouse: true, touch: true },
    })
    const imageWatermark = createImageWatermark(chart.panes()[0], optionMeshWordmarkUrl, {
      alpha: 0.11,
      maxWidth: 240,
      maxHeight: 30,
      padding: 18,
    })

    const candleData = bars.map((bar) => ({ time: bar.time as UTCTimestamp, open: bar.open, high: bar.high, low: bar.low, close: bar.close }))
    const series = style === 'line'
      ? chart.addSeries(LineSeries, { color: flux, lineWidth: 2, priceLineColor: flux, priceLineWidth: 1, priceLineStyle: LineStyle.Dashed, lastValueVisible: true, priceLineVisible: true })
      : chart.addSeries(CandlestickSeries, { upColor: positive, downColor: negative, borderUpColor: positive, borderDownColor: negative, wickUpColor: positive, wickDownColor: negative, priceLineColor: flux, priceLineWidth: 1, priceLineStyle: LineStyle.Dashed, lastValueVisible: true, priceLineVisible: true })
    // A bounded logical-bar extension leaves room for drawings without
    // manufacturing a multi-week future market.
    const futureCount = futureBars
    const whitespace = Array.from({ length: futureCount }, (_, index) => ({ time: (lastBarTime.current + (index + 1) * barStep.current) as UTCTimestamp }))
    if (style === 'line') series.setData(bars.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.close })) as never)
    else series.setData(candleData as never)
    const futureSeries = chart.addSeries(LineSeries, { color: 'rgba(0,0,0,0)', lineVisible: false, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false })
    futureSeries.setData(whitespace)
    const volume = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false, base: 0 }, 1)
    volume.setData(bars.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume, color: bar.close >= bar.open ? positive : negative })))

    chart.subscribeCrosshairMove((param) => {
      if (!param.time || !param.point) { crosshairCallback.current?.(null); return }
      const row = param.seriesData.get(series) as Partial<CrosshairBar> | undefined
      if (!row) { crosshairCallback.current?.(null); return }
      if (style === 'line') {
        const source = barsRef.current.find((bar) => Number(bar.time) === Number(param.time))
        crosshairCallback.current?.(source ? { time: source.time as Time, open: source.open, high: source.high, low: source.low, close: source.close } : null)
        return
      }
      if ([row.open, row.high, row.low, row.close].every(Number.isFinite)) crosshairCallback.current?.({ time: param.time, open: Number(row.open), high: Number(row.high), low: Number(row.low), close: Number(row.close) })
    })

    const indicatorBars = bars as Bar[]
    let lowerPane = 2
    for (const indicator of indicators) {
      if (indicator.name === 'MA' || indicator.name === 'EMA') {
        const result = indicator.name === 'MA' ? SMA.calculate(indicatorBars, { len: indicator.period }) : EMA.calculate(indicatorBars, { length: indicator.period })
        const line = chart.addSeries(LineSeries, { color: indicator.name === 'MA' ? '#b0b9ff' : '#d9b6ff', lineWidth: 2, priceLineVisible: false, lastValueVisible: false }, 0)
        line.setData(plotData(result.plots.plot0))
      } else if (indicator.name === 'BOLL') {
        const result = BollingerBands.calculate(indicatorBars, { length: indicator.period })
        ;[result.plots.plot0, result.plots.plot1, result.plots.plot2].forEach((plot, index) => {
          const line = chart.addSeries(LineSeries, { color: ['#8f9dff', '#d9b6ff', '#8f9dff'][index], lineWidth: index === 1 ? 2 : 1, priceLineVisible: false, lastValueVisible: false }, 0)
          line.setData(plotData(plot))
        })
      } else if (indicator.name === 'RSI') {
        const result = RSI.calculate(indicatorBars, { length: indicator.period })
        const line = chart.addSeries(LineSeries, { color: '#8f9dff', lineWidth: 2, priceLineVisible: false, lastValueVisible: true }, lowerPane++)
        line.setData(plotData(result.plots.plot0))
      } else {
        const result = MACD.calculate(indicatorBars, { fastLength: indicator.period, slowLength: 26, signalLength: 9 })
        const pane = lowerPane++
        const histogram = chart.addSeries(HistogramSeries, { color: positive, priceLineVisible: false, lastValueVisible: false }, pane)
        histogram.setData(plotData(result.plots.plot0).map((point) => ({ ...point, color: point.value >= 0 ? positive : negative })))
        ;[result.plots.plot1, result.plots.plot2].forEach((plot, index) => {
          const line = chart.addSeries(LineSeries, { color: index ? '#d9b6ff' : '#8f9dff', lineWidth: 1, priceLineVisible: false, lastValueVisible: false }, pane)
          line.setData(plotData(plot))
        })
      }
    }
    chart.panes().forEach((pane, index) => pane.setStretchFactor(index === 0 ? 4 : 1))

    const manager = new OptionMeshDrawingManager(chart, series as ISeriesApi<SeriesType>, {
      bars: () => barsRef.current.map(bar => ({ ...bar, time: bar.time as UTCTimestamp })),
      timeInfo: () => ({ timeZone: chartTimeZone(), intraday: barStep.current < 86_400 }),
    })
    chartRef.current = chart; seriesRef.current = series as ISeriesApi<SeriesType>; futureSeriesRef.current = futureSeries; volumeSeriesRef.current = volume; managerRef.current = manager
    loadDrawings(manager, layouts.current[symbol] ?? [])
    let editing = false
    const unsubscribe = [
      manager.on('update', (drawing, previous) => {
        if (restoring.current || pending.current?.id === drawing.id || editing) return
        checkpoint(snapshot(previous))
        editing = true
      }),
      manager.on('add', drawing => {
        if (restoring.current || pending.current?.id === drawing.id || storedDrawings.current.has(drawing.id)) return
        // The manager can clone the selected drawing on Ctrl+drag.
        const original = manager.drawings().find(item => item.id !== drawing.id && item.points === drawing.points)
        const stored = original && storedDrawings.current.get(original.id)
        if (!stored) return
        checkpoint()
        storedDrawings.current.set(drawing.id, { ...stored, id: drawing.id })
        editing = true
      }),
      manager.on('remove', drawing => {
        if (storedDrawings.current.delete(drawing.id)) save()
      }),
      manager.on('gestureEnd', () => {
        if (!editing) return
        editing = false
        save()
      }),
    ]

    focusLatestCandles(chart, bars, element)
    element.dataset.engine = 'lightweight-charts'
    element.dataset.loadedBars = String(bars.length)
    element.dataset.futureBars = String(futureCount)
    const coverage = candleCoverageDiagnostics(data.records, interval)
    element.dataset.expectedBuckets = String(coverage.expected)
    element.dataset.missingBuckets = String(coverage.missing)
    element.dataset.duplicateBuckets = String(coverage.duplicates)

    return () => {
      unsubscribe.forEach((off) => off())
      if (editing) save()
      pending.current = null
      manager.destroy(); imageWatermark.detach(); chart.remove()
      chartRef.current = null; seriesRef.current = null; futureSeriesRef.current = null; volumeSeriesRef.current = null; managerRef.current = null
    }
  }, [style, symbol, indicators, interval])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart || !visibleRangeBars) return
    requestedRange.current = visibleRangeBars
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, barCount.current - visibleRangeBars), to: barCount.current + 3 })
  }, [visibleRangeBars])

  useEffect(() => {
    const series = seriesRef.current
    const futureSeries = futureSeriesRef.current
    const volumeSeries = volumeSeriesRef.current
    const element = container.current
    if (!series || !futureSeries || !volumeSeries || !data?.records.length) return
    const bars = barsFrom(data, style)
    if (!bars.length) return
    const previousCount = barCount.current
    const previousFirstTime = Number(barsRef.current.at(0)?.time ?? 0)
    const hydratedEarlierHistory = previousCount > 0 && bars.length > previousCount && Number(bars.at(0)?.time ?? 0) < previousFirstTime
    barsRef.current = bars
    barCount.current = bars.length
    lastBarTime.current = Number(bars.at(-1)?.time ?? 0)
    barStep.current = intervalSeconds(interval)
    if (style === 'line') series.setData(bars.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.close })) as never)
    else series.setData(bars.map((bar) => ({ time: bar.time as UTCTimestamp, open: bar.open, high: bar.high, low: bar.low, close: bar.close })) as never)
    volumeSeries.setData(bars.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume, color: bar.close >= bar.open ? positive : negative })))
    const futureCount = futureBars
    futureSeries.setData(Array.from({ length: futureCount }, (_, index) => ({ time: (lastBarTime.current + (index + 1) * barStep.current) as UTCTimestamp })))
    if (element) {
      const coverage = candleCoverageDiagnostics(data.records, interval)
      element.dataset.loadedBars = String(bars.length)
      element.dataset.futureBars = String(futureCount)
      element.dataset.lastPrice = String(bars.at(-1)?.close ?? '')
      element.dataset.expectedBuckets = String(coverage.expected)
      element.dataset.missingBuckets = String(coverage.missing)
      element.dataset.duplicateBuckets = String(coverage.duplicates)
    }
    if (hydratedEarlierHistory && chartRef.current) {
      requestAnimationFrame(() => {
        const chart = chartRef.current
        if (!chart) return
        const count = requestedRange.current
        chart.timeScale().setVisibleLogicalRange(count
          ? { from: Math.max(0, barsRef.current.length - count), to: barsRef.current.length + 3 }
          : { from: 0, to: barsRef.current.length + 5 })
      })
    }
  }, [data, style, interval])

  useEffect(() => { cancelPending() }, [activeTool, toolNonce])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement || (event.target instanceof HTMLElement && event.target.isContentEditable)) return
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
        event.preventDefault()
        if (event.shiftKey) redo()
        else undo()
        return
      }
      if (event.key === 'Escape') { cancelPending(); return }
      if (event.key !== 'Delete' && event.key !== 'Backspace') return
      const manager = managerRef.current
      if (manager?.selection().some(id => !manager.get(id)?.locked)) checkpoint()
    }
    // Record the layout before the manager handles Delete on the bubble phase.
    window.addEventListener('keydown', onKeyDown, true)
    return () => window.removeEventListener('keydown', onKeyDown, true)
  }, [symbol])

  const pointerAnchor = (event: ReactPointerEvent<HTMLDivElement>): DataPoint | null => {
    const element = container.current; const chart = chartRef.current; const series = seriesRef.current
    if (!element || !chart || !series) return null
    const bounds = element.getBoundingClientRect(); const x = event.clientX - bounds.left; const scale = chart.timeScale(); let time = scale.coordinateToTime(x); const price = series.coordinateToPrice(event.clientY - bounds.top)
    if (time == null) {
      const logical = scale.coordinateToLogical(x)
      if (logical != null && lastBarTime.current) time = (lastBarTime.current + Math.round(Number(logical) - (barCount.current - 1)) * barStep.current) as UTCTimestamp
    }
    return time == null || price == null ? null : { time, price }
  }
  const finishDrawing = (stored: StoredDrawing) => {
    const manager = managerRef.current
    if (!manager) return
    const drawing = toChartDrawing(stored)
    if (!drawing) return
    const existing = manager.get(stored.id)
    checkpoint()
    storedDrawings.current.set(stored.id, stored)
    if (existing) manager.update(drawing)
    else manager.add(drawing)
    pending.current = null
    manager.select([stored.id])
    save()
    window.dispatchEvent(new CustomEvent('optionmesh:drawing-complete'))
  }

  const beginDrawing = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (activeTool === 'cursor' || event.button !== 0) return
    const anchor = pointerAnchor(event)
    const manager = managerRef.current
    if (!anchor || !manager) return
    event.preventDefault()
    if (pending.current) {
      finishDrawing({ ...pending.current, anchors: [pending.current.anchors[0], anchor] })
      return
    }
    const stored = createStoredDrawing(activeTool, [anchor, anchor], font)
    const drawing = toChartDrawing(stored)
    if (!drawing) return
    pending.current = stored
    manager.add(drawing)
    if (activeTool === 'brush') event.currentTarget.setPointerCapture(event.pointerId)
  }

  const movePreview = (event: ReactPointerEvent<HTMLDivElement>) => {
    const anchor = pointerAnchor(event)
    const draft = pending.current
    const manager = managerRef.current
    if (!anchor || !draft || !manager) return
    const stored = { ...draft, anchors: [draft.anchors[0], anchor] }
    const drawing = toChartDrawing(stored)
    if (drawing) {
      pending.current = stored
      manager.update(drawing)
    }
  }
  const finishBrush = () => {
    if (activeTool === 'brush' && pending.current) finishDrawing(pending.current)
  }

  const placeDrawingFromKeyboard = () => {
    if (activeTool === 'cursor' || !lastBarTime.current) return
    const close = barsRef.current.at(-1)?.close
    if (!Number.isFinite(close)) return
    cancelPending()
    const first = { time: lastBarTime.current as UTCTimestamp, price: Number(close) }
    const second = { time: (lastBarTime.current + 8 * barStep.current) as UTCTimestamp, price: Number(close) * 1.02 }
    finishDrawing(createStoredDrawing(activeTool, [first, second], font))
  }

  return <div className="charting-tool-chart-shell"><div ref={container} className="charting-tool-chart lightweight-chart-host" aria-label={`Interactive ${symbol} chart`} />{activeTool !== 'cursor' && <div className="charting-drawing-layer" tabIndex={0} role="application" aria-label={`${activeTool} drawing canvas. Press Enter to place a drawing from the latest bar.`} onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); placeDrawingFromKeyboard() } }} onPointerDown={(event) => { event.stopPropagation(); if (activeTool === 'brush') beginDrawing(event) }} onPointerMove={(event) => { event.stopPropagation(); movePreview(event) }} onPointerCancel={cancelPending} onPointerUp={(event) => { event.stopPropagation(); if (activeTool === 'brush') finishBrush(); else beginDrawing(event) }} />}</div>
})
