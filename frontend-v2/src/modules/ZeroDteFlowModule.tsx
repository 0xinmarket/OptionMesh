import { useUiState } from '../lib/uiSession'
import Highcharts, { refreshHighcharts } from '../lib/highcharts'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { UnderlyingSelect, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { type Candle, type LiveFlowRecord } from '../lib/api'
import { candlesResource, catalogResource, odteFlowResource } from '../lib/marketResources'
import { signalColors } from '../lib/palette'
import { bindHighchartsAxisNavigation, eventPoint, resetHighchartsAxes } from '../lib/highchartsYAxisScale'
import { useTerminalResource } from '../lib/terminalStore'
import { useModalOverlay } from '../lib/useModalOverlay'
import { useNearViewport } from '../lib/useNearViewport'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { ContractDetail } from './ContractDetail'
import './zero-dte-flow.css'

type ExpiryScope = 'zero' | 'weekly'
type MoneyScope = 'all' | 'itm' | 'atm' | 'otm'
export type Point = { time: number; spot: number | null; calls: number | null; puts: number | null; contracts: number | null; bucket: number | null; record: LiveFlowRecord | null; measured: number; missing: number; reasons: string[]; partial: boolean }
type Option<T extends string> = { value: T; label: string }
type CandleStatus = { label: string; tone: 'ok' | 'warning' | 'error' } | null

export const numeric = (value: unknown) => {
  if (value == null) return null
  if (typeof value === 'string' && value.trim() === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}
const string = (value: unknown) => String(value ?? '').trim()
export const optionKind = (row: LiveFlowRecord) => {
  const value = string(row.option_type).toUpperCase()
  if (value === 'C' || value === 'CALL') return 'call'
  if (value === 'P' || value === 'PUT') return 'put'
  return null
}
const sideDirection = (row: LiveFlowRecord) => {
  const value = string(row.side).toUpperCase()
  if (value === 'ASK' || value === 'BUY') return 1
  if (value === 'BID' || value === 'SELL') return -1
  if (value === 'MID' || value === 'NEUTRAL') return 0
  return null
}
const money = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : `$${value.toLocaleString('en-US', { maximumFractionDigits: 2 })}`
const compact = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : `${value < 0 ? '−' : value > 0 ? '+' : ''}$${Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(Math.abs(value))}`
const quantity = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : `${value < 0 ? '−' : value > 0 ? '+' : ''}${Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(Math.abs(value))}`
const browserTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
const clock = (time: number) => new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: browserTimeZone() }).format(time)
const expiryIdentity = (row: LiveFlowRecord) => string(row.expiry)

function median(values: number[]) {
  const data = values.filter(Number.isFinite).sort((a, b) => a - b)
  if (!data.length) return null
  const middle = Math.floor(data.length / 2)
  return data.length % 2 ? data[middle] : (data[middle - 1] + data[middle]) / 2
}

export function buildTimeline(rows: LiveFlowRecord[], candles: Candle[]) {
  const bucketMs = 30_000
  const buckets = new Map<number, { calls: number; puts: number; contracts: number; callMeasured: number; putMeasured: number; contractMeasured: number; spot: number[]; missing: number; reasons: Set<string>; record: LiveFlowRecord }>()
  for (const record of [...rows].sort((a, b) => Date.parse(string(a.timestamp)) - Date.parse(string(b.timestamp)))) {
    const observedAt = Date.parse(string(record.timestamp))
    if (!Number.isFinite(observedAt)) continue
    const time = Math.floor(observedAt / bucketMs) * bucketMs
    const state = buckets.get(time) ?? { calls: 0, puts: 0, contracts: 0, callMeasured: 0, putMeasured: 0, contractMeasured: 0, spot: [], missing: 0, reasons: new Set<string>(), record }
    const kind = optionKind(record)
    const direction = sideDirection(record)
    const premium = numeric(record.premium_usd)
    const size = numeric(record.size)
    if (kind == null && (premium != null || size != null)) {
      state.missing += 1
      state.reasons.add('option_type_unavailable')
    }
    if (direction == null && (premium != null || size != null)) {
      state.missing += 1
      state.reasons.add('side_unavailable')
    }
    if (premium == null || premium < 0) {
      state.missing += 1
      state.reasons.add('premium_usd_unavailable')
    } else if (kind != null && direction != null) {
      const signedPremium = Math.abs(premium) * direction
      if (kind === 'call') {
        state.calls += signedPremium
        state.callMeasured += 1
      } else {
        state.puts += signedPremium
        state.putMeasured += 1
      }
    }
    if (size == null || size < 0) {
      state.missing += 1
      state.reasons.add('print_size_unavailable')
    } else if (direction != null) {
      state.contracts += Math.abs(size) * direction
      state.contractMeasured += 1
    }
    const spot = numeric(record.underlying_price)
    if (spot != null && spot > 0) state.spot.push(spot)
    else {
      state.missing += 1
      state.reasons.add('spot_unavailable')
    }
    state.record = record
    buckets.set(time, state)
  }
  if (!buckets.size) return [] as Point[]
  const observedCandles = candles.flatMap((candle) => {
    const candleTime = Date.parse(candle.timestamp)
    return Number.isFinite(candleTime) && Number.isFinite(candle.close) && candle.close > 0
      ? [{ time: candleTime, close: candle.close }]
      : []
  }).sort((left, right) => left.time - right.time)
  let calls = 0, puts = 0, contracts = 0, callMeasured = 0, putMeasured = 0, contractMeasured = 0, missing = 0
  let candleIndex = 0
  let priorCandle: { time: number; close: number } | null = null
  const cumulativeReasons = new Set<string>()
  const timeline: Point[] = []
  for (const [time, state] of [...buckets.entries()].sort(([a], [b]) => a - b)) {
    calls += state.calls
    puts += state.puts
    contracts += state.contracts
    callMeasured += state.callMeasured
    putMeasured += state.putMeasured
    contractMeasured += state.contractMeasured
    missing += state.missing
    for (const reason of state.reasons) cumulativeReasons.add(reason)
    while (candleIndex < observedCandles.length && observedCandles[candleIndex].time <= time) {
      priorCandle = observedCandles[candleIndex]
      candleIndex += 1
    }
    const candleSpot = priorCandle && time - priorCandle.time <= 5 * 60_000 ? priorCandle.close : null
    const spot = candleSpot ?? median(state.spot)
    const measured = callMeasured + putMeasured + contractMeasured
    timeline.push({
      time,
      spot,
      calls: callMeasured ? calls : null,
      puts: putMeasured ? puts : null,
      contracts: contractMeasured ? contracts : null,
      bucket: state.contractMeasured ? state.contracts : null,
      record: state.record,
      measured,
      missing,
      reasons: [...cumulativeReasons].sort(),
      partial: missing > 0,
    })
  }
  return timeline
}

export function buildSpotSeries(points: Point[], candles: Candle[]) {
  if (!points.length) return [] as [number, number | null][]
  const start = points[0].time - 5 * 60_000
  const end = points.at(-1)!.time
  const factual = candles.flatMap((candle) => {
    const time = Date.parse(candle.timestamp)
    return Number.isFinite(time) && time >= start && time <= end && Number.isFinite(candle.close) && candle.close > 0
      ? [[time, candle.close] as [number, number]]
      : []
  }).sort(([left], [right]) => left - right)
  return factual.length > 1 ? factual : points.map((point) => [point.time, point.spot])
}

export function selectNearestExpiryRows(rows: LiveFlowRecord[]) {
  const eligible = rows.filter((row) => (numeric(row.dte) ?? -1) >= 0)
  const sameDay = eligible.filter((row) => (numeric(row.dte) ?? 9) < 1)
  if (sameDay.length) {
    const orderedSameDay = sameDay
      .filter((row) => expiryIdentity(row))
      .sort((left, right) => (numeric(left.dte) ?? Infinity) - (numeric(right.dte) ?? Infinity) || expiryIdentity(left).localeCompare(expiryIdentity(right)))
    const nearestSameDay = orderedSameDay[0]
    if (nearestSameDay) {
      const identity = expiryIdentity(nearestSameDay)
      return { eligible, sameDay, nearestDte: numeric(nearestSameDay.dte) ?? 0, nearestScope: sameDay.filter((row) => expiryIdentity(row) === identity), nearestExpiry: identity, zeroExpiry: identity }
    }
    return { eligible, sameDay, nearestDte: 0, nearestScope: sameDay, nearestExpiry: 'same-day', zeroExpiry: null }
  }
  const ordered = eligible
    .filter((row) => expiryIdentity(row))
    .sort((left, right) => (numeric(left.dte) ?? Infinity) - (numeric(right.dte) ?? Infinity) || expiryIdentity(left).localeCompare(expiryIdentity(right)))
  const nearest = ordered[0]
  if (!nearest) return { eligible, sameDay, nearestDte: Infinity, nearestScope: [] as LiveFlowRecord[], nearestExpiry: '—', zeroExpiry: null }
  const identity = expiryIdentity(nearest)
  return {
    eligible,
    sameDay,
    nearestDte: numeric(nearest.dte) ?? Infinity,
    nearestScope: eligible.filter((row) => expiryIdentity(row) === identity),
    nearestExpiry: identity,
    zeroExpiry: identity,
  }
}

export function filterExpiryRows(rows: LiveFlowRecord[], expiry: ExpiryScope, zeroExpiry: string | null) {
  if (expiry === 'weekly') {
    return rows.filter((row) => {
      const dte = numeric(row.dte)
      return dte != null && dte >= 0 && dte <= 7
    })
  }
  if (zeroExpiry) return rows.filter((row) => expiryIdentity(row) === zeroExpiry)
  return rows.filter((row) => !expiryIdentity(row) && (numeric(row.dte) ?? 9) < 1)
}

export function filterMoneynessRows(rows: LiveFlowRecord[], moneyness: MoneyScope, side: 'call' | 'put' | undefined, terminalSpot: number | null) {
  return rows.filter((row) => {
    if (side && optionKind(row) !== side) return false
    if (moneyness === 'all') return true
    if (!terminalSpot) return false
    const kind = optionKind(row)
    if (!kind) return false
    const strike = numeric(row.strike)
    if (!strike) return false
    const distance = Math.abs(strike - terminalSpot) / terminalSpot
    if (moneyness === 'atm') return distance <= .01
    const itm = kind === 'call' ? strike < terminalSpot : strike > terminalSpot
    return moneyness === 'itm' ? itm : !itm && distance > .01
  })
}

function latestSpot(rows: LiveFlowRecord[], candles: Candle[]) {
  let latestTime = -Infinity
  let latestValue: number | null = null
  for (const candle of candles) {
    const time = Date.parse(candle.timestamp)
    if (time > latestTime && Number.isFinite(candle.close) && candle.close > 0) {
      latestTime = time
      latestValue = candle.close
    }
  }
  if (latestValue != null) return latestValue
  for (const row of rows) {
    const time = Date.parse(string(row.timestamp))
    const value = numeric(row.underlying_price)
    if (time > latestTime && value != null && value > 0) {
      latestTime = time
      latestValue = value
    }
  }
  return latestValue
}

function rollingMean(values: Array<number | null>, window = 5) {
  return values.map((_, index) => {
    const from = Math.max(0, index - window + 1)
    const sample = values.slice(from, index + 1).filter((value): value is number => value != null && Number.isFinite(value))
    if (!sample.length) return null
    return sample.reduce((total, value) => total + value, 0) / sample.length
  })
}

function flowDataState(snapshot: { meta?: { data_state?: unknown } } | null) {
  const value = string(snapshot?.meta?.data_state).toUpperCase()
  return value || null
}

export function zeroDteStatus(symbol: string, snapshot: { meta?: { data_state?: unknown; missing_reasons?: unknown[]; sources?: { failed?: unknown[] } }; trades?: unknown[] } | null, loading: boolean, refreshing: boolean, error: string | null, candleStatus: CandleStatus) {
  const state = flowDataState(snapshot)
  const count = snapshot?.trades?.length ?? 0
  const reasons = (snapshot?.meta?.missing_reasons ?? []).map(String)
  const failedSources = snapshot?.meta?.sources?.failed?.length ?? 0
  if (!snapshot && loading) return `UPDATING · LOADING ${symbol} OPTION PRINTS`
  if (error && snapshot) return 'SHOWING LAST AVAILABLE DATA · UPDATE FAILED'
  if (error) return 'MARKET DATA IS TEMPORARILY UNAVAILABLE'
  if (candleStatus?.tone === 'error' && snapshot) return `SHOWING LAST AVAILABLE DATA · ${candleStatus.label}`
  if (state === 'PARTIAL') {
    if (reasons.includes('complete_flow_snapshot_pending')) return `LOADING EARLIER HISTORY · ${count.toLocaleString('en-US')} PRINTS`
    if (reasons.includes('complete_flow_snapshot_refreshing')) return `${count.toLocaleString('en-US')} RECENT PRINTS · HISTORY UPDATING`
    if (failedSources) return `${count.toLocaleString('en-US')} RECENT PRINTS · ${failedSources} SOURCE${failedSources === 1 ? '' : 'S'} TEMPORARILY UNAVAILABLE`
    return `${count.toLocaleString('en-US')} RECENT PRINTS`
  }
  if (refreshing && snapshot) return `${count.toLocaleString('en-US')} RECENT PRINTS · UPDATING`
  if (state === 'STALE') return `LAST AVAILABLE DATA · ${count.toLocaleString('en-US')} PRINTS`
  if (state === 'NOT_SUPPORTED') return `NOT SUPPORTED · ${symbol} 0DTE FLOW IS NOT AVAILABLE FOR THIS SCOPE`
  if (state === 'NO_DATA') return `NO DATA · NO ${symbol} PRINTS FOR THIS SELECTION`
  if (state === 'ERROR') return `${symbol} 0DTE FLOW IS TEMPORARILY UNAVAILABLE`
  if (state === 'SYNCHRONIZING') return `UPDATING${count ? ` · ${count.toLocaleString('en-US')} PRINTS` : ''}`
  if (snapshot && count === 0) return `NO ${symbol} PRINTS FOR THIS SELECTION`
  return null
}

export function candleStatus(candles: Candle[], loading: boolean, refreshing: boolean, error: string | null): CandleStatus {
  if (error && candles.length) return { label: 'LAST AVAILABLE PRICE · UPDATE FAILED', tone: 'error' }
  if (error) return { label: 'PRICE CANDLES UNAVAILABLE', tone: 'error' }
  if (refreshing && candles.length) return { label: 'PRICE UPDATING', tone: 'warning' }
  if (loading && !candles.length) return { label: 'PRICE LOADING', tone: 'warning' }
  if (!candles.length) return { label: 'PRICE CANDLES NO DATA', tone: 'warning' }
  return null
}

function ChartSelect<T extends string>({ label, value, options, open, onOpenChange, onChange }: { label: string; value: T; options: Option<T>[]; open: boolean; onOpenChange: (open: boolean) => void; onChange: (value: T) => void }) {
  const current = options.find((item) => item.value === value) ?? options[0]
  return <div className={`zero-chart-select ${open ? 'is-open' : ''}`}>
    <button type="button" className="zero-select-trigger" aria-label={label} aria-haspopup="listbox" aria-expanded={open} onClick={() => onOpenChange(!open)}>{current.label}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg></button>
    {open && <div className="zero-select-menu" role="listbox" aria-label={label}>{options.map((item) => <button key={item.value} type="button" role="option" aria-selected={item.value === value} className={item.value === value ? 'is-selected' : ''} onClick={() => { onChange(item.value); onOpenChange(false) }}>{item.label}</button>)}</div>}
  </div>
}

function TideInfo({ title, close }: { title: string; close: () => void }) {
  const layerRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  useModalOverlay({ active: true, rootRef: layerRef, initialFocusRef: closeRef, onDismiss: close })
  return <div ref={layerRef} className="zero-info-layer" role="dialog" aria-modal="true" aria-labelledby="zero-info-title"><button className="zero-info-backdrop" tabIndex={-1} aria-label="Close information" onClick={close} /><section className="zero-info-modal"><button ref={closeRef} className="zero-info-close" aria-label="Close" onClick={close}>×</button><header><h2 id="zero-info-title">Reading {title}</h2><p>Observed public-options activity, organized by the selected expiry and moneyness scope.</p></header><dl><div><dt>SPOT</dt><dd>Each bucket uses its observed underlying price, or the latest factual public candle at or before the print within a maximum tolerance of five minutes.</dd></div><div><dt>NCP · NET CALL PREMIUM</dt><dd>Cumulative signed call premium. Ask / buy prints add to the series; bid / sell prints subtract from it. Unknown types or sides are excluded and counted as unavailable.</dd></div><div><dt>NPP · NET PUT PREMIUM</dt><dd>Cumulative signed put premium using the same observed-side convention.</dd></div><div><dt>PRINT SIZE</dt><dd>Signed public print size, plotted around zero. The chart does not multiply by contract multiplier or invent missing size.</dd></div></dl><footer>Source scope: available public venue observations. Missing observations are never synthesized.</footer></section></div>
}

const pointValueText = (point: Point) => `${clock(point.time)} spot ${money(point.spot)} print size ${quantity(point.contracts)} net put ${compact(point.puts)} net call ${compact(point.calls)}${point.missing ? `, ${point.missing} metric fields unavailable` : ''}`

function exactChartPoint(chart: Highcharts.Chart, time: number, bucket?: Point): Point {
  const value = (name: string) => chart.series.find(series => series.name === name && series.visible)?.points.find(point => point.x === time && point.y != null)?.y ?? null
  return { time, spot: value('SPOT'), calls: value('NCP'), puts: value('NPP'), contracts: value('PRINT SIZE'),
    bucket: bucket?.bucket ?? null, record: bucket?.record ?? null, measured: bucket?.measured ?? 0,
    missing: bucket?.missing ?? 3, reasons: bucket?.reasons ?? ['No flow bucket at this timestamp'], partial: bucket?.partial ?? true }
}

export function HighTide({ points, candles, onHover, onContract }: { points: Point[]; candles: Candle[]; onHover: (point: Point | null) => void; onContract: (record: LiveFlowRecord) => void }) {
  const visibility = useNearViewport<HTMLDivElement>()
  const element = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Highcharts.Chart | null>(null)
  const xRangeRef = useRef<[number, number] | null>(null)
  const [tooltip, setTooltip] = useState<{ point: Point; left: number; top: number } | null>(null)
  const [keyboardIndex, setKeyboardIndex] = useState<number | null>(null)
  const hoverRef = useRef(onHover)
  const contractRef = useRef(onContract)
  hoverRef.current = onHover
  contractRef.current = onContract
  const byTimeRef = useRef(new Map<number, Point>())
  byTimeRef.current = new Map(points.map((point) => [point.time, point]))
  const chartOptions = useMemo<Highcharts.Options>(() => {
    const smoothedVolume = rollingMean(points.map((point) => point.contracts), 5)
    return {
      time: { timezone: browserTimeZone() },
      chart: { backgroundColor: 'transparent', marginTop: 29, marginRight: 58, marginBottom: 44, marginLeft: 54, spacing: [0, 0, 0, 0], animation: false, panning: { enabled: false }, zooming: { type: undefined, mouseWheel: false, singleTouch: false } },
      accessibility: { enabled: true }, title: { text: undefined }, credits: { enabled: false }, exporting: { enabled: false },
      tooltip: { enabled: false },
      xAxis: { type: 'datetime', lineColor: 'rgba(220,224,239,.32)', tickColor: 'rgba(220,224,239,.32)', tickLength: 4, crosshair: { color: 'rgba(176,183,210,.48)', dashStyle: 'ShortDash', snap: true, width: 1 }, labels: { style: { color: '#aeb2bd', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, format: '{value:%H:%M}' } },
      yAxis: [
        { top: '0%', height: '64%', opposite: true, lineWidth: 1, lineColor: '#707073', tickWidth: 0, gridLineWidth: 0, title: { text: 'NET PUT / CALL', style: { color: '#c7cad2', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#c7cad2', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' } } },
        { top: '0%', height: '64%', lineWidth: 1, lineColor: '#707073', tickWidth: 0, gridLineWidth: 0, title: { text: 'SPOT', style: { color: '#8d9cff', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#9aa8ff', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' } } },
        { top: '66%', height: '26%', lineWidth: 1, lineColor: '#707073', tickWidth: 0, gridLineWidth: 0, title: { text: 'PRINT SIZE', style: { color: '#b7bbc3', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#b7bbc3', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return Highcharts.numberFormat(this.value as number, 0) } }, plotLines: [{ value: 0, color: '#999999', width: 1 }] },
      ],
      legend: { enabled: false },
      plotOptions: { series: { animation: false, marker: { enabled: false, symbol: 'circle' }, states: { hover: { enabled: true, lineWidthPlus: 1 }, inactive: { enabled: false, opacity: 1 } }, point: { events: { click: function () { const match = byTimeRef.current.get(this.x); if (match?.record) contractRef.current(match.record) } } } } },
      series: [
        { type: 'line', name: 'SPOT', yAxis: 1, color: '#5f75ec', data: buildSpotSeries(points, candles), lineWidth: 2, zIndex: 4 },
        { type: 'area', name: 'PRINT SIZE', yAxis: 2, showInLegend: false, color: signalColors.call, fillColor: signalColors.call, opacity: .8, zones: [{ value: 0, color: signalColors.put, fillColor: signalColors.put }, { color: signalColors.call, fillColor: signalColors.call }], data: points.map((point, index) => [point.time, smoothedVolume[index]]), lineWidth: 2, threshold: 0, zIndex: 1 },
        { type: 'line', name: 'NPP', yAxis: 0, color: signalColors.put, data: points.map((point) => [point.time, point.puts]), lineWidth: 2, zIndex: 3 },
        { type: 'line', name: 'NCP', yAxis: 0, color: signalColors.call, data: points.map((point) => [point.time, point.calls]), lineWidth: 2, zIndex: 3 },
      ],
    }
  }, [candles, points])
  const optionsRef = useRef(chartOptions)
  optionsRef.current = chartOptions
  useEffect(() => {
    if (!visibility.near || !element.current) return
    const chart = Highcharts.chart(element.current, { ...optionsRef.current,
      chart: { ...optionsRef.current.chart, height: Math.max(1, element.current.clientHeight) } })
    chartRef.current = chart
    if (xRangeRef.current) chart.xAxis[0].setExtremes(xRangeRef.current[0], xRangeRef.current[1], false, false)
    const unbindAxisNavigation = bindHighchartsAxisNavigation(chart, chart.xAxis)
    const host = element.current
    const resize = new ResizeObserver(([entry]) => {
      const width = Math.floor(entry.contentRect.width), height = Math.floor(entry.contentRect.height)
      if (width > 0 && height > 0) chart.setSize(width, height, false)
    })
    resize.observe(host)
    let highlighted: Highcharts.Point[] = []
    const clearPointer = () => {
      highlighted.forEach(point => { if (point.series?.chart === chart) point.setState('') })
      highlighted = []
      hoverRef.current(null); setTooltip(null); chart.xAxis[0].hideCrosshair()
    }
    const followPointer = (event: MouseEvent) => {
      const position = eventPoint(chart, event)
      if (!position) return clearPointer()
      const normalized = { ...chart.pointer.normalize(event), chartX: position.x, chartY: position.y }
      const inside = chart.isInsidePlot(normalized.chartX - chart.plotLeft, normalized.chartY - chart.plotTop)
      if (!inside) {
        return clearPointer()
      }
      let anchor: Highcharts.Point | undefined, distance = 10
      for (const series of chart.series.filter(series => series.visible)) {
        const indexed = series.searchPoint(normalized, true)
        // The rendered points are usable before Highcharts builds its first index.
        for (const candidate of indexed ? [indexed] : series.points) {
          if (candidate.y == null || candidate.visible === false) continue
          const x = series.xAxis.toPixels(candidate.x), y = series.yAxis.toPixels(candidate.y)
          if (!chart.isInsidePlot(x - chart.plotLeft, y - chart.plotTop)) continue
          const next = Math.hypot(x - position.x, y - position.y)
          if (next <= distance) { anchor = candidate; distance = next }
        }
      }
      if (!anchor) {
        clearPointer()
        return
      }
      const exact = exactChartPoint(chart, anchor.x, byTimeRef.current.get(anchor.x))
      highlighted.forEach(point => { if (point.series?.chart === chart) point.setState('') })
      highlighted = chart.series.filter(series => series.visible).flatMap(series => series.points.filter(point => point.x === anchor!.x && point.y != null))
      highlighted.forEach(point => point.setState('hover'))
      hoverRef.current(exact)
      const rect = host.getBoundingClientRect()
      const overlay = host.parentElement?.querySelector<HTMLElement>('.zero-chart-tooltip')
      const width = overlay?.offsetWidth ?? 180, height = overlay?.offsetHeight ?? 180
      setTooltip({
        point: exact,
        left: Math.max(8, Math.min(host.clientWidth - width - 8, position.x)),
        top: Math.max(8, Math.min(host.clientHeight - height - 8, (window.innerHeight - rect.top) * host.clientHeight / rect.height - height - 8, position.y)),
      })
      chart.xAxis[0].drawCrosshair(normalized, anchor)
    }
    host.addEventListener('mousemove', followPointer)
    host.addEventListener('mouseleave', clearPointer)
    return () => {
      const { min, max } = chart.xAxis[0].getExtremes()
      if (Number.isFinite(min) && Number.isFinite(max)) xRangeRef.current = [min, max]
      chartRef.current = null
      unbindAxisNavigation()
      resize.disconnect()
      host.removeEventListener('mousemove', followPointer)
      host.removeEventListener('mouseleave', clearPointer)
      chart.destroy()
    }
  }, [visibility.near])
  useEffect(() => {
    if (chartRef.current) refreshHighcharts(chartRef.current, chartOptions)
  }, [chartOptions, visibility.near])
  const activeKeyboardBucket = keyboardIndex == null ? null : points[keyboardIndex] ?? null
  const activeKeyboardPoint = activeKeyboardBucket && chartRef.current ? exactChartPoint(chartRef.current, activeKeyboardBucket.time, activeKeyboardBucket) : activeKeyboardBucket
  const visibleTooltip = tooltip ?? (activeKeyboardPoint ? { point: activeKeyboardPoint, left: 14, top: 104 } : null)
  const moveKeyboard = (next: number) => {
    const index = Math.max(0, Math.min(points.length - 1, next))
    setKeyboardIndex(index)
    setTooltip(null)
    const bucket = points[index]
    hoverRef.current(bucket && chartRef.current ? exactChartPoint(chartRef.current, bucket.time, bucket) : bucket ?? null)
  }
  return <div ref={visibility.ref} className="zero-chart-stage"><button type="button" className="zero-chart-reset" onClick={() => { xRangeRef.current = null; resetHighchartsAxes(chartRef.current) }} aria-label="Reset options flow chart zoom">RESET ZOOM</button>{visibility.near ? <div ref={element} className="zero-highchart" role="slider" tabIndex={0} aria-label="Observed options flow chart. Use arrow keys to inspect retained print buckets." aria-valuemin={1} aria-valuemax={Math.max(points.length, 1)} aria-valuenow={(keyboardIndex ?? Math.max(points.length - 1, 0)) + 1} aria-valuetext={pointValueText(points[keyboardIndex ?? Math.max(points.length - 1, 0)] ?? points[0])} onFocus={() => moveKeyboard(keyboardIndex ?? Math.max(points.length - 1, 0))} onBlur={() => { setKeyboardIndex(null); hoverRef.current(null) }} onKeyDown={(event) => { if (event.key === 'ArrowLeft') { event.preventDefault(); moveKeyboard((keyboardIndex ?? points.length - 1) - 1) } else if (event.key === 'ArrowRight') { event.preventDefault(); moveKeyboard((keyboardIndex ?? 0) + 1) } else if (event.key === 'Home') { event.preventDefault(); moveKeyboard(0) } else if (event.key === 'End') { event.preventDefault(); moveKeyboard(points.length - 1) } }} /> : <div className="zero-highchart" aria-hidden="true" />}{visibleTooltip && <div className="zero-chart-tooltip" role="tooltip" style={{ left: visibleTooltip.left, top: visibleTooltip.top }}><b>{clock(visibleTooltip.point.time)}</b><span>SPOT <strong>{money(visibleTooltip.point.spot)}</strong></span><span>SIZE <strong>{quantity(visibleTooltip.point.contracts)}</strong></span><span>NPP <strong className="is-put">{compact(visibleTooltip.point.puts)}</strong></span><span>NCP <strong className="is-call">{compact(visibleTooltip.point.calls)}</strong></span>{visibleTooltip.point.missing > 0 && <span className="zero-missing">PARTIAL <strong>{visibleTooltip.point.missing}</strong></span>}</div>}</div>
}

export function TideChart({ title, rows, candles, candleState, defaultScope, zeroLabel = 'Same-day 0DTE', zeroExpiry = null, side, onContract }: { title: string; rows: LiveFlowRecord[]; candles: Candle[]; candleState: CandleStatus; defaultScope: ExpiryScope; zeroLabel?: string; zeroExpiry?: string | null; side?: 'call' | 'put'; onContract: (record: LiveFlowRecord) => void }) {
  const panelKey = `${defaultScope}-${side ?? 'both'}`
  const [expiry, setExpiry] = useUiState<ExpiryScope>(`${panelKey}:expiry`, defaultScope)
  const [moneyness, setMoneyness] = useUiState<MoneyScope>(`${panelKey}:moneyness`, 'all')
  const [open, setOpen] = useState<'expiry' | 'money' | null>(null)
  const [info, setInfo] = useState(false)
  const [hovered, setHovered] = useState<Point | null>(null)
  const expiryRows = useMemo(() => filterExpiryRows(rows, expiry, zeroExpiry), [expiry, rows, zeroExpiry])
  const terminalSpot = useMemo(() => latestSpot(expiryRows, candles), [candles, expiryRows])
  const selectedRows = useMemo(() => filterMoneynessRows(expiryRows, moneyness, side, terminalSpot), [expiryRows, moneyness, side, terminalSpot])
  const points = useMemo(() => buildTimeline(selectedRows, candles), [candles, selectedRows])
  const active = hovered ?? points.at(-1) ?? null
  const emptyText = moneyness !== 'all' && !terminalSpot ? 'SPOT UNAVAILABLE · MONEYNESS FILTER CANNOT BE EVALUATED' : selectedRows.length ? 'NO MEASURABLE 0DTE METRICS FOR THIS FILTER' : 'NO PRINTS AVAILABLE FOR THIS SELECTION'
  return <article className="zero-tide-panel"><header className="zero-tide-head"><div className="zero-tide-copy"><h2>{title}</h2><div className="zero-tide-metrics"><span className="zero-time">{active ? clock(active.time) : '—'}</span><span>SPOT <b className="is-spot">{money(active?.spot)}</b></span><span>SIZE <b>{quantity(active?.contracts)}</b></span><span>NPP <b className="is-put">{compact(active?.puts)}</b></span><span>NCP <b className="is-call">{compact(active?.calls)}</b></span>{active?.missing ? <span title="Some source fields are unavailable">LIMITED <b>{active.missing}</b></span> : null}{candleState && <span className={`zero-candle-state is-${candleState.tone}`}>{candleState.label}</span>}</div></div><div className="zero-tide-controls"><div className="zero-selects"><ChartSelect label="Expiry" value={expiry} options={[{ value: 'zero', label: zeroLabel }, { value: 'weekly', label: 'Weekly ≤ 7D' }]} open={open === 'expiry'} onOpenChange={(isOpen) => setOpen(isOpen ? 'expiry' : null)} onChange={setExpiry} /><ChartSelect label="Moneyness" value={moneyness} options={[{ value: 'all', label: 'All moneyness' }, { value: 'itm', label: 'ITM' }, { value: 'atm', label: 'ATM' }, { value: 'otm', label: 'OTM' }]} open={open === 'money'} onOpenChange={(isOpen) => setOpen(isOpen ? 'money' : null)} onChange={setMoneyness} /><button type="button" className="zero-info-button" onClick={() => setInfo(true)}>Info</button></div></div></header>{points.length ? <HighTide points={points} candles={candles} onHover={setHovered} onContract={onContract} /> : <div className="zero-chart-empty">{emptyText}</div>}{info && <TideInfo title={title} close={() => setInfo(false)} />}</article>
}

export function ZeroDteFlowModule({ sessionId, rawVenues, initialSymbol, onSymbolChange, onLiveFlow, onIntervalFlow }: { sessionId: string; rawVenues: string[]; initialSymbol?: string; onSymbolChange?: (symbol: string) => void; onLiveFlow: () => void; onIntervalFlow: () => void }) {
  const [activeContract, setActiveContract] = useState<LiveFlowRecord | null>(null)
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? '') || 'BTC')
  const appliedInitialSymbol = useRef(initialSymbol)
  const catalog = useTerminalResource(useMemo(() => catalogResource(sessionId), [sessionId]))
  const flowResource = useTerminalResource(useMemo(() => odteFlowResource(sessionId, symbol, rawVenues), [rawVenues, sessionId, symbol]))
  const priceResource = useTerminalResource(useMemo(() => candlesResource(symbol, '5m', 2_500), [symbol]))
  const snapshot = flowResource.value ?? null
  const candles = useMemo<Candle[]>(() => priceResource.value?.records ?? [], [priceResource.value?.records])
  const error = flowResource.error
  const loading = flowResource.loading
  const refresh = useCallback(() => {
    void flowResource.refresh().catch(() => undefined)
    void priceResource.refresh().catch(() => undefined)
  }, [flowResource.refresh, priceResource.refresh])
  useMarketUpdateRefresh(refresh, 2_000)
  const historyPending = (snapshot?.meta?.missing_reasons ?? []).map(String).includes('complete_flow_snapshot_pending')
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (historyPending) void flowResource.refresh().catch(() => undefined)
      else refresh()
    }, historyPending ? 5_000 : 30_000)
    return () => window.clearInterval(timer)
  }, [flowResource.refresh, historyPending, refresh])
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) { setSymbol(next); setActiveContract(null) }
  }, [initialSymbol, symbol])
  const trades = useMemo(() => snapshot?.trades ?? [], [snapshot])
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog.value, [symbol, ...trades.map((row) => string(row.underlying ?? row.symbol))]), [catalog.value, symbol, trades])
  const { eligible, sameDay, nearestDte, nearestScope, nearestExpiry, zeroExpiry } = useMemo(() => selectNearestExpiryRows(trades), [trades])
  const activeCandleStatus = candleStatus(candles, priceResource.loading, priceResource.refreshing, priceResource.error)
  const zeroLabel = sameDay.length ? 'Same-day 0DTE' : `Nearest expiry ${nearestExpiry}`
  const status = zeroDteStatus(symbol, snapshot, loading, flowResource.refreshing, error, activeCandleStatus)
  return <><main className="zero-dte-page"><header className="zero-dte-heading"><div className="zero-dte-heading-copy"><div className="zero-dte-titleline"><h1>0DTE Flow</h1></div><p>Observed crypto public-options flow, organized by same-day / nearest expiry and weekly scopes. Unavailable observations are not synthesized.</p></div><div className="zero-dte-summaryline"><span><b>{nearestScope.length.toLocaleString('en-US')}</b>PRINTS</span><span><b>{sameDay.length ? '0DTE' : Number.isFinite(nearestDte) ? `${nearestDte.toFixed(2)}D` : '—'}</b>ACTIVE EXPIRY</span><button type="button" onClick={() => void refresh()}>{loading ? 'LOADING' : flowResource.refreshing || priceResource.refreshing ? 'UPDATING' : 'REFRESH'}</button></div></header><nav className="zero-dte-mode"><UnderlyingSelect value={symbol} options={underlyings} onChange={(next) => { setSymbol(next); onSymbolChange?.(next); setActiveContract(null) }} label="TICKER" /><button type="button" onClick={onLiveFlow}>LIVE FLOW</button><button type="button" onClick={onIntervalFlow}>INTERVAL</button><button type="button" className="is-active">0DTE</button><span>{symbol} · RAW OBSERVATIONS · MULTI-VENUE · {snapshot?.updated_at ? `UPDATED ${clock(Date.parse(snapshot.updated_at))} ${browserTimeZone().toUpperCase()}` : 'WAITING FOR DATA'}</span></nav>{status && <p className={error ? 'zero-dte-error' : 'zero-dte-status'} aria-live="polite">{status}</p>}{loading && !snapshot ? <div className="zero-page-empty">LOADING {symbol} OPTION FLOW…</div> : <section className="zero-dte-grid"><TideChart title={`${symbol} ${zeroLabel} Tide`} rows={nearestScope} candles={candles} candleState={activeCandleStatus} defaultScope="zero" zeroLabel={zeroLabel} zeroExpiry={zeroExpiry} onContract={setActiveContract} /><TideChart title={`${symbol} Weekly ≤ 7D Tide`} rows={eligible} candles={candles} candleState={activeCandleStatus} defaultScope="weekly" zeroLabel={zeroLabel} zeroExpiry={zeroExpiry} onContract={setActiveContract} /><TideChart title={`${symbol} ${zeroLabel} Calls`} rows={eligible} candles={candles} candleState={activeCandleStatus} defaultScope="zero" zeroLabel={zeroLabel} zeroExpiry={zeroExpiry} side="call" onContract={setActiveContract} /><TideChart title={`${symbol} ${zeroLabel} Puts`} rows={eligible} candles={candles} candleState={activeCandleStatus} defaultScope="zero" zeroLabel={zeroLabel} zeroExpiry={zeroExpiry} side="put" onContract={setActiveContract} /></section>}</main>{activeContract && <ContractDetail record={activeContract} trades={trades} onBack={() => setActiveContract(null)} />}</>
}
