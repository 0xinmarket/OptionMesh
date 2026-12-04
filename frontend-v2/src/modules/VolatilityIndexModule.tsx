import { useUiState } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { ResourceWaitNotice } from '../components/ResourceWaitNotice'
import { TerminalSelect } from '../components/TerminalSelect'
import Highcharts from '../lib/highcharts'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { UnderlyingSelect, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { type DataMode, type VolatilityIndexResponse } from '../lib/api'
import { catalogResource, volatilityIndexResource } from '../lib/marketResources'
import { signalColors } from '../lib/palette'
import { bindHighchartsAxisNavigation, bindHighchartsYAxisScaling, resetHighchartsAxes } from '../lib/highchartsYAxisScale'
import { preloadResource, useTerminalResource } from '../lib/terminalStore'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { independentVolatilitySeries, indexValue, realizedValue, volatilityHistory, volatilityHistoryDisplay, volatilityHourlyCoverage, volatilityIndexState, volatilitySeries } from '../lib/volatilityIndexValues'
import { customerReason, customerStateLabel, moduleCoverageLine, moduleDataState, moduleMissingExplanation, moduleStateRecovery } from '../lib/moduleStateEvidence'
import './volatility-index.css'

const viewPublications = ['volatility-index']

type Props = { sessionId: string; mode: DataMode; rawVenues: string[]; availableVenues?: string[]; onRawVenuesChange?: (venues: string[]) => void; initialSymbol?: string; onSymbolChange?: (symbol: string) => void }
type Range = 1 | 7 | 30 | 90 | 0

const flux: Highcharts.GradientColorObject = { linearGradient: { x1: 0, y1: 0, x2: 1, y2: 0 }, stops: [[0, '#7657ff'], [.48, '#4f5dff'], [1, '#2168ff']] }
const finite = (value: unknown) => value == null || value === '' || !Number.isFinite(Number(value)) ? null : Number(value)
const number = (value: unknown, digits = 2) => finite(value) == null ? '—' : new Intl.NumberFormat('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(value))
const date = (value: string | null | undefined) => value ? new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Europe/Paris' }).format(new Date(value)) : '—'
const utcDate = (value: string | null | undefined) => value ? new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' }).format(new Date(value)) : '—'
const clock = (value: string | null | undefined) => value ? new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'Europe/Paris' }).format(new Date(value)) : '—'
const age = (seconds: number | null) => seconds == null ? '—' : seconds < 60 ? `${Math.round(seconds)}s` : seconds < 3600 ? `${Math.round(seconds / 60)}m` : `${(seconds / 3600).toFixed(1)}h`
const tone = (value: unknown) => { const next = finite(value); return next == null ? 'is-unavailable' : next >= 0 ? 'is-positive' : 'is-negative' }
const signed = (value: unknown, suffix = '') => finite(value) == null ? '—' : `${Number(value) >= 0 ? '+' : ''}${number(value)}${suffix}`
const stateClass = (value: string) => value.toLowerCase().replace(/[^a-z0-9]+/g, '-')
const warningLabel = (warning: string) => warning.startsWith('SPOT_CANDLES_')
  ? 'Realized-volatility price history is still building.'
  : customerReason(warning)


function tooltip(contents: string) { return `<div class="om-chart-tooltip">${contents}</div>` }

export function HistoryChart({ data, range, now = Date.now(), sampling = '5m' }: { data: VolatilityIndexResponse; range: Range; now?: number; sampling?: '5m' | 'daily' }) {
  const container = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Highcharts.Chart | null>(null)
  const previousRange = useRef(range)
  const previousEnd = useRef(now)
  const end = now
  const points = useMemo(() => volatilityHistory(data, range || 365, end).filter((p) => p.time <= end), [data.history, range, end])
  const independent = useMemo(() => independentVolatilitySeries(data, range, end, sampling), [data, range, end, sampling])
  const hasPoints = independent ? Boolean(independent.rv.length || independent.vi.length) : points.length > 0
  useEffect(() => {
    if (!container.current || !hasPoints) return
    const chart = Highcharts.stockChart(container.current, {
      time: { timezone: 'Europe/Paris' },
      chart: { backgroundColor: 'transparent', animation: false, height: 438, margin: [18, 62, 34, 58], spacing: [0, 0, 0, 0], panning: { enabled: false }, zooming: { mouseWheel: { enabled: false } }, style: { fontFamily: 'Futura, Futura PT, sans-serif' } },
      accessibility: { enabled: true }, credits: { enabled: false }, exporting: { enabled: false }, title: { text: undefined }, rangeSelector: { enabled: false }, navigator: { enabled: false }, scrollbar: { enabled: false },
      legend: { enabled: true, align: 'right', verticalAlign: 'top', y: -9, symbolWidth: 18, symbolHeight: 2, itemDistance: 14, itemStyle: { color: '#c7cad2', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' }, itemHoverStyle: { color: '#fff' } },
      tooltip: { useHTML: true, shared: true, split: false, outside: false, backgroundColor: 'transparent', borderWidth: 0, shadow: false, formatter: function () {
        // Anchor to the curve under the pointer, not the denser RV clock.
        // The other rows still require exactly the same observation time.
        const rvLabel = `RV${data.target_days}`
        const byName = (name: string) => this.series.chart.series.find((series) => series.visible && series.name === name)?.points.find((point) => point.x === this.x && point.y != null)
        const vi = byName(data.index_name), rv = byName(rvLabel), drift = byName('Drift')
        const observed = new Date(Number(this.x)).toISOString()
        return tooltip(`<span class="om-chart-tooltip__time" title="${utcDate(observed)} UTC">${date(observed)} Europe/Paris</span><span class="om-chart-tooltip__row"><i class="flux"></i><span>${data.index_name}</span><b>${vi?.y == null ? '—' : Highcharts.numberFormat(Number(vi.y), 2)}</b></span><span class="om-chart-tooltip__row"><i class="call"></i><span>${rvLabel}</span><b>${rv?.y == null ? '—' : Highcharts.numberFormat(Number(rv.y), 2)}</b></span><span class="om-chart-tooltip__row"><i class="${Number(drift?.y ?? 0) >= 0 ? 'call' : 'put'}"></i><span>Drift</span><b>${drift?.y == null ? '—' : `${Number(drift.y) >= 0 ? '+' : ''}${Highcharts.numberFormat(Number(drift.y), 2)} pts`}</b></span>`)
      } },
      xAxis: { type: 'datetime', ordinal: false, min: end - (range || 365) * 86400000, max: end, crosshair: { color: 'rgba(211,218,241,.58)', width: 1, dashStyle: 'ShortDot' }, lineColor: '#34363d', tickColor: '#34363d', labels: { style: { color: '#a8abb5', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' } } },
      yAxis: [
        { crosshair: { color: 'rgba(211,218,241,.58)', width: 1, dashStyle: 'ShortDot' }, top: '0%', height: '66%', offset: 0, opposite: false, gridLineColor: 'rgba(255,255,255,.08)', title: { text: 'VOLATILITY', style: { color: '#92959f', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#b9bdc7', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return `${Highcharts.numberFormat(Number(this.value), 0)}` } } },
        { crosshair: { color: 'rgba(211,218,241,.58)', width: 1, dashStyle: 'ShortDot' }, top: '78%', height: '18%', offset: 0, opposite: false, gridLineColor: 'rgba(255,255,255,.07)', plotLines: [{ value: 0, color: 'rgba(210,216,235,.5)', width: 1, dashStyle: 'ShortDot' }], title: { text: 'DRIFT', style: { color: '#92959f', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } }, labels: { style: { color: '#b9bdc7', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return `${Number(this.value) >= 0 ? '+' : ''}${Highcharts.numberFormat(Number(this.value), 0)}` } } },
      ],
      plotOptions: { series: { animation: false, stickyTracking: true, findNearestPointBy: 'x', dataGrouping: { enabled: false }, marker: { enabled: true, radius: 2, states: { hover: { enabled: true, radius: 3 } } }, states: { inactive: { opacity: 1 }, hover: { lineWidthPlus: 0, halo: { size: 3, opacity: .12 } } } }, area: { threshold: 0, fillOpacity: .24 } },
      series: [
        { type: 'line', name: data.index_name, data: [], color: flux, lineWidth: 2.2, connectNulls: false, zIndex: 4 },
        { type: 'line', name: `RV${data.target_days}`, data: [], color: signalColors.call, marker: { enabled: false }, lineWidth: 1.75, connectNulls: false, zIndex: 3 },
        { type: 'area', name: 'Drift', yAxis: 1, data: [], color: signalColors.call, negativeColor: signalColors.put, fillColor: 'rgba(53,230,163,.2)', negativeFillColor: 'rgba(255,85,116,.2)', lineWidth: 1.25, threshold: 0, connectNulls: false },
      ],
    })
    // Direct curve hits beat the dense RV clock; elsewhere keep time-column hover.
    const nearestPoint = chart.pointer.findNearestKDPoint
    chart.pointer.findNearestKDPoint = function (series, shared, event) {
      // A hover marker can cover adjacent observations; prefer the nearest indexed point.
      const marker = (event.target as Element | null)?.classList?.contains('highcharts-point')
      let closest: Highcharts.Point | undefined, closestDistance = 10
      for (const candidate of series) {
        const point = candidate.searchPoint(event, true) ?? (marker ? candidate.points.find(point => point.graphic?.element === event.target) : undefined)
        if (point?.y == null) continue
        const distance = Math.hypot(candidate.xAxis.toPixels(point.x) - event.chartX, candidate.yAxis.toPixels(point.y) - event.chartY)
        if (distance <= closestDistance) { closest = point; closestDistance = distance }
      }
      return closest ?? nearestPoint.call(this, series, shared, event)
    }
    chartRef.current = chart
    // Page scrolling must not silently stretch the volatility scale.
    // Vertical scaling remains available by dragging the axis itself.
    const unbindAxisNavigation = bindHighchartsAxisNavigation(chart, chart.xAxis)
    const unbindYAxisScale = bindHighchartsYAxisScaling(chart, chart.yAxis, false)
    return () => { chartRef.current = null; unbindAxisNavigation(); unbindYAxisScale(); chart.destroy() }
  }, [data.index_name, data.target_days, hasPoints])
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    chart.series[0].setData(independent?.vi ?? volatilitySeries(points, indexValue), false, false)
    chart.series[1].setData(independent?.rv ?? volatilitySeries(points, realizedValue), false, false)
    chart.series[2].setData(independent?.drift ?? volatilitySeries(points, (point) => finite(point.drift_vol_points)), false, false)
    const followsLatest = Math.abs((chart.xAxis[0].getExtremes?.().max ?? previousEnd.current) - previousEnd.current) < 1000
    if (previousRange.current !== range || followsLatest) {
      chart.xAxis[0].setExtremes(end - (range || 365) * 86400000, end, false, false)
    }
    previousEnd.current = end
    if (previousRange.current !== range) {
      chart.yAxis.forEach((axis) => axis.setExtremes(undefined, undefined, false, false))
      previousRange.current = range
    }
    chart.redraw(false)
  }, [points, independent, data.index_name, data.target_days, range, end])
  if (!hasPoints) return <div className="vi-history-empty">{data.historical?.replay_state === 'UNAVAILABLE' ? 'No historical observations are available for this scope. See the explanation below.' : data.history_scope === 'okx_reconstructed' ? 'No published OKX archive observations in this period. Archives normally arrive about three days later; choose a longer range.' : 'Historical observations will appear after factual index snapshots have been retained.'}</div>
  return <>{independent && <p className="vi-history-resolution">RV{data.target_days} / Drift: {independent.sampling === 'daily' ? 'daily closing prices (historical fallback)' : 'five-minute closing prices'} · missing VIB observations remain gaps.</p>}<div className="vi-history-chart-wrap"><button type="button" className="vi-chart-reset" onClick={() => resetHighchartsAxes(chartRef.current)} aria-label="Reset volatility history zoom">RESET ZOOM</button><div ref={container} className="vi-history-chart" aria-label={`${data.index_name}, realized volatility, and drift history`} /></div></>
}

export function VolatilityIndexModule({ sessionId, mode, rawVenues, availableVenues = [], onRawVenuesChange, initialSymbol, onSymbolChange }: Props) {
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? '') || 'BTC')
  const appliedInitialSymbol = useRef(initialSymbol)
  const [targetDays, setTargetDays] = useUiState('targetDays', 30)
  const [range, setRange] = useUiState<Range>('range', 1)
  const [historyScope, setHistoryScope] = useUiState<'recorded' | 'okx_reconstructed'>('historyScope', 'recorded', `volatility-index-history:${symbol}`)
  const [sampling, setSampling] = useUiState<'5m' | 'daily'>('sampling', '5m')
  const catalog = useTerminalResource(useMemo(() => catalogResource(sessionId), [sessionId]))
  const descriptor = useMemo(() => volatilityIndexResource(mode, sessionId, rawVenues, symbol, targetDays, historyScope, range || 365), [mode, rawVenues, sessionId, symbol, targetDays, historyScope, range])
  const resource = useTerminalResource(descriptor)

  const catalogSymbols = useMemo(() => underlyingsFromCatalog(catalog.value), [catalog.value])
  const symbols = catalogSymbols.length ? catalogSymbols : [symbol || 'BTC']
  const catalogState: 'loading' | 'ready' | 'fallback' = catalog.loading ? 'loading' : catalogSymbols.length ? 'ready' : 'fallback'

  useEffect(() => {
    if (catalog.loading) return
    const next = symbols.includes(symbol) ? symbol : symbols[0]
    if (next === symbol) return
    setSymbol(next)
    onSymbolChange?.(next)
  }, [catalog.loading, onSymbolChange, symbol, symbols])
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) setSymbol(next)
  }, [initialSymbol, symbol])

  const load = useCallback(() => resource.refresh().catch(() => undefined), [resource.refresh])
  const refreshVisible = useCallback(() => document.visibilityState === 'visible' ? load() : undefined, [load])
  // Quote callbacks rebuild this view autonomously; trade events must not consume its refresh slot.
  useMarketUpdateRefresh(refreshVisible, 5_000, undefined, 60_000, viewPublications, true)

  const data = resource.value
  const displayed = data ? volatilityHistoryDisplay(data, sampling) : null
  const loading = resource.loading
  const error = resource.error
  const validHistory = displayed ? volatilityHistory(displayed).filter((row) => indexValue(row) != null) : []
  const latest = validHistory.at(-1)
  const cutoff = latest?.timestamp ? Date.parse(latest.timestamp) - 86_400_000 : Number.NaN
  const prior = [...validHistory].reverse().find((row) => row.time <= cutoff && row.time >= cutoff - (historyScope === 'recorded' ? 30 : 60) * 60_000)
  const latestValue = indexValue(latest)
  const priorValue = indexValue(prior)
  const change24h = latestValue != null && priorValue != null ? latestValue - priorValue : null
  const current = displayed?.current
  const normalizedState = moduleDataState(data, loading)
  const [now, setNow] = useState(Date.now)
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 15_000); return () => window.clearInterval(timer) }, [])
  const state = volatilityIndexState(data, loading || resource.refreshing, error, now)
  const marketStateLabel = state === 'LAST AVAILABLE' ? `LAST AVAILABLE · ${clock(data?.timestamp)}` : state
  const stateLabel = historyScope === 'okx_reconstructed' ? `CURRENT MARKET · ${marketStateLabel}` : marketStateLabel
  const indexMissing = Boolean(data && indexValue(data.current) == null)
  const recovery = indexMissing && !loading && !data?.updating && !error
    ? { heading: `${symbol} volatility index unavailable`, body: moduleMissingExplanation(data, 'Volatility index'), action: 'Refresh volatility index' }
    : moduleStateRecovery(data, loading || Boolean(data?.updating), `${symbol} volatility index`, error)
  const showStatePanel = !data || indexMissing
  const coverageLine = moduleCoverageLine(data, 'volatility index snapshot unavailable')
  const historyCount = data?.historical?.coverage.vi?.rows ?? data?.history.length ?? 0
  const term = (value: VolatilityIndexResponse['consolidated']['near_term']) => value ? `${value.expiry} · ${number(value.dte, 1)} DTE · ${value.strike_count} STRIKES` : 'UNAVAILABLE'

  return <main className="vi-page"><ResourceWaitNotice waiting={resource.waitExceeded} />
    <header className="vi-page-head"><div><h1>Volatility Index</h1><p>Model-free expected volatility from available public crypto option data.</p></div><span title={data ? `${utcDate(data.timestamp)} UTC` : undefined}>{data ? `${data.index_name} · ${date(data.timestamp)} Europe/Paris` : 'LOADING INDEX'}</span></header>
    <section className="vi-market-ribbon"><strong><i className="vi-dot" />{symbol} OPTIONS</strong><span>INDEX <b>{data?.index_name ?? `VI${targetDays}`}</b></span><span>HORIZON <b>{targetDays}D</b></span><span>SELECTED <b>{data?.meta?.index_coverage.requested_venues.length ?? data?.selected_venues?.length ?? 0}</b></span><span>CONTRIBUTING <b>{data?.meta?.index_coverage.contributing_venues.length ?? data?.consolidated.venues.length ?? 0}</b></span><span className={`vi-state is-${stateClass(state)}`} aria-live="polite">{stateLabel}</span><button type="button" onClick={() => void load()} disabled={loading}>{loading ? 'LOADING' : 'REFRESH'}</button></section>
    <section className="vi-controls" aria-label="Volatility index controls">
      <UnderlyingSelect label="TICKER" value={symbol} options={symbols} onChange={(value) => { setSymbol(value); onSymbolChange?.(value) }} onPreview={(value) => { void preloadResource(volatilityIndexResource(mode, sessionId, rawVenues, value, targetDays, historyScope), { priority: 'interaction' }).promise.catch(() => undefined) }} />
      <TerminalSelect className="vi-select" label="TARGET HORIZON" value={targetDays} options={[{ value: 14, label: '14 days' }, { value: 30, label: '30 days' }, { value: 60, label: '60 days' }]} onChange={setTargetDays} />
      <TerminalSelect<typeof historyScope> className="vi-select" label="HISTORY" value={historyScope} options={[{ value: 'recorded', label: 'Multivenue observations' }, { value: 'okx_reconstructed', label: 'Reconstructed OKX history' }]} onChange={(value) => { setHistoryScope(value); setSampling('5m') }} />
      <TerminalSelect<typeof sampling> className="vi-select" label="RV SAMPLING" value={sampling} disabled={historyScope === 'okx_reconstructed'} options={[{ value: '5m', label: 'Five-minute closes' }, { value: 'daily', label: 'Daily closes · explicit fallback' }]} onChange={setSampling} />
      <span className="vi-control-note">{catalogState === 'loading' ? 'DISCOVERING PUBLIC OPTION UNDERLYINGS' : catalogState === 'fallback' ? 'CATALOG UNAVAILABLE · RETAINING LAST VALID UNDERLYING' : `${symbols.length} DISCOVERED UNDERLYINGS`} · TWO-TERM VARIANCE INTERPOLATION</span>
    </section>
    {mode === 'RAW' && onRawVenuesChange && <div className="gex-venue-pills" role="group" aria-label="RAW sources"><span className="source-label">RAW SOURCES</span>{availableVenues.map((venue) => <button type="button" key={venue} aria-pressed={rawVenues.includes(venue)} className={rawVenues.includes(venue) ? 'selected' : ''} onClick={() => { const selected = rawVenues.includes(venue) ? rawVenues.filter((value) => value !== venue) : [...rawVenues, venue]; if (selected.length) onRawVenuesChange(selected) }}>{venueLabel(venue)}</button>)}</div>}
    {showStatePanel && <section className="vi-state-panel" aria-live="polite"><div><b>{recovery.heading}</b><span>{recovery.body}</span></div><button type="button" onClick={() => void load()} disabled={loading}>{loading ? 'LOADING' : recovery.action}</button></section>}
    {!data && loading ? <div className="vi-loading"><i />LOADING VOLATILITY DATA</div> : !data ? <div className="vi-empty">{recovery.heading.toUpperCase()}</div> : <>
      <section className="vi-overview">
        <article className="vi-history-panel">
          <header><div><span className="vi-kicker">INDEX HISTORY · {historyScope === 'okx_reconstructed' ? 'OKX RECONSTRUCTED · HOURLY' : historyCount < 2 ? `BUILDING HISTORY · ${historyCount} OBSERVATIONS` : 'MULTIVENUE OBSERVATIONS'}</span><div className="vi-value-row"><strong>{number(indexValue(current))}</strong><span className={tone(change24h)} title={change24h == null ? 'No comparable observation around 24 hours ago.' : undefined}>24H {signed(change24h)}</span></div><p>{displayed?.display_name} · last observation {date(displayed?.timestamp)} Europe/Paris. Gaps are not interpolated.</p></div><div className="vi-range" aria-label="History range">{([1, 7, 30, 90, 0] as Range[]).map((value) => <button type="button" key={value} aria-pressed={range === value} className={range === value ? 'is-active' : ''} onClick={() => setRange(value)}>{value === 0 ? 'ALL' : `${value}D`}</button>)}</div></header>
          <div className="vi-metrics"><span title={realizedValue(current) == null ? moduleMissingExplanation(data, `RV${data.target_days}`) : undefined}>RV{data.target_days} <b>{number(realizedValue(current))}</b></span><span title={current?.drift_vol_points == null ? moduleMissingExplanation(data, 'Drift') : undefined}>DRIFT <b className={tone(current?.drift_vol_points)}>{signed(current?.drift_vol_points, ' PTS')}</b></span><span title={current?.variance_risk_premium == null ? moduleMissingExplanation(data, 'Variance risk premium') : undefined}>VRP <b className={tone(current?.variance_risk_premium)}>{signed(current?.variance_risk_premium)}</b></span><span>OBSERVATION AGE <b>{age(Number.isFinite(Date.parse(displayed?.timestamp ?? '')) ? Math.max(0, (now - Date.parse(displayed!.timestamp)) / 1000) : null)}</b></span></div>
          <HistoryChart data={displayed!} range={range} now={now} sampling={sampling} />
          {historyScope === 'okx_reconstructed' && <p className="vi-history-resolution">Hourly OKX bid/ask reconstruction; RV30 uses Bybit five-minute closes. Separate from multivenue observations. Archives usually arrive three days later; the period still ends today.</p>}
          {historyScope === 'okx_reconstructed' && data.historical?.progress && <p className="vi-history-resolution" role="status">{({ IMPORTING: 'Import running', PAUSED: 'Import paused', COMPLETE: 'Import complete', PARTIAL: 'Import incomplete', DIAGNOSTIC_REQUIRED: 'Coverage below target — extension paused' } as Record<string, string>)[data.historical.progress.state ?? ''] ?? 'Import'}: {data.historical.progress.processed_days ?? 0}/{data.historical.progress.requested_days ?? 0} days · {data.historical.progress.vi_points ?? 0} VIB points · {data.historical.progress.drift_points ?? 0} Drift points · {((data.historical.progress.bytes_transferred ?? 0) / 1048576).toFixed(1)} MiB transferred. {Object.values(data.historical.progress.errors ?? {}).join(' · ')}</p>}
          {data.historical && <details className="vi-history-coverage"><summary>Coverage of the selected period, including unpublished days</summary>{volatilityHourlyCoverage(data, range, now, sampling).map((item) => <p key={item.key}>{item.key.toUpperCase()}: {item.available}/{item.expected} {item.unit} with an observation ({(100 * item.available / item.expected).toFixed(1)}%).</p>)}</details>}
          {data.historical?.limitation && <p role="status" className="vi-history-resolution">{data.historical.limitation}</p>}
          {Object.keys(data.historical?.gap_reasons ?? {}).length > 0 && <details className="vi-history-coverage"><summary>Reasons for unavailable hourly checkpoints</summary>{Object.entries(data.historical!.gap_reasons!).map(([reason, count]) => <p key={reason}>{reason}: {count}</p>)}</details>}
          {data.historical && <details className="vi-history-coverage"><summary>Series history coverage</summary>{(['vi', 'rv', 'rv_daily', 'drift', 'drift_daily'] as const).map((key) => { const coverage = data.historical!.coverage[key]; return <p key={key}>{({ vi: data.index_name, rv: `RV${targetDays} · 5m`, rv_daily: `RV${targetDays} · daily`, drift: 'Drift · 5m', drift_daily: 'Drift · daily' })[key]}: {coverage?.rows ?? 0} observations · {date(coverage?.from)} — {date(coverage?.to)}</p> })}<p>Five-minute price history: {data.historical.price_rows.toLocaleString()} / {data.historical.price_rows_required.toLocaleString()} required observations. {data.historical.replay_state === 'BUILDING' ? 'Checking retained option quotes.' : 'Retained option quotes checked; unrecoverable periods remain unavailable.'}</p></details>}
        </article>
        <aside className="vi-coverage">
          <header><span>CURRENT MARKET · MULTIVENUE</span><strong>{normalizedState === 'PARTIAL' ? 'LIMITED COVERAGE' : indexMissing ? 'NO DATA' : 'AVAILABLE'}</strong></header>
          <dl><div><dt>Contributing sources</dt><dd>{(data.meta?.index_coverage.contributing_venues ?? data.consolidated.venues).map(venueLabel).join(' · ') || '—'}</dd></div><div><dt>Unavailable sources</dt><dd>{Object.keys(data.meta?.index_coverage.unavailable_by_venue ?? {}).map(venueLabel).join(' · ') || 'NONE'}</dd></div><div><dt>Near term</dt><dd title={!data.consolidated.near_term ? moduleMissingExplanation(data, 'Near term') : undefined}>{term(data.consolidated.near_term)}</dd></div><div><dt>Next term</dt><dd title={!data.consolidated.next_term ? moduleMissingExplanation(data, 'Next term') : undefined}>{term(data.consolidated.next_term)}</dd></div><div><dt>Realized volatility price coverage</dt><dd title={data.meta ? `${data.meta.price_history.source} · ${data.meta.price_history.completeness_state}` : coverageLine}>{data.meta?.price_history.coverage_from ? `${date(data.meta.price_history.coverage_from)} — ${date(data.meta.price_history.coverage_to)}` : data.quality.coverage_from ? `${date(data.quality.coverage_from)} — ${date(data.quality.coverage_to)}` : 'BUILDING HISTORY'}</dd></div><div><dt>Price observations</dt><dd>{data.meta ? `${data.meta.price_history.rows} · ${data.meta.price_history.sampling ?? '—'}` : data.methodology.rv_sampling ?? '—'}</dd></div><div><dt>Index history</dt><dd title={coverageLine}>{data.history.length} RECORDED OBSERVATIONS</dd></div></dl>
          <section><span>METHOD</span><b>Option bid/ask variance strip</b><p>{data.methodology.year_days}-day annualization · {(data.methodology.risk_free_rate * 100).toFixed(2)}% risk-free rate.</p></section>
          {data.quality.warnings.length > 0 && <details className="vi-history-coverage"><summary>Availability details</summary>{[...new Set(data.quality.warnings.map(warningLabel))].map((warning) => <p key={warning}>{warning}</p>)}</details>}
        </aside>
      </section>
      <section className="vi-diagnostics">
        <header><div><h2>Venue diagnostics</h2><p>Independent venue calculations before consolidated strip interpolation. Missing observations remain explicit.</p></div><span>{data.by_venue.length} SOURCE{data.by_venue.length === 1 ? '' : 'S'}</span></header>
        <div className="vi-table-wrap"><table><thead><tr><th>Venue</th><th>Index</th><th>Value</th><th>Δ Consolidated</th><th>Status</th><th>Updated</th><th>Near expiry</th><th>Near strikes</th><th>Next expiry</th><th>Next strikes</th><th>Availability</th></tr></thead><tbody>{data.by_venue.map((row) => { const diagnostic = row.reason ? customerReason(row.reason) : row.value == null ? 'Data is not available yet.' : 'Available'; return <tr key={row.venue}><td><b>{venueLabel(row.venue)}</b></td><td>{row.index_name}</td><td title={row.value == null ? diagnostic : undefined}>{number(row.value)}</td><td className={tone(row.difference_to_consolidated)} title={row.difference_to_consolidated == null ? diagnostic : undefined}>{signed(row.difference_to_consolidated)}</td><td><span className={`vi-table-state is-${stateClass(row.state)}`}>{customerStateLabel(moduleDataState(row))}</span></td><td>{date(row.updated_at)}</td><td title={!row.near_term ? diagnostic : undefined}>{row.near_term?.expiry ?? '—'}</td><td>{row.near_term?.strike_count ?? '—'}</td><td title={!row.next_term ? diagnostic : undefined}>{row.next_term?.expiry ?? '—'}</td><td>{row.next_term?.strike_count ?? '—'}</td><td title={diagnostic}>{diagnostic}</td></tr> })}</tbody></table></div>
      </section>
      <details className="vi-methodology"><summary>Methodology & limitations</summary><div><p>The index integrates out-of-the-money calls and puts around the forward level, excludes unusable or crossed quotes, estimates variance for the two expiries surrounding the target, then interpolates variance-time to {data.target_days} days.</p><p>It is an analytical estimate from public venue data, not a tradable product, a forecast guarantee or financial advice.</p></div></details>
    </>}
  </main>
}
