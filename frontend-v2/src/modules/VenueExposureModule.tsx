import { useUiState, validUiExpiry } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import Highcharts, { refreshHighcharts } from '../lib/highcharts'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { compact, money, terminalTime } from '../lib/format'
import { signalColors } from '../lib/palette'
import { type Candles, type DataMode, type ExposureGreek, type InstrumentCatalog, type VenueExposureProfile } from '../lib/api'
import { bindHighchartsAxisNavigation, bindHighchartsYAxisScaling } from '../lib/highchartsYAxisScale'
import { candlesResource, venueExposureProfileResource } from '../lib/marketResources'
import { useNearViewport } from '../lib/useNearViewport'
import { useTerminalResource } from '../lib/terminalStore'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { customerReason } from '../lib/moduleStateEvidence'
import { UnderlyingSelect, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import './venue-exposure.css'

type MeasureKey = 'gex' | 'dex' | 'vanna' | 'charm'
type VenueMeasure = { key: MeasureKey; label: string }
type Readout = { label: string; value: string; tone?: 'positive' | 'negative' | 'muted' }
type VenueControl = 'greek' | 'expiry' | 'dte' | 'display' | 'lookback' | 'price-style'
type VenueSelectOption<T extends string | number> = { value: T; label: string }
type PriceStyle = 'candles' | 'heikin-ashi' | 'line'
type VenuePanelKind = 'price' | 'profile' | 'summary'
type VenuePanelState = 'chart' | 'syncing' | 'error' | 'no-data' | 'not-supported' | 'partial' | 'stale'
type VenueHistoryState = 'chart' | 'one-point' | 'empty'

const greekLabels: Record<ExposureGreek, string> = { gamma: 'Gamma', delta: 'Delta', vanna: 'Vanna / VEX', charm: 'Charm / CEX' }
const measures: VenueMeasure[] = [
  { key: 'gex', label: 'GEX · USD / 1% MOVE' },
  { key: 'dex', label: 'DEX · DELTA NOTIONAL USD' },
  { key: 'vanna', label: 'VEX · USD / VOLATILITY POINT' },
  { key: 'charm', label: 'CEX · USD / UTC DAY' },
]
const greekCopy: Record<ExposureGreek, { key: MeasureKey; code: string; unit: string; methodology: string }> = {
  gamma: { key: 'gex', code: 'GEX', unit: 'USD / 1% MOVE', methodology: 'GEX is estimated USD exposure for a 1% underlying move from public OI and model Greeks.' },
  delta: { key: 'dex', code: 'DEX', unit: 'DELTA NOTIONAL USD', methodology: 'DEX is estimated delta notional in USD from public OI and model Greeks.' },
  vanna: { key: 'vanna', code: 'VEX', unit: 'USD / VOLATILITY POINT', methodology: 'Vanna (VEX) is a model proxy in USD per volatility point from public OI and model Greeks.' },
  charm: { key: 'charm', code: 'CEX', unit: 'USD / UTC DAY', methodology: 'Charm (CEX) is a model proxy in USD per UTC day from public OI and model Greeks.' },
}

function numeric(value: unknown, fallback = 0) {
  const next = Number(value)
  return Number.isFinite(next) ? next : fallback
}

export function nullableNumeric(value: unknown) {
  if (value == null || value === '') return null
  const next = Number(value)
  return Number.isFinite(next) ? next : null
}

function sumNullable(values: unknown[]) {
  let total = 0
  let observed = false
  for (const value of values) {
    const next = nullableNumeric(value)
    if (next == null) continue
    total += next
    observed = true
  }
  return observed ? total : null
}

function clock(value: string | null | undefined) {
  return value ? terminalTime(value) : 'WAITING'
}

function signedCompact(value: number | null | undefined) {
  return compact(value).replace('+', '+').replace('-', '-')
}

function dataTone(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return 'muted'
  return value >= 0 ? 'positive' : 'negative'
}

function normalizedState(value: string | null | undefined) {
  return String(value ?? '').trim().toUpperCase().replace(/[^A-Z_]+/g, '_')
}

export function venueExposurePanelState(kind: VenuePanelKind, options: { pointCount: number; valueAvailable: boolean; loading: boolean; error?: string | null; backendState?: string | null }): VenuePanelState {
  if (options.pointCount > 0) return 'chart'
  if (!options.valueAvailable && options.loading) return 'syncing'
  if (!options.valueAvailable && options.error) return 'error'
  if (kind === 'profile' || kind === 'summary') {
    const state = normalizedState(options.backendState)
    if (['SYNCHRONIZING', 'CONNECTING', 'COLLECTING', 'WARMUP'].includes(state)) return 'syncing'
    if (state === 'NOT_SUPPORTED') return 'not-supported'
    if (state === 'PARTIAL') return 'partial'
    if (state === 'STALE') return 'stale'
    if (state === 'ERROR') return 'error'
    if (state === 'NO_DATA' || state === 'EMPTY') return 'no-data'
  }
  return 'no-data'
}

function venuePanelCopy(kind: VenuePanelKind, state: VenuePanelState, symbol: string) {
  if (kind === 'price') {
    if (state === 'syncing') return `UPDATING ${symbol} PRICE DATA.`
    if (state === 'error') return `NO DATA · ${symbol} PRICE HISTORY IS UNAVAILABLE.`
    return `NO DATA · PUBLIC PRICE HISTORY IS UNAVAILABLE FOR ${symbol}.`
  }
  if (kind === 'summary') {
    if (state === 'syncing') return 'UPDATING SOURCE BREAKDOWN.'
    if (state === 'error') return 'NO DATA · SOURCE BREAKDOWN IS UNAVAILABLE.'
    if (state === 'not-supported' || state === 'partial') return 'NO DATA · NO SOURCE ROWS MATCH THIS SELECTION.'
    if (state === 'stale') return 'SHOWING LAST AVAILABLE SOURCE DATA · NO VENUE ROWS MATCH THIS FILTER.'
    return 'NO VENUE EXPOSURE DATA AVAILABLE FOR THIS SELECTION.'
  }
  if (state === 'syncing') return 'UPDATING EXPOSURE PROFILE.'
  if (state === 'error') return 'NO DATA · EXPOSURE PROFILE IS UNAVAILABLE.'
  if (state === 'not-supported' || state === 'partial') return 'NO DATA · NO STRIKE ROWS MATCH THIS SELECTION.'
  if (state === 'stale') return 'SHOWING LAST AVAILABLE EXPOSURE DATA · NO STRIKE ROWS MATCH THIS FILTER.'
  return 'NO EXPOSURE PROFILE DATA AVAILABLE FOR THIS SELECTION.'
}

export function venueExposureReadouts(profile: VenueExposureProfile | null, profileStrikeCount: number | null): Readout[] {
  const rows = profile?.source_rows ?? []
  const greek = greekCopy[profile?.greek ?? 'gamma']
  const netExposure = rows.length ? sumNullable(rows.map((row) => row[greek.key])) : null
  const contracts = profile ? sumNullable(rows.map((row) => row.contracts)) : null
  const coverage = venueExposureCoverage(profile)
  return [
    { label: 'SOURCES CONTRIBUTING', value: profile ? `${coverage.contributors.length}/${coverage.connected.length}` : '—' },
    { label: 'OBSERVED CONTRACTS', value: profile ? (contracts ?? 0).toLocaleString('en-US') : '—' },
    { label: `NET ${greek.code} · ${greek.unit}`, value: netExposure == null ? '—' : signedCompact(netExposure), tone: netExposure == null ? 'muted' : dataTone(netExposure) },
    { label: 'PROFILE STRIKES', value: profileStrikeCount == null ? '—' : profileStrikeCount.toLocaleString('en-US') },
  ]
}

export function venueExposureHistoryRows(profile: VenueExposureProfile | null) {
  const deduped = new Map<string, VenueExposureProfile['history'][number]>()
  for (const row of profile?.history ?? []) {
    const timestamp = Date.parse(row.timestamp)
    if (Number.isFinite(timestamp)) deduped.set(new Date(timestamp).toISOString(), row)
  }
  return [...deduped.values()].sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp))
}

export function venueExposureCoverage(profile: VenueExposureProfile | null) {
  const coverage = profile?.meta?.exposure_coverage
  const venues = (values: string[] | undefined) => [...new Set((values ?? []).map((venue) => venue.trim().toUpperCase()).filter(Boolean))]
  const connected = coverage ? venues(coverage.connected_venues) : venues(profile?.venues)
  const contributors = coverage ? venues(coverage.contributor_venues) : venues(profile?.source_rows?.map((row) => row.exchange))
  const excludedRows = coverage?.excluded_by_venue ?? {}
  const excluded = connected.filter((venue) => !contributors.includes(venue)).map((venue) => {
    const rows = excludedRows[venue.toLowerCase()] ?? excludedRows[venue] ?? 0
    return `${venueLabel(venue)}: ${rows > 0 ? `${rows} ${rows === 1 ? 'row' : 'rows'} excluded; ` : ''}no eligible contracts with complete public OI, IV, spot and multiplier inputs.`
  })
  return { connected, contributors, excluded }
}

export function toggleVenueExposureSource(rawVenues: string[], availableVenues: string[], venue: string) {
  const selected = rawVenues.length ? rawVenues : availableVenues
  const next = selected.includes(venue) ? selected.filter((item) => item !== venue) : [...selected, venue]
  return next.length === availableVenues.length ? [] : next.length ? next : [venue]
}

export function venueExposureStateLabel(state: string | null | undefined, hasData = false, updating = false, freshness?: string | null, dataAgeSeconds?: number | null, updatedAt?: string | null, syncStateValue?: string | null) {
  const syncState = normalizedState(syncStateValue ?? state)
  const freshnessState = normalizedState(freshness ?? state)
  const age = nullableNumeric(dataAgeSeconds)
  const rebuilding = updating || ['SYNCHRONIZING', 'CONNECTING', 'COLLECTING', 'WARMUP', 'UPDATING', 'REBUILDING'].includes(syncState)
  if (rebuilding) return 'UPDATING'
  if (!hasData) return 'NO DATA'
  if (freshnessState === 'DELAYED') return `DELAYED · ${Math.max(1, Math.floor((age ?? 0) / 60))} MIN`
  if (['CACHE_FALLBACK', 'STALE', 'ERROR', 'FAILED', 'FAILURE'].includes(freshnessState) || ['CACHE_FALLBACK', 'STALE', 'ERROR', 'FAILED', 'FAILURE'].includes(syncState)) return `LAST AVAILABLE · ${clock(updatedAt)}`
  if (freshnessState === 'LIVE') return 'LIVE'
  return `LAST AVAILABLE · ${clock(updatedAt)}`
}

export function venueExposureHistoryEvidence(profile: VenueExposureProfile | null): { visible: boolean; pointCount: number; state: VenueHistoryState | null; copy: string | null } {
  if (!profile) return { visible: false, pointCount: 0, state: null, copy: null }
  const pointCount = venueExposureHistoryRows(profile).length
  if (pointCount > 1) return { visible: true, pointCount, state: 'chart', copy: null }
  if (pointCount === 1) return { visible: true, pointCount, state: 'one-point', copy: 'BUILDING HISTORY 1/2 · ONE MORE POINT REQUIRED' }
  return { visible: true, pointCount, state: 'empty', copy: 'NO EXPOSURE HISTORY AVAILABLE FOR THIS SELECTION' }
}

function VenueSelect<T extends string | number>({ label, value, options, open, disabled = false, onOpenChange, onChange }: { label: string; value: T; options: VenueSelectOption<T>[]; open: boolean; disabled?: boolean; onOpenChange: (open: boolean) => void; onChange: (value: T) => void }) {
  const current = options.find((option) => option.value === value) ?? options[0]
  const trigger = useRef<HTMLButtonElement>(null)
  const optionButtons = useRef<Array<HTMLButtonElement | null>>([])
  const currentIndex = Math.max(0, options.findIndex((option) => option.value === current.value))
  const focusOption = (index: number) => window.requestAnimationFrame(() => optionButtons.current[index]?.focus())
  const close = () => { onOpenChange(false); trigger.current?.focus() }
  const select = (index: number) => { onChange(options[index].value); close() }
  const openAt = (index: number) => { onOpenChange(true); focusOption(index) }
  const toggleOpen = () => { if (open) close(); else openAt(currentIndex) }
  return <div className={`periscope-select ${open ? 'is-open' : ''} ${disabled ? 'is-disabled' : ''}`}>
    <span>{label}</span>
    <button ref={trigger} type="button" className="periscope-select-trigger" disabled={disabled} aria-haspopup="listbox" aria-expanded={open} onClick={toggleOpen} onKeyDown={(event) => { const index = event.key === 'ArrowUp' ? Math.max(0, currentIndex - 1) : event.key === 'ArrowDown' ? Math.min(options.length - 1, currentIndex + 1) : event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : null; if (index != null) { event.preventDefault(); openAt(index) } else if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggleOpen() } else if (event.key === 'Escape') { event.preventDefault(); close() } }}>{current.label}<svg aria-hidden="true" viewBox="0 0 12 12"><path d="m3 4.5 3 3 3-3" /></svg></button>
    {open && !disabled && <div className="periscope-select-menu" role="listbox" aria-label={label}>{options.map((option, index) => <button ref={(element) => { optionButtons.current[index] = element }} type="button" role="option" aria-selected={option.value === value} className={option.value === value ? 'is-selected' : ''} key={String(option.value)} onClick={() => select(index)} onKeyDown={(event) => { const next = event.key === 'ArrowUp' ? Math.max(0, index - 1) : event.key === 'ArrowDown' ? Math.min(options.length - 1, index + 1) : event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : null; if (next != null) { event.preventDefault(); focusOption(next) } else if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(index) } else if (event.key === 'Escape') { event.preventDefault(); close() } }}>{option.label}</button>)}</div>}
  </div>
}

function tooltip(rows: string) {
  return `<div class="om-chart-tooltip">${rows}</div>`
}

function bindAdaptiveCandleWidth(chart: Highcharts.Chart, timestamps: number[]) {
  const axis = chart.xAxis[0]
  if (!axis || !timestamps.length) return () => undefined

  const syncWidth = () => {
    const candleSeries = chart.series.find((series) => series.type === 'candlestick')
    const { min, max } = axis.getExtremes()
    if (!candleSeries || !Number.isFinite(min) || !Number.isFinite(max) || !chart.plotWidth) return

    const visiblePoints = timestamps.reduce((total, timestamp) => total + (timestamp >= min! && timestamp <= max! ? 1 : 0), 0)
    // At a broad range a hard-coded width made adjacent bodies overlap. Their
    // alpha compositing is what created the pale/translucent "ribbon".
    // Keep a deliberate gap at every range and only reach the full body width
    // once the available slot actually supports it.
    const slot = chart.plotWidth / Math.max(visiblePoints, 1)
    const nextWidth = Math.max(1, Math.min(4, Math.floor(slot * .64)))
    const currentWidth = Number((candleSeries.options as Highcharts.SeriesCandlestickOptions).pointWidth)
    if (currentWidth === nextWidth) return
    candleSeries.update({ pointWidth: nextWidth } as Highcharts.SeriesCandlestickOptions, false)
    chart.redraw(false)
  }

  syncWidth()
  const unbind = Highcharts.addEvent(axis, 'afterSetExtremes', syncWidth)
  const onResize = () => window.requestAnimationFrame(syncWidth)
  window.addEventListener('resize', onResize)
  return () => { unbind(); window.removeEventListener('resize', onResize) }
}

export function Chart({ options, className, navigation, candleTimestamps }: { options: Highcharts.Options; className: string; navigation: 'x' | 'y'; candleTimestamps?: number[] }) {
  const visibility = useNearViewport<HTMLDivElement>()
  const element = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Highcharts.Chart | null>(null)
  useEffect(() => {
    if (!visibility.near || !element.current) return undefined
    const chart = Highcharts.chart(element.current, options)
    chartRef.current = chart
    const unbindNavigation = navigation === 'x'
      ? bindHighchartsAxisNavigation(chart, chart.xAxis)
      : bindHighchartsYAxisScaling(chart)
    return () => { unbindNavigation(); chart.destroy(); chartRef.current = null }
  }, [navigation, visibility.near])
  useEffect(() => { if (chartRef.current) refreshHighcharts(chartRef.current, options) }, [options, navigation, visibility.near])
  useEffect(() => {
    if (chartRef.current && candleTimestamps?.length) return bindAdaptiveCandleWidth(chartRef.current, candleTimestamps)
  }, [candleTimestamps, navigation, visibility.near])
  return <div ref={visibility.ref} className={className}>{visibility.near && <div ref={element} />}</div>
}

function standardLegend(overrides: Highcharts.LegendOptions = {}): Highcharts.LegendOptions {
  return {
    enabled: true,
    itemStyle: {
      color: '#a7aab3',
      fontFamily: 'Futura PT, Futura, Century Gothic, sans-serif',
      fontSize: '9px',
      fontWeight: '700',
    },
    itemHoverStyle: { color: '#f4f5f7' },
    symbolWidth: 12,
    symbolHeight: 2,
    symbolRadius: 0,
    symbolPadding: 6,
    itemDistance: 16,
    squareSymbol: false,
    ...overrides,
  }
}

function baseChart(): Highcharts.Options {
  return {
    chart: { backgroundColor: 'transparent', animation: false, spacing: [0, 0, 0, 0], style: { fontFamily: 'Futura PT, Futura, Century Gothic, Trebuchet MS, sans-serif' } },
    accessibility: { enabled: true },
    credits: { enabled: false },
    exporting: { enabled: false },
    title: { text: undefined },
    legend: standardLegend(),
    plotOptions: { series: { animation: false, marker: { enabled: false, states: { hover: { enabled: true, radiusPlus: 0 } } }, states: { hover: { lineWidthPlus: 0, halo: { size: 4, opacity: .14 } } } } },
  }
}

function initialWindow(rows: Array<{ timestamp: string }>, visible = 180) {
  const first = Math.max(0, rows.length - visible)
  return rows.length ? { min: Date.parse(rows[first].timestamp), max: Date.parse(rows.at(-1)!.timestamp) } : {}
}

function historyOptions(profile: VenueExposureProfile | null, symbol: string): Highcharts.Options {
  const history = venueExposureHistoryRows(profile)
  const greek = greekCopy[profile?.greek ?? 'gamma']
  const datetimeAxis: Highcharts.XAxisOptions = { type: 'datetime', ordinal: false, lineColor: '#34363d', tickColor: '#34363d', crosshair: { color: 'rgba(211,218,241,.56)', width: 1, dashStyle: 'ShortDot' }, labels: { style: { color: '#90939d', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '9px' }, formatter: function (this: Highcharts.AxisLabelsFormatterContextObject) { return Highcharts.dateFormat('%d %b %H:%M', Number(this.value)) } } }
  return {
    ...baseChart(),
    chart: { ...baseChart().chart, height: 358, zooming: { type: undefined } },
    tooltip: { useHTML: true, shared: true, backgroundColor: 'transparent', borderWidth: 0, shadow: false, formatter: function () {
      const points = this.points ?? []
      const spot = points.find((point) => point.series.name === `${symbol} spot`)
      const exposure = points.find((point) => point.series.name === `${greek.code} · ${greek.unit}`)
      const timestamp = this.x ?? points[0]?.x
      return tooltip(`<span class="om-chart-tooltip__time">${timestamp == null ? '—' : Highcharts.dateFormat('%d %b %H:%M', Number(timestamp))}</span><span class="om-chart-tooltip__row"><i class="spot"></i><span>${symbol} spot</span><b>${spot?.y == null ? '—' : `$${Highcharts.numberFormat(Number(spot.y), 2)}`}</b></span><span class="om-chart-tooltip__row"><i class="${Number(exposure?.y ?? 0) >= 0 ? 'call' : 'put'}"></i><span>${greek.code} · ${greek.unit}</span><b>${exposure?.y == null ? '—' : signedCompact(Number(exposure.y))}</b></span>`)
    } },
    legend: standardLegend({ align: 'left', verticalAlign: 'top', x: 58, y: 0 }),
    xAxis: datetimeAxis,
    yAxis: [
      { title: { text: `${greek.code} · ${greek.unit}`, style: { color: '#9b9ea8', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '8px', fontWeight: '700' } }, gridLineColor: 'rgba(255,255,255,.08)', labels: { style: { color: '#a5a8b2', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '9px' }, formatter: function () { return compact(Number(this.value)) } } },
      { opposite: true, title: { text: 'SPOT', style: { color: '#9b9ea8', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '8px', fontWeight: '700' } }, gridLineWidth: 0, labels: { style: { color: '#c9a45b', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '9px' }, formatter: function () { return `$${Highcharts.numberFormat(Number(this.value), 0)}` } } },
    ],
    series: [
      { name: `${greek.code} · ${greek.unit}`, type: 'column', data: history.map((row) => [Date.parse(row.timestamp), nullableNumeric(row.value)] as [number, number | null]), colorByPoint: true, colors: history.map((row) => numeric(row.value) >= 0 ? signalColors.call : signalColors.put), borderWidth: 0, pointPadding: .04, groupPadding: .04, minPointLength: 2, maxPointWidth: 14 },
      {
        name: `${symbol} spot`,
        type: 'line',
        yAxis: 1,
        data: history.map((row) => [Date.parse(row.timestamp), nullableNumeric(row.spot)] as [number, number | null]),
        color: {
          linearGradient: { x1: 0, y1: 0, x2: 1, y2: 0 },
          stops: [[0, '#1658e8'], [.52, '#2447cf'], [1, '#8a4df3']],
        },
        lineWidth: 2.8,
        marker: { enabled: false },
        connectNulls: false,
        gapSize: 15 * 60 * 1000,
        gapUnit: 'value',
      },
    ],
  }
}

export function validPriceRows(rows: NonNullable<Candles['records']>) {
  return rows.filter((row) => Number.isFinite(Date.parse(row.timestamp)) && nullableNumeric(row.close) != null)
}

export function validCandleRows(rows: NonNullable<Candles['records']>) {
  return validPriceRows(rows).filter((row) => {
    const open = nullableNumeric(row.open)
    const high = nullableNumeric(row.high)
    const low = nullableNumeric(row.low)
    const close = nullableNumeric(row.close)
    return open != null && high != null && low != null && close != null && low <= Math.min(open, close) && high >= Math.max(open, close)
  })
}

export function heikinAshiRows(rows: NonNullable<Candles['records']>) {
  let previousOpen: number | null = null
  let previousClose: number | null = null
  return validCandleRows(rows).map((row) => {
    const close = (numeric(row.open) + numeric(row.high) + numeric(row.low) + numeric(row.close)) / 4
    const open = previousOpen == null || previousClose == null ? (numeric(row.open) + numeric(row.close)) / 2 : (previousOpen + previousClose) / 2
    const next = [Date.parse(row.timestamp), open, Math.max(numeric(row.high), open, close), Math.min(numeric(row.low), open, close), close] as [number, number, number, number, number]
    previousOpen = open
    previousClose = close
    return next
  })
}

function priceOptions(candles: Candles | null, symbol: string, style: PriceStyle): Highcharts.Options {
  const rows = style === 'line' ? validPriceRows(candles?.records ?? []) : validCandleRows(candles?.records ?? [])
  // Keep enough history for context without squeezing five-minute candles into
  // an opaque ribbon. The chart still expands naturally through wheel zoom.
  const window = initialWindow(rows, 140)
  const lastClose = rows.length ? numeric(rows.at(-1)?.close, Number.NaN) : Number.NaN
  const displayName = style === 'heikin-ashi' ? 'Heikin-Ashi' : style === 'line' ? 'Line' : 'Japanese candles'
  const series: Highcharts.SeriesOptionsType = style === 'line'
    ? {
        name: `${symbol} observed price`,
        type: 'line',
        data: rows.map((row) => [Date.parse(row.timestamp), numeric(row.close)] as [number, number]),
        color: { linearGradient: { x1: 0, y1: 0, x2: 1, y2: 0 }, stops: [[0, '#0a2e86'], [.54, '#111184'], [1, '#3a2575']] },
        lineWidth: 2,
        marker: { enabled: false },
        zIndex: 3,
      }
    : {
        name: `${symbol} observed price`,
        type: 'candlestick',
        data: style === 'heikin-ashi' ? heikinAshiRows(rows) : rows.map((row) => [Date.parse(row.timestamp), row.open, row.high, row.low, row.close] as [number, number, number, number, number]),
        color: signalColors.put,
        upColor: signalColors.call,
        // Opaque bodies with a darker one-pixel edge preserve individual
        // candles on the terminal's black surface.
        lineColor: signalColors.put,
        upLineColor: signalColors.call,
        opacity: 1,
        // Safe first paint. The mounted chart then derives the body width from
        // its visible time range instead of allowing bodies to stack.
        pointWidth: 1,
        lineWidth: 1,
        turboThreshold: 0,
        states: { inactive: { opacity: 1 }, hover: { enabled: false } },
      }
  return {
    ...baseChart(),
    chart: { ...baseChart().chart, height: 416, zooming: { type: undefined }, panning: { enabled: false } },
    tooltip: {
      useHTML: true,
      shared: true,
      split: false,
      outside: false,
      backgroundColor: 'transparent',
      borderWidth: 0,
      shadow: false,
      formatter: function () {
        const point = this.points?.[0]
        return tooltip(`<span class="om-chart-tooltip__time">${Highcharts.dateFormat('%d %b %H:%M UTC', Number(this.x))}</span><span class="om-chart-tooltip__row"><i class="spot"></i><span>${symbol} · ${displayName}</span><b>${point?.y == null ? '—' : `$${Highcharts.numberFormat(Number(point.y), 2)}`}</b></span>`)
      },
    },
    legend: { enabled: false },
    xAxis: { type: 'datetime', ordinal: false, min: window.min, max: window.max, minRange: 60 * 60 * 1000, lineColor: '#34363d', tickColor: '#34363d', crosshair: { color: 'rgba(211,218,241,.56)', width: 1, dashStyle: 'ShortDot' }, labels: { style: { color: '#90939d', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '9px' } } },
    yAxis: {
      opposite: true,
      gridLineColor: 'rgba(255,255,255,.08)',
      crosshair: { color: 'rgba(211,218,241,.56)', width: 1, dashStyle: 'ShortDot' },
      title: { text: 'SPOT', style: { color: '#90939d', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '8px', fontWeight: '700' } },
      labels: {
        useHTML: true,
        align: 'left',
        x: 6,
        style: { color: '#90939d', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '9px' },
        formatter: function () {
          if (Number.isFinite(lastClose) && Math.abs(Number(this.value) - lastClose) < .01) return `<span class="om-spot-axis-tag">$${Highcharts.numberFormat(lastClose, 0)}</span>`
          return `$${Highcharts.numberFormat(Number(this.value), 0)}`
        },
      },
      tickPositioner: function () {
        const minimum = Number(this.min)
        const maximum = Number(this.max)
        const interval = Number((this as unknown as { tickInterval?: number }).tickInterval) || Math.max(1, (maximum - minimum) / 5)
        const positions = this.getLinearTickPositions(interval, minimum, maximum)
        if (Number.isFinite(lastClose) && lastClose >= minimum && lastClose <= maximum && !positions.some((value) => Math.abs(value - lastClose) < .01)) positions.push(lastClose)
        return positions.sort((left, right) => left - right)
      },
      plotLines: Number.isFinite(lastClose) ? [{
        value: lastClose,
        // Current price is a reference, not a fourth visual series: keep it
        // crisp and Flux-bright without cutting through the candle structure.
        color: '#4c7dff',
        width: 1,
        dashStyle: 'ShortDash',
        zIndex: 4,
      }] : [],
    },
    plotOptions: {
      // A small, controlled interval keeps candles visibly separated at the
      // default view and prevents overlap/transparency when zooming out.
      candlestick: { dataGrouping: { enabled: false }, pointPadding: .12, groupPadding: .04, turboThreshold: 0 },
      series: { animation: false },
    },
    series: [series],
  }
}

export function profileRows(profile: VenueExposureProfile | null) {
  const byStrike = new Map<number, VenueExposureProfile['rows'][number]>()
  for (const row of profile?.rows ?? []) {
    const strike = nullableNumeric(row.strike)
    const rowExpiry = typeof row.expiry === 'string' ? row.expiry.trim() : null
    if (strike == null || rowExpiry === '') continue
    const current = byStrike.get(strike)
    if (!current) {
      byStrike.set(strike, { ...row, expiry: rowExpiry ?? undefined })
      continue
    }
    byStrike.set(strike, {
      ...current,
      value: sumNullable([current.value, row.value]),
      call: sumNullable([current.call, row.call]),
      put: sumNullable([current.put, row.put]),
      previous: sumNullable([current.previous, row.previous]),
      change: sumNullable([current.change, row.change]),
      contracts: sumNullable([current.contracts, row.contracts]) ?? 0,
      venues: [...new Set(`${current.venues},${row.venues}`.split(',').map((venue) => venue.trim()).filter(Boolean))].join(', '),
    })
  }
  return [...byStrike.values()].sort((left, right) => numeric(right.strike) - numeric(left.strike))
}

function profileOptions(profile: VenueExposureProfile | null, extended = false): Highcharts.Options {
  const rows = profileRows(profile)
  const greek = greekCopy[profile?.greek ?? 'gamma']
  const categories = rows.map((row) => `$${Highcharts.numberFormat(row.strike, 0)}`)
  const spotIndex = profile?.spot == null || !rows.length ? null : rows.reduce((best, row, index) => Math.abs(row.strike - Number(profile.spot)) < Math.abs(rows[best].strike - Number(profile.spot)) ? index : best, 0)
  const flipIndex = profile?.gamma_flip == null || !rows.length ? null : rows.reduce((best, row, index) => Math.abs(row.strike - Number(profile.gamma_flip)) < Math.abs(rows[best].strike - Number(profile.gamma_flip)) ? index : best, 0)
  const field = profile?.display === 'change' ? 'change' : 'value'
  // These references intentionally have no `plotLine.label`: Highcharts places such
  // labels over the plot area. The highlighted values are rendered by the category
  // axis formatter below, so they remain in the y-axis column at every viewport width.
  const plotLines = [
    ...(spotIndex == null ? [] : [{ value: spotIndex, color: '#3478ff', dashStyle: 'ShortDash' as const, width: 1, zIndex: 5 }]),
    ...(flipIndex == null ? [] : [{ value: flipIndex, color: signalColors.put, dashStyle: 'Dot' as const, width: 1, zIndex: 5 }]),
  ]
  return {
    ...baseChart(),
    // Keep the Highcharts drawing area aligned with the fixed panel height.
    // The former 332px chart sat inside a 416px container and left a visual void.
    chart: { ...baseChart().chart, type: 'bar', height: extended ? 358 : 416, zooming: { type: undefined } },
    tooltip: { useHTML: true, shared: true, outside: false, backgroundColor: 'transparent', borderWidth: 0, shadow: false, formatter: function () {
      const points = this.points ?? []
      const body = points.map((point) => {
        const value = nullableNumeric(point.y)
        const tone = point.series.name.toLowerCase().includes('put') ? 'put' : value != null && value >= 0 ? 'call' : 'put'
        return `<span class="om-chart-tooltip__row"><i class="${tone}"></i><span>${point.series.name}</span><b>${value == null ? '—' : signedCompact(value)}</b></span>`
      }).join('')
      return tooltip(`<span class="om-chart-tooltip__time">${greek.code} · ${greek.unit} · STRIKE ${String((points[0] as unknown as { category?: unknown } | undefined)?.category ?? '')}</span>${body}`)
    } },
    legend: extended ? standardLegend({ align: 'left', verticalAlign: 'top', x: 58, y: 0 }) : { enabled: false },
    xAxis: {
      categories,
      min: rows.length > 44 ? Math.max(0, (spotIndex ?? 0) - 18) : undefined,
      max: rows.length > 44 ? Math.min(rows.length - 1, (spotIndex ?? 0) + 18) : undefined,
      lineColor: '#34363d',
      tickColor: '#34363d',
      plotLines,
      crosshair: { color: 'rgba(211,218,241,.5)', width: 1, dashStyle: 'ShortDot' },
      labels: {
        useHTML: true,
        style: { color: '#b4b8c4', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' },
        formatter: function () {
          if (spotIndex != null && this.pos === spotIndex) return `<span class="om-spot-axis-tag">$${money(profile?.spot)}</span>`
          if (flipIndex != null && this.pos === flipIndex) return `<span class="om-flip-axis-tag">FLIP $${money(profile?.gamma_flip)}</span>`
          return String(this.value)
        },
      },
    },
    yAxis: { gridLineColor: 'rgba(255,255,255,.08)', title: { text: `${greek.code} · ${greek.unit}`, style: { color: '#9b9ea8', fontFamily: 'Futura PT, Futura, sans-serif', fontSize: '8px', fontWeight: '700' } }, plotLines: [{ value: 0, color: 'rgba(239,239,236,.5)', width: 1, zIndex: 4 }], labels: { style: { color: '#9fa3ad', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return compact(Number(this.value)) } } },
    plotOptions: {
      bar: { borderWidth: 0, groupPadding: extended ? .018 : 0, pointPadding: 0, pointWidth: extended ? 4 : 9, minPointLength: 2 },
      series: { animation: false, borderWidth: 0, states: { inactive: { opacity: 1 } } },
    },
    series: extended ? [
      { name: `Call ${greek.code} · ${greek.unit}`, type: 'bar', data: rows.map((row) => nullableNumeric(row.call)), color: signalColors.call, borderWidth: 0 },
      { name: `Put ${greek.code} · ${greek.unit}`, type: 'bar', data: rows.map((row) => nullableNumeric(row.put)), color: signalColors.put, borderWidth: 0 },
      { name: `Net ${greek.code} · ${greek.unit}`, type: 'bar', data: rows.map((row) => nullableNumeric(row.value)), color: '#c2c4c9', borderWidth: 0 },
    ] : [{ name: profile?.display === 'change' ? `${greek.code} change · ${greek.unit}` : `${greek.code} · ${greek.unit}`, type: 'bar', data: rows.map((row) => { const value = nullableNumeric(row[field]); return { y: value, color: value == null || value >= 0 ? signalColors.call : signalColors.put } }), borderWidth: 0 }],
  }
}

function EmptyChart({ children, detail }: { children: ReactNode; detail?: string | null }) {
  return <div className="periscope-empty-chart" role="status" aria-live="polite"><span>{children}</span>{detail ? <small>{detail}</small> : null}</div>
}

export function VenueExposureModule({ mode, sessionId, rawVenues, availableVenues, onRawVenuesChange, catalog, initialSymbol, onSymbolChange }: { mode: DataMode; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; catalog: InstrumentCatalog | null; initialSymbol?: string; onSymbolChange?: (symbol: string) => void }) {
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? '') || 'BTC')
  const appliedInitialSymbol = useRef(initialSymbol)
  const [greek, setGreek] = useUiState<ExposureGreek>('greek', 'gamma')
  const [expiry, setExpiry] = useUiState('expiry', '')
  const [dteMax, setDteMax] = useUiState('dteMax', 3650)
  const [display, setDisplay] = useUiState<'absolute' | 'change'>('display', 'absolute')
  const [lookback, setLookback] = useUiState<0 | 10 | 20 | 30>('lookback', 0)
  const [priceStyle, setPriceStyle] = useUiState<PriceStyle>('priceStyle', 'candles')
  const [openControl, setOpenControl] = useState<VenueControl | null>(null)
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [symbol]), [catalog, symbol])
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const profileResource = useTerminalResource(useMemo(() => venueExposureProfileResource(mode, sessionId, selectedRawVenues, symbol, { greek, expiry: expiry || undefined, dteMax, display, lookback }), [display, dteMax, expiry, greek, lookback, mode, selectedRawVenues, sessionId, symbol]))
  const priceResource = useTerminalResource(useMemo(() => candlesResource(symbol, '5m', 720), [symbol]))
  const profile = useMemo<VenueExposureProfile | null>(() => profileResource.value ? {
    ...profileResource.value,
    available_expiries: [...new Set(profileResource.value.available_expiries.map((value) => value.trim()).filter(Boolean))],
  } : null, [profileResource.value])
  const candles = priceResource.value ?? null
  const loading = profileResource.loading
  const refreshing = profileResource.refreshing || priceResource.refreshing
  const error = profileResource.error
    ?? priceResource.error
  const refresh = useCallback(() => {
    void profileResource.refresh().catch(() => undefined)
    void priceResource.refresh().catch(() => undefined)
  }, [priceResource.refresh, profileResource.refresh])

  useMarketUpdateRefresh(refresh, 5_000)
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) { setSymbol(next); setExpiry(''); setOpenControl(null) }
  }, [initialSymbol, symbol])
  useEffect(() => {
    const closeOnOutsidePointer = (event: PointerEvent) => { if (!(event.target instanceof Element) || !event.target.closest('.periscope-select')) setOpenControl(null) }
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpenControl(null) }
    document.addEventListener('pointerdown', closeOnOutsidePointer)
    document.addEventListener('keydown', closeOnEscape)
    return () => { document.removeEventListener('pointerdown', closeOnOutsidePointer); document.removeEventListener('keydown', closeOnEscape) }
  }, [])

  const rows = profile?.source_rows ?? []
  const coverage = venueExposureCoverage(profile)
  const profileData = profileRows(profile)
  const hasFactualData = Boolean(profileData.length || rows.length || profile?.history.length)
  const venueState = venueExposureStateLabel(profileResource.error ? 'ERROR' : profile?.state, hasFactualData, profileResource.loading || (profileResource.refreshing && !profileResource.error), profileResource.error ? 'ERROR' : profile?.freshness, profile?.data_age_seconds, profile?.updated_at, profileResource.error ? 'ERROR' : profile?.sync_state)
  const pricePanelState = venueExposurePanelState('price', { pointCount: (priceStyle === 'line' ? validPriceRows : validCandleRows)(candles?.records ?? []).length, valueAvailable: Boolean(candles), loading: priceResource.loading, error: priceResource.error })
  const profilePanelState = venueExposurePanelState('profile', { pointCount: profileData.length, valueAvailable: Boolean(profile), loading: profileResource.loading, error: profileResource.error, backendState: profile?.state })
  const summaryPanelState = venueExposurePanelState('summary', { pointCount: rows.length, valueAvailable: Boolean(profile), loading: profileResource.loading, error: profileResource.error, backendState: profile?.state })
  const expiryOptions = useMemo(() => profile?.available_expiries ?? [], [profile?.available_expiries])
  useEffect(() => { if (expiryOptions.length) { const next = validUiExpiry(expiry, expiryOptions, ''); if (next !== expiry) setExpiry(next) } }, [expiry, expiryOptions])
  const priceChartOptions = useMemo(() => priceOptions(candles, symbol, priceStyle), [candles, symbol, priceStyle])
  const observedCandleTimes = useMemo(() => validCandleRows(candles?.records ?? []).map((row) => Date.parse(row.timestamp)), [candles])
  const historyChartOptions = useMemo(() => historyOptions(profile, symbol), [profile, symbol])
  const historyEvidence = venueExposureHistoryEvidence(profile)
  const profileChartOptions = useMemo(() => profileOptions(profile), [profile])
  const componentChartOptions = useMemo(() => profileOptions(profile, true), [profile])
  const scale = useMemo(() => Math.max(1, ...rows.flatMap((row) => measures.map(({ key }) => Math.abs(nullableNumeric(row[key]) ?? 0)))), [rows])
  const readouts = venueExposureReadouts(profile, profile ? profileData.length : null)
  const greekMethodology = greekCopy[greek].methodology
  const setDisplayMode = (next: 'absolute' | 'change') => {
    setDisplay(next)
    if (next === 'change' && lookback === 0) setLookback(10)
    if (next === 'absolute') setLookback(0)
  }
  const selectSymbol = (next: string) => {
    const normalized = normalizeUnderlying(next)
    if (!normalized || normalized === symbol) return
    setSymbol(normalized)
    onSymbolChange?.(normalized)
    setExpiry('')
    setOpenControl(null)
  }
  const toggleVenue = useCallback((venue: string) => {
    onRawVenuesChange(toggleVenueExposureSource(rawVenues, availableVenues, venue))
  }, [availableVenues, onRawVenuesChange, rawVenues])

  return <main className="periscope-page">
    <header className="periscope-heading"><div><h1>Venue Exposure</h1><p>Estimated market-maker exposure from public open interest, broken down by source.</p></div><span aria-live="polite">{venueState} · DATA AS OF {clock(profile?.updated_at)}</span></header>
    <section className="periscope-ribbon">
      <UnderlyingSelect value={symbol} options={underlyings} onChange={selectSymbol} label="TICKER" />
      {mode === 'RAW' && <><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills" role="group" aria-label="Venue Exposure raw sources">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></>}
      {readouts.map((item) => <span key={item.label} className={item.tone ? `is-${item.tone}` : ''}><small>{item.label}</small><b>{item.value}</b></span>)}
      <button className="periscope-refresh" type="button" onClick={() => void refresh()} disabled={refreshing}>{refreshing ? 'UPDATING' : 'REFRESH'}</button>
    </section>
    <section className="periscope-controls" aria-label="Venue exposure controls">
      <VenueSelect label="GREEK" value={greek} options={Object.entries(greekLabels).map(([value, label]) => ({ value: value as ExposureGreek, label }))} open={openControl === 'greek'} onOpenChange={(open) => setOpenControl(open ? 'greek' : null)} onChange={setGreek} />
      <VenueSelect label="EXPIRY" value={expiry} options={[{ value: '', label: 'All expiries' }, ...expiryOptions.map((value) => ({ value, label: value }))]} open={openControl === 'expiry'} onOpenChange={(open) => setOpenControl(open ? 'expiry' : null)} onChange={setExpiry} />
      <VenueSelect label="DTE" value={dteMax} options={[{ value: 7, label: '7 days' }, { value: 30, label: '30 days' }, { value: 90, label: '90 days' }, { value: 3650, label: 'All' }]} open={openControl === 'dte'} onOpenChange={(open) => setOpenControl(open ? 'dte' : null)} onChange={setDteMax} />
      <VenueSelect label="DISPLAY" value={display} options={[{ value: 'absolute', label: 'Absolute' }, { value: 'change', label: 'Change' }]} open={openControl === 'display'} onOpenChange={(open) => setOpenControl(open ? 'display' : null)} onChange={setDisplayMode} />
      <VenueSelect label="LOOKBACK" value={lookback} disabled={display === 'absolute'} options={[{ value: 0, label: 'Current' }, { value: 10, label: '10 min' }, { value: 20, label: '20 min' }, { value: 30, label: '30 min' }]} open={openControl === 'lookback'} onOpenChange={(open) => setOpenControl(open ? 'lookback' : null)} onChange={setLookback} />
      <span className="periscope-control-status">{mode === 'RAW' ? `${selectedRawVenues.length} SELECTED SOURCES` : 'AGGREGATED SOURCES'}</span>
    </section>
    {display === 'change' && !loading && !profile?.compared_at && <p className="periscope-warning">COMPARISON NOT AVAILABLE YET · Choose another period or refresh later.</p>}
    {error && <p className="periscope-error">{customerReason(error)}</p>}
    <section className="periscope-grid periscope-workspace">
      <article className="periscope-panel"><header><div><h2>{symbol} Observed Price</h2><p>{candles?.source ?? 'Public candles'} · five-minute interval · observed venue price.</p></div><div className="periscope-chart-style"><VenueSelect label="CHART" value={priceStyle} options={[{ value: 'candles', label: 'Japanese candles' }, { value: 'heikin-ashi', label: 'Heikin-Ashi' }, { value: 'line', label: 'Line' }]} open={openControl === 'price-style'} onOpenChange={(open) => setOpenControl(open ? 'price-style' : null)} onChange={setPriceStyle} /></div></header>{pricePanelState === 'chart' ? <Chart key={[symbol, priceStyle, candles?.source].join('|')} options={priceChartOptions} className="periscope-price-chart" navigation="x" candleTimestamps={priceStyle === 'line' ? undefined : observedCandleTimes} /> : <EmptyChart detail={priceResource.error ? customerReason(priceResource.error) : null}>{venuePanelCopy('price', pricePanelState, symbol)}</EmptyChart>}</article>
      <article className="periscope-panel"><header><div><h2>{greekLabels[greek]} · {greekCopy[greek].unit}</h2><p>{greekMethodology}</p></div><span>{venueState}</span></header>{profilePanelState === 'chart' ? <Chart key={['profile', symbol, mode, mode === 'RAW' ? [...selectedRawVenues].sort().join(',') : '', greek, expiry, dteMax, display, lookback].join('|')} options={profileChartOptions} className="periscope-profile-chart" navigation="y" /> : <EmptyChart detail={profileResource.error ? customerReason(profileResource.error) : null}>{venuePanelCopy('profile', profilePanelState, symbol)}</EmptyChart>}</article>
    </section>
    <section className="periscope-grid periscope-lower">
      <article className="periscope-panel"><header><div><h2>Estimated Market Maker Positions</h2><p>Call and put components derived from public option OI.</p></div><span>{venueState}</span></header>{profilePanelState === 'chart' ? <Chart key={['components', symbol, mode, mode === 'RAW' ? [...selectedRawVenues].sort().join(',') : '', greek, expiry, dteMax, display, lookback].join('|')} options={componentChartOptions} className="periscope-secondary-chart" navigation="y" /> : <EmptyChart detail={profileResource.error ? customerReason(profileResource.error) : null}>{venuePanelCopy('profile', profilePanelState, symbol)}</EmptyChart>}</article>
    </section>
    {historyEvidence.visible && <section className="periscope-history periscope-panel">
      <header><div><h2>{greekCopy[greek].code} History · {greekCopy[greek].unit}</h2><p>Recorded market observations; gaps indicate unavailable snapshots</p></div><span>{historyEvidence.pointCount} POINTS</span></header>
      {historyEvidence.state === 'chart' ? <Chart key={['history', symbol, mode, mode === 'RAW' ? [...selectedRawVenues].sort().join(',') : '', greek, expiry, dteMax, display, lookback].join('|')} options={historyChartOptions} className="periscope-history-chart" navigation="x" /> : <EmptyChart>{historyEvidence.copy}</EmptyChart>}
    </section>}
    <section className="periscope-source periscope-panel">
      <header><div><h2>Source Breakdown</h2><p>Connected sources and sources contributing usable public inputs.</p></div><span>{coverage.connected.length} CONNECTED · {coverage.contributors.length} CONTRIBUTING · {venueState}</span></header>
      <details className="gex-exposure-coverage"><summary>EXPOSURE SOURCES</summary><p><b>Connected:</b> {coverage.connected.length ? coverage.connected.map(venueLabel).join(', ') : 'not reported'}</p><p><b>Contributing:</b> {coverage.contributors.length ? coverage.contributors.map(venueLabel).join(', ') : 'not reported'}</p>{coverage.excluded.map((reason) => <p key={reason}>{reason}</p>)}</details>
      <div className="periscope-source-list">{rows.map((row) => <article className="periscope-source-row" key={row.exchange}><div className="periscope-source-name"><strong>{venueLabel(row.exchange)}</strong><span>{nullableNumeric(row.contracts)?.toLocaleString('en-US') ?? '—'} CONTRACTS · OI {row.oi_notional_usd == null ? '—' : `$${money(row.oi_notional_usd)}`}</span></div>{measures.map(({ key, label }) => { const value = nullableNumeric(row[key]); const width = value == null ? 0 : Math.max(2, Math.min(100, Math.abs(value) / scale * 100)); return <div className={`periscope-source-measure ${dataTone(value)}`} key={key}><span>{label}</span><i><u style={{ width: `${width}%` }} /></i><b>{value == null ? '—' : signedCompact(value)}</b></div> })}</article>)}{!rows.length && <div className="periscope-source-empty" role="status" aria-live="polite">{venuePanelCopy('summary', summaryPanelState, symbol)}</div>}</div>
    </section>
  </main>
}
