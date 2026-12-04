import { useUiState } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import Highcharts, { refreshHighcharts } from '../lib/highcharts'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { localPoint } from '@visx/event'
import { scaleLinear, scaleTime } from '@visx/scale'
import { curveStepAfter } from '@visx/curve'
import { AreaClosed, LinePath } from '@visx/shape'
import { UnderlyingContextBar, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { type Candle, type ChainRecord, type ChainSnapshot, type ContractDataState, type DataMode, type InstrumentCatalog, type OptionVolumeBucket } from '../lib/api'
import { candlePayloadMatchesReference } from '../lib/candleSanity'
import { candlesResource, optionVolumeHistoryResource, volatilityChainResource } from '../lib/marketResources'
import { signalColors } from '../lib/palette'
import { sameUnderlying } from '../lib/underlyings'
import { bindHighchartsAxisNavigation, bindHighchartsYAxisScaling } from '../lib/highchartsYAxisScale'
import { optionMeshSvgWatermark } from '../lib/chartWatermark'
import { useTerminalResource } from '../lib/terminalStore'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { customerStateLabel } from '../lib/moduleStateEvidence'
import './market-tide.css'
import './market-tide-refinement.css'
import './gex-module.css'

type Range = 1 | 7
type Point = { time: number; call: number | null; put: number | null; net: number | null; volume: number | null; bucketVolume: number | null; spot: number | null; missing: number; measured: number }
type TideHover = Pick<Point, 'time' | 'call' | 'put' | 'volume' | 'spot' | 'missing' | 'measured'>

const compact = (value: number) => new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(value)
export function marketTideStrikeTicks(min: number, max: number, rowCount: number, spotIndex: number, target = 12) {
  const lower = Math.max(0, Math.ceil(Math.min(min, max)))
  const upper = Math.min(rowCount - 1, Math.floor(Math.max(min, max)))
  if (lower > upper) return []
  const step = Math.max(1, Math.ceil((upper - lower + 1) / target))
  const ticks = Array.from({ length: Math.floor((upper - lower) / step) + 1 }, (_, index) => lower + index * step)
  if (spotIndex >= lower && spotIndex <= upper && !ticks.includes(spotIndex)) ticks.push(spotIndex)
  return ticks.sort((left, right) => left - right)
}
export const marketTideMoney = (value: number) => {
  const formatted = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(Math.abs(value))
  return value < 0 ? `-$${formatted}` : `$${formatted}`
}
const money = marketTideMoney
const nullableNumber = (value: unknown) => {
  if (value == null || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}
const nonNegative = (value: unknown) => {
  const number = nullableNumber(value)
  return number != null && number >= 0 ? number : null
}
const positive = (value: unknown) => {
  const number = nullableNumber(value)
  return number != null && number > 0 ? number : null
}
export const marketTideOptionSide = (row: Record<string, unknown>) => {
  const kind = String(row.option_type ?? '').trim().toUpperCase()
  return kind === 'C' || kind === 'CALL' ? 'call' : kind === 'P' || kind === 'PUT' ? 'put' : null
}
const median = (values: number[]) => {
  const sorted = values.filter(Number.isFinite).sort((left, right) => left - right)
  if (!sorted.length) return null
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2
}
const chainSpotReference = (records: ChainRecord[]) => median(records.map((record) => positive(record.underlying_price)).filter((value): value is number => value != null))

export function marketTideTimeline(buckets: OptionVolumeBucket[], candles: Candle[]) {
  const candleByBucket = new Map<number, number>()
  candles.forEach((candle) => {
    const timestamp = Date.parse(candle.timestamp)
    const close = positive(candle.close)
    if (Number.isFinite(timestamp) && close != null) candleByBucket.set(Math.floor(timestamp / 300_000) * 300_000, close)
  })
  let call = 0, put = 0, volume = 0, callMeasured = 0, putMeasured = 0, volumeMeasured = 0, missing = 0
  return [...buckets].sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp)).flatMap((bucket) => {
    const timestamp = Date.parse(bucket.timestamp)
    if (!Number.isFinite(timestamp)) return []
    const time = Math.floor(timestamp / 300_000) * 300_000
    const bucketCall = nullableNumber(bucket.call_net_premium_usd)
    const bucketPut = nullableNumber(bucket.put_net_premium_usd)
    const callVolume = nonNegative(bucket.call_volume)
    const putVolume = nonNegative(bucket.put_volume)
    const bucketVolume = callVolume == null && putVolume == null ? null : (callVolume ?? 0) + (putVolume ?? 0)
    if (bucketCall != null) { call += bucketCall; callMeasured += Number(bucket.call_net_premium_usd_measured ?? 1) }
    if (bucketPut != null) { put += bucketPut; putMeasured += Number(bucket.put_net_premium_usd_measured ?? 1) }
    if (bucketVolume != null) {
      volume += bucketVolume
      volumeMeasured += Number(bucket.call_volume_measured ?? 0) + Number(bucket.put_volume_measured ?? 0) || 1
    }
    missing += Number(bucket.call_net_premium_usd_missing ?? 0) + Number(bucket.put_net_premium_usd_missing ?? 0) + Number(bucket.call_volume_missing ?? 0) + Number(bucket.put_volume_missing ?? 0)
    const spot = candleByBucket.get(time) ?? positive(bucket.underlying_price)
    return [{ time, call: callMeasured ? call : null, put: putMeasured ? put : null, net: callMeasured || putMeasured ? call + put : null, volume: volumeMeasured ? volume : null, bucketVolume, spot, missing, measured: callMeasured + putMeasured + volumeMeasured }]
  })
}

export function marketTideChainBalance(records: ChainRecord[], field: 'volume' | 'oi') {
  const result = {
    call: null as number | null,
    put: null as number | null,
    callMeasured: 0,
    putMeasured: 0,
    missing: 0,
  }
  for (const record of records) {
    const side = marketTideOptionSide(record)
    const value = nonNegative(field === 'volume' ? record.volume_underlying : record.open_interest_underlying)
    if (!side) {
      result.missing += 1
      continue
    }
    if (value == null) {
      result.missing += 1
      continue
    }
    if (side === 'call') {
      result.call = (result.call ?? 0) + value
      result.callMeasured += 1
    } else {
      result.put = (result.put ?? 0) + value
      result.putMeasured += 1
    }
  }
  return result
}

export function marketTideStateLabel(state?: ContractDataState | string | null, loading = false, refreshing = false, error?: string | null, hasValue = false) {
  const normalized = String(state ?? '').toUpperCase()
  if (loading && !hasValue) return 'UPDATING'
  if (error && !hasValue) return 'TEMPORARILY UNAVAILABLE'
  if (error && hasValue) return 'LAST AVAILABLE · UPDATE FAILED'
  if (refreshing && hasValue) return 'UPDATING'
  if (normalized === 'PARTIAL' || normalized === 'STALE' || normalized === 'ERROR' || normalized === 'NOT_SUPPORTED' || normalized === 'NO_DATA' || normalized === 'SYNCHRONIZING') return customerStateLabel(normalized)
  return hasValue ? 'LIVE' : 'UPDATING'
}

export function marketTideCandleState(loading: boolean, refreshing: boolean, error: string | null | undefined, accepted: boolean, recordCount: number) {
  if (loading && !accepted) return 'UPDATING'
  if (error && !accepted) return 'TEMPORARILY UNAVAILABLE'
  if (error && accepted) return 'LAST AVAILABLE · UPDATE FAILED'
  if (refreshing && accepted) return 'UPDATING'
  if (!accepted) return 'UPDATING'
  return recordCount > 0 ? 'LIVE' : 'NO DATA'
}

function TideTimelineVisx({ points, emptyLabel, onHover }: { points: Point[]; emptyLabel: string; onHover: (point: TideHover | null) => void }) {
  const frame = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [active, setActive] = useState<Point | null>(null)
  useEffect(() => {
    const node = frame.current
    if (!node) return
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  useEffect(() => { setActive(null) }, [points])
  if (!points.length || width < 180) return <div ref={frame} className="tide-visx-chart tide-empty">{emptyLabel}</div>
  const firstTime = points[0].time
  const lastTime = points.at(-1)!.time
  const fullDomain: [number, number] = firstTime === lastTime ? [firstTime - 300_000, lastTime + 300_000] : [firstTime, lastTime]
  const view: [number, number] = fullDomain
  const series = points.filter((point) => point.time >= view[0] && point.time <= view[1])
  const height = 446, margin = { top: 20, right: 58, bottom: 30, left: 70 }
  const plotWidth = Math.max(1, width - margin.left - margin.right)
  const mainHeight = 270, volumeTop = 322, volumeHeight = 74
  const bounds = (values: Array<number | null>, includeZero = false): [number, number] => {
    const clean = values.filter((value): value is number => Number.isFinite(value))
    if (!clean.length && !includeZero) return [-1, 1]
    const low = Math.min(...clean, includeZero ? 0 : Infinity); const high = Math.max(...clean, includeZero ? 0 : -Infinity); const gap = Math.max((high - low) * .08, Math.abs(high || 1) * .02); return [low - gap, high + gap]
  }
  const x = scaleTime({ domain: [new Date(view[0]), new Date(view[1])], range: [0, plotWidth] })
  const yPremium = scaleLinear({ domain: bounds(series.flatMap((point) => [point.call, point.put]), true), range: [mainHeight, 0], nice: true })
  const ySpot = scaleLinear({ domain: bounds(series.map((point) => point.spot)), range: [mainHeight, 0], nice: true })
  const yVolume = scaleLinear({ domain: bounds(series.map((point) => point.volume), true), range: [volumeHeight, 0], nice: true })
  const nearest = (event: React.PointerEvent<SVGRectElement> | React.WheelEvent<SVGRectElement>) => {
    const point = localPoint(event); if (!point) return null
    const timestamp = x.invert(Math.max(0, Math.min(plotWidth, point.x - margin.left))).getTime()
    return series.reduce((closest, candidate) => Math.abs(candidate.time - timestamp) < Math.abs(closest.time - timestamp) ? candidate : closest, series[0])
  }
  const stepActive = (step: -1 | 1) => {
    const index = active ? series.findIndex((point) => point.time === active.time) : -1
    setHovered(series[Math.max(0, Math.min(series.length - 1, index < 0 ? 0 : index + step))] ?? null)
  }
  const setHovered = (point: Point | null) => { setActive(point); onHover(point ? { time: point.time, call: point.call, put: point.put, volume: point.volume, spot: point.spot, missing: point.missing, measured: point.measured } : null) }
  const mainTicks = ySpot.ticks(4), premiumTicks = yPremium.ticks(4), volumeTicks = yVolume.ticks(3), xTicks = x.ticks(5)
  const label = (value: number) => compact(value)
  const currentSpot = active?.spot ?? series.at(-1)?.spot ?? null
  const currentSpotY = currentSpot == null ? null : ySpot(currentSpot)
  const currentSpotLabel = currentSpot == null ? '' : Highcharts.numberFormat(currentSpot, 2)
  const currentSpotLabelWidth = Math.ceil(currentSpotLabel.length * 5.15 + 6)
  const describedPoint = active ?? series.at(-1) ?? null
  const activeIndex = describedPoint ? Math.max(0, series.findIndex((point) => point.time === describedPoint.time)) : 0
  const xLabel = new Intl.DateTimeFormat('en-GB', lastTime - firstTime > 36 * 3_600_000 ? { day: '2-digit', month: 'short' } : { hour: '2-digit', minute: '2-digit', hour12: false })
  const activeValueText = describedPoint ? `${new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(describedPoint.time)}; call ${describedPoint.call == null ? 'unavailable' : money(describedPoint.call)}; put ${describedPoint.put == null ? 'unavailable' : money(describedPoint.put)}; size ${describedPoint.volume == null ? 'unavailable' : compact(describedPoint.volume)}; ${describedPoint.missing} fields unavailable` : 'No interval selected'
  return <div ref={frame} className="tide-visx-chart"><svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Interactive market tide chart">
    <defs><linearGradient id="market-tide-flux" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stopColor="#8b5cf6"/><stop offset="48%" stopColor="#4f5dff"/><stop offset="100%" stopColor="#2168ff"/></linearGradient><clipPath id="tide-volume-window"><rect x={0} y={0} width={plotWidth} height={volumeHeight}/></clipPath><clipPath id="tide-volume-crosshair-window"><rect x={margin.left} y={volumeTop} width={plotWidth} height={volumeHeight}/></clipPath></defs>
    <image {...optionMeshSvgWatermark(margin.left, margin.top, plotWidth, volumeTop + volumeHeight - margin.top)} />
    <g transform={`translate(${margin.left},${margin.top})`}>
      {mainTicks.map((tick) => <line key={`spot-grid-${tick}`} x1={0} x2={plotWidth} y1={ySpot(tick)} y2={ySpot(tick)} stroke="rgba(178,186,210,.22)" strokeDasharray="2 3" />)}
      <line x1={0} x2={plotWidth} y1={yPremium(0)} y2={yPremium(0)} stroke="rgba(210,216,235,.52)" strokeDasharray="4 3" />
      <LinePath data={series} defined={(point) => point.spot != null} x={(point) => x(new Date(point.time)) ?? 0} y={(point) => ySpot(point.spot ?? 0)} stroke="url(#market-tide-flux)" strokeWidth={2} />
      <LinePath data={series.filter((point) => point.put != null)} x={(point) => x(new Date(point.time)) ?? 0} y={(point) => yPremium(point.put ?? 0)} stroke="#ff5d7d" strokeWidth={2} />
      <LinePath data={series.filter((point) => point.call != null)} x={(point) => x(new Date(point.time)) ?? 0} y={(point) => yPremium(point.call ?? 0)} stroke="#3af0aa" strokeWidth={2} />
      {mainTicks.map((tick) => <text key={`spot-${tick}`} x={-8} y={ySpot(tick) + 3} textAnchor="end" className="tide-visx-axis">{Highcharts.numberFormat(tick, 2)}</text>)}
      {currentSpot != null && currentSpotY != null && <g className="tide-price-axis-badge" transform={`translate(${-currentSpotLabelWidth - 6},${currentSpotY - 9})`}>
        <rect width={currentSpotLabelWidth} height={18} rx={2} />
        <text x={currentSpotLabelWidth - 3} y={12.5} textAnchor="end">{currentSpotLabel}</text>
      </g>}
      {premiumTicks.map((tick) => <text key={`premium-${tick}`} x={plotWidth + 8} y={yPremium(tick) + 3} className="tide-visx-axis">{label(tick)}</text>)}
      <text x={0} y={-7} className="tide-visx-title">SPOT</text><text x={plotWidth} y={-7} textAnchor="end" className="tide-visx-title">NET PREMIUMS</text>
    </g>
    <g transform={`translate(${margin.left},${volumeTop})`}>
      <g clipPath="url(#tide-volume-window)">
        <line x1={0} x2={plotWidth} y1={yVolume(0)} y2={yVolume(0)} stroke="rgba(210,216,235,.52)" strokeDasharray="4 3" />
        <AreaClosed data={series.filter((point) => point.volume != null)} x={(point) => x(new Date(point.time)) ?? 0} yScale={yVolume} y={(point) => point.volume ?? 0} y0={() => yVolume(0)} curve={curveStepAfter} fill={signalColors.call} fillOpacity={.74} />
        <LinePath data={series.filter((point) => point.volume != null)} x={(point) => x(new Date(point.time)) ?? 0} y={(point) => yVolume(point.volume ?? 0)} curve={curveStepAfter} stroke={signalColors.call} strokeWidth={1.2} />
      </g>
      {volumeTicks.map((tick) => <text key={`volume-${tick}`} x={plotWidth + 8} y={yVolume(tick) + 3} className="tide-visx-axis">{label(tick)}</text>)}
      <text x={0} y={-7} className="tide-visx-title">CUMULATIVE PRINT SIZE</text>
      {xTicks.map((tick) => <text key={String(tick)} x={x(tick)} y={volumeHeight + 20} textAnchor="middle" className="tide-visx-axis">{xLabel.format(tick)}</text>)}
    </g>
    {active && <><g transform={`translate(${margin.left},${margin.top})`} pointerEvents="none"><line x1={x(new Date(active.time))} x2={x(new Date(active.time))} y1={0} y2={volumeTop + volumeHeight - margin.top} stroke="rgba(212,218,237,.72)" strokeDasharray="2 2" />{[[active.spot, ySpot, 'url(#market-tide-flux)'], [active.put, yPremium, '#ff5d7d'], [active.call, yPremium, '#3af0aa']].map(([value, scale, color], index) => value != null && <circle key={index} cx={x(new Date(active.time))} cy={(scale as typeof ySpot)(Number(value))} r="3.5" fill={String(color)} stroke="#f5f7ff" strokeWidth="1.5" />)}</g>{active.volume != null && <g clipPath="url(#tide-volume-crosshair-window)" pointerEvents="none"><line x1={margin.left} x2={margin.left + plotWidth} y1={volumeTop + yVolume(active.volume)} y2={volumeTop + yVolume(active.volume)} stroke={series.at(-1)?.net == null ? 'rgba(158,164,184,.58)' : series.at(-1)!.net! >= 0 ? 'rgba(58,240,170,.58)' : 'rgba(255,93,125,.58)'} strokeDasharray="2 3" /><circle cx={margin.left + x(new Date(active.time))} cy={volumeTop + yVolume(active.volume)} r="3.5" fill={series.at(-1)?.net == null ? '#9ea4b8' : series.at(-1)!.net! >= 0 ? '#3af0aa' : '#ff5d7d'} stroke="#f5f7ff" strokeWidth="1.5" /></g>}</>}
    <rect className="tide-visx-hitbox" x={margin.left} y={margin.top} width={plotWidth} height={volumeTop + volumeHeight - margin.top} fill="transparent" tabIndex={0} role="slider" aria-label="Inspect market tide timeline buckets" aria-valuemin={0} aria-valuemax={Math.max(0, series.length - 1)} aria-valuenow={activeIndex} aria-valuetext={activeValueText} onFocus={() => setHovered(series.at(-1) ?? null)} onBlur={() => setHovered(null)} onKeyDown={(event) => { if (event.key === 'ArrowLeft') { stepActive(-1); event.preventDefault() } else if (event.key === 'ArrowRight') { stepActive(1); event.preventDefault() } else if (event.key === 'Home') { setHovered(series[0] ?? null); event.preventDefault() } else if (event.key === 'End') { setHovered(series.at(-1) ?? null); event.preventDefault() } }} onPointerMove={(event) => setHovered(nearest(event))} onPointerLeave={() => setHovered(null)} />
  </svg></div>
}

export function ImpactChart({ records, spot }: { records: ChainRecord[]; spot: number }) {
  const element = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Highcharts.Chart | null>(null)
  const releaseRef = useRef<() => void>(() => undefined)
  const rows = useMemo(() => {
    const levels = new Map<number, { strike: number; call: number | null; put: number | null }>()
    records.forEach((record) => {
      const strike = positive(record.strike)
      const amount = nonNegative(record.open_interest_underlying)
      const side = marketTideOptionSide(record)
      if (strike == null || amount == null || !side) return
      const current = levels.get(strike) ?? { strike, call: null, put: null }
      if (side === 'call') current.call = (current.call ?? 0) + amount
      else current.put = (current.put ?? 0) + amount
      levels.set(strike, current)
    })
    return [...levels.values()].sort((left, right) => right.strike - left.strike)
  }, [records, spot])
  useEffect(() => {
    if (!element.current || !rows.length) {
      releaseRef.current(); chartRef.current?.destroy(); chartRef.current = null
      releaseRef.current = () => undefined
      return
    }
    const nearestIndex = rows.reduce((nearest, row, index) => Math.abs(row.strike - spot) < Math.abs(rows[nearest].strike - spot) ? index : nearest, 0)
    const visible = Math.min(34, rows.length)
    const start = Math.max(0, Math.min(nearestIndex - Math.floor(visible / 2), rows.length - visible))
    const end = start + visible - 1
    const options: Highcharts.Options = {
      chart: { type: 'bar', backgroundColor: 'transparent', animation: false, height: 430, margin: [20, 30, 38, 68], spacing: [0, 0, 0, 0], style: { fontFamily: 'Futura PT, Futura, Century Gothic, Trebuchet MS, sans-serif' }, zooming: { type: undefined, mouseWheel: false }, panning: { enabled: false } },
      accessibility: { enabled: true }, credits: { enabled: false }, exporting: { enabled: false }, title: { text: undefined }, legend: { enabled: true, align: 'left', verticalAlign: 'top', x: 58, y: 0, itemStyle: { color: '#a7aab3', fontFamily: 'Futura PT, Futura, Century Gothic, sans-serif', fontSize: '9px', fontWeight: '700' }, itemHoverStyle: { color: '#f4f5f7' }, symbolWidth: 12, symbolHeight: 2, symbolRadius: 0, symbolPadding: 6, itemDistance: 16, squareSymbol: false }, tooltip: { useHTML: true, shared: true, backgroundColor: 'transparent', borderWidth: 0, shadow: false, outside: false, formatter: function () { const points = this.points ?? []; const calls = points.find((point) => point.series.name === 'Calls'); const puts = points.find((point) => point.series.name === 'Puts'); const strike = String((points[0] as unknown as { category?: unknown } | undefined)?.category ?? ''); const formatOi = (value: unknown) => Number.isFinite(Number(value)) ? compact(Math.abs(Number(value))) : '—'; return `<div class="om-chart-tooltip"><span class="om-chart-tooltip__time">STRIKE ${strike}</span><span class="om-chart-tooltip__row"><i class="call"></i><span>CALL OI</span><b>${formatOi(calls?.y)}</b></span><span class="om-chart-tooltip__row"><i class="put"></i><span>PUT OI</span><b>${formatOi(puts?.y)}</b></span></div>` } },
      xAxis: { categories: rows.map((row) => `$${Highcharts.numberFormat(row.strike, 0)}`), min: start, max: end, minPadding: 0, maxPadding: 0, tickPositioner: function () { return marketTideStrikeTicks(Number(this.min ?? start), Number(this.max ?? end), rows.length, nearestIndex) }, lineColor: '#34363d', tickColor: '#34363d', crosshair: { color: 'rgba(211,218,241,.5)', width: 1, dashStyle: 'ShortDot' }, labels: { useHTML: true, style: { color: '#b4b8c4', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' }, formatter: function () { return this.pos === nearestIndex ? `<span class="om-spot-axis-tag">$${Highcharts.numberFormat(spot, 0)}</span>` : String(this.value) } }, plotLines: [{ value: nearestIndex, color: '#6873ff', width: 1, dashStyle: 'ShortDash', zIndex: 4 }] },
      yAxis: { title: { text: undefined }, gridLineColor: 'rgba(255,255,255,.08)', plotLines: [{ value: 0, color: 'rgba(239,239,236,.5)', width: 1, zIndex: 4 }], labels: { style: { color: '#9fa3ad', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return compact(Math.abs(this.value as number)) } } },
      plotOptions: { series: { stacking: 'normal', animation: false, borderWidth: 0 } },
      series: [{ name: 'Calls', type: 'bar', data: rows.map((row) => row.call == null ? null : -row.call), color: signalColors.call }, { name: 'Puts', type: 'bar', data: rows.map((row) => row.put), color: signalColors.put }],
    }
    if (chartRef.current) refreshHighcharts(chartRef.current, options)
    else {
      const chart = Highcharts.chart(element.current, options)
      chartRef.current = chart
      const unbindNavigation = bindHighchartsAxisNavigation(chart, chart.xAxis)
      const unbindAxisScale = bindHighchartsYAxisScaling(chart, chart.xAxis, false)
      releaseRef.current = () => { unbindAxisScale(); unbindNavigation() }
    }
  }, [rows, spot])
  useEffect(() => () => { releaseRef.current(); chartRef.current?.destroy(); chartRef.current = null }, [])
  return rows.length ? <div className="tide-impact-chart"><div ref={element} /></div> : <div className="tide-empty">NO CURRENT OI PROFILE IS AVAILABLE.</div>
}

export function MarketTideModule({ mode, snapshot, sessionId, rawVenues, availableVenues, onRawVenuesChange, catalog, initialSymbol, onSymbolChange }: { mode: DataMode; snapshot: ChainSnapshot; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; catalog?: InstrumentCatalog | null; initialSymbol?: string; onSymbolChange?: (symbol: string) => void }) {
  const [range, setRange] = useUiState<Range>('range', 7)
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? snapshot.symbol) || 'BTC')
  const appliedInitialSymbol = useRef(initialSymbol)
  const [tideHover, setTideHover] = useState<TideHover | null>(null)
  const handleTideHover = useCallback((point: TideHover | null) => setTideHover(point), [])
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [snapshot.symbol, ...snapshot.records.map((record) => String(record.underlying ?? ''))]), [catalog, snapshot.records, snapshot.symbol])
  const selectedRawVenues = useMemo(() => rawVenues.length ? rawVenues : availableVenues, [availableVenues, rawVenues])
  const scopedVenues = useMemo(() => mode === 'RAW' ? selectedRawVenues : [], [mode, selectedRawVenues])
  const historyDescriptor = useMemo(() => optionVolumeHistoryResource(sessionId, symbol, range, 5, scopedVenues), [range, scopedVenues, sessionId, symbol])
  const candleDescriptor = useMemo(() => candlesResource(symbol, '5m', range === 1 ? 500 : 2_500), [range, symbol])
  const chainDescriptor = useMemo(() => volatilityChainResource(mode, sessionId, selectedRawVenues, symbol), [mode, selectedRawVenues, sessionId, symbol])
  const historyResource = useTerminalResource(historyDescriptor)
  const candleResource = useTerminalResource(candleDescriptor)
  const chainResource = useTerminalResource(chainDescriptor)
  useEffect(() => {
    setTideHover(null)
  }, [symbol])
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) { setSymbol(next); setTideHover(null) }
  }, [initialSymbol, symbol])
  const refresh = useCallback(() => Promise.allSettled([historyResource.refresh(), candleResource.refresh(), chainResource.refresh()]), [candleResource.refresh, chainResource.refresh, historyResource.refresh])
  useMarketUpdateRefresh(refresh, 5_000)
  const history = historyResource.value
  const candle = candleResource.value
  const chain = chainResource.value && sameUnderlying(symbol, chainResource.value.symbol) ? chainResource.value : null
  useEffect(() => {
    if (!history || history.window?.complete) return undefined
    const timer = window.setInterval(() => { void historyResource.refresh() }, 3_000)
    return () => window.clearInterval(timer)
  }, [history, historyResource.refresh])
  const buckets = history && sameUnderlying(symbol, history.symbol) ? history.records : []
  const candleReference = chain ? chainSpotReference(chain.records) : null
  const candleAccepted = Boolean(candle && sameUnderlying(symbol, candle.symbol) && candlePayloadMatchesReference(candle.records, candleReference))
  const candleValidationError = candle && !candleAccepted ? !sameUnderlying(symbol, candle.symbol) ? `Rejected ${candle.symbol || 'unknown'} candles while ${symbol} is selected.` : `Rejected ${symbol} public candles because their prices do not match the current ${symbol} option-chain spot.` : null
  const candles = candleAccepted ? candle?.records ?? [] : []
  const source = candleAccepted ? candle?.source ?? 'PUBLIC CANDLES' : `${symbol} PUBLIC CANDLES UNAVAILABLE`
  const error = (history && !sameUnderlying(symbol, history.symbol) ? `Rejected ${history.symbol || 'unknown'} flow while ${symbol} is selected.` : null)
    ?? (chainResource.value && !sameUnderlying(symbol, chainResource.value.symbol) ? `Rejected ${chainResource.value.symbol || 'unknown'} option snapshot while ${symbol} is selected.` : null)
    ?? candleValidationError
    ?? (chainResource.error ? `${symbol} option chain is temporarily unavailable.` : null)
    ?? (historyResource.error ? `${symbol} observed flow is temporarily unavailable.` : null)
    ?? (candleResource.error ? `${symbol} public candles are temporarily unavailable.` : null)
  const loading = historyResource.loading || candleResource.loading || chainResource.loading
  const refreshing = historyResource.refreshing || candleResource.refreshing || chainResource.refreshing
  const points = useMemo(() => marketTideTimeline(buckets, candles), [buckets, candles])
  const records = chain?.records ?? []
  const volumeBalance = useMemo(() => marketTideChainBalance(records, 'volume'), [records])
  const oiBalance = useMemo(() => marketTideChainBalance(records, 'oi'), [records])
  const callVol = volumeBalance.call, putVol = volumeBalance.put, callOi = oiBalance.call, putOi = oiBalance.put
  const spot = chainSpotReference(records)
  const total = callVol != null && putVol != null ? callVol + putVol : null
  const callShare = total != null && total > 0 && callVol != null ? callVol / total * 100 : null
  const sentimentVolumeLabel = total === 0 ? 'factually zero underlying volume' : total == null ? 'partial volume basis' : 'underlying volume ratio'
  const annualizedSharpe = nullableNumber(chain?.analytics?.sharpe_annualized)
  const annualizedObservations = nullableNumber(chain?.analytics?.daily_observations)
  const flowState = marketTideStateLabel(history?.window?.complete ? 'READY' : history?.meta?.data_state, historyResource.loading, historyResource.refreshing, historyResource.error, Boolean(history))
  const chainState = marketTideStateLabel(chain?.meta?.data_state ?? chain?.sync_state, chainResource.loading, chainResource.refreshing, chainResource.error, Boolean(chain))
  const candleState = marketTideCandleState(candleResource.loading, candleResource.refreshing, candleResource.error ?? candleValidationError, candleAccepted, candle?.records?.length ?? 0)
  const chainMetricMissing = volumeBalance.missing + oiBalance.missing
  const chainMetricNote = chainMetricMissing > 0 ? `LIMITED CHAIN DATA · ${chainMetricMissing} FIELDS UNAVAILABLE` : null
  const emptyTimelineLabel = flowState.includes('UNAVAILABLE') ? 'FLOW DATA IS TEMPORARILY UNAVAILABLE' : flowState.includes('LIMITED') ? 'LIMITED FLOW DATA · NO PREMIUM SERIES AVAILABLE' : flowState === 'NO DATA' ? 'NO PUBLIC PRINTS AVAILABLE FOR THIS SELECTION' : 'UPDATING PUBLIC PRINTS.'
  const tideReadout = tideHover ?? points.at(-1) ?? null
  const tideTimestamp = tideReadout ? new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(tideReadout.time) : 'AWAITING DATA'
  const formatNullable = (value: number | null) => value == null ? '—' : compact(value)
  const formatMoneyNullable = (value: number | null) => value == null ? '—' : money(value)
  const toggleVenue = (venue: string) => {
    const next = selectedRawVenues.includes(venue) ? selectedRawVenues.filter((item) => item !== venue) : [...selectedRawVenues, venue]
    onRawVenuesChange(next.length ? next : [venue])
  }
  return <main className="market-tide-page">
    <header className="tide-heading"><div><h1>Market Tide</h1><p>Observed call / put premium through time, with the current public open-interest profile.</p></div><span>{chain?.scope ?? `${symbol} SNAPSHOT UNAVAILABLE`} · {source}</span></header>
    <UnderlyingContextBar value={symbol} options={underlyings} onChange={(next) => { setSymbol(next); onSymbolChange?.(next); setTideHover(null) }} ariaLabel="Market tide underlying" className="tide-ribbon"><span className="positive" title={volumeBalance.missing ? `${volumeBalance.missing} volume fields unavailable in the current option chain.` : 'Call volume uses volume_underlying only.'}>CALL VOL <b>{formatNullable(callVol)}</b></span><span className="negative" title={volumeBalance.missing ? `${volumeBalance.missing} volume fields unavailable in the current option chain.` : 'Put volume uses volume_underlying only.'}>PUT VOL <b>{formatNullable(putVol)}</b></span><span title={oiBalance.missing ? `${oiBalance.missing} open-interest fields unavailable in the current option chain.` : 'Call OI uses open_interest_underlying only.'}>CALL OI <b>{formatNullable(callOi)}</b></span><span title={oiBalance.missing ? `${oiBalance.missing} open-interest fields unavailable in the current option chain.` : 'Put OI uses open_interest_underlying only.'}>PUT OI <b>{formatNullable(putOi)}</b></span><em>{mode} · FLOW {flowState} · CHAIN {chainState} · CANDLES {candleState}</em></UnderlyingContextBar>
    {mode === 'RAW' && <section className="tide-source-bar" aria-label="Market Tide raw sources"><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></section>}
    {error && <p className="tide-error">{error}</p>}
    <section className="tide-grid"><article className="tide-panel tide-primary"><header><div><h2>Market Tide</h2><p>Net call and put premium against public {symbol} candles.</p></div><div className="tide-controls"><button type="button" onClick={() => void refresh()} disabled={loading}>{loading ? 'LOADING' : refreshing ? 'UPDATING' : 'REFRESH'}</button><button type="button" className={range === 1 ? 'is-active' : ''} onClick={() => setRange(1)}>1D</button><button type="button" className={range === 7 ? 'is-active' : ''} onClick={() => setRange(7)}>7D</button></div></header><div className="tide-live-readout"><time>{tideTimestamp}</time><div className="tide-live-metrics"><span className="tide-readout-spot"><i /><small>{symbol} SPOT</small><b>{tideReadout?.spot != null ? `$${Highcharts.numberFormat(tideReadout.spot, 2)}` : '—'}</b></span><span className="tide-readout-volume" title={tideReadout?.volume == null ? 'No measured print size is available for this interval.' : `${tideReadout.missing} cumulative fields unavailable.`}><small>CUM. SIZE</small><b>{formatNullable(tideReadout?.volume ?? null)}</b></span><span className="tide-readout-put" title={tideReadout?.put == null ? 'No measured put premium is available for this interval.' : `${tideReadout.missing} cumulative fields unavailable.`}><small>NPP</small><b>{formatMoneyNullable(tideReadout?.put ?? null)}</b></span><span className="tide-readout-call" title={tideReadout?.call == null ? 'No measured call premium is available for this interval.' : `${tideReadout.missing} cumulative fields unavailable.`}><small>NCP</small><b>{formatMoneyNullable(tideReadout?.call ?? null)}</b></span></div>{tideReadout?.missing ? <small className="tide-readout-note">LIMITED DATA · {tideReadout.missing} FIELDS UNAVAILABLE</small> : null}<aside><i className="spot" />SPOT<i className="put" />NET PUT<i className="call" />NET CALL</aside></div><TideTimelineVisx points={points} emptyLabel={emptyTimelineLabel} onHover={handleTideHover} /></article><article className="tide-panel tide-impact"><header><div><h2>Open Interest Impact</h2><p>Underlying-normalized current OI by strike; not a time series.</p></div><span>SPOT {spot == null ? '—' : `$${compact(spot)}`}</span></header>{spot == null ? <div className="tide-empty">NO CURRENT POSITIVE SPOT REFERENCE IS AVAILABLE.</div> : <ImpactChart key={[symbol, mode, mode === 'RAW' ? [...selectedRawVenues].sort().join(',') : ''].join('|')} records={records} spot={spot} />}<footer>{chainMetricNote ? `${chainMetricNote} · ` : ''}CALLS ← · → PUTS · CURRENT DATA</footer></article></section>
    <article className="tide-panel tide-sentiment"><header><div><h2>Market Sentiment</h2><p>Factual underlying-volume balance and an annualized public-data follow-up; not a trading signal.</p></div></header><section className="tide-sentiment-layout"><div className="tide-sentiment-gauge" style={{ background: callShare == null ? 'conic-gradient(from -32deg, rgba(158,164,184,.18), rgba(158,164,184,.08))' : `conic-gradient(from -32deg, #3af0aa 0 ${callShare}%, #ff5d7d ${callShare}% 100%)` }}><div><span>CALL / PUT</span><b>{callVol != null && putVol != null && putVol > 0 ? (callVol / putVol).toFixed(2) : '—'}</b><small>{sentimentVolumeLabel}</small></div></div><div className="tide-meters"><label><span>CALL VOLUME</span><i className={callShare == null ? 'call is-unavailable' : 'call'}>{callShare == null ? null : <u style={{ width: `${callShare}%` }} />}</i><b className="positive">{formatNullable(callVol)}</b></label><label><span>PUT VOLUME</span><i className={callShare == null ? 'put is-unavailable' : 'put'}>{callShare == null ? null : <u style={{ width: `${100 - callShare}%` }} />}</i><b className="negative">{formatNullable(putVol)}</b></label></div><aside className="tide-annualized"><span>SHARPE · ANNUALIZED</span><b className={annualizedSharpe != null ? annualizedSharpe >= 0 ? 'positive' : 'negative' : ''}>{annualizedSharpe != null ? annualizedSharpe.toFixed(2) : '—'}</b><small>{annualizedObservations != null ? `${annualizedObservations.toLocaleString('en-US')} DAILY OBSERVATIONS` : 'NOT AVAILABLE FOR THIS SELECTION'}</small></aside></section></article>
  </main>
}
