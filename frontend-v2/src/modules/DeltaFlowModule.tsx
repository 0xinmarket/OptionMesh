import { useUiState } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import Highcharts, { refreshHighcharts } from '../lib/highcharts'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { TerminalSelect } from '../components/TerminalSelect'
import { clientTimeZone, compact, terminalTime } from '../lib/format'
import { signalColors } from '../lib/palette'
import { api, type Candles, type DataMode, type DeltaFlowSnapshot } from '../lib/api'
import type { InstrumentCatalog } from '../lib/api'
import { UnderlyingContextBar, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { bindHighchartsAxisNavigation, bindHighchartsYAxisScaling } from '../lib/highchartsYAxisScale'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { deltaFlowRecovery, deltaFlowState } from '../lib/chainCellEvidence'
import { customerStateLabel } from '../lib/moduleStateEvidence'
import { finiteNumber } from '../lib/numeric'
import './delta-flow.css'

type FlowPoint = { time: number; call: number; put: number; callPremium: number | null; putPremium: number | null; net: number; spot: number | null; venues: string[]; eligiblePrints: number }

const flux = { linearGradient: { x1: 0, y1: 0, x2: 1, y2: 0 }, stops: [[0, '#0a2e86'], [.52, '#111184'], [1, '#5b3caf']] }
const optionFont = 'Futura PT, Futura, Century Gothic, Trebuchet MS, sans-serif'

function number(value: unknown) { return finiteNumber(value) }

function time(value: number) {
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value)).replace(',', '')
}

export function pointData(response: DeltaFlowSnapshot | null, candles: Candles | null, intervalMinutes: number): FlowPoint[] {
  const grouped = new Map<number, { call: number; put: number; callPremium: number | null; putPremium: number | null; spots: number[]; venues: Set<string>; eligiblePrints: number }>()
  for (const row of response?.rows ?? []) {
    const timestamp = Date.parse(row.bucket)
    if (!Number.isFinite(timestamp)) continue
    const signedDelta = number(row.signed_delta_usd)
    if (signedDelta == null) continue
    const premium = number(row.premium_usd)
    const current = grouped.get(timestamp) ?? { call: 0, put: 0, callPremium: null, putPremium: null, spots: [], venues: new Set<string>(), eligiblePrints: 0 }
    const call = String(row.option_type).toUpperCase().startsWith('C')
    if (call) {
      current.call += signedDelta
      if (premium != null) current.callPremium = (current.callPremium ?? 0) + premium
    } else {
      current.put += signedDelta
      if (premium != null) current.putPremium = (current.putPremium ?? 0) + premium
    }
    const spot = number(row.spot_price)
    if (spot != null) current.spots.push(spot)
    if (row.venue) current.venues.add(row.venue)
    for (const venue of row.venues ?? []) current.venues.add(venue)
    current.eligiblePrints += number(row.eligible_prints) ?? 0
    grouped.set(timestamp, current)
  }
  const closes = (candles?.records ?? []).map((candle) => ({ time: Date.parse(candle.timestamp), close: number(candle.close) })).filter((candle): candle is { time: number; close: number } => Number.isFinite(candle.time) && candle.close != null).sort((left, right) => left.time - right.time)
  const priorClose = (stamp: number) => {
    let left = 0
    let right = closes.length - 1
    let match: { time: number; close: number } | null = null
    while (left <= right) {
      const middle = Math.floor((left + right) / 2)
      if (closes[middle].time <= stamp) { match = closes[middle]; left = middle + 1 } else right = middle - 1
    }
    return match
  }
  const tolerance = Math.max(5, intervalMinutes * 2) * 60_000
  return [...grouped.entries()].sort(([left], [right]) => left - right).map(([stamp, row]) => {
    const sortedSpots = row.spots.sort((left, right) => left - right)
    const rowSpot = sortedSpots.length ? sortedSpots[Math.floor(sortedSpots.length / 2)] : null
    const candle = priorClose(stamp)
    const spot = candle && stamp - candle.time <= tolerance ? candle.close : rowSpot
    return { time: stamp, call: row.call, put: row.put, callPremium: row.callPremium, putPremium: row.putPremium, net: row.call + row.put, spot, venues: [...row.venues].sort(), eligiblePrints: row.eligiblePrints }
  })
}

export function spotSeries(points: FlowPoint[], candles: Candles | null): Array<[number, number]> {
  const latestFlow = points.at(-1)?.time ?? Infinity
  const candlePoints = (candles?.records ?? [])
    .map((candle) => [Date.parse(candle.timestamp), number(candle.close)] as const)
    .filter((point): point is readonly [number, number] => Number.isFinite(point[0]) && point[1] != null && point[0] <= latestFlow)
    .sort((left, right) => left[0] - right[0])
  if (candlePoints.length) return [...new Map(candlePoints.map((point) => [point[0], [point[0], point[1]] as [number, number]])).values()]
  return points.flatMap((point) => point.spot == null ? [] : [[point.time, point.spot]])
}

function tooltip(contents: string) { return `<div class="om-chart-tooltip">${contents}</div>` }

export function DeltaChart({ points, candles, symbol, intervalMinutes }: { points: FlowPoint[]; candles: Candles | null; symbol: string; intervalMinutes: number }) {
  const target = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Highcharts.Chart | null>(null)
  const options = useMemo<Highcharts.Options>(() => {
    const latestBucket = points.at(-1)?.time ?? 0
    const twelveHoursAgo = latestBucket - 12 * 60 * 60 * 1000
    const gapSize = Math.max(5, intervalMinutes * 2) * 60_000
    const priceData = spotSeries(points, candles)
    const pointByTime = new Map(points.map((point) => [point.time, point]))
    return {
      time: { timezone: clientTimeZone() },
      chart: { backgroundColor: 'transparent', animation: false, height: 820, spacing: [12, 62, 26, 60], style: { fontFamily: optionFont } },
      accessibility: { enabled: true }, credits: { enabled: false }, exporting: { enabled: false }, title: { text: undefined },
      legend: { enabled: true, align: 'right', verticalAlign: 'top', itemStyle: { color: '#b8bac2', fontFamily: optionFont, fontSize: '9px', fontWeight: '700' }, itemHoverStyle: { color: '#fff' }, symbolWidth: 12, symbolHeight: 2, symbolRadius: 0, itemDistance: 16, y: -3 },
      tooltip: { useHTML: true, shared: true, backgroundColor: 'transparent', borderWidth: 0, shadow: false, outside: false, formatter: function () {
        const rows = this.points ?? []
        const price = rows.find((item) => item.series.name === 'Underlying price')
        const net = rows.find((item) => item.series.name === 'Net delta flow')
        const call = rows.find((item) => item.series.name === 'Call delta')
        const put = rows.find((item) => item.series.name === 'Put delta')
        const callPremium = rows.find((item) => item.series.name === 'Call premium')
        const putPremium = rows.find((item) => item.series.name === 'Put premium')
        const stamp = Number(this.x)
        const point = pointByTime.get(stamp)
        return tooltip(`<span class="om-chart-tooltip__time">${time(stamp)}</span><span class="om-chart-tooltip__row"><i class="flux"></i><span>${symbol} spot</span><b>${price?.y == null ? '—' : `$${Highcharts.numberFormat(Number(price.y), 2)}`}</b></span><span class="om-chart-tooltip__row"><i class="call"></i><span>Net delta</span><b>${net?.y == null ? '—' : compact(Number(net.y))}</b></span><span class="om-chart-tooltip__row"><i class="call"></i><span>Call delta</span><b>${call?.y == null ? '—' : compact(Number(call.y))}</b></span><span class="om-chart-tooltip__row"><i class="put"></i><span>Put delta</span><b>${put?.y == null ? '—' : compact(Number(put.y))}</b></span><span class="om-chart-tooltip__row"><i class="flux"></i><span>Call premium</span><b>${callPremium?.y == null ? '—' : compact(Number(callPremium.y))}</b></span><span class="om-chart-tooltip__row"><i class="put"></i><span>Put premium</span><b>${putPremium?.y == null ? '—' : compact(Math.abs(Number(putPremium.y)))}</b></span><span class="om-chart-tooltip__row"><span>Sources</span><b>${point?.venues.length ? point.venues.map((venue) => venueLabel(venue)).join(' · ') : '—'}</b></span><span class="om-chart-tooltip__row"><span>Eligible prints</span><b>${point?.eligiblePrints.toLocaleString('en-US') ?? '—'}</b></span>`)
      } },
      xAxis: { type: 'datetime', ordinal: false, min: twelveHoursAgo, max: latestBucket, minRange: intervalMinutes * 12 * 60_000, lineColor: '#34363d', tickColor: '#34363d', crosshair: { color: 'rgba(183,190,227,.56)', width: 1, dashStyle: 'ShortDot' }, labels: { style: { color: '#90939d', fontFamily: optionFont, fontSize: '9px' }, format: '{value:%d %b %H:%M}' } },
      yAxis: [
        { top: '5%', height: '34%', opposite: true, gridLineColor: 'rgba(255,255,255,.08)', title: { text: 'SPOT', style: { color: '#9b9ea8', fontFamily: optionFont, fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#adb0ba', fontFamily: optionFont, fontSize: '9px' }, formatter: function () { return `$${Highcharts.numberFormat(Number(this.value), 0)}` } } },
        { top: '45%', height: '14%', offset: 0, opposite: true, gridLineColor: 'rgba(255,255,255,.075)', title: { text: 'NET DELTA USD', style: { color: '#9b9ea8', fontFamily: optionFont, fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#adb0ba', fontFamily: optionFont, fontSize: '9px' }, formatter: function () { return compact(Number(this.value)) } }, plotLines: [{ value: 0, color: 'rgba(210,215,230,.42)', width: 1, dashStyle: 'ShortDash' }] },
        { top: '65%', height: '13%', offset: 0, opposite: true, gridLineColor: 'rgba(255,255,255,.075)', title: { text: 'CALL / PUT DELTA USD', style: { color: '#9b9ea8', fontFamily: optionFont, fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#adb0ba', fontFamily: optionFont, fontSize: '9px' }, formatter: function () { return compact(Number(this.value)) } }, plotLines: [{ value: 0, color: 'rgba(210,215,230,.42)', width: 1, dashStyle: 'ShortDash' }] },
        { top: '84%', height: '12%', offset: 0, opposite: true, gridLineColor: 'rgba(255,255,255,.075)', title: { text: 'PREMIUM USD', style: { color: '#9b9ea8', fontFamily: optionFont, fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#adb0ba', fontFamily: optionFont, fontSize: '9px' }, formatter: function () { return compact(Number(this.value)) } }, plotLines: [{ value: 0, color: 'rgba(210,215,230,.42)', width: 1, dashStyle: 'ShortDash' }] },
      ],
      plotOptions: { series: { animation: false, marker: { enabled: false }, states: { hover: { lineWidthPlus: 0, halo: { size: 4, opacity: .14 } }, inactive: { opacity: 1 } } }, column: { pointPadding: .04, groupPadding: .02, borderWidth: 0, maxPointWidth: 24, minPointLength: 2 } },
      series: [
        { name: 'Underlying price', type: 'line', data: priceData, color: flux, lineWidth: 2.5, zIndex: 4, connectNulls: false, gapUnit: 'value', gapSize },
        { name: 'Net delta flow', type: 'column', yAxis: 1, data: points.map((point) => ({ x: point.time, y: point.net, color: point.net >= 0 ? signalColors.call : signalColors.put })), zIndex: 2 },
        { name: 'Call delta', type: 'column', yAxis: 2, stack: 'delta-components', data: points.map((point) => [point.time, point.call]), color: signalColors.call },
        { name: 'Put delta', type: 'column', yAxis: 2, stack: 'delta-components', data: points.map((point) => [point.time, point.put]), color: signalColors.put },
        { name: 'Call premium', type: 'column', yAxis: 3, stack: 'premium-components', data: points.map((point) => [point.time, point.callPremium]), color: '#6f95ff' },
        { name: 'Put premium', type: 'column', yAxis: 3, stack: 'premium-components', data: points.map((point) => [point.time, point.putPremium == null ? null : -point.putPremium]), color: '#c481d8' },
      ],
    }
  }, [candles, intervalMinutes, points, symbol])
  useEffect(() => {
    if (!target.current) return undefined
    const chart = Highcharts.chart(target.current, options)
    chartRef.current = chart
    const release = bindHighchartsAxisNavigation(chart, chart.xAxis)
    const unbindYAxisScale = bindHighchartsYAxisScaling(chart)
    return () => { unbindYAxisScale(); release(); chart.destroy(); chartRef.current = null }
  }, [symbol, intervalMinutes])
  useEffect(() => { if (chartRef.current) refreshHighcharts(chartRef.current, options) }, [options])
  return <div className="delta-flow-chart" ref={target} aria-label="Observed signed delta flow chart" />
}

function DeltaSelect({ label, value, values, onChange }: { label: string; value: number; values: Array<{ value: number; label: string }>; onChange: (value: number) => void }) {
  return <TerminalSelect className="delta-select" label={label} ariaLabel={label.toLowerCase()} value={value} options={values} onChange={onChange} />
}

export function toggleDeltaFlowSource(rawVenues: string[], availableVenues: string[], venue: string) {
  const selected = rawVenues.length ? rawVenues : availableVenues
  const next = selected.includes(venue) ? selected.filter((item) => item !== venue) : [...selected, venue]
  return next.length === availableVenues.length ? [] : next.length ? next : [venue]
}

export function DeltaFlowModule({ mode, sessionId, rawVenues, availableVenues, onRawVenuesChange, catalog, initialSymbol, onSymbolChange }: { mode: DataMode; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; catalog?: InstrumentCatalog | null; initialSymbol?: string; onSymbolChange?: (symbol: string) => void }) {
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? '') || 'BTC')
  const appliedInitialSymbol = useRef(initialSymbol)
  const [days, setDays] = useUiState('days', 7)
  const [interval, setInterval] = useUiState('interval', 5)
  const [snapshot, setSnapshot] = useState<DeltaFlowSnapshot | null>(null)
  const [candles, setCandles] = useState<Candles | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [candleError, setCandleError] = useState(false)
  const refreshRequest = useRef(0)
  const refreshAbort = useRef<AbortController | null>(null)
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const refresh = useCallback(async () => {
    refreshAbort.current?.abort()
    const controller = new AbortController()
    refreshAbort.current = controller
    const requestId = ++refreshRequest.current
    setError(null)
    setCandleError(false)
    const candleInterval = interval <= 1 ? '1m' : interval <= 5 ? '5m' : '15m'
    const deltaRequest = api.deltaFlow(symbol, sessionId, days, interval, mode, mode === 'RAW' ? selectedRawVenues : undefined, controller.signal).then((nextSnapshot) => {
      if (requestId === refreshRequest.current) {
        setSnapshot(nextSnapshot)
        setLoading(false)
      }
      return nextSnapshot
    })
    const candleRequest = api.candles(symbol, candleInterval, 2_000, controller.signal).then((nextCandles) => {
      if (requestId === refreshRequest.current) setCandles(nextCandles)
      return nextCandles
    })
    const [deltaResult, candleResult] = await Promise.allSettled([deltaRequest, candleRequest])
    if (requestId !== refreshRequest.current) return
    if (deltaResult.status === 'rejected') {
      const reason = deltaResult.reason
      if (!(reason instanceof DOMException && reason.name === 'AbortError')) setError(reason instanceof Error ? reason.message : 'DELTA FLOW UNAVAILABLE.')
    }
    if (candleResult.status === 'rejected') setCandleError(true)
    setLoading(false)
  }, [days, interval, mode, selectedRawVenues, sessionId, symbol])
  useMarketUpdateRefresh(refresh, 1_000)
  useEffect(() => { setLoading(true); void refresh(); return () => refreshAbort.current?.abort() }, [refresh])
  useEffect(() => () => refreshAbort.current?.abort(), [])
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) { setSnapshot(null); setCandles(null); setLoading(true); setSymbol(next) }
  }, [initialSymbol, symbol])
  const selectSymbol = useCallback((value: string) => {
    const next = normalizeUnderlying(value) || 'BTC'
    if (next === symbol) return
    setSnapshot(null)
    setCandles(null)
    setLoading(true)
    setSymbol(next)
    onSymbolChange?.(next)
  }, [onSymbolChange, symbol])
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [symbol, snapshot?.symbol ?? '']), [catalog, snapshot?.symbol, symbol])
  const points = useMemo(() => pointData(snapshot, candles, interval), [candles, interval, snapshot])
  const net = points.reduce((total, point) => total + point.net, 0)
  const positive = points.filter((point) => point.net > 0).length
  const observed = snapshot?.coverage?.coverage_ratio
  const displayedUpdate = snapshot?.meta?.generated_at ?? snapshot?.published_at ?? snapshot?.updated_at
  const updated = displayedUpdate ? terminalTime(displayedUpdate) : 'WAITING'
  const stateLabel = deltaFlowState(snapshot, loading)
  const recovery = deltaFlowRecovery(snapshot, loading, symbol, error)
  const requestedSources = snapshot?.coverage?.requested_venues?.length ?? (mode === 'RAW' ? selectedRawVenues.length : availableVenues.length)
  const contributorSources = snapshot?.coverage?.contributor_venues?.length ?? snapshot?.venues.length ?? 0
  const showStatePanel = loading || Boolean(error) || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED', 'PARTIAL'].includes(stateLabel) || !points.length
  return <main className="delta-flow-page">
    <header className="delta-flow-heading"><div><h1>Delta Flow</h1><p>Observed option prints adjusted by causal delta, contract multiplier and spot price.</p></div><span title={snapshot?.updated_at ? `Last observed option print ${terminalTime(snapshot.updated_at)}` : undefined}>{mode} · {contributorSources}/{requestedSources} SOURCES CONTRIBUTING · {customerStateLabel(loading ? 'SYNCHRONIZING' : stateLabel)} · UPDATED {updated}</span></header>
    <UnderlyingContextBar value={symbol} options={underlyings} onChange={selectSymbol} ariaLabel="Delta flow underlying" className="delta-flow-ribbon"><span className="delta-flow-ribbon-metric"><small>RANGE</small><b>{days}D</b></span><span className="delta-flow-ribbon-metric"><small>BUCKET</small><b>{interval} MIN</b></span><span className="delta-flow-ribbon-metric"><small>OBSERVED BUCKETS</small><b>{points.length.toLocaleString('en-US')}</b></span><span className="delta-flow-ribbon-metric"><small>OBSERVED</small><b>{observed == null ? '—' : `${(observed * 100).toFixed(1)}%`}</b></span><span className={`delta-flow-ribbon-metric ${net >= 0 ? 'is-positive' : 'is-negative'}`}><small>NET DELTA</small><b>{compact(net)}</b></span><span className="delta-flow-ribbon-metric"><small>POSITIVE FLOW</small><b>{points.length ? `${Math.round(positive / points.length * 100)}%` : '—'}</b></span><button type="button" className="delta-flow-ribbon-refresh" onClick={(event) => { event.stopPropagation(); void refresh() }} disabled={loading}>{loading ? 'LOADING' : 'REFRESH'}</button></UnderlyingContextBar>
    {mode === 'RAW' && <section className="delta-flow-source-bar" aria-label="Delta Flow raw sources"><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills" role="group" aria-label="Delta Flow raw source selection">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => onRawVenuesChange(toggleDeltaFlowSource(rawVenues, availableVenues, venue))}>{venueLabel(venue)}</button>)}</div></section>}
    <section className="delta-flow-controls">
      <DeltaSelect label="TIME RANGE" value={days} values={[1, 3, 7, 14, 30].map((value) => ({ value, label: `${value} day${value > 1 ? 's' : ''}` }))} onChange={setDays}/>
      <DeltaSelect label="INTERVAL" value={interval} values={[1, 5, 10, 15, 30, 60].map((value) => ({ value, label: `${value} min` }))} onChange={setInterval}/>
      <span className="delta-flow-scope">{snapshot?.scope ?? 'PUBLIC PRINTS'} · WHEEL ZOOM · DRAG TO PAN</span>
    </section>
    {candleError && <p className="delta-flow-error" role="status">Spot history is temporarily unavailable; retained print spot is shown.</p>}
    {showStatePanel && <section className="delta-flow-state" aria-live="polite"><div><b>{recovery.heading}</b><span>{recovery.body}</span></div><button type="button" onClick={(event) => { event.stopPropagation(); void refresh() }} disabled={loading}>{loading ? 'LOADING' : recovery.action}</button></section>}
    <article className="delta-flow-workspace"><header><div><h2>{symbol} observed price and signed delta flow</h2><p>Spot, delta notional and option premium use separate scales; gaps indicate unavailable observations.</p></div><span>{points.length ? time(points.at(-1)!.time) : 'AWAITING PRINTS'}</span></header>{points.length ? <DeltaChart key={[symbol, mode, days, interval, mode === 'RAW' ? [...selectedRawVenues].sort().join(',') : ''].join('|')} points={points} candles={candles} symbol={symbol} intervalMinutes={interval} /> : <div className="delta-flow-empty">{loading ? `LOADING ${symbol} OPTION FLOW…` : 'NO OPTION FLOW WITH THE REQUIRED MARKET DATA IS AVAILABLE FOR THIS RANGE.'}</div>}</article>
  </main>
}
