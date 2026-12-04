import { useUiState, validUiExpiry } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { ResourceWaitNotice } from '../components/ResourceWaitNotice'
import Highcharts from '../lib/highcharts'
import * as echarts from '../lib/echarts'
import { Suspense, lazy, memo, useCallback, useEffect, useId, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type { ChainRecord, ChainSnapshot, DataMode, InstrumentCatalog, OptionMetricPoint, VolatilitySurfaceSnapshot, VolatilityHistorySource } from '../lib/api'
import { UnderlyingSelect, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { signalColors } from '../lib/palette'
import { optionMeshEchartsWatermark } from '../lib/chartWatermark'
import { copyText } from '../lib/clipboard'
import { bindHighchartsAxisNavigation, bindHighchartsYAxisScaling, resetHighchartsAxes } from '../lib/highchartsYAxisScale'
import { volatilityDisplayResource } from '../lib/marketResources'
import { preloadResource, useTerminalResource } from '../lib/terminalStore'
import { useModalOverlay } from '../lib/useModalOverlay'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { useNearViewport } from '../lib/useNearViewport'
import { customerReason, customerStateLabel, moduleDataState, moduleMissingReasons } from '../lib/moduleStateEvidence'
import './volatility.css'
import './volatility-surface.css'
import './volatility-strike.css'

const viewPublications = ['chain']

export function volatilitySkewMethodLabel(method?: unknown): string {
  return ({ EXACT_25_DELTA: 'Exact 25Δ', INTERPOLATED_25_DELTA: 'Interpolated 25Δ',
    APPROXIMATE_25_DELTA: 'Approximate 25Δ', MATCHED_25_DELTA: 'Legacy 25Δ selection',
    MATCHED_ATM_STRIKE: 'ATM strike' } as Record<string, string>)[typeof method === 'string' ? method : ''] ?? 'Unavailable'
}

type Props = { mode: DataMode; snapshot?: ChainSnapshot | null; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; catalog?: InstrumentCatalog | null; initialSymbol?: string; onSymbolChange?: (symbol: string) => void }
const HISTORY_GAP_LABELS: Record<string, string> = {
  IV_RANK_REQUIRES_252_SESSIONS: 'IV Rank and percentile require 252 verified daily sessions; this history contains 30.',
  CRASH_NOT_RECONSTRUCTED_FROM_MARKS: 'Crash Probability is not reconstructed from model marks; its panel uses the selected live market scope.',
}
const HISTORY_SOURCES: Array<{ value: VolatilityHistorySource; label: string }> = [
  { value: 'recorded', label: 'Multivenue observations' },
  { value: 'okx_reconstructed', label: 'OKX reconstructed history' },
  { value: 'delta_mark', label: 'Delta India mark history · BTC' },
]
function VolatilitySelect({ value, onChange, choices, label, ariaLabel }: { value: string; onChange: (value: string) => void; choices: Array<{ value: string; label: string }>; label: string; ariaLabel: string }) {
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)
  const root = useRef<HTMLDivElement>(null), trigger = useRef<HTMLButtonElement>(null)
  const options = useRef<Array<HTMLButtonElement | null>>([])
  const menuId = useId()
  const currentIndex = Math.max(0, choices.findIndex((source) => source.value === value))
  const close = (restoreFocus = false) => { setOpen(false); if (restoreFocus) trigger.current?.focus() }
  useEffect(() => {
    if (!open) return
    const frame = window.requestAnimationFrame(() => options.current[activeIndex]?.focus())
    const outside = (event: PointerEvent) => { if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false) }
    window.addEventListener('pointerdown', outside)
    return () => { window.cancelAnimationFrame(frame); window.removeEventListener('pointerdown', outside) }
  }, [activeIndex, open])
  return <div ref={root} className={`vol-history-source ${open ? 'is-open' : ''}`} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false) }} onKeyDown={(event) => {
    const index = open ? activeIndex : currentIndex
    const next = event.key === 'ArrowDown' ? (index + 1) % choices.length : event.key === 'ArrowUp' ? (index + choices.length - 1) % choices.length : event.key === 'Home' ? 0 : event.key === 'End' ? choices.length - 1 : null
    if (next != null) { event.preventDefault(); setActiveIndex(next); setOpen(true) }
    else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true) }
  }}>
    <small>{label}</small>
    <button ref={trigger} className="vol-history-trigger" type="button" aria-label={ariaLabel} aria-haspopup="listbox" aria-expanded={open} aria-controls={menuId} data-history-source={label === 'HISTORY' ? value : undefined} onClick={() => { setActiveIndex(currentIndex); setOpen(!open) }}>
      <strong>{choices[currentIndex]?.label}</strong><svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg>
    </button>
    {open && <div className="vol-history-menu" id={menuId} role="listbox" aria-label={label === 'HISTORY' ? 'Volatility history sources' : `${ariaLabel} options`}>{choices.map((source, index) => <button ref={(element) => { options.current[index] = element }} type="button" role="option" tabIndex={-1} aria-label={source.label} aria-selected={source.value === value} className={`${source.value === value ? 'is-selected' : ''} ${activeIndex === index ? 'is-active' : ''}`.trim()} key={source.value} onPointerEnter={() => setActiveIndex(index)} onFocus={() => setActiveIndex(index)} onClick={() => { onChange(source.value); close(true) }}>{source.label}</button>)}</div>}
  </div>
}
function HistorySourceSelect({ value, onChange }: { value: VolatilityHistorySource; onChange: (value: VolatilityHistorySource) => void }) {
  return <VolatilitySelect value={value} onChange={(next) => onChange(next as VolatilityHistorySource)} choices={HISTORY_SOURCES} label="HISTORY" ariaLabel="Volatility history source" />
}
export type Point = [number, number]
export type SeriesSpec = { name: string; data: Array<[number, number | null]>; color: string; type?: 'line' | 'spline' | 'column' | 'bar' | 'area' | 'scatter'; negativeColor?: string; markers?: boolean; showInLegend?: boolean; mouseTracking?: boolean; pointRange?: number; lineWidth?: number; sizes?: number[] }
const FLUX = '#5864ff', FLUX_SOFT = '#8a78ff', AMBER = '#f0c75e'
const finite = (value: unknown) => value == null || value === '' || !Number.isFinite(Number(value)) ? null : Number(value)
export const volatilityIvPercent = (value: unknown) => {
  const n = finite(value)
  // Backend contract: mark_iv/term iv values are already volatility_percent.
  // Keep units strict; reject physically unusable observations instead of converting.
  return n == null || n <= 0 || n >= 500 ? null : n
}
const mean = (values: number[]) => values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null
const median = (values: number[]) => { const sorted = values.filter(Number.isFinite).sort((a, b) => a - b); if (!sorted.length) return null; const m = Math.floor(sorted.length / 2); return sorted.length % 2 ? sorted[m] : (sorted[m - 1] + sorted[m]) / 2 }
export function volatilityIvDistribution(points: Array<[number, number | null]>, reference: number | null) {
  const values = points.map(([, value]) => volatilityIvPercent(value)).filter((value): value is number => value != null)
  if (!values.length) return { bins: [] as Array<{ from: number; to: number; count: number }>, referenceIndex: undefined }
  const domain = reference == null ? values : [...values, reference]
  const low = Math.floor(Math.min(...domain)), high = Math.max(low + 1, Math.ceil(Math.max(...domain)))
  const count = Math.min(12, Math.max(1, Math.ceil(Math.sqrt(values.length)))), width = (high - low) / count
  const bins = Array.from({ length: count }, (_, index) => ({ from: low + index * width, to: low + (index + 1) * width, count: 0 }))
  values.forEach((value) => bins[Math.min(count - 1, Math.max(0, Math.floor((value - low) / width)))].count++)
  return { bins, referenceIndex: reference == null ? undefined : Math.min(count - .5, Math.max(-.5, (reference - low) / width - .5)) }
}

export function volatilityDistributionHistory(snapshot: ChainSnapshot) {
  const source = snapshot.volatility_history?.series.iv_atm
  if (!source?.length) {
    // Legacy rows lack an IV history method. Only the last uninterrupted
    // segment is comparable; do not pool observations across an unknown gap.
    const points = volatilitySeriesPoints(snapshot, 'iv_atm')
    const lastBreak = points.findLastIndex(([, value]) => value == null)
    return points.slice(lastBreak + 1)
  }
  const latest = [...source].reverse().find((row) => volatilityIvPercent(row.value) != null)
  if (!latest) return []
  const compatible = new Set(source.filter((row) => row.scope_id === latest.scope_id && row.history_method === latest.history_method).map((row) => volatilityTimestamp(row.timestamp)))
  return volatilitySeriesPoints(snapshot, 'iv_atm').filter(([timestamp]) => compatible.has(timestamp))
}

export function volatilityIvMatrix(rows: ChainRecord[], metric: 'iv' | 'volume' = 'iv') {
  const cells = new Map<string, { strike: number; expiry: string; dte: number; values: number[] }>()
  for (const row of rows) {
    const strike = finite(row.strike), dte = finite(row.dte), iv = metric === 'iv' ? volatilityIvPercent(row.mark_iv) : finite(row.volume_underlying)
    if (strike == null || strike <= 0 || dte == null || dte <= 0 || !row.expiry || iv == null || iv < 0) continue
    const key = JSON.stringify([row.expiry, strike]), cell = cells.get(key) ?? { strike, expiry: row.expiry, dte, values: [] }
    cell.values.push(iv); cells.set(key, cell)
  }
  const strikes = [...new Set([...cells.values()].map((cell) => cell.strike))].sort((a, b) => a - b)
  const expiryMap = new Map<string, number>()
  cells.forEach((cell) => expiryMap.set(cell.expiry, Math.min(expiryMap.get(cell.expiry) ?? Infinity, cell.dte)))
  const expiries = [...expiryMap].sort((a, b) => a[1] - b[1]).map(([expiry]) => expiry)
  const strikeIndex = new Map(strikes.map((strike, index) => [strike, index])), expiryIndex = new Map(expiries.map((expiry, index) => [expiry, index]))
  return { strikes, expiries, data: [...cells.values()].map((cell) => [strikeIndex.get(cell.strike)!, expiryIndex.get(cell.expiry)!, metric === 'iv' ? median(cell.values)! : cell.values.reduce((sum, value) => sum + value, 0)] as [number, number, number]) }
}

export function volatilityDailySummary(points: Array<[number, number | null]>) {
  const groups = new Map<string, { timestamp: number; values: number[] }>()
  const day = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Paris', year: 'numeric', month: '2-digit', day: '2-digit' })
  points.forEach(([at, value]) => {
    if (value == null || !Number.isFinite(value) || !Number.isFinite(at)) return
    const key = day.format(at), group = groups.get(key) ?? { timestamp: at, values: [] }
    group.timestamp = Math.min(group.timestamp, at); group.values.push(value); groups.set(key, group)
  })
  return [...groups].map(([day, group]) => ({ day, timestamp: group.timestamp, median: median(group.values)!, min: Math.min(...group.values), max: Math.max(...group.values), count: group.values.length })).sort((a, b) => a.timestamp - b.timestamp)
}

export function volatilitySmileSeries(rows: ChainRecord[], expiries: string[], spot: number | null, moneyness: boolean): SeriesSpec[] {
  return expiries.flatMap((expiry, index) => (index === 0 ? ['C', 'P'] : ['ALL']).map((side) => {
    const grouped = new Map<number, number[]>()
    rows.filter((row) => row.expiry === expiry && (side === 'ALL' || volatilityOptionSide(row.option_type) === volatilityOptionSide(side))).forEach((row) => {
      const strike = finite(row.strike), iv = volatilityIvPercent(row.mark_iv)
      if (strike != null && strike > 0 && iv != null && (!moneyness || spot != null && spot > 0)) {
        const x = moneyness ? (strike / spot! - 1) * 100 : strike
        grouped.set(x, [...(grouped.get(x) ?? []), iv])
      }
    })
    return { name: `${expiry} · ${side === 'ALL' ? 'C/P median' : side === 'C' ? 'Calls' : 'Puts'}`, color: index === 0 ? side === 'C' ? signalColors.call : signalColors.put : index === 1 ? FLUX : AMBER, markers: true, data: [...grouped].map(([x, values]) => [x, median(values)!] as Point).sort((a, b) => a[0] - b[0]) }
  }))
}
const std = (values: number[]) => { const average = mean(values); return average == null || values.length < 2 ? null : Math.sqrt(values.reduce((sum, value) => sum + (value - average) ** 2, 0) / (values.length - 1)) }
export const volatilityOptionSide = (value: unknown): 'call' | 'put' | null => {
  const normalized = String(value ?? '').trim().toUpperCase()
  if (normalized === 'C' || normalized === 'CALL') return 'call'
  if (normalized === 'P' || normalized === 'PUT') return 'put'
  return null
}
const compact = (value: number | null, digits = 2) => value == null ? '—' : new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: digits }).format(value)
const pct = (value: number | null | undefined, digits = 2) => value == null ? '—' : `${value.toFixed(digits)}%`
export const volatilityTimestamp = (value: string | null | undefined) => { const n = value ? Date.parse(value) : NaN; return Number.isFinite(n) ? n : null }
export const volatilityUpdatedLabel = (value: string | null | undefined) => {
  const time = volatilityTimestamp(value)
  return time == null ? 'WAITING' : new Date(time).toLocaleTimeString('en-GB', { timeZone: 'Europe/Paris', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}
const sortedUpper = (values: unknown[] | null | undefined) => [...(values ?? [])].map((value) => String(value).trim().toUpperCase()).filter(Boolean).sort()
const sameVenueSet = (left: unknown[] | null | undefined, right: unknown[] | null | undefined) => {
  const a = sortedUpper(left), b = sortedUpper(right)
  return a.length === b.length && a.every((value, index) => value === b[index])
}
export function volatilitySnapshotMatchesScope(snapshot: ChainSnapshot | null | undefined, symbol: string, mode: DataMode, rawVenues: string[]) {
  if (!snapshot || normalizeUnderlying(snapshot.symbol) !== normalizeUnderlying(symbol)) return false
  const scope = String(snapshot.scope ?? snapshot.sync_state ?? snapshot.state ?? '').toUpperCase()
  if (mode === 'RAW') return scope.includes('RAW') && sameVenueSet(snapshot.requested_venues ?? snapshot.meta?.sources?.requested ?? snapshot.venues, rawVenues)
  return scope.includes(mode.toUpperCase())
}
export function volatilityStateEvidence(snapshot: ChainSnapshot | null | undefined, loading: boolean, error?: string | null) {
  const retainedEvidence = volatilityHasRetainedEvidence(snapshot)
  const state = error && !retainedEvidence ? 'ERROR' : moduleDataState(snapshot, loading)
  const reasons = [...moduleMissingReasons(snapshot), ...(snapshot?.meta?.missing_reasons ?? []), ...(snapshot?.missing_reasons ?? [])]
    .map((reason) => String(reason ?? '').trim())
    .filter((reason, index, all) => reason && all.indexOf(reason) === index)
    .map(customerReason)
  const retained = Boolean(error && retainedEvidence)
  const label = retained ? 'LAST AVAILABLE DATA · UPDATE FAILED' : customerStateLabel(state)
  return { state, label, reasons, show: state !== 'READY' || loading || retained || reasons.length > 0 }
}
export function volatilityHasRetainedEvidence(snapshot: ChainSnapshot | null | undefined) {
  if (!snapshot) return false
  if (snapshot.records?.length) return true
  if (snapshot.metric_history?.length) return true
  if (snapshot.surface_history?.some((item) => item.observations?.length)) return true
  if (snapshot.volatility_quant?.term_structure?.length) return true
  if (snapshot.volatility_quant?.iv_distribution_moments?.length) return true
  if (snapshot.volatility_quant?.forward_variance?.length) return true
  const analytics = snapshot.analytics ?? {}
  return Object.values(analytics).some((value) => finite(value) != null)
}
export function volatilityTermState(term: Array<{ iv: number }>) {
  if (term.length < 2) return 'UNAVAILABLE'
  const first = term[0].iv, last = term.at(-1)!.iv
  if (last > first) return 'CONTANGO'
  if (last < first) return 'BACKWARDATION'
  return 'FLAT'
}
export function volatilityTermRows(rows: NonNullable<ChainSnapshot['volatility_quant']>['term_structure'] | null | undefined) {
  return (rows ?? [])
    .map((row) => {
      const dte = finite(row.dte)
      const iv = volatilityIvPercent(row.iv)
      return {
        expiry: row.expiry,
        dte,
        iv,
        callIv: volatilityIvPercent(row.call_iv),
        putIv: volatilityIvPercent(row.put_iv),
      }
    })
    .filter((row): row is { expiry: string; dte: number; iv: number; callIv: number | null; putIv: number | null } => row.dte != null && row.dte > 0 && row.iv != null)
    .sort((a, b) => a.dte - b.dte)
}
export function volatilitySurfaceData(observations: unknown[][], spot: number | null) {
  const admissible = observations
    .map(([strike, dte, iv]) => [finite(strike), finite(dte), volatilityIvPercent(iv)] as [number | null, number | null, number | null])
    .filter((row): row is [number, number, number] => row.every((value) => value != null))
    .filter(([strike, dte, iv]) => Number.isFinite(strike) && Number.isFinite(dte) && Number.isFinite(iv) && strike > 0 && dte >= 0 && dte <= 730 && iv > 0 && iv < 500 && (!spot || (strike >= spot * .55 && strike <= spot * 1.45)))
  const cells = new Map<string, { strike: number; dte: number; values: number[] }>()
  admissible.forEach(([strike, dte, iv]) => { const key = `${strike}:${dte}`; const cell = cells.get(key) ?? { strike, dte, values: [] }; cell.values.push(iv); cells.set(key, cell) })
  const all = [...cells.values()].map(({ strike, dte, values }) => [strike, dte, median(values)!] as [number, number, number]).sort((a, b) => a[1] - b[1] || a[0] - b[0])
  const groups = new Map<number, typeof all>()
  all.forEach((point) => { const group = groups.get(point[1]) ?? []; group.push(point); groups.set(point[1], group) })
  let points = all
  if (all.length > 4000) {
    // Deterministic round-robin distributes the budget across maturities, not venues.
    const selections = [...groups.values()].map((group) => {
      const atm = group.reduce((best, point, index) => Math.abs(point[0] - (spot ?? group[Math.floor(group.length / 2)][0])) < Math.abs(group[best][0] - (spot ?? group[Math.floor(group.length / 2)][0])) ? index : best, 0)
      const order = [...new Set([0, group.length - 1, atm])]
      // Breadth-first interval midpoints keep strikes spread out as the budget fills.
      const intervals = [[0, group.length - 1]]
      for (let i = 0; i < intervals.length; i++) {
        const [left, right] = intervals[i], middle = Math.floor((left + right) / 2)
        if (right - left <= 1) continue
        order.push(middle); intervals.push([left, middle], [middle, right])
      }
      return [...new Set(order)].map((index) => group[index])
    })
    points = []
    for (let index = 0; points.length < 4000; index++) {
      for (const group of selections) { if (group[index]) points.push(group[index]); if (points.length === 4000) break }
    }
    points.sort((a, b) => a[1] - b[1] || a[0] - b[0])
  }
  return { points, admissibleObservations: admissible.length, totalCells: all.length, representedCells: points.length }
}
export function volatilitySurfacePoints(observations: unknown[][], spot: number | null) {
  return volatilitySurfaceData(observations, spot).points
}
export function volatilityPriorSurface(surfaceSnapshots: Array<{ timestamp: string; observations: [number, number, number][] }>, surfaceIndex: string, spot: number | null) {
  const selectedIndex = surfaceIndex === 'current' ? surfaceSnapshots.length : surfaceSnapshots.findIndex((item) => item.timestamp === surfaceIndex)
  if (selectedIndex <= 0) return []
  return volatilitySurfacePoints(surfaceSnapshots[selectedIndex - 1]?.observations ?? [], spot)
}
export const chartHasRenderableSeries = (series: SeriesSpec[]) => series.some((item) => item.data.some(([, y]) => y != null && Number.isFinite(y)))
export function volatilityHistoryPoints(history: OptionMetricPoint[], field: keyof OptionMetricPoint): Array<[number, number | null]> {
  const points: Array<[number, number | null]> = []
  let previous: OptionMetricPoint | undefined
  for (const row of [...history].sort((a, b) => (volatilityTimestamp(a.timestamp) ?? 0) - (volatilityTimestamp(b.timestamp) ?? 0))) {
    const timestamp = volatilityTimestamp(row.timestamp)
    if (timestamp == null) continue
    const priorTime = volatilityTimestamp(previous?.timestamp)
    const incompatible = previous && (previous.scope_id !== row.scope_id || (field === 'skew' && previous.skew_method !== row.skew_method) || ((field === 'realized_vol_30d' || field === 'variance_risk_premium') && previous.realized_vol_method !== row.realized_vol_method))
    if (priorTime != null && (timestamp - priorTime > 30 * 60_000 || incompatible)) points.push([priorTime + 1, null])
    points.push([timestamp, finite(row[field])])
    previous = row
  }
  return points
}
export function volatilityAxisLabel(value: number, interval: number, suffix = '') {
  const digits = Number.isFinite(interval) && interval > 0 ? Math.min(8, Math.max(1, 1 - Math.floor(Math.log10(interval)))) : 2
  const rounded = Number(value.toFixed(digits))
  return `${Highcharts.numberFormat(Object.is(rounded, -0) ? 0 : rounded, digits)}${suffix}`
}
export function volatilityRollingHistory(points: Array<[number, number | null]>, size: number, calculate: (values: number[]) => number | null): Array<[number, number | null]> {
  let window: number[] = []
  return points.map(([timestamp, value]) => {
    if (value == null) { window = []; return [timestamp, null] }
    window.push(value)
    if (window.length > size) window.shift()
    return [timestamp, window.length === size ? calculate(window) : null]
  })
}
export function volatilityRollingProgress(points: Array<[number, number | null]>, required: number) {
  let count = 0
  for (const [, value] of points) count = value == null ? 0 : Math.min(required, count + 1)
  return count
}
export function volatilitySeriesPoints(snapshot: ChainSnapshot, field: keyof OptionMetricPoint): Array<[number, number | null]> {
  const independent = snapshot.volatility_history
  const reconstructed = (snapshot.volatility_history_source ?? 'recorded') !== 'recorded'
  if (reconstructed && independent?.source !== snapshot.volatility_history_source) return []
  if (!independent || (!reconstructed && independent.scope_id !== snapshot.history_scope_id) || !independent.series[String(field)]) return reconstructed ? [] : volatilityHistoryPoints(snapshot.metric_history ?? [], field)
  const points: Array<[number, number | null]> = []
  const cadence = independent.coverage[String(field)]?.cadence_seconds ?? 900
  let previous: (typeof independent.series)[string][number] | undefined
  for (const row of independent.series[String(field)]) {
    const stamp = volatilityTimestamp(row.timestamp), prior = volatilityTimestamp(previous?.timestamp)
    if (stamp == null) continue
    const incompatible = row.scope_id !== previous?.scope_id || row.history_method !== previous?.history_method || (field === 'skew' && row.skew_method !== previous?.skew_method) || ((field === 'realized_vol_30d' || field === 'variance_risk_premium') && row.realized_vol_method !== previous?.realized_vol_method)
    if (prior != null && (stamp - prior > cadence * 2000 || incompatible)) points.push([prior + 1, null])
    points.push([stamp, finite(row.value)])
    previous = row
  }
  return points
}
export function volatilityRankLabel(analytics: NonNullable<ChainSnapshot['analytics']>) {
  const sessions = finite(analytics.iv_rank_sessions), required = finite(analytics.iv_rank_required_sessions)
  return String(analytics.iv_rank_status ?? '').toUpperCase() === 'WARMING' && sessions != null && required != null
    ? `BUILDING HISTORY · ${sessions}/${required}`
    : pct(finite(analytics.iv_rank))
}
export function volatilityRegimeHistory(points: Point[]) {
  return points.map((row, index) => {
    const window = points.slice(Math.max(0, index - 59), index + 1).map((item) => item[1])
    const average = mean(window), deviation = std(window)
    return [row[0], average != null && deviation != null && deviation > 1e-12 ? (row[1] - average) / deviation : null] as [number, number | null]
  }).filter((row): row is Point => row[1] != null)
}
const LazyVolatilitySurface3D = lazy(() => import('./VolatilitySurface3D').then((module) => ({ default: module.VolatilitySurface3D })))

function tooltip(title: string, rows: Array<{ color: string; label: string; value: string }>, utc?: string) { return `<div class="om-chart-tooltip"><span class="om-chart-tooltip__time"${utc ? ` title="${utc} UTC"` : ''}>${title}</span>${rows.map((row) => `<span class="om-chart-tooltip__row"><i style="background:${row.color}"></i><span>${row.label}</span><b>${row.value}</b></span>`).join('')}</div>` }

function IvMatrixChart({ rows, spot, metric = 'iv' }: { rows: ChainRecord[]; spot: number | null; metric?: 'iv' | 'volume' }) {
  const host = useRef<HTMLDivElement>(null), instance = useRef<echarts.EChartsType | null>(null)
  const [side, setSide] = useState('ALL')
  const filtered = useMemo(() => rows.filter((row) => side === 'ALL' || volatilityOptionSide(row.option_type) === volatilityOptionSide(side)), [rows, side])
  const matrix = useMemo(() => volatilityIvMatrix(filtered, metric), [filtered, metric])
  const hasData = matrix.data.length > 0
  useEffect(() => {
    if (!host.current || !hasData) return
    const chart = echarts.init(host.current, undefined, { renderer: 'canvas', devicePixelRatio: Math.min(window.devicePixelRatio, 2) })
    instance.current = chart
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(host.current)
    const reset = () => { chart.dispatchAction({ type: 'dataZoom', start: 0, end: 100 }) }
    host.current.addEventListener('dblclick', reset)
    const element = host.current
    return () => { element.removeEventListener('dblclick', reset); resize.disconnect(); chart.dispose(); instance.current = null }
  }, [hasData])
  useEffect(() => {
    const chart = instance.current
    if (!chart) return
    const previous = (chart.getOption() ?? {}) as { dataZoom?: Array<{ start?: number; end?: number }> }
    const values = matrix.data.map((cell) => cell[2]).sort((a, b) => a - b), nearest = spot == null ? 0 : matrix.strikes.reduce((best, strike, index) => Math.abs(strike - spot) < Math.abs(matrix.strikes[best] - spot) ? index : best, 0)
    const low = values[Math.floor((values.length - 1) * .1)], high = Math.max(low + .0001, values[Math.ceil((values.length - 1) * .9)])
    const initial = initialStrikeWindow(matrix.strikes.length, nearest, 25)
    const label = (expiry: string) => { const stamp = volatilityTimestamp(expiry); return stamp == null ? expiry : new Date(stamp).toLocaleDateString('en-GB', { timeZone: 'Europe/Paris', day: '2-digit', month: 'short', year: '2-digit' }) }
    const escape = (value: string) => value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]!))
    chart.setOption({
      animation: false, backgroundColor: 'transparent', graphic: [optionMeshEchartsWatermark()],
      textStyle: { fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, color: '#aeb1bc' },
      grid: { left: 88, right: 22, top: 20, bottom: 96 },
      xAxis: { type: 'category', data: matrix.strikes.map((strike) => Highcharts.numberFormat(strike, 0)), name: 'Strike · USD', nameLocation: 'middle', nameGap: 30, axisLabel: { hideOverlap: true, color: '#aeb1bc' }, splitArea: { show: true, areaStyle: { color: ['#07080b', '#090a0e'] } } },
      yAxis: { type: 'category', data: matrix.expiries.map(label), axisLabel: { hideOverlap: true, color: '#aeb1bc' }, splitArea: { show: true, areaStyle: { color: ['#07080b', '#090a0e'] } } },
      visualMap: { min: low, max: high, dimension: 2, calculable: false, orient: 'horizontal', left: 'center', bottom: 6, itemWidth: 10, itemHeight: 170, precision: 1, text: [`≥ ${high.toFixed(1)}${metric === 'iv' ? '%' : ''}`, `≤ ${low.toFixed(1)}${metric === 'iv' ? '%' : ''}`], textStyle: { color: '#aeb1bc', fontSize: 9 }, inRange: { color: ['#111184', '#5864ff', '#8a78ff', '#f0c75e'] } },
      dataZoom: [
        { type: 'inside', xAxisIndex: 0, start: previous.dataZoom?.[0]?.start ?? initial.start, end: previous.dataZoom?.[0]?.end ?? initial.end, filterMode: 'none', zoomOnMouseWheel: true, moveOnMouseMove: true },
        { type: 'inside', yAxisIndex: 0, start: previous.dataZoom?.[1]?.start ?? 0, end: previous.dataZoom?.[1]?.end ?? 100, filterMode: 'none', zoomOnMouseWheel: 'shift', moveOnMouseMove: false },
      ],
      tooltip: { trigger: 'item', confine: true, backgroundColor: 'transparent', borderWidth: 0, padding: 0, formatter: (item: { data: [number, number, number] }) => {
        const [strike, expiry, iv] = item.data
        const cohort = filtered.filter((row) => row.expiry === matrix.expiries[expiry] && row.strike === matrix.strikes[strike])
        return tooltip(`${escape(matrix.expiries[expiry])} · OBSERVED`, [
          { color: FLUX, label: 'Strike', value: `$${Highcharts.numberFormat(matrix.strikes[strike], 0)}` },
          { color: FLUX_SOFT, label: metric === 'iv' ? 'Median listed mark IV' : 'Observed volume · underlying units', value: `${iv.toFixed(2)}${metric === 'iv' ? '%' : ''}` },
          { color: AMBER, label: 'Contributors', value: escape([...new Set(cohort.flatMap((row) => String(row.venues ?? row.exchange ?? 'unknown').split(',')))].map(venueLabel).join(' · ')) },
        ])
      } },
      series: [{ id: 'observed-iv', name: metric === 'iv' ? 'Observed mark IV' : 'Observed volume', type: 'heatmap', data: matrix.data, itemStyle: { borderWidth: .5, borderColor: '#030304' }, emphasis: { itemStyle: { borderColor: '#fff', borderWidth: 1 } }, markLine: { silent: true, symbol: 'none', label: { formatter: 'ATM', color: AMBER }, lineStyle: { color: AMBER, type: 'dashed' }, data: spot == null ? [] : [{ xAxis: nearest }] } }],
    })
  }, [matrix, spot, hasData, filtered, metric])
  return <><div className="vol-panel-controls" role="group" aria-label={`${metric === 'iv' ? 'IV matrix' : 'Volume matrix'} option side`}>{['ALL', 'C', 'P'].map((value) => <button type="button" key={value} aria-pressed={side === value} onClick={() => setSide(value)}>{value === 'C' ? 'CALLS' : value === 'P' ? 'PUTS' : 'ALL'}</button>)}</div>{hasData ? <><div className="vol-chart vol-matrix-chart" role="img" aria-label={`Observed ${metric === 'iv' ? 'IV' : 'volume'} matrix: ${matrix.strikes.length} strikes, ${matrix.expiries.length} expiries, ${matrix.data.length} populated cells`} ref={host} /><button className="vol-chart-reset" type="button" onClick={() => instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })}>RESET ZOOM</button></> : <div className="vol-empty">NO OBSERVED {metric === 'iv' ? 'IV' : 'VOLUME'} CELLS FOR THIS MARKET SCOPE</div>}<p className="vol-disclosure">{metric === 'iv' ? 'OBSERVED MARK IV · Median' : 'OBSERVED VOLUME · Sum'} within each exact expiry / strike · Empty cells have no observation · Colour scale saturates at the observed 10th/90th percentiles; tooltips retain exact values · Shift + wheel zooms expiries.</p></>
}

function VolatilitySurfacePlaceholder({ label }: { label: string }) {
  return <div className="vol-surface-empty" role="status" aria-live="polite">{label}</div>
}

function HistoryObservationMap({ points }: { points: Array<[number, number | null]> }) {
  const host = useRef<HTMLDivElement>(null), instance = useRef<echarts.EChartsType | null>(null)
  const cells = useMemo(() => {
    const formatter = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Paris', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23' })
    const groups = new Map<string, { day: string; hour: number; values: number[]; times: number[] }>()
    points.forEach(([at, value]) => {
      if (value == null || !Number.isFinite(value)) return
      const parts = Object.fromEntries(formatter.formatToParts(at).map((part) => [part.type, part.value]))
      const day = `${parts.year}-${parts.month}-${parts.day}`, hour = Number(parts.hour), key = `${day}:${hour}`
      const cell = groups.get(key) ?? { day, hour, values: [], times: [] }
      cell.values.push(value); cell.times.push(at); groups.set(key, cell)
    })
    return [...groups.values()].sort((a, b) => a.times[0] - b.times[0])
  }, [points])
  const hasData = cells.length > 0
  useEffect(() => {
    if (!host.current || !hasData) return
    const chart = echarts.init(host.current, undefined, { renderer: 'canvas', devicePixelRatio: Math.min(window.devicePixelRatio, 2) })
    instance.current = chart
    const resize = new ResizeObserver(() => chart.resize()); resize.observe(host.current)
    const reset = () => chart.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })
    const element = host.current; element.addEventListener('dblclick', reset)
    return () => { element.removeEventListener('dblclick', reset); resize.disconnect(); chart.dispose(); instance.current = null }
  }, [hasData])
  useEffect(() => {
    const chart = instance.current
    if (!chart) return
    const days = [...new Set(cells.map((cell) => cell.day))].sort(), values = cells.map((cell) => Math.abs(median(cell.values)!)), extent = Math.max(.01, ...values)
    const previous = chart.getOption() as { dataZoom?: Array<{ start?: number; end?: number }> }
    chart.setOption({ animation: false, backgroundColor: 'transparent', graphic: [optionMeshEchartsWatermark()],
      grid: { left: 95, right: 25, top: 18, bottom: 60 },
      xAxis: { type: 'category', data: Array.from({ length: 24 }, (_, hour) => `${String(hour).padStart(2, '0')}:00`), axisLabel: { color: '#aeb1bc', interval: 3 }, splitArea: { show: true, areaStyle: { color: ['#111218'] } } },
      yAxis: { type: 'category', data: days, axisLabel: { color: '#aeb1bc', hideOverlap: true }, splitArea: { show: true, areaStyle: { color: ['#111218'] } } },
      visualMap: { min: -extent, max: extent, dimension: 2, orient: 'horizontal', bottom: 0, left: 'center', precision: 2, textStyle: { color: '#aeb1bc' }, inRange: { color: [signalColors.put, '#111184', signalColors.call] } },
      dataZoom: [{ type: 'inside', yAxisIndex: 0, start: previous.dataZoom?.[0]?.start ?? 0, end: previous.dataZoom?.[0]?.end ?? 100, filterMode: 'none' }],
      tooltip: { trigger: 'item', confine: true, backgroundColor: 'transparent', borderWidth: 0, padding: 0, formatter: (item: { data: number[] }) => {
        const cell = cells[item.data[3]]
        return tooltip(`${cell.day} · ${String(cell.hour).padStart(2, '0')}:00 Europe/Paris`, [
          { color: FLUX_SOFT, label: 'Observed skew · median', value: `${median(cell.values)!.toFixed(2)} pp` },
          { color: AMBER, label: 'Actual observations', value: String(cell.values.length) },
        ], `${new Date(Math.min(...cell.times)).toISOString()} — ${new Date(Math.max(...cell.times)).toISOString()}`)
      } },
      series: [{ type: 'heatmap', data: cells.map((cell, index) => [cell.hour, days.indexOf(cell.day), median(cell.values), index]), itemStyle: { borderWidth: .5, borderColor: '#030304' } }],
    })
  }, [cells])
  return hasData ? <><div ref={host} className="vol-chart" role="img" aria-label="Risk reversal day by hour observed coverage" /><button className="vol-chart-reset" type="button" onClick={() => instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })}>RESET ZOOM</button><p className="vol-disclosure">Europe/Paris · Median of actual observations in each hour · Grey cells are missing, not zero. Repeated DST hours are grouped; exact UTC observations remain in the detail.</p></> : <div className="vol-empty">NO VERIFIED SKEW OBSERVATIONS</div>
}

function LazyVolatilitySurface({ observations, previous, deltaMode }: {
  observations: Array<[number, number, number]>
  previous: Array<[number, number, number]>
  deltaMode: boolean
}) {
  const visibility = useNearViewport<HTMLDivElement>('900px')
  return <div ref={visibility.ref} className="vol-surface-renderer">
    {visibility.near ? <Suspense fallback={<VolatilitySurfacePlaceholder label="Loading volatility surface…" />}><LazyVolatilitySurface3D observations={observations} previous={previous} deltaMode={deltaMode} /></Suspense> : <VolatilitySurfacePlaceholder label="Volatility surface will load when it approaches the viewport." />}
  </div>
}

type ChartProps = { series: SeriesSpec[]; xType?: 'datetime' | 'linear' | 'category'; suffix?: string; categories?: string[]; zero?: boolean; height?: number; xUnit?: string; valueDigits?: number; referenceX?: number; tooltipExtra?: { name: string; data: Array<[number, number | null]>; suffix: string }; emptyLabel?: string; inverted?: boolean; yBounds?: [number, number] }
export const Chart = memo(function Chart({ series, xType = 'datetime', suffix = '', categories, zero = false, height = 290, xUnit, valueDigits, referenceX, tooltipExtra, emptyLabel = 'NO CHART DATA AVAILABLE FOR THIS FACTUAL SCOPE', inverted = false, yBounds }: ChartProps) {
  const visibility = useNearViewport<HTMLDivElement>()
  const host = visibility.ref
  const instance = useRef<Highcharts.Chart | null>(null)
  const labels = useRef(categories)
  labels.current = categories
  const extra = useRef(tooltipExtra)
  extra.current = tooltipExtra
  const hasData = chartHasRenderableSeries(series)
  useEffect(() => {
    if (!host.current || !hasData || !visibility.near) return
    const chart: Highcharts.Chart = Highcharts.chart(host.current, {
      chart: { inverted: inverted || series.some((item) => item.type === 'bar'), backgroundColor: 'transparent', animation: false, reflow: true, spacing: [12, 12, 8, 8], margin: [42, 62, 64, inverted ? 100 : 66], style: { fontFamily: 'Futura, "Futura PT", sans-serif' } },
      time: { timezone: 'Europe/Paris' },
      accessibility: { enabled: true }, credits: { enabled: false }, exporting: { enabled: false }, title: { text: undefined },
      legend: { enabled: true, align: 'right', verticalAlign: 'top', y: -8, symbolWidth: 18, symbolHeight: 2, itemDistance: 13, itemStyle: { color: '#bfc1ca', fontSize: '9px', fontWeight: '500', fontFamily: 'Futura, "Futura PT", sans-serif' }, itemHoverStyle: { color: '#fff' }, itemHiddenStyle: { color: '#51535d' } },
      xAxis: { type: xType, categories, title: { text: xUnit, style: { color: '#aeb1bc', fontSize: '10px' } }, gridLineWidth: 0, lineColor: '#30323a', tickColor: '#30323a', labels: { rotation: 0, step: categories && !inverted ? Math.max(1, Math.ceil(categories.length / 6)) : 1, style: { color: '#aeb1bc', fontSize: '10px' }, formatter: function () { if (xType === 'datetime') return this.axis.chart.time.dateFormat((this.axis.max ?? 0) - (this.axis.min ?? 0) < 86_400_000 ? '%H:%M' : (this.axis.max ?? 0) - (this.axis.min ?? 0) <= 2 * 86_400_000 ? '%d %b %H:%M' : '%d %b', Number(this.value)); const value = String(this.value); return /^\d{4}-\d{2}-\d{2}/.test(value) ? new Date(value).toLocaleDateString('en-GB', { timeZone: 'Europe/Paris', day: '2-digit', month: 'short' }) : value } }, crosshair: { color: 'rgba(205,211,235,.45)', dashStyle: 'ShortDot', width: 1 } },
      yAxis: { minTickInterval: valueDigits === 0 ? 1 : undefined, gridLineColor: 'rgba(255,255,255,.075)', title: { text: undefined }, labels: { style: { color: '#aeb1bc', fontSize: '10px' }, formatter: function () { if (valueDigits === 0) return Highcharts.numberFormat(Number(this.value), 0); return volatilityAxisLabel(Number(this.value), (this.axis as Highcharts.Axis & { tickInterval: number }).tickInterval, suffix) } }, plotLines: zero ? [{ value: 0, color: 'rgba(214,219,237,.38)', dashStyle: 'ShortDot', width: 1 }] : [] },
      tooltip: { useHTML: true, shared: true, outside: false, backgroundColor: 'transparent', borderWidth: 0, shadow: false, formatter: function () { const label = xType === 'datetime' ? `${this.series.chart.time.dateFormat('%d %b %Y · %H:%M', Number(this.x))} Europe/Paris` : labels.current?.[Number(this.x)] ?? `${this.x}${xUnit ? ` ${xUnit}` : ''}`; const rows = (this.points ?? []).filter((point) => point.x === this.x && point.y != null).map((point) => ({ color: String(point.color), label: point.series.name, value: `${Highcharts.numberFormat(Number(point.y), valueDigits ?? (suffix ? 2 : 6))}${suffix}` })); const value = extra.current?.data.find(([x]) => x === this.x)?.[1]; if (value != null && extra.current) rows.push({ color: FLUX_SOFT, label: extra.current.name, value: `${Highcharts.numberFormat(value, 2)}${extra.current.suffix}` }); return tooltip(label, rows, xType === 'datetime' ? new Date(Number(this.x)).toISOString() : undefined) } },
      plotOptions: { series: { animation: false, connectNulls: false, states: { hover: { lineWidthPlus: 0, halo: { size: 3, opacity: .12 } }, inactive: { opacity: .28 } }, marker: { enabled: false } }, column: { borderWidth: 0, groupPadding: .08, pointPadding: .05, maxPointWidth: 22 } },
      series: [],
    })
    instance.current = chart
    const resize = new ResizeObserver(([entry]) => {
      const width = Math.floor(entry.contentRect.width)
      const nextHeight = Math.floor(entry.contentRect.height)
      if (width > 0 && nextHeight > 0) chart.setSize(width, nextHeight, false)
    })
    resize.observe(host.current)
    const unbindXAxis = bindHighchartsAxisNavigation(chart, chart.xAxis)
    const unbindYAxisScale = bindHighchartsYAxisScaling(chart, chart.yAxis, false)
    return () => { instance.current = null; unbindXAxis(); unbindYAxisScale(); resize.disconnect(); chart.destroy() }
    // Options are fixed for a panel; incoming data is updated below, never remounted.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasData, visibility.near])
  useEffect(() => {
    const chart = instance.current
    if (!chart) return
    const names = new Set(series.map((item) => item.name))
    chart.series.slice().filter((item) => !names.has(item.name)).forEach((item) => item.remove(false))
    series.forEach((item) => {
      const existing = chart.series.find((value) => value.name === item.name)
      const data = item.data.map(([x, y], index) => ({ x, y, marker: { enabled: y != null && (item.markers || item.data[index - 1]?.[1] == null && item.data[index + 1]?.[1] == null), radius: item.sizes?.[index] ?? 3 } }))
      if (existing) existing.setData(data, false, false, false)
      else chart.addSeries({ id: item.name, type: item.type ?? 'line', name: item.name, data, color: item.color, negativeColor: item.negativeColor, threshold: 0, lineWidth: item.lineWidth ?? 2, fillOpacity: .32, showInLegend: item.showInLegend ?? true, enableMouseTracking: item.mouseTracking ?? true, pointRange: item.pointRange, ...(item.pointRange != null ? { groupPadding: 0, pointPadding: 0, grouping: false, maxPointWidth: undefined } : {}) } as Highcharts.SeriesOptionsType, false)
    })
    if (yBounds) chart.yAxis[0].update({ min: yBounds[0], max: yBounds[1], startOnTick: false, endOnTick: false }, false)
    if (categories) { chart.xAxis[0].setCategories(categories, false); chart.xAxis[0].update({ labels: { step: inverted ? 1 : Math.max(1, Math.ceil(categories.length / 6)) } }, false) }
    // Highstock 13.1.1 exports these axis methods at runtime but omits their declarations.
    const referenceAxis = chart.xAxis[0] as Highcharts.Axis & {
      removePlotLine?(id: string): void
      addPlotLine(options: Highcharts.XAxisPlotLinesOptions): Highcharts.PlotLineOrBand | undefined
    }
    referenceAxis.removePlotLine?.('iv-reference')
    if (referenceX != null) referenceAxis.addPlotLine({ id: 'iv-reference', value: referenceX, color: AMBER, width: 1, dashStyle: 'ShortDash', zIndex: 4, label: { text: 'Latest IV', rotation: 0, style: { color: AMBER, fontSize: '9px' } } })
    chart.redraw(false)
  }, [categories, series, hasData, referenceX, yBounds, visibility.near])
  if (!hasData) return <div className="vol-empty" role="status" aria-live="polite">{emptyLabel}</div>
  return <><div className="vol-chart" ref={host} style={{ '--vol-chart-height': `${height}px` } as CSSProperties} /><button className="vol-chart-reset" type="button" onClick={() => resetHighchartsAxes(instance.current, instance.current ? [...instance.current.xAxis, ...instance.current.yAxis] : [])}>RESET ZOOM</button></>
}, (a, b) => a.inverted === b.inverted && JSON.stringify(a.yBounds) === JSON.stringify(b.yBounds) && a.valueDigits === b.valueDigits && JSON.stringify(a.tooltipExtra) === JSON.stringify(b.tooltipExtra) && a.referenceX === b.referenceX && a.emptyLabel === b.emptyLabel && a.xType === b.xType && a.suffix === b.suffix && a.zero === b.zero && a.height === b.height && a.xUnit === b.xUnit && JSON.stringify(a.categories) === JSON.stringify(b.categories) && JSON.stringify(a.series) === JSON.stringify(b.series))

type StrikeBucket = { strike: number; venue: string; callOi: number | null; putOi: number | null; callVol: number | null; putVol: number | null; missing: number; reasons: Set<string> }

const addNullable = (current: number | null, value: number) => (current ?? 0) + value
const strikeMetric = (row: ChainRecord, variant: 'oi' | 'volume') => {
  const value = variant === 'oi' ? finite(row.open_interest_underlying) : finite(row.volume_underlying)
  return value == null || value < 0 ? null : value
}
const signedBar = (value: number | null, sign = 1) => value == null ? null : value * sign
const compactStrikeAxis = (value: number | null) => {
  if (value == null || !Number.isFinite(value)) return '—'
  const absolute = Math.abs(value)
  const formatted = absolute >= 1e9 ? `${Highcharts.numberFormat(absolute / 1e9, 1)}B` : absolute >= 1e6 ? `${Highcharts.numberFormat(absolute / 1e6, 1)}M` : absolute >= 1e3 ? `${Highcharts.numberFormat(absolute / 1e3, 1)}K` : Highcharts.numberFormat(absolute, 0)
  return value < 0 ? `−${formatted}` : formatted
}

export function volatilityStrikeBuckets(rows: ChainRecord[], variant: 'oi' | 'volume') {
  const grouped = new Map<string, StrikeBucket>()
  rows.forEach((row) => {
    const strike = finite(row.strike)
    if (strike == null || strike <= 0) return
    const key = String(strike)
    const bucket = grouped.get(key) ?? { strike, venue: 'AGG', callOi: null, putOi: null, callVol: null, putVol: null, missing: 0, reasons: new Set<string>() }
    const side = volatilityOptionSide(row.option_type)
    const value = strikeMetric(row, variant)
    if (side == null) {
      bucket.missing += 1
      bucket.reasons.add('option_type_unavailable')
    } else if (value == null) {
      bucket.missing += 1
      bucket.reasons.add(variant === 'oi' ? 'open_interest_underlying_unavailable' : 'volume_underlying_unavailable')
    } else if (variant === 'oi' && side === 'call') bucket.callOi = addNullable(bucket.callOi, value)
    else if (variant === 'oi' && side === 'put') bucket.putOi = addNullable(bucket.putOi, value)
    else if (variant === 'volume' && side === 'call') bucket.callVol = addNullable(bucket.callVol, value)
    else if (variant === 'volume' && side === 'put') bucket.putVol = addNullable(bucket.putVol, value)
    grouped.set(key, bucket)
  })
  return [...grouped.values()].sort((left, right) => left.strike - right.strike || left.venue.localeCompare(right.venue))
}

function initialStrikeWindow(length: number, focusIndex: number, visible: number) {
  if (length <= visible) return { start: 0, end: 100 }
  const startIndex = Math.max(0, Math.min(length - visible, focusIndex - Math.floor(visible / 2)))
  return { start: startIndex / length * 100, end: (startIndex + visible) / length * 100 }
}

function StrikeDistributionChart({ rows, spot, variant }: { rows: ChainRecord[]; spot: number | null; variant: 'oi' | 'volume' }) {
  const host = useRef<HTMLDivElement>(null)
  const instance = useRef<ReturnType<typeof echarts.init> | null>(null)
  const observer = useRef<ResizeObserver | null>(null)
  const buckets = useMemo(() => volatilityStrikeBuckets(rows, variant), [rows, variant])
  const hasMeasured = buckets.some((bucket) => variant === 'oi' ? bucket.callOi != null || bucket.putOi != null : bucket.callVol != null || bucket.putVol != null)

  useEffect(() => {
    if (!host.current || !buckets.length || !hasMeasured) {
      observer.current?.disconnect(); instance.current?.dispose(); observer.current = null; instance.current = null
      return
    }
    const previous = instance.current?.getOption() as { dataZoom?: Array<{ start: number; end: number }>; legend?: Array<{ selected?: Record<string, boolean> }> } | undefined
    const chart = instance.current ?? echarts.init(host.current, undefined, { renderer: 'canvas', devicePixelRatio: Math.min(window.devicePixelRatio, 2) })
    instance.current = chart
    const labels = buckets.map((bucket) => Highcharts.numberFormat(bucket.strike, 0))
    const nearestIndex = spot == null ? Math.floor(buckets.length / 2) : buckets.reduce((best, bucket, index) => Math.abs(bucket.strike - spot) < Math.abs(buckets[best].strike - spot) ? index : best, 0)
    const nearestLabel = labels[nearestIndex]
    const visibleWindow = previous?.dataZoom?.[0] ?? initialStrikeWindow(buckets.length, nearestIndex, variant === 'oi' ? 11 : 28)
    const common = {
      backgroundColor: 'transparent', animation: false,
      graphic: [optionMeshEchartsWatermark()],
      textStyle: { color: '#d7d8de', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10 },
      legend: { top: 12, left: 6, itemWidth: 12, itemHeight: 7, itemGap: 16, icon: 'roundRect', selectedMode: true, textStyle: { color: '#c9cbd3', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, fontWeight: 500 } },
      tooltip: {
        trigger: 'axis', confine: true, appendToBody: false, backgroundColor: 'transparent', borderWidth: 0, padding: 0,
        axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(88,100,255,.075)' } },
        formatter: (params: Array<{ axisValueLabel?: string; seriesName?: string; value?: unknown; color?: string }>) => tooltip(params[0]?.axisValueLabel ?? '', params.map((item) => ({ color: String(item.color), label: item.seriesName ?? '', value: compactStrikeAxis(finite(item.value)) }))),
      },
    }
    const spotLine = nearestLabel && spot != null ? {
      symbol: 'none', silent: true,
      label: { show: false },
      lineStyle: { color: '#5864ff', width: 1, type: 'dashed', opacity: .95 },
      data: variant === 'oi' ? [{ yAxis: nearestLabel }] : [{ xAxis: nearestLabel }],
    } : undefined
    chart.setOption(variant === 'oi' ? {
      ...common,
      grid: { left: 62, right: 44, top: 44, bottom: 54, containLabel: false },
      xAxis: { type: 'value', axisLine: { lineStyle: { color: '#363841' } }, axisTick: { show: false }, axisLabel: { color: '#aeb1bc', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, formatter: (value: number) => compactStrikeAxis(value), margin: 13 }, splitLine: { lineStyle: { color: 'rgba(113,118,134,.28)', type: 'dashed', width: 1 } } },
      yAxis: { type: 'category', data: labels, axisLine: { show: true, onZero: true, lineStyle: { color: 'rgba(239,82,107,.68)', type: 'dashed', width: 1 } }, axisTick: { show: false }, axisLabel: { color: '#aeb1bc', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, margin: 10 }, splitLine: { show: false } },
      dataZoom: [{ type: 'inside', yAxisIndex: 0, start: visibleWindow.start, end: visibleWindow.end, filterMode: 'filter', zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false }],
      series: [
        { name: 'Put OI · underlying units', type: 'bar', data: buckets.map((bucket) => signedBar(bucket.putOi, -1)), barWidth: 6, itemStyle: { color: signalColors.put } },
        { name: 'Call OI · underlying units', type: 'bar', data: buckets.map((bucket) => bucket.callOi), barWidth: 6, itemStyle: { color: signalColors.call } },
      ],
    } : {
      ...common,
      grid: { left: 74, right: 34, top: 48, bottom: 54, containLabel: false },
      xAxis: { type: 'category', data: labels, axisLine: { lineStyle: { color: '#363841' } }, axisTick: { show: false }, axisLabel: { color: '#d2d3da', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, margin: 13, hideOverlap: true, formatter: (value: string) => value === nearestLabel ? `{spot|${value}}` : value, rich: { spot: { color: '#fff', backgroundColor: '#111184', borderColor: '#5864ff', borderWidth: 1, borderRadius: 2, padding: [3, 5], fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, fontWeight: 600 } } }, splitLine: { show: false } },
      yAxis: { type: 'value', axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#aeb1bc', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10, formatter: (value: number) => compactStrikeAxis(value) }, splitLine: { lineStyle: { color: 'rgba(255,255,255,.075)' } } },
      dataZoom: [{ type: 'inside', xAxisIndex: 0, start: visibleWindow.start, end: visibleWindow.end, filterMode: 'filter', zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false }],
      series: [
        { name: 'Call volume · underlying units', type: 'bar', stack: 'volume', data: buckets.map((bucket) => bucket.callVol), barMinWidth: 5, barMaxWidth: 20, itemStyle: { color: signalColors.call }, markLine: spotLine },
        { name: 'Put volume · underlying units', type: 'bar', stack: 'volume', data: buckets.map((bucket) => bucket.putVol), barMinWidth: 5, barMaxWidth: 20, itemStyle: { color: signalColors.put } },
      ],
    } as echarts.EChartsOption, true)
    if (previous?.legend?.[0]?.selected) chart.setOption({ legend: { selected: previous.legend[0].selected } })
    if (!observer.current) {
      observer.current = new ResizeObserver(() => chart.resize())
      observer.current.observe(host.current)
    }
  }, [buckets, hasMeasured, spot, variant])
  useEffect(() => () => { observer.current?.disconnect(); instance.current?.dispose(); observer.current = null; instance.current = null }, [])

  if (!buckets.length) return <div className="vol-strike-empty">No strike-level observations are available for this scope.</div>
  if (!hasMeasured) return <div className="vol-strike-empty">Strike observations exist, but {variant === 'oi' ? 'underlying open-interest' : 'underlying volume'} fields are unavailable for this scope.</div>
  const missing = buckets.reduce((sum, bucket) => sum + bucket.missing, 0)
  const reasons = [...new Set(buckets.flatMap((bucket) => [...bucket.reasons]))].sort()
  const reasonText = reasons.map((reason) => reason === 'volume_underlying_unavailable'
    ? 'Underlying volume is not supplied for these contracts; observed volumes remain displayed.'
    : reason === 'open_interest_underlying_unavailable'
      ? 'Underlying open interest is not supplied for these contracts; observed positions remain displayed.'
      : 'Option side is not supplied for these contracts.').join(' ')
  const reset = () => { instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 }) }
  return <div className="vol-strike-shell"><div className={`vol-strike-chart is-${variant}`} ref={host} onDoubleClick={reset} aria-label={variant === 'oi' ? 'Call and put underlying open interest by strike' : 'Call and put underlying option volume by strike'} />{missing > 0 && <p className="vol-strike-note" title={reasonText} aria-label={`${missing} strike profile values unavailable. ${reasonText}`}>LIMITED DATA · {missing} VALUES UNAVAILABLE · {reasonText}</p>}</div>
}

function SurfaceRange({ label, domain, value, suffix, onChange }: { label: string; domain: [number, number]; value: [number, number]; suffix?: string; onChange: (next: [number, number]) => void }) {
  const span = Math.max(domain[1] - domain[0], 1)
  const step = label === 'DTE RANGE' ? 1 : Math.max(.01, span / 500)
  const left = (value[0] - domain[0]) / span * 100
  const right = (value[1] - domain[0]) / span * 100
  return <div className="vol-surface-range"><b>{label}</b><output>{Highcharts.numberFormat(value[0], 0)}</output><div className="vol-surface-range__track" style={{ '--range-start': `${left}%`, '--range-end': `${right}%` } as CSSProperties}><input aria-label={`${label} minimum`} type="range" min={domain[0]} max={domain[1]} step={step} value={value[0]} onChange={(event) => onChange([Math.min(Number(event.target.value), value[1]), value[1]])} /><input aria-label={`${label} maximum`} type="range" min={domain[0]} max={domain[1]} step={step} value={value[1]} onChange={(event) => onChange([value[0], Math.max(Number(event.target.value), value[0])])} /></div><output>{Highcharts.numberFormat(value[1], 0)}</output><span>{Highcharts.numberFormat(value[0], 0)} – {Highcharts.numberFormat(value[1], 0)}{suffix ? ` ${suffix}` : ''}</span></div>
}

function Panel({ id, title, subtitle, children, wide = false }: { id?: string; title: string; subtitle: string; children: ReactNode; wide?: boolean }) {
  const [expanded, setExpanded] = useState(false), [info, setInfo] = useState(false)
  const modalRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  useModalOverlay({ active: expanded, rootRef: modalRef, initialFocusRef: closeRef, onDismiss: () => setExpanded(false) })
  const content = <><header className="vol-panel-head"><div><h2>{title}</h2>{info && <p>{subtitle}</p>}</div><div><button ref={closeRef} type="button" onClick={() => setExpanded((value) => !value)}>{expanded ? 'CLOSE' : 'ENLARGE'}</button><button type="button" className={info ? 'is-active' : ''} onClick={() => setInfo((value) => !value)}>INFO</button></div></header>{children}<footer><span>Wheel zoom · shift + drag pan</span><small>Observed metrics · surface interpolation labelled</small></footer></>
  return <><article id={id} className={`vol-panel${wide || id === 'vol-surface' ? ' is-wide' : ''}`}>{content}</article>{expanded && <div ref={modalRef} className="vol-modal" role="dialog" aria-modal="true" aria-label={`${title} enlarged chart`} onMouseDown={(event) => event.target === event.currentTarget && setExpanded(false)}><article className="vol-panel is-expanded">{content}</article></div>}</>
}
function Metric({ label, value, tone }: { label: string; value: string; tone?: 'call' | 'put' | 'flux' }) { return <div className={`vol-metric ${tone ? `is-${tone}` : ''}`}><span>{label}</span><b>{value}</b></div> }

function IvCohortDistribution({ rows }: { rows: ChainRecord[] }) {
  const [open, setOpen] = useState(false), [expiry, setExpiry] = useState('')
  const expiries = useMemo(() => [...new Set(rows.map((row) => row.expiry).filter((value): value is string => !!value))].sort(), [rows])
  const selected = expiries.includes(expiry) ? expiry : expiries[0]
  const distribution = useMemo(() => volatilityIvDistribution(rows.filter((row) => row.expiry === selected).map((row, index) => [index, volatilityIvPercent(row.mark_iv)]), null), [rows, selected])
  return <div className="vol-data-detail"><button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>IV COHORT DISTRIBUTION</button>{open && <><div className="vol-panel-controls"><VolatilitySelect label="EXPIRY" ariaLabel="IV distribution expiry" value={selected ?? ''} onChange={setExpiry} choices={expiries.map((value) => ({ value, label: volatilityUpdatedLabel(value) }))} /></div><Chart valueDigits={0} xType="category" categories={distribution.bins.map((bin) => `${bin.from.toFixed(1)}–${bin.to.toFixed(1)}%`)} xUnit="Observed mark IV · %" series={[{ name: 'Listed IV observations', data: distribution.bins.map((bin, index) => [index, bin.count]), color: FLUX, type: 'column' }]} /><p className="vol-disclosure">{distribution.bins.reduce((sum, bin) => sum + bin.count, 0)} actual listed IV observations · Cross-sectional, not historical.</p></>}</div>
}

export function volatilityFreshnessLabel(snapshot: ChainSnapshot, updating: boolean, error: string | null | undefined, now = Date.now()) {
  if (!volatilityHasRetainedEvidence(snapshot)) return updating ? 'UPDATING' : 'NO DATA'
  const timestamp = volatilityTimestamp(snapshot.updated_at)
  const age = timestamp == null ? null : Math.max(0, (now - timestamp) / 1000)
  if (error || age == null || age > 600) return `LAST AVAILABLE · ${volatilityUpdatedLabel(snapshot.updated_at)}`
  return age <= 120 ? 'LIVE' : 'DELAYED'
}
function VolatilityFreshness({ snapshot, updating, error }: { snapshot: ChainSnapshot; updating: boolean; error?: string | null }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer) }, [])
  const timestamp = volatilityTimestamp(snapshot.updated_at)
  const age = timestamp == null ? 'age unavailable' : `${Math.max(0, Math.floor((now - timestamp) / 1000))}s old`
  return <span title={`Market observation: ${snapshot.updated_at ?? 'unavailable'} UTC`}>{volatilityFreshnessLabel(snapshot, updating, error, now)}{updating || snapshot.updating ? ' · UPDATING' : ''} · {volatilityUpdatedLabel(snapshot.updated_at)} Europe/Paris · {age}</span>
}
export function volatilityMatchedPrior(current: VolatilitySurfaceSnapshot, prior: VolatilitySurfaceSnapshot | undefined): Array<[number, number, number]> {
  if (!prior?.points || !current.points || !current.scope_id || current.scope_id !== prior.scope_id || !current.method || current.method !== prior.method) return []
  if (volatilityTimestamp(prior.timestamp) == null || Date.parse(prior.timestamp) >= Date.parse(current.timestamp)) return []
  const values = new Map(prior.points.map((point) => [`${point.expiry}:${point.strike}`, point.iv]))
  return current.points.flatMap((point) => { const previous = values.get(`${point.expiry}:${point.strike}`); return previous == null || !Number.isFinite(previous) ? [] : [[point.strike, point.dte, previous] as [number, number, number]] })
}

export function volatilityCurrentSurface(rows: ChainRecord[], spot: number | null) {
  const cells = new Map<string, { strike: number; expiry: string; dtes: number[]; ivs: number[] }>()
  for (const row of rows) {
    const strike = finite(row.strike), dte = finite(row.dte), iv = volatilityIvPercent(row.mark_iv)
    if (!row.expiry || strike == null || strike <= 0 || dte == null || dte < 0 || dte > 730 || iv == null || (spot && (strike < spot * .55 || strike > spot * 1.45))) continue
    const key = JSON.stringify([row.expiry, strike]), cell = cells.get(key) ?? { strike, expiry: row.expiry, dtes: [], ivs: [] }
    cell.dtes.push(dte); cell.ivs.push(iv); cells.set(key, cell)
  }
  const all = [...cells.values()].map((cell) => ({ strike: cell.strike, expiry: cell.expiry, dte: median(cell.dtes)!, iv: median(cell.ivs)! })).sort((a, b) => a.dte - b.dte || a.strike - b.strike || a.expiry.localeCompare(b.expiry))
  const surface = volatilitySurfaceData(all.map((point) => [point.strike, point.dte, point.iv]), spot)
  const represented = new Set(surface.points.map(([strike, dte]) => `${strike}:${dte}`))
  return { observations: surface.points, points: all.filter((point) => represented.has(`${point.strike}:${point.dte}`)), surface_counts: { admissible_observations: [...cells.values()].reduce((sum, cell) => sum + cell.ivs.length, 0), total_cells: all.length, represented_cells: surface.points.length } }
}

export function VolatilityModule({ mode, snapshot: seedSnapshot, sessionId, rawVenues, availableVenues, onRawVenuesChange, catalog, initialSymbol, onSymbolChange }: Props) {
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? seedSnapshot?.symbol) || 'BTC')
  const [historyDays, setHistoryDays] = useUiState('historyDays', 30)
  const [historySource, setHistorySource] = useUiState<VolatilityHistorySource>('historySource', 'recorded', `volatility-history:${symbol}`)
  const [termAll, setTermAll] = useUiState('termAll', false), [moneyness, setMoneyness] = useUiState('moneyness', false)
  const [compareTerm, setCompareTerm] = useUiState('compareTerm', false)
  const [smileExpiry, setSmileExpiry] = useUiState('smileExpiry', ''), [smileCompare, setSmileCompare] = useUiState('smileCompare', ''), [smileCompare2, setSmileCompare2] = useUiState('smileCompare2', '')
  const [profileExpiry, setProfileExpiry] = useUiState('profileExpiry', 'ALL')
  const [skewMap, setSkewMap] = useUiState('skewMap', false), [volumeMap, setVolumeMap] = useUiState('volumeMap', false)
  const [surfaceCut, setSurfaceCut] = useUiState('surfaceCut', ''), [surfaceStrikeCut, setSurfaceStrikeCut] = useUiState('surfaceStrikeCut', '')
  const appliedInitialSymbol = useRef(initialSymbol)
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const toggleVenue = (venue: string) => {
    const next = selectedRawVenues.includes(venue) ? selectedRawVenues.filter((item) => item !== venue) : [...selectedRawVenues, venue]
    if (next.length) onRawVenuesChange(next)
  }
  const descriptor = useMemo(() => volatilityDisplayResource(mode, sessionId, rawVenues, symbol, false, historyDays, historySource), [mode, rawVenues, sessionId, symbol, historyDays, historySource])
  const resource = useTerminalResource(descriptor)
  const surfaceVisibility = useNearViewport<HTMLDivElement>('900px')
  const surfaceDescriptor = useMemo(() => volatilityDisplayResource(mode, sessionId, rawVenues, symbol, true, historyDays), [mode, rawVenues, sessionId, symbol, historyDays])
  const surfaceResource = useTerminalResource(surfaceDescriptor, { enabled: surfaceVisibility.near })
  const snapshot = useMemo<ChainSnapshot>(() => {
    if (volatilitySnapshotMatchesScope(resource.value, symbol, mode, selectedRawVenues) && (resource.value?.volatility_history_source ?? 'recorded') === historySource) return resource.value!
    if (seedSnapshot && volatilitySnapshotMatchesScope(seedSnapshot, symbol, mode, selectedRawVenues)) return historySource === 'recorded' ? seedSnapshot : { ...seedSnapshot, volatility_history: undefined, metric_history: [], volatility_history_source: historySource }
    return { symbol, scope: mode, venues: mode === 'RAW' ? rawVenues : [], state: resource.loading ? 'SYNCHRONIZING' : 'UNAVAILABLE', updated_at: null, records: [], volatility_history_source: historySource }
  }, [historySource, mode, rawVenues, selectedRawVenues, resource.loading, resource.value, seedSnapshot, symbol])
  const rows = snapshot.records, analytics = snapshot.analytics ?? {}
  const [surfaceIndex, setSurfaceIndex] = useState('current'), [surfaceDelta, setSurfaceDelta] = useState(false)
  const [copyMessage, setCopyMessage] = useState<string | null>(null)
  const loading = resource.loading || resource.refreshing
  const error = resource.error
  const refresh = useCallback(() => {
    void resource.refresh().catch(() => undefined)
    if (surfaceVisibility.near) void surfaceResource.refresh().catch(() => undefined)
  }, [resource.refresh, surfaceResource.refresh, surfaceVisibility.near])
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) { setSymbol(next); setSurfaceIndex('current'); setSurfaceDelta(false) }
  }, [initialSymbol, symbol])
  const selectSymbol = useCallback((value: string) => {
    const next = normalizeUnderlying(value) || 'BTC'
    if (next === symbol) return
    setSymbol(next)
    onSymbolChange?.(next)
    setSurfaceIndex('current')
    setSurfaceDelta(false)
  }, [onSymbolChange, symbol])
  useMarketUpdateRefresh(refresh, 5_000, undefined, 60_000, viewPublications)
  const spot = useMemo(() => median(rows.map((row) => finite(row.underlying_price)).filter((value): value is number => value != null && value > 0)), [rows])
  const expiries = useMemo(() => [...new Set(rows.map((row) => String(row.expiry ?? '')).filter(Boolean))].sort(), [rows])
  const ivs = useMemo(() => rows.map((row) => volatilityIvPercent(row.mark_iv)).filter((value): value is number => value != null), [rows])
  const medianIv = median(ivs), maxIv = ivs.length ? Math.max(...ivs) : null
  const term = useMemo(() => volatilityTermRows(snapshot.volatility_quant?.term_structure), [snapshot.volatility_quant?.term_structure])
  const displayedTerm = useMemo(() => term.filter((row) => termAll || row.dte <= 90), [term, termAll])
  const primaryExpiry = expiries.includes(smileExpiry) ? smileExpiry : term.reduce<string>((best, row) => !best || Math.abs(row.dte - 30) < Math.abs((term.find((other) => other.expiry === best)?.dte ?? Infinity) - 30) ? row.expiry : best, '') || expiries[0]
  useEffect(() => {
    if (!expiries.length) return
    const next = validUiExpiry(profileExpiry, expiries, 'ALL')
    if (next !== profileExpiry) setProfileExpiry(next)
    if (smileCompare && !expiries.includes(smileCompare)) setSmileCompare('')
    if (smileCompare2 && !expiries.includes(smileCompare2)) setSmileCompare2('')
  }, [expiries, profileExpiry, smileCompare, smileCompare2])
  const expiryChoices = useMemo(() => expiries.map((expiry) => ({ value: expiry, label: new Date(expiry).toLocaleString('en-GB', { timeZone: 'Europe/Paris', day: '2-digit', month: 'short', year: '2-digit', hour: '2-digit', minute: '2-digit' }) })), [expiries])
  const profileRows = useMemo(() => rows.filter((row) => profileExpiry === 'ALL' || row.expiry === profileExpiry), [rows, profileExpiry])
  const ivHistory = useMemo(() => volatilitySeriesPoints(snapshot, 'iv_atm'), [snapshot])
  const rvHistory = useMemo(() => volatilitySeriesPoints(snapshot, 'realized_vol_30d'), [snapshot])
  const skewHistory = useMemo(() => volatilitySeriesPoints(snapshot, 'skew'), [snapshot])
  const vrpHistory = useMemo(() => volatilitySeriesPoints(snapshot, 'variance_risk_premium'), [snapshot])
  const dailyVrp = useMemo(() => volatilityDailySummary(vrpHistory), [vrpHistory])
  const rankHistory = useMemo(() => volatilitySeriesPoints(snapshot, 'iv_rank'), [snapshot])
  const rankWindow = snapshot.volatility_history?.windows?.iv_rank
  const rankBasis = historySource !== 'recorded' ? snapshot.volatility_history?.current_reference ?? { iv_rank: null, iv_percentile: null, iv_rank_status: 'WARMING' } : analytics
  const rankAnalytics = rankWindow ? { ...rankBasis, iv_rank_sessions: rankWindow.observations, iv_rank_required_sessions: rankWindow.required, iv_rank_status: rankWindow.state === 'BUILDING' ? 'WARMING' : rankBasis.iv_rank_status } : rankBasis
  const ivRankLabel = volatilityRankLabel(rankAnalytics)
  const ivPercentileLabel = finite(rankAnalytics.iv_percentile) == null ? volatilityRankLabel({ ...rankAnalytics, iv_rank: null }) : pct(finite(rankAnalytics.iv_percentile))
  const hasRank = rankHistory.some(([, value]) => value != null)
  const latestHistoryIv = [...ivHistory].reverse().find(([, value]) => volatilityIvPercent(value) != null)?.[1] ?? null
  const ivReference = latestHistoryIv
  const comparisonIv = historySource === 'recorded' ? volatilityIvPercent(analytics.iv_atm) : ivReference
  const distributionHistory = useMemo(() => volatilityDistributionHistory(snapshot), [snapshot])
  const ivDistribution = useMemo(() => volatilityIvDistribution(distributionHistory, ivReference), [distributionHistory, ivReference])
  const expirySkew = useMemo(() => (snapshot.volatility_quant?.skew_by_expiry ?? []).filter((row) => Number.isFinite(row.dte) && row.dte > 0).sort((a, b) => a.dte - b.dte), [snapshot.volatility_quant?.skew_by_expiry])
  const expirySkewLabels = useMemo(() => expirySkew.map((row) => row.expiry), [expirySkew])
  const vov = useMemo(() => snapshot.volatility_history?.series.vol_of_vol ? volatilitySeriesPoints(snapshot, 'vol_of_vol' as keyof OptionMetricPoint) : volatilityRollingHistory(ivHistory, 20, std), [ivHistory, snapshot])
  const regime = useMemo(() => snapshot.volatility_history?.series.regime ? volatilitySeriesPoints(snapshot, 'regime' as keyof OptionMetricPoint) : volatilityRollingHistory(vrpHistory, 60, (window) => { const average = mean(window), deviation = std(window); return average != null && deviation != null && deviation > 1e-12 ? (window.at(-1)! - average) / deviation : null }), [vrpHistory, snapshot])
  const hasVov = chartHasRenderableSeries([{ name: 'Vol of vol', data: vov, color: FLUX_SOFT }])
  const hasRegime = chartHasRenderableSeries([{ name: 'Regime z-score', data: regime, color: FLUX }])
  const moments = useMemo(() => (snapshot.volatility_quant?.iv_distribution_moments ?? []).map((row) => ({ expiry: row.expiry, skew: finite(row.skew), kurtosis: finite(row.excess_kurtosis), count: row.observation_count })), [snapshot.volatility_quant?.iv_distribution_moments])
  const vovProgress = snapshot.volatility_history?.windows?.vol_of_vol?.observations ?? volatilityRollingProgress(ivHistory, 20), regimeProgress = snapshot.volatility_history?.windows?.regime?.observations ?? volatilityRollingProgress(vrpHistory, 60)
  const historyCoverage = (field: string) => {
    const row = snapshot.volatility_history?.coverage[field]
    return row ? `${row.valid_points}/${row.expected_points} observations · ${row.cadence_seconds === 86400 ? 'daily closed prices' : '15-minute factual checkpoints'}` : 'Recorded history coverage is loading.'
  }
  const progress = snapshot.volatility_history?.reconstruction
  const forwardRows = snapshot.volatility_quant?.forward_variance ?? []
  const forward = useMemo(() => forwardRows.map((row) => [finite(row.dte), finite(row.value)] as [number | null, number | null]).filter((row): row is Point => row[0] != null && row[1] != null), [forwardRows])
  const forwardReason = forwardRows.map((row) => String(row.reason ?? '').trim()).find(Boolean) ?? 'no positive backend forward variance pairs'
  const expiryPercentiles = useMemo(() => { const values = term.map((item) => item.iv); return term.map((item) => values.filter((value) => value <= item.iv).length / values.length * 100) }, [term])
  const crashMetric = snapshot.volatility_quant?.crash_probability
  const crashProbability = finite(crashMetric?.probability)
  const crashThreshold = finite(crashMetric?.threshold_return)
  const crash = crashProbability == null || crashThreshold == null ? [] as Point[] : [[Math.abs(crashThreshold * 100), crashProbability * 100] as Point]
  const reconstructedCrash = useMemo(() => volatilitySeriesPoints(snapshot, 'crash_probability' as keyof OptionMetricPoint).map(([at, value]) => [at, value == null ? null : value * 100] as [number, number | null]), [snapshot])
  const currentRR = finite(analytics.skew)
  const latestVrp = finite(analytics.variance_risk_premium)
  const skewLabel = `${volatilitySkewMethodLabel(analytics.skew_method).toUpperCase()} PUT/CALL SKEW`
  const vrpUnit = snapshot.volatility_quant?.variance_risk_premium_unit === 'decimal_variance' ? 'decimal variance' : String(snapshot.volatility_quant?.variance_risk_premium_unit ?? 'decimal variance').replace(/_/g, ' ')
  const crashReason = String(crashMetric?.unavailable_reason ?? snapshot.volatility_quant?.unavailable_metrics?.crash_probability ?? 'insufficient source data').replaceAll('_', ' ')
  const smileSeries = useMemo(() => volatilitySmileSeries(rows, [...new Set([primaryExpiry, smileCompare, smileCompare2].filter((expiry) => expiries.includes(expiry)))], spot, moneyness), [expiries, rows, primaryExpiry, smileCompare, smileCompare2, spot, moneyness])
  const crashCurves = useMemo(() => (crashMetric?.expirations ?? []).flatMap((expiry, index) => ['bid_usd', 'ask_usd'].map((side) => ({ name: `${expiry.expiry} · ${side === 'bid_usd' ? 'Put bid' : 'Put ask'}`, color: index === 0 ? side === 'bid_usd' ? signalColors.call : FLUX : side === 'bid_usd' ? signalColors.put : AMBER, markers: true, data: (crashMetric?.quote_curves ?? []).filter((row) => row.expiry === expiry.expiry).map((row) => [row.strike, row[side as 'bid_usd' | 'ask_usd']] as Point).sort((a, b) => a[0] - b[0]) }))), [crashMetric])
  const surfaceSnapshots = useMemo(() => volatilitySnapshotMatchesScope(surfaceResource.value, symbol, mode, selectedRawVenues) ? surfaceResource.value?.surface_history ?? [] : snapshot.surface_history ?? [], [mode, selectedRawVenues, snapshot.surface_history, surfaceResource.value, symbol])
  const previousTermSnapshot = useMemo(() => [snapshot.previous_term_snapshot, ...surfaceSnapshots].filter((item) => item && item.scope_id === snapshot.history_scope_id && item.term_method === 'ATM_NEAREST_LOG_MONEYNESS_MARK_IV_V1' && item.term_structure?.length && Date.parse(item.timestamp) < Date.parse(snapshot.updated_at ?? '')).sort((a, b) => Date.parse(a!.timestamp) - Date.parse(b!.timestamp)).at(-1), [snapshot.history_scope_id, snapshot.updated_at, snapshot.previous_term_snapshot, surfaceSnapshots])
  const previousTerm = useMemo(() => volatilityTermRows(previousTermSnapshot?.term_structure).filter((row) => (termAll || row.dte <= 90) && term.some((current) => current.expiry === row.expiry)), [previousTermSnapshot, term, termAll])
  const currentSurfaceData = useMemo(() => volatilityCurrentSurface(rows, spot), [rows, spot])
  const currentSurface = currentSurfaceData.observations
  const currentSurfaceSnapshot = useMemo<VolatilitySurfaceSnapshot>(() => ({ ...currentSurfaceData, timestamp: snapshot.updated_at ?? '', scope_id: snapshot.history_scope_id, spot, method: 'OBSERVED_MARK_IV_MEDIAN_V1', generation_id: snapshot.generation_id }), [currentSurfaceData, snapshot.generation_id, snapshot.history_scope_id, snapshot.updated_at, spot])
  const selectedSurfaceSnapshot = surfaceIndex === 'current' ? currentSurfaceSnapshot : surfaceSnapshots.find((item) => item.timestamp === surfaceIndex)
  const selectedSurface = useMemo(() => surfaceIndex === 'current' ? currentSurface : volatilitySurfacePoints(selectedSurfaceSnapshot?.observations ?? [], selectedSurfaceSnapshot?.spot ?? null), [currentSurface, selectedSurfaceSnapshot, surfaceIndex])
  const priorSurface = useMemo(() => {
    if (!selectedSurfaceSnapshot) return []
    const previous = surfaceSnapshots.filter((item) => Date.parse(item.timestamp) < Date.parse(selectedSurfaceSnapshot.timestamp) && item.scope_id === selectedSurfaceSnapshot.scope_id && item.method === selectedSurfaceSnapshot.method && item.points?.length).sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)).at(-1)
    return volatilityMatchedPrior(selectedSurfaceSnapshot, previous)
  }, [selectedSurfaceSnapshot, surfaceSnapshots])
  const surfaceDomain = useMemo(() => {
    if (!selectedSurface.length) return { strike: [0, 1] as [number, number], dte: [0, 1] as [number, number] }
    const strikes = selectedSurface.map(([strike]) => strike), dtes = selectedSurface.map(([, dte]) => dte)
    return { strike: [Math.min(...strikes), Math.max(...strikes)] as [number, number], dte: [Math.min(...dtes), Math.max(...dtes)] as [number, number] }
  }, [selectedSurface])
  const [surfaceRange, setSurfaceRange] = useState<{ strike: [number, number]; dte: [number, number] } | null>(null)
  useEffect(() => setSurfaceRange(null), [snapshot.symbol, surfaceIndex])
  const activeSurfaceRange = surfaceRange ?? surfaceDomain
  const filteredSurface = useMemo(() => selectedSurface.filter(([strike, dte]) => strike >= activeSurfaceRange.strike[0] && strike <= activeSurfaceRange.strike[1] && dte >= activeSurfaceRange.dte[0] && dte <= activeSurfaceRange.dte[1]), [activeSurfaceRange, selectedSurface])
  const filteredPrior = useMemo(() => {
    const keys = new Set(filteredSurface.map(([strike, dte]) => `${strike}:${dte}`))
    return priorSurface.filter(([strike, dte]) => keys.has(`${strike}:${dte}`))
  }, [filteredSurface, priorSurface])
  const surfaceExpiryChoices = useMemo(() => [...new Set(selectedSurfaceSnapshot?.points?.map((point) => point.expiry) ?? [])].sort().map((expiry) => ({ value: expiry, label: new Date(expiry).toLocaleString('en-GB', { timeZone: 'Europe/Paris' }) })), [selectedSurfaceSnapshot])
  const surfaceStrikeChoices = useMemo(() => [...new Set(selectedSurfaceSnapshot?.points?.map((point) => point.strike) ?? [])].sort((a, b) => a - b).map((strike) => ({ value: String(strike), label: `$${Highcharts.numberFormat(strike, 0)}` })), [selectedSurfaceSnapshot])
  const surfaceCutExpiry = surfaceExpiryChoices.some((option) => option.value === surfaceCut) ? surfaceCut : surfaceExpiryChoices[0]?.value
  const surfaceCutStrike = surfaceStrikeChoices.some((option) => option.value === surfaceStrikeCut) ? surfaceStrikeCut : surfaceStrikeChoices[Math.floor(surfaceStrikeChoices.length / 2)]?.value
  const surfaceCuts = useMemo(() => ({
    expiry: (selectedSurfaceSnapshot?.points ?? []).filter((point) => point.expiry === surfaceCutExpiry).map((point) => [point.strike, point.iv] as Point).sort((a, b) => a[0] - b[0]),
    strike: (selectedSurfaceSnapshot?.points ?? []).filter((point) => String(point.strike) === surfaceCutStrike).map((point) => [point.dte, point.iv] as Point).sort((a, b) => a[0] - b[0]),
  }), [selectedSurfaceSnapshot, surfaceCutExpiry, surfaceCutStrike])
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [symbol, seedSnapshot?.symbol ?? symbol, snapshot.symbol, ...snapshot.records.map((record) => String(record.underlying ?? ''))]), [catalog, seedSnapshot?.symbol, snapshot.records, snapshot.symbol, symbol])
  const stateEvidence = volatilityStateEvidence(snapshot, loading, error)
  const missingReasons = stateEvidence.reasons.slice(0, 4).join(' · ')
  const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  return <main className="vol-page"><ResourceWaitNotice waiting={resource.waitExceeded} />
    <header className="vol-page-head"><div><h1>Volatility</h1><p>{snapshot.symbol} · implied, realized and distributional volatility analytics from available public markets.</p></div><VolatilityFreshness snapshot={snapshot} updating={loading} error={error} /></header>
    {mode === 'RAW' && <section className="vol-source-bar" aria-label="Volatility raw sources"><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills" role="group" aria-label="Volatility raw source selection">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></section>}
    <nav className="vol-jump"><div className="vol-jump-ticker"><UnderlyingSelect label="TICKER" value={symbol} options={underlyings} onChange={selectSymbol} onPreview={(value) => { void preloadResource(volatilityDisplayResource(mode, sessionId, rawVenues, value), { priority: 'interaction' }).promise.catch(() => undefined) }} /></div><button onClick={() => scrollTo('vol-rank')}><b>Volatility Radar →</b><span>IV rank, percentile, variance premium and regime</span></button><button onClick={() => scrollTo('vol-regime')}><b>Volatility Character →</b><span>Smile, moments, term structure and tail risk</span></button></nav>
    {stateEvidence.show && <p className={error && !rows.length ? 'vol-error' : 'vol-state'}>{stateEvidence.label}{loading && rows.length ? ' · UPDATING' : ''}{missingReasons ? ` · ${missingReasons}` : ''}{error ? ` · ${customerReason(error)}` : ''}</p>}
    <section className="vol-summary"><article><header><b>{snapshot.symbol} TERM STRUCTURE</b><span>{volatilityTermState(term)}</span></header><div><Metric label="M1" value={term[0] ? `${Math.round(term[0].dte)}D · ${pct(term[0].iv)}` : '—'} /><Metric label="M2" value={term[1] ? `${Math.round(term[1].dte)}D · ${pct(term[1].iv)}` : '—'} /></div></article><article><header><b>MARKET VRP</b><span>BACKEND MODEL · {vrpUnit}</span></header><div><Metric label="LATEST VRP" value={latestVrp == null ? '—' : compact(latestVrp, 4)} tone="flux" /><Metric label={historySource === 'recorded' ? 'REGIME Z-SCORE' : `${historySource === 'delta_mark' ? 'DELTA INDIA MARK' : 'OKX'} HISTORY · REGIME`} value={finite(regime.at(-1)?.[1])?.toFixed(2) ?? '—'} /></div></article></section>
    <section className="vol-section-head"><div><h2>{snapshot.symbol} volatility</h2><p>Implied-volatility smile, term structure, surface, realized history and skew from the selected live scope.</p></div><div><button onClick={() => scrollTo('vol-rank')}>IV RANK</button><button onClick={() => scrollTo('vol-term')}>TERM STRUCTURE</button><button onClick={() => scrollTo('vol-surface')}>SURFACE</button><button onClick={() => { void copyText(JSON.stringify({ symbol: snapshot.symbol, analytics, volatility_quant: snapshot.volatility_quant }, null, 2)).then((ok) => setCopyMessage(ok ? 'Data copied.' : 'Copy unavailable. Select the data manually.')) }}>COPY DATA</button></div></section>
    <section className="vol-metrics"><Metric label="IV RANK" value={ivRankLabel} tone="flux" /><Metric label="IV PERCENTILE" value={ivPercentileLabel} /><Metric label="IMPLIED VOLATILITY" value={pct(finite(analytics.iv_atm))} /><Metric label="REALIZED VOLATILITY" value={pct(finite(analytics.realized_vol_30d))} /><Metric label={`VRP · ${vrpUnit.toUpperCase()}`} value={latestVrp == null ? '—' : compact(latestVrp, 4)} /><Metric label="CRYPTO VIX · 30D" value={pct(finite(analytics.vix_style_30d))} /><Metric label={skewLabel} value={currentRR == null ? '—' : `${currentRR.toFixed(2)} pp`} /><Metric label="SHARPE · ANNUALIZED" value={finite(analytics.sharpe_annualized)?.toFixed(2) ?? '—'} /><Metric label="LISTED IV MEDIAN / MAX" value={`${pct(medianIv)} / ${pct(maxIv)}`} /></section>
    <p className="vol-disclosure">{copyMessage ? `${copyMessage} ` : ''}{loading ? `Updating ${symbol} data · ` : ''}IV history: {String(rankAnalytics.iv_rank_sessions ?? 0)} / {String(rankAnalytics.iv_rank_required_sessions ?? 252)} observed daily sessions. Historical panels use retained observations; undocumented older methods remain separate. Risk-neutral measures are analytical model outputs, not forecasts.</p>
    <div className="vol-section-head vol-history-toolbar"><HistorySourceSelect value={historySource} onChange={setHistorySource} /><div role="group" aria-label="History range">{[[1, '1D'], [7, '7D'], [30, '30D'], [90, '90D'], [365, 'ALL']].map(([days, label]) => <button type="button" key={days} aria-pressed={historyDays === days} onClick={() => setHistoryDays(Number(days))}>{label}</button>)}</div><p role="status">{progress?.state === 'IMPORTING' ? `${historySource === 'delta_mark' ? 'DELTA INDIA' : 'OKX'} HISTORY · ${progress.stage ?? 'IMPORTING'} · ${progress.processed_days ?? 0}/${progress.requested_days ?? 30} days · ${progress.recovered_points ?? 0} observations` : progress?.state === 'REBUILDING' ? `UPDATING LOCAL HISTORY · ${progress.files_processed ?? 0} files · ${progress.recovered_points ?? 0} observations` : progress?.state === 'PAUSED_STORAGE' ? 'HISTORY PAUSED · Local storage quota reached' : progress?.state === 'FAILED' ? 'HISTORY REBUILD FAILED · Last valid data retained' : 'Factual history · gaps are not interpolated'}</p></div>
    {historySource === 'okx_reconstructed' && <p className="vol-disclosure">OKX ONLY · BID/ASK MIDPOINT BS IV · 15-MINUTE CHECKPOINTS{snapshot.volatility_history?.research_only ? ' · RESEARCH ONLY' : ''}. {snapshot.volatility_history?.limitation} Import is explicit; opening this page never downloads archives. Live panels remain in the selected market scope.</p>}
    {historySource === 'delta_mark' && <p className="vol-disclosure">DELTA ONLY · CLOSED MODEL MARK BS IV · 15-MINUTE CHECKPOINTS{snapshot.volatility_history?.research_only ? ' · RESEARCH ONLY' : ''}. {snapshot.volatility_history?.limitation} Import is explicit; opening this page never downloads history.</p>}
    {historySource !== 'recorded' && <details className="vol-disclosure"><summary>History diagnostics · coverage and gaps</summary><p>{progress?.last_error}</p>{Object.entries(snapshot.volatility_history?.coverage ?? {}).map(([field, coverage]) => <p key={field}>{field.replaceAll('_', ' ')}: {coverage.valid_points}/{coverage.expected_points} · {coverage.method}</p>)}{Object.entries(snapshot.volatility_history?.gap_reasons ?? {}).map(([reason, count]) => <p key={reason}>{HISTORY_GAP_LABELS[reason] ?? customerReason(reason)}: {count}</p>)}</details>}
    <section className="vol-grid" key={`${symbol}:${mode}:${mode === 'RAW' ? [...rawVenues].sort().join("|") : ''}`}>
      <header className="vol-group-head"><h2>MARKET SNAPSHOT</h2><p>Current market scope · Compare listed strikes and expiries without inventing historical observations.</p></header>
      <Panel title={`IV Matrix · ${snapshot.symbol}`} subtitle="Observed mark IV by exact strike and expiry; no interpolation or historical valuation claim."><IvMatrixChart rows={rows} spot={spot} /></Panel>
      <Panel id="vol-term" title={`Term Structure · ${snapshot.symbol}`} subtitle="Call IV / Put IV and ATM IV across factual listed expiries."><div className="vol-panel-controls"><button type="button" aria-pressed={!termAll} onClick={() => setTermAll(false)}>0–90D</button><button type="button" aria-pressed={termAll} onClick={() => setTermAll(true)}>ALL</button><button type="button" aria-pressed={compareTerm} disabled={!previousTerm.length} onClick={() => setCompareTerm(!compareTerm)}>COMPARE PREVIOUS</button></div><Chart xType="linear" xUnit="DTE · days" suffix="%" series={[{ name: 'ATM IV', data: displayedTerm.map((row) => [row.dte, row.iv]), color: FLUX }, { name: 'Call IV', data: displayedTerm.map((row) => [row.dte, row.callIv]), color: signalColors.call }, { name: 'Put IV', data: displayedTerm.map((row) => [row.dte, row.putIv]), color: signalColors.put }, ...(compareTerm && previousTermSnapshot ? [{ name: `Previous ATM · ${volatilityUpdatedLabel(previousTermSnapshot.timestamp)}`, data: previousTerm.map((row) => [row.dte, row.iv] as Point), color: AMBER }] : [])]} /><p className="vol-disclosure">{displayedTerm.length}/{term.length} listed expiries · {previousTerm.length ? `Compatible previous snapshot: ${volatilityUpdatedLabel(previousTermSnapshot?.timestamp)} Europe/Paris` : 'Previous comparison requires a same-scope snapshot with verified ATM methodology.'}</p></Panel>
      <Panel title={`Implied Volatility Smile · ${snapshot.symbol}`} subtitle="Observed call/put mark IV, exact expiry and strike; no fitted quote is used as an observation."><div className="vol-panel-controls"><VolatilitySelect label="EXPIRY" ariaLabel="Smile primary expiry" value={primaryExpiry ?? ''} onChange={setSmileExpiry} choices={expiryChoices} /><VolatilitySelect label="COMPARE" ariaLabel="Smile comparison expiry" value={smileCompare} onChange={setSmileCompare} choices={[{ value: '', label: 'None' }, ...expiryChoices.filter((option) => option.value !== primaryExpiry)]} /><VolatilitySelect label="COMPARE 2" ariaLabel="Smile second comparison expiry" value={smileCompare2} onChange={setSmileCompare2} choices={[{ value: '', label: 'None' }, ...expiryChoices.filter((option) => option.value !== primaryExpiry && option.value !== smileCompare)]} /><button type="button" aria-pressed={moneyness} disabled={spot == null} onClick={() => setMoneyness(!moneyness)}>{moneyness ? 'DISTANCE TO SPOT' : 'STRIKE · USD'}</button></div><Chart xType="linear" xUnit={moneyness ? 'Distance to current spot · %' : 'Strike · USD'} suffix="%" series={smileSeries} /><p className="vol-disclosure">Primary Calls/Puts are separate; comparison curves show the observed C/P median. Values are unchanged; connecting lines are visual guides, not interpolated quotes.</p></Panel>
      <Panel title={`25Δ Put/Call Skew by Expiry · ${snapshot.symbol}`} subtitle="Target 25Δ within each venue and exact expiry. Exact, interpolated and nearby selections are identified below; no ATM replacement."><Chart inverted height={Math.max(290, expirySkew.length * 26 + 100)} xType="category" categories={expirySkewLabels} xUnit="Listed expiry" suffix="%" tooltipExtra={{ name: 'Put minus Call · 25Δ', data: expirySkew.map((row, index) => [index, finite(row.value)]), suffix: ' pp' }} series={[{ name: '25Δ Call IV', data: expirySkew.map((row, index) => [index, volatilityIvPercent(row.call_iv)]), color: signalColors.call, type: 'bar' }, { name: '25Δ Put IV', data: expirySkew.map((row, index) => [index, volatilityIvPercent(row.put_iv)]), color: signalColors.put, type: 'bar' }]} /><details className="vol-data-detail"><summary>Volatility run · exact expiry and matched pairs</summary><table><thead><tr><th>Expiry</th><th>ATM IV</th><th>Call 25Δ</th><th>Put 25Δ</th><th>Spread · pp</th><th>Pairs</th></tr></thead><tbody>{expirySkew.map((row) => <tr key={row.expiry}><td>{volatilityUpdatedLabel(row.expiry)}</td><td>{pct(term.find((item) => item.expiry === row.expiry)?.iv ?? null)}</td><td>{pct(finite(row.call_iv))}</td><td>{pct(finite(row.put_iv))}</td><td>{finite(row.value)?.toFixed(2) ?? '—'}</td><td>{row.contributing_pairs}</td></tr>)}</tbody></table>{expirySkew.map((row) => <p className="vol-disclosure" key={row.expiry}>{volatilityUpdatedLabel(row.expiry)} · {volatilitySkewMethodLabel(row.method)} · {row.selection_details?.map((pair) => `${pair.source}: C ${pair.call.abs_deltas.map((delta) => `${(delta * 100).toFixed(2)}Δ`).join(' / ')}; P ${pair.put.abs_deltas.map((delta) => `${(delta * 100).toFixed(2)}Δ`).join(' / ')}`).join(' · ') || 'Delta inputs not recorded'}</p>)}</details><p className="vol-disclosure">Median matched spread across contributing venues · Endpoints represent its middle pair(s). Current 30D measure remains {skewLabel}: {currentRR == null ? 'unavailable' : `${currentRR.toFixed(2)} pp`}.</p></Panel>
      <Panel id="vol-surface" title={`Volatility Surface · ${snapshot.symbol}`} subtitle="Interpolated strike × maturity surface; observed mark IV points are distinguished. No extrapolation outside observed support."><div ref={surfaceVisibility.ref} className="vol-surface-shell">{selectedSurface.length ? <><div className="vol-surface-ranges"><SurfaceRange label="DTE RANGE" domain={surfaceDomain.dte} value={activeSurfaceRange.dte} suffix="D" onChange={(dte) => setSurfaceRange({ strike: activeSurfaceRange.strike, dte })} /><SurfaceRange label="STRIKE RANGE" domain={surfaceDomain.strike} value={activeSurfaceRange.strike} onChange={(strike) => setSurfaceRange({ strike, dte: activeSurfaceRange.dte })} /></div><div className="vol-surface-controls"><span className="vol-surface-snapshot"><small>SNAPSHOT</small><b>{surfaceIndex === 'current' ? 'Current snapshot' : new Date(surfaceIndex).toLocaleString('en-GB', { timeZone: 'Europe/Paris' })}</b></span><span className="vol-surface-match"><small>{surfaceDelta ? 'EXACT EXPIRY / STRIKE MATCH' : 'OBSERVED SUPPORT · INTERPOLATED MESH'}</small><b>{surfaceDelta ? filteredPrior.length : filteredSurface.length} / {selectedSurface.length} POINTS{!selectedSurfaceSnapshot?.points ? ' · LEGACY Δ UNVERIFIED' : ''}</b></span><label>HISTORY<select value={surfaceIndex} onChange={(event) => setSurfaceIndex(event.target.value)}><option value="current">Current snapshot</option>{surfaceSnapshots.slice().reverse().filter((item) => volatilityTimestamp(item.timestamp) != null).map((item) => <option key={item.timestamp} value={item.timestamp}>{new Date(item.timestamp).toLocaleString('en-GB', { timeZone: 'Europe/Paris' })}</option>)}</select></label><button className={surfaceDelta ? 'is-active' : ''} disabled={!filteredPrior.length && !surfaceDelta} onClick={() => setSurfaceDelta((value) => !value)}>{surfaceDelta ? 'SHOW IV' : 'Δ VS PREVIOUS'}</button></div><LazyVolatilitySurface observations={filteredSurface} previous={filteredPrior} deltaMode={surfaceDelta} /></> : <div className="vol-empty">{surfaceIndex === 'current' ? 'NO CURRENT VOLATILITY SURFACE POINTS FOR THIS SCOPE' : 'NO VOLATILITY SURFACE IS AVAILABLE FOR THIS DATE'}</div>}</div></Panel>
      <p className="vol-disclosure vol-surface-counts" role="status">{selectedSurfaceSnapshot?.surface_counts ? `${selectedSurfaceSnapshot.surface_counts.admissible_observations} admissible observations · ${selectedSurfaceSnapshot.surface_counts.total_cells} consolidated cells · ${selectedSurfaceSnapshot.surface_counts.represented_cells} represented · ${filteredSurface.length} in selected range` : `${filteredSurface.length} represented cells · Legacy pre-selection coverage unverified`}</p>
      <header className="vol-group-head"><h2>HISTORICAL VOLATILITY</h2><p>Selected history source · Real timestamps, compatible methods and explicit gaps.</p></header>
      {surfaceExpiryChoices.length > 0 && <div className="vol-surface-cuts" role="group" aria-label="Observed surface sections"><section><div className="vol-panel-controls"><VolatilitySelect label="EXPIRY CUT" ariaLabel="Surface expiry section" value={surfaceCutExpiry ?? ''} onChange={setSurfaceCut} choices={surfaceExpiryChoices} /></div><Chart xType="linear" xUnit="Strike · USD" suffix="%" series={[{ name: 'Observed surface section · mark IV median', data: surfaceCuts.expiry, color: FLUX, markers: true }]} /></section><section><div className="vol-panel-controls"><VolatilitySelect label="STRIKE CUT" ariaLabel="Surface strike section" value={surfaceCutStrike ?? ''} onChange={setSurfaceStrikeCut} choices={surfaceStrikeChoices} /></div><Chart xType="linear" xUnit="DTE · days" suffix="%" series={[{ name: 'Observed surface section · mark IV median', data: surfaceCuts.strike, color: AMBER, markers: true }]} /></section><p className="vol-disclosure">Sections use the selected surface snapshot · {volatilityUpdatedLabel(selectedSurfaceSnapshot?.timestamp)} Europe/Paris · Observed mark medians only, never interpolated mesh values.</p></div>}
      <Panel title={`Historical Risk Reversal Skew · ${snapshot.symbol}`} subtitle="Persisted skew observations; method changes remain gaps."><div className="vol-panel-controls"><button type="button" aria-pressed={!skewMap} onClick={() => setSkewMap(false)}>HISTORY</button><button type="button" aria-pressed={skewMap} onClick={() => setSkewMap(true)}>DAY × HOUR</button></div>{skewMap ? <HistoryObservationMap points={skewHistory} /> : <Chart suffix=" pp" zero series={[{ name: 'Observed put/call skew', data: skewHistory, color: FLUX_SOFT }]} />}<p className="vol-disclosure">{historyCoverage('skew')}</p></Panel>
      <Panel title={`IV vs RV30 · ${snapshot.symbol}`} subtitle="Independent daily RV: 31 consecutive closed UTC days; implied history remains factual."><div className="vol-current-comparison"><Metric label={historySource === 'recorded' ? 'CURRENT IV · LIVE SCOPE' : 'LATEST IV · SELECTED HISTORY'} value={pct(comparisonIv)} tone="flux" /><Metric label="LATEST RV30 · SELECTED HISTORY" value={pct([...rvHistory].reverse().find(([, value]) => value != null)?.[1])} /></div><Chart suffix="%" series={[{ name: 'Realized', data: rvHistory, color: AMBER }, { name: 'Implied', data: ivHistory, color: FLUX }]} /><p className="vol-disclosure">RV30: {historyCoverage('realized_vol_30d')} · IV: {historyCoverage('iv_atm')} · Latest values may have different timestamps; tooltip never substitutes neighbouring points.</p></Panel>
      <Panel title={`Variance Risk Premium · ${snapshot.symbol}`} subtitle="Backend decimal variance: (IV/100)^2 minus contemporaneous (RV/100)^2."><Chart zero tooltipExtra={historyDays > 7 ? { name: 'Actual observations', data: dailyVrp.map((day) => [day.timestamp, day.count]), suffix: '' } : undefined} series={historyDays > 7 ? [{ name: 'Observed daily median', data: dailyVrp.map((day) => [day.timestamp, day.median]), color: AMBER, type: 'column', negativeColor: signalColors.put }, { name: 'Observed daily minimum', data: dailyVrp.map((day) => [day.timestamp, day.min]), color: signalColors.put, lineWidth: 0, markers: true }, { name: 'Observed daily maximum', data: dailyVrp.map((day) => [day.timestamp, day.max]), color: signalColors.call, lineWidth: 0, markers: true }] : [{ name: 'VRP', data: vrpHistory, color: AMBER, type: 'column', negativeColor: signalColors.put }]} /><p className="vol-disclosure">{historyCoverage('variance_risk_premium')} · {historyDays > 7 ? 'Daily summaries use observed samples only, located at the first actual observation of each local day. Missing days remain absent.' : 'Original checkpoints, without temporal interpolation.'}</p></Panel>
      <header className="vol-group-head"><h2>ADVANCED ANALYTICS</h2><p>All indicators retained · Statistical windows and quote coverage remain mandatory.</p></header>
      <Panel id="vol-rank" title={`${hasRank ? 'IV Rank' : 'Historical IV Distribution'} · ${snapshot.symbol}${historySource === 'okx_reconstructed' ? ' · OKX' : historySource === 'delta_mark' ? ' · DELTA INDIA MARK' : ''}`} subtitle={hasRank ? 'Backend rank over 252 distinct daily sessions, within one compatible history method.' : 'Distribution of compatible ATM IV observations in the selected period. Descriptive, not a 252-session IV Rank.'}>{hasRank ? <Chart key="rank" suffix="%" series={[{ name: 'IV Rank', data: rankHistory, color: FLUX }]} /> : <Chart key="distribution" valueDigits={0} xType="category" xUnit="ATM IV interval · %" categories={ivDistribution.bins.map((bin) => `${bin.from.toFixed(2)}–${bin.to.toFixed(2)}%`)} referenceX={ivDistribution.referenceIndex} series={[{ name: 'Observed IV samples', data: ivDistribution.bins.map((bin, index) => [index, bin.count]), color: FLUX, type: 'column' }]} />}<p className="vol-disclosure">IV Rank: {ivRankLabel} · {hasRank ? historyCoverage('iv_rank') : `${ivDistribution.bins.reduce((sum, bin) => sum + bin.count, 0)} valid IV observations · Latest compatible reference: ${pct(ivReference)} · ${historyCoverage('iv_atm')}`}</p></Panel>
      <Panel title={`Volatility of Volatility · ${snapshot.symbol}`} subtitle="Rolling variability of 20 consecutive factual IV snapshots."><Chart emptyLabel="No verified IV inputs for this scope" suffix="%" series={[{ name: hasVov ? 'Vol of vol' : 'Observed ATM IV · calculation input', data: hasVov ? vov : ivHistory, color: FLUX_SOFT, type: hasVov ? 'area' : 'line' }]} />{!hasVov && <p className="vol-disclosure">INPUT HISTORY · Not a Vol-of-Vol estimate. The calculation needs 20 consecutive compatible observations.</p>}<p className="vol-disclosure">{vovProgress}/20 current window · {hasVov ? historyCoverage('vol_of_vol') : `INPUTS · ${historyCoverage('iv_atm')}`}</p></Panel>
      <Panel title={`Crash Probability · ${snapshot.symbol}`} subtitle={`${crashMetric?.horizon_days ?? 30}-day risk-neutral probability from backend methodology ${crashMetric?.methodology_version ?? 'pending'}.`}><div className="vol-current-comparison"><Metric label={`CURRENT RISK-NEUTRAL · ${crashMetric?.horizon_days ?? 30}D · DROP ${pct(crashThreshold == null ? null : Math.abs(crashThreshold * 100))}`} value={pct(crashProbability == null ? null : crashProbability * 100)} tone="put" /><Metric label="MARKET OBSERVATION" value={volatilityUpdatedLabel(snapshot.updated_at)} /></div>{historySource === 'okx_reconstructed' ? <><Chart suffix="%" series={[{ name: 'OKX risk-neutral probability', data: reconstructedCrash, color: signalColors.put }]} /><p className="vol-disclosure">{historyCoverage('crash_probability')}</p></> : crash.length ? <><Chart xType="linear" xUnit="Admissible put strike · USD" suffix=" USD" series={crashCurves} /><p className="vol-disclosure">Observed normalized put bid/ask cohorts used by the current calculation, not a new probability-by-threshold model. {crashMetric?.coverage?.common_strike_count ?? 0} common strikes · Barrier ${Highcharts.numberFormat(crashMetric?.coverage?.barrier ?? 0, 0)} · Risk-neutral, not predictive.</p></> : <div className="vol-empty">CRASH PROBABILITY UNAVAILABLE · {crashReason.toUpperCase()}</div>}</Panel>
      <Panel id="vol-regime" title={`Volatility Regime · ${snapshot.symbol}`} subtitle="Rolling 60 consecutive VRP snapshots; zero variance has no defined z-score."><Chart emptyLabel="No verified VRP inputs for this scope" zero series={[{ name: hasRegime ? 'Regime z-score' : 'Observed VRP · calculation input', data: hasRegime ? regime : vrpHistory, color: FLUX, type: 'column', negativeColor: signalColors.put }]} />{!hasRegime && <p className="vol-disclosure">INPUT HISTORY · Not a regime classification. The calculation needs 60 consecutive compatible observations and nonzero variance.</p>}<p className="vol-disclosure">{regimeProgress}/60 current window · {hasRegime ? historyCoverage('regime') : `INPUTS · ${historyCoverage('variance_risk_premium')}`} · {hasRegime ? 'Colour identifies positive/negative z-score, not a trading signal.' : 'Colour identifies positive/negative variance premium; no regime classification is inferred.'}</p></Panel>
      <Panel title={`IV Percentile by Expiry · ${snapshot.symbol}`} subtitle="Current cross-sectional percentile across listed expiries, not a historical percentile."><Chart yBounds={[0, 100]} xType="category" categories={term.map((row) => row.expiry)} suffix="%" series={[{ name: 'Listed-expiry IV percentile', data: expiryPercentiles.map((value, index) => [index, value]), color: FLUX, markers: true, lineWidth: 2 }]} /><p className="vol-disclosure">Cohort: {term.length} current listed expiries · Historical percentile requires 252 compatible daily sessions.</p></Panel>
      <Panel title={`Volatility Kurtosis · ${snapshot.symbol}`} subtitle="Cross-sectional excess kurtosis of listed IV, not spot returns."><Chart xType="category" categories={moments.map((row) => row.expiry)} zero tooltipExtra={{ name: 'IV observations', data: moments.map((row, index) => [index, row.count]), suffix: '' }} series={[{ name: 'Kurtosis', data: moments.map((row, index) => [index, row.kurtosis]), color: signalColors.call, markers: true, lineWidth: 2 }]} /><IvCohortDistribution rows={rows} /></Panel>
      <Panel title={`Volatility Skewness · ${snapshot.symbol}`} subtitle="Cross-sectional listed-IV skewness, not spot returns."><Chart xType="category" categories={moments.map((row) => row.expiry)} zero tooltipExtra={{ name: 'IV observations', data: moments.map((row, index) => [index, row.count]), suffix: '' }} series={[{ name: 'Skewness', data: moments.map((row, index) => [index, row.skew]), color: AMBER, markers: true, lineWidth: 2 }]} /><IvCohortDistribution rows={rows} /></Panel>
      <Panel title={`Forward Variance · ${snapshot.symbol}`} subtitle="Backend-versioned adjacent-expiry forward variance in annualized decimal variance units.">{forward.length ? <Chart xType="linear" xUnit="Interval between actual listed maturities · days" series={forwardRows.filter((row) => finite(row.value) != null && finite(row.near_dte) != null && finite(row.far_dte) != null).map((row) => ({ name: `${row.near_expiry} → ${row.far_expiry} · decimal variance`, data: [[(row.near_dte! + row.far_dte!) / 2, row.value!]], color: FLUX, type: 'column', showInLegend: false, pointRange: row.far_dte! - row.near_dte! }))} /> : <div className="vol-empty">FORWARD VARIANCE UNAVAILABLE · {forwardReason.toUpperCase()}</div>}<p className="vol-disclosure">Each bar spans its actual near/far maturities. Invalid intervals remain missing.</p></Panel>
      <Panel title={`Volatility by Open Interest · ${snapshot.symbol}`} subtitle="V1 bilateral profile: puts are signed left, calls right, centred on current spot." wide><StrikeDistributionChart rows={rows} spot={spot} variant="oi" /></Panel>
      <Panel title={`Option Volume by Strike · ${snapshot.symbol}`} subtitle="Observed underlying volume, separated by option side and actual expiry." wide><div className="vol-panel-controls"><VolatilitySelect label="EXPIRY" ariaLabel="Volume expiry filter" value={profileExpiry} onChange={setProfileExpiry} choices={[{ value: 'ALL', label: 'All listed expiries' }, ...expiryChoices]} /><button type="button" aria-pressed={!volumeMap} onClick={() => setVolumeMap(false)}>PROFILE</button><button type="button" aria-pressed={volumeMap} onClick={() => setVolumeMap(true)}>STRIKE × EXPIRY</button></div>{volumeMap ? <IvMatrixChart rows={profileRows} spot={spot} metric="volume" /> : <StrikeDistributionChart rows={profileRows} spot={spot} variant="volume" />}</Panel>
    </section>
  </main>
}
