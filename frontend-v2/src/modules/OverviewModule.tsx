import { useUiState } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { TickerLogo } from '../components/TickerLogo'
import { UnderlyingSelect, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { type Candles, type ChainRecord, type ChainSnapshot, type DataMode, type InstrumentCatalog } from '../lib/api'
import { compact, money, terminalTime } from '../lib/format'
import { signalColors } from '../lib/palette'
import { optionMeshSvgWatermark } from '../lib/chartWatermark'
import { candlesResource, volatilityChainResource } from '../lib/marketResources'
import { customerReason, customerStateLabel, moduleCoverageLine, moduleDataState } from '../lib/moduleStateEvidence'
import { useTerminalResource } from '../lib/terminalStore'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import './overview.css'
import './gex-module.css'

type Props = { mode: DataMode; snapshot: ChainSnapshot; candles: Candles; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; catalog?: InstrumentCatalog | null; initialSymbol?: string; onSymbolChange?: (symbol: string) => void; onOptionsChain: (symbol: string) => void; onGex: (symbol: string) => void }
type View = 'activity' | 'volatility' | 'structure'
type OverviewStats = { callVolume: number | null; putVolume: number | null; callOi: number | null; putOi: number | null; callNotional: number | null; putNotional: number | null; contracts: number; oiObserved: number; volumeObserved: number }
type OverviewPoint = { timestamp: string; value: number }
type OverviewChartState = 'chart' | 'syncing' | 'error' | 'no-data' | 'not-supported' | 'partial' | 'stale'
type ExpirySummary = { contracts: number; volume: number | null; oi: number | null; call: number | null; put: number | null; callShare: number | null }

export const nullableNumber = (value: unknown) => {
  if (value == null || value === '') return null
  const next = Number(value)
  return Number.isFinite(next) ? next : null
}
const optionType = (row: ChainRecord) => String(row.option_type ?? '').toUpperCase()

function optionSide(row: ChainRecord): 'call' | 'put' | null {
  const value = optionType(row)
  if (value === 'C' || value === 'CALL') return 'call'
  if (value === 'P' || value === 'PUT') return 'put'
  return null
}

function addNullable(current: number | null, value: unknown) {
  const next = nullableNumber(value)
  if (next == null) return current
  return (current ?? 0) + next
}

function baseQuantity(row: ChainRecord, normalized: string, native: unknown) {
  const observed = nullableNumber(row[normalized])
  if (observed != null) return observed
  const value = nullableNumber(native)
  if (value == null || value === 0) return value
  const unit = String(row.quantity_unit ?? '').toUpperCase()
  if (unit === 'UNDERLYING') return value
  const multiplier = nullableNumber(row.contract_multiplier)
  return unit === 'CONTRACTS' && multiplier != null && multiplier > 0 ? value * multiplier : null
}

function sumNullable(values: Array<number | null | undefined>) {
  let total = 0
  let observed = false
  values.forEach((value) => {
    if (value == null) return
    total += value
    observed = true
  })
  return observed ? total : null
}

export function overviewQuantityGaps(records: ChainRecord[]) {
  const byVenue = new Map<string, { oi: number; volume: number }>()
  for (const row of records) {
    if (!optionSide(row)) continue
    const venue = String(row.exchange ?? 'AGGREGATED')
    const missing = byVenue.get(venue) ?? { oi: 0, volume: 0 }
    if (baseQuantity(row, 'open_interest_underlying', row.open_interest) == null) missing.oi++
    if (baseQuantity(row, 'volume_underlying', row.volume_24h ?? row.volume) == null) missing.volume++
    byVenue.set(venue, missing)
  }
  return [...byVenue].filter(([, missing]) => missing.oi || missing.volume)
}

function compactNullable(value: number | null | undefined) {
  return value == null ? '—' : compact(value)
}

function percentNullable(value: number | null | undefined) {
  return value == null ? '—' : `${value.toFixed(1)}%`
}

function percent2Nullable(value: unknown) {
  const next = nullableNumber(value)
  return next == null ? '—' : `${next.toFixed(2)}%`
}

export function overviewStats(records: ChainRecord[]): OverviewStats {
  return records.reduce<OverviewStats>((result, row) => {
    const side = optionSide(row)
    if (!side) return result
    const volume = baseQuantity(row, 'volume_underlying', row.volume_24h ?? row.volume)
    const oi = baseQuantity(row, 'open_interest_underlying', row.open_interest)
    result.contracts += 1
    if (volume != null) result.volumeObserved += 1
    if (oi != null) result.oiObserved += 1
    const notional = row.volume_notional_usd ?? row.premium_notional_usd
    if (side === 'call') {
      result.callVolume = addNullable(result.callVolume, volume)
      result.callOi = addNullable(result.callOi, oi)
      result.callNotional = addNullable(result.callNotional, notional)
    } else {
      result.putVolume = addNullable(result.putVolume, volume)
      result.putOi = addNullable(result.putOi, oi)
      result.putNotional = addNullable(result.putNotional, notional)
    }
    return result
  }, { callVolume: null, putVolume: null, callOi: null, putOi: null, callNotional: null, putNotional: null, contracts: 0, oiObserved: 0, volumeObserved: 0 })
}

export function callVolumeShare(stats: Pick<OverviewStats, 'callVolume' | 'putVolume'>) {
  if (stats.callVolume == null || stats.putVolume == null) return null
  const total = stats.callVolume + stats.putVolume
  return total > 0 ? stats.callVolume / total * 100 : null
}

export function overviewSeriesPoints(view: View, snapshot: ChainSnapshot | null, candles: Candles | null): OverviewPoint[] {
  if (view === 'activity') {
    return (candles?.records ?? []).flatMap((row) => {
      const value = nullableNumber(row.close)
      return value == null || !row.timestamp ? [] : [{ timestamp: row.timestamp, value }]
    }).sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp))
  }
  const field = view === 'volatility' ? 'iv_atm' : 'total_open_interest'
  return (snapshot?.metric_history ?? []).flatMap((row) => {
    const value = nullableNumber(row[field])
    return value == null || !row.timestamp ? [] : [{ timestamp: row.timestamp, value }]
  }).sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp))
}

export function overviewExpiries(records: ChainRecord[]): Array<[string, ExpirySummary]> {
  const map = new Map<string, ExpirySummary>()
  records.forEach((row) => {
    const expiry = String(row.expiry ?? '').trim()
    const side = optionSide(row)
    if (!expiry || !side) return
    const current = map.get(expiry) ?? { contracts: 0, volume: null, oi: null, call: null, put: null, callShare: null }
    const volume = baseQuantity(row, 'volume_underlying', row.volume_24h ?? row.volume)
    current.contracts += 1
    current.volume = addNullable(current.volume, volume)
    current.oi = addNullable(current.oi, baseQuantity(row, 'open_interest_underlying', row.open_interest))
    if (side === 'call') current.call = addNullable(current.call, volume)
    else current.put = addNullable(current.put, volume)
    current.callShare = callVolumeShare({ callVolume: current.call, putVolume: current.put })
    map.set(expiry, current)
  })
  return [...map.entries()].sort(([left], [right]) => left.localeCompare(right))
}

const sortedVenues = (venues: unknown[] | null | undefined) => [...(venues ?? [])].map((venue) => String(venue).trim().toUpperCase()).filter(Boolean).sort()
const sameVenueSet = (left: unknown[] | null | undefined, right: unknown[] | null | undefined) => {
  const a = sortedVenues(left); const b = sortedVenues(right)
  return a.length === b.length && a.every((venue, index) => venue === b[index])
}

export function overviewSnapshotMatchesScope(snapshot: ChainSnapshot | null | undefined, symbol: string, mode: DataMode, rawVenues: string[]) {
  if (!snapshot || normalizeUnderlying(snapshot.symbol) !== normalizeUnderlying(symbol)) return false
  const scope = String(snapshot.scope ?? snapshot.sync_state ?? snapshot.state ?? '').toUpperCase()
  return mode === 'RAW' ? scope.includes('RAW') && sameVenueSet(snapshot.requested_venues ?? snapshot.meta?.sources?.requested ?? snapshot.venues, rawVenues) : scope.includes('AGGREGATED')
}

export function overviewChartState(view: View, points: OverviewPoint[], options: { loading: boolean; error?: string | null; snapshot?: ChainSnapshot | null; hasValue: boolean }): OverviewChartState {
  if (points.length > 1) return 'chart'
  if (!options.hasValue && options.loading) return 'syncing'
  if (!options.hasValue && options.error) return 'error'
  if (view !== 'activity') {
    const state = moduleDataState(options.snapshot, options.loading)
    if (state === 'NOT_SUPPORTED') return 'not-supported'
    if (state === 'PARTIAL') return 'partial'
    if (state === 'STALE') return 'stale'
    if (state === 'ERROR') return 'error'
  }
  return 'no-data'
}

export function sameUnderlyingValue<T extends { symbol: string }>(symbol: string, resourceValue: T | null | undefined, seedValue: T | null | undefined) {
  const target = normalizeUnderlying(symbol)
  if (resourceValue && normalizeUnderlying(resourceValue.symbol) === target) return resourceValue
  if (seedValue && normalizeUnderlying(seedValue.symbol) === target) return seedValue
  return null
}

function overviewEmptyCopy(view: View, state: OverviewChartState, symbol: string, detail?: string | null, snapshot?: ChainSnapshot | null) {
  const subject = view === 'activity' ? `${symbol} price history` : view === 'volatility' ? 'ATM IV history' : 'open-interest history'
  if (state === 'syncing') return `UPDATING ${subject.toUpperCase()}.`
  if (state === 'error') return `${subject.toUpperCase()} IS TEMPORARILY UNAVAILABLE${detail ? ` · ${customerReason(detail)}` : ''}.`
  if (state === 'not-supported') return `${subject.toUpperCase()} NOT SUPPORTED · ${moduleCoverageLine(snapshot)}`
  if (state === 'partial') return `${subject.toUpperCase()} · LIMITED DATA · ${moduleCoverageLine(snapshot)}`
  if (state === 'stale') return `${subject.toUpperCase()} · LAST AVAILABLE DATA · ${moduleCoverageLine(snapshot)}`
  return view === 'activity' ? `NO PUBLIC PRICE HISTORY AVAILABLE FOR ${symbol}.` : `NO ${subject.toUpperCase()} AVAILABLE.`
}

function linePath(values: number[], width: number, height: number) {
  if (values.length < 2) return ''
  const min = Math.min(...values); const max = Math.max(...values); const span = Math.max(1e-9, max - min)
  return values.map((value, index) => `${index ? 'L' : 'M'} ${(index / (values.length - 1) * width).toFixed(2)} ${(height - (value - min) / span * height).toFixed(2)}`).join(' ')
}

function formatExpiry(value: string) {
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date).toUpperCase()
}

export function OverviewModule({ mode, snapshot, candles, sessionId, rawVenues, availableVenues, onRawVenuesChange, catalog, initialSymbol, onSymbolChange, onOptionsChain, onGex }: Props) {
  const [view, setView] = useUiState<View>('view', 'activity')
  const [hoverIndex, setHoverIndex] = useState<number | null>(null)
  const [chartRange, setChartRange] = useState<[number, number] | null>(null)
  const dragRef = useRef<{ x: number; range: [number, number] } | null>(null)
  const previousLength = useRef(0)
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol || snapshot.symbol) || 'BTC')
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [snapshot.symbol, ...snapshot.records.map((record) => String(record.underlying ?? ''))]), [catalog, snapshot.records, snapshot.symbol])
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const chainDescriptor = useMemo(() => volatilityChainResource(mode, sessionId, selectedRawVenues, symbol), [mode, selectedRawVenues, sessionId, symbol])
  const candleDescriptor = useMemo(() => candlesResource(symbol, '1d', 365), [symbol])
  const chainResource = useTerminalResource(chainDescriptor)
  const candleResource = useTerminalResource(candleDescriptor)
  const refreshChain = useCallback(() => { void chainResource.refresh().catch(() => undefined) }, [chainResource.refresh])
  useMarketUpdateRefresh(refreshChain, 5_000, undefined, 30_000)
  useEffect(() => {
    const next = normalizeUnderlying(initialSymbol)
    if (next && next !== symbol) setSymbol(next)
  }, [initialSymbol, symbol])
  useEffect(() => { setChartRange(null); setHoverIndex(null) }, [symbol])
  const seedSymbol = normalizeUnderlying(snapshot.symbol)
  const seedCandleSymbol = normalizeUnderlying(candles.symbol)
  const activeSnapshot = overviewSnapshotMatchesScope(chainResource.value, symbol, mode, selectedRawVenues)
    ? chainResource.value!
    : overviewSnapshotMatchesScope(symbol === seedSymbol ? snapshot : null, symbol, mode, selectedRawVenues) ? snapshot : null
  const activeCandles = sameUnderlyingValue(symbol, candleResource.value, symbol === seedCandleSymbol ? candles : null)
  const records = activeSnapshot?.records ?? []
  const stats = useMemo(() => overviewStats(records), [records])
  const missingQuantities = useMemo(() => overviewQuantityGaps(records), [records])
  const spot = nullableNumber(activeCandles?.records.at(-1)?.close) ?? nullableNumber(records.find((row) => {
    const value = nullableNumber(row.underlying_price)
    return value != null && value > 0
  })?.underlying_price)
  const seriesPoints = overviewSeriesPoints(view, activeSnapshot, activeCandles)
  useEffect(() => {
    const before = previousLength.current
    previousLength.current = seriesPoints.length
    setChartRange((current) => {
      if (!current || seriesPoints.length < 2) return null
      const span = Math.min(current[1] - current[0], seriesPoints.length - 1)
      const end = current[1] >= before - 1 ? seriesPoints.length - 1 : Math.min(current[1], seriesPoints.length - 1)
      return [Math.max(0, end - span), end]
    })
  }, [seriesPoints.length])
  const chartState = overviewChartState(view, seriesPoints, {
    loading: view === 'activity' ? candleResource.loading : chainResource.loading,
    error: view === 'activity' ? candleResource.error : chainResource.error,
    snapshot: activeSnapshot,
    hasValue: view === 'activity' ? Boolean(activeCandles) : Boolean(activeSnapshot),
  })
  const visiblePoints = chartRange ? seriesPoints.slice(chartRange[0], chartRange[1] + 1) : seriesPoints
  const values = chartState === 'chart' ? visiblePoints.map((point) => point.value) : []
  const chartWidth = 1000; const chartHeight = 300
  const path = linePath(values, chartWidth, chartHeight)
  const selectedIndex = hoverIndex == null ? values.length - 1 : Math.max(0, Math.min(values.length - 1, hoverIndex))
  const selectedValue = values[selectedIndex] ?? null
  const selectedTime = visiblePoints[selectedIndex]?.timestamp ?? activeSnapshot?.updated_at ?? null
  const expiries = useMemo(() => overviewExpiries(records), [records])
  const callShare = callVolumeShare(stats)
  const openInterest = sumNullable([stats.callOi, stats.putOi])
  const chainState = activeSnapshot ? moduleDataState(activeSnapshot, chainResource.loading) : chainResource.loading ? 'SYNCHRONIZING' : 'NO_DATA'
  const headerState = customerStateLabel(!activeSnapshot && chainResource.loading ? 'SYNCHRONIZING' : chainState)
  const gammaFlip = nullableNumber(activeSnapshot?.analytics?.gamma_flip_spot)
  const error = chainResource.error ?? candleResource.error
  const toggleVenue = (venue: string) => {
    const next = selectedRawVenues.includes(venue) ? selectedRawVenues.filter((item) => item !== venue) : [...selectedRawVenues, venue]
    onRawVenuesChange(next.length ? next : [venue])
  }

  return <main className="overview-page">
    <header className="overview-heading"><div className="overview-title"><TickerLogo symbol={symbol} size={31} /><div><h1>{symbol} Market Overview</h1><p>Observed public crypto-options intelligence across {activeSnapshot?.venues.length ?? 0} active venues.</p></div></div><div className="overview-status"><span className={chainState === 'READY' ? 'is-live' : ''}>{headerState}</span><b>{activeSnapshot?.scope ?? `${mode} · AWAITING SNAPSHOT`}</b><small>UPDATED {terminalTime(activeSnapshot?.updated_at ?? null)}</small></div></header>
    {mode === 'RAW' && <section className="overview-source-bar" aria-label="Overview raw sources"><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></section>}
    {error && <p className="overview-empty">{customerReason(error)}</p>}
    {missingQuantities.length > 0 && <details className="overview-quantity-coverage"><summary>QUANTITY COVERAGE · OI {stats.oiObserved}/{stats.contracts} · 24H VOLUME {stats.volumeObserved}/{stats.contracts} contracts</summary><p>Quantities are expressed in {symbol}. Unreported values, unverified reporting periods and unknown conversions are excluded, never replaced by zero.</p>{missingQuantities.map(([venue, missing]) => <p key={venue}>{venueLabel(venue)} · unavailable: OI {missing.oi} · 24H volume {missing.volume}</p>)}</details>}
    <section className="overview-kpis" aria-label={`${symbol} market snapshot`}><div className="overview-kpi-ticker"><UnderlyingSelect value={symbol} options={underlyings} onChange={(next) => { setSymbol(next); onSymbolChange?.(next); setHoverIndex(null) }} label="TICKER" /></div><div><span>SPOT</span><b>{spot == null ? '—' : `$${money(spot)}`}</b></div><div><span>ATM IV</span><b>{percent2Nullable(activeSnapshot?.analytics?.iv_atm)}</b></div><div><span>CALL VOLUME</span><b className="is-call">{compactNullable(stats.callVolume)}</b></div><div><span>PUT VOLUME</span><b className="is-put">{compactNullable(stats.putVolume)}</b></div><div><span>OPEN INTEREST</span><b>{compactNullable(openInterest)}</b></div><div><span>CONTRACTS</span><b>{activeSnapshot ? records.length.toLocaleString('en-US') : '—'}</b></div></section>
    <section className="overview-workspace">
      <article className="overview-chart-panel">
        <header><div><h2>{view === 'activity' ? 'Observed Market Activity' : view === 'volatility' ? 'Implied Volatility' : 'Open Interest Structure'}</h2><p>{view === 'activity' ? `Observed public ${symbol} price history.` : view === 'volatility' ? 'ATM implied-volatility history.' : 'Observed total open-interest history.'}</p></div><nav>{chartRange && <button type="button" onClick={() => setChartRange(null)} aria-label="Reset overview chart zoom">RESET ZOOM</button>}{(['activity', 'volatility', 'structure'] as View[]).map((item) => <button type="button" key={item} className={view === item ? 'is-active' : ''} onClick={() => { setView(item); setHoverIndex(null); setChartRange(null) }}>{item.toUpperCase()}</button>)}</nav></header>
        <div className="overview-live-readout"><b>{selectedTime && selectedValue != null ? new Date(selectedTime).toLocaleString('en-GB', { timeZone: 'UTC', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'AWAITING DATA'}</b><span>{view === 'activity' ? `${symbol} SPOT` : view === 'volatility' ? 'ATM IV' : 'TOTAL OI'}</span><strong>{selectedValue == null ? '—' : view === 'activity' ? `$${money(selectedValue)}` : view === 'volatility' ? `${selectedValue.toFixed(2)}%` : compact(selectedValue)}</strong></div>
        <div className="overview-chart" onDoubleClick={() => setChartRange(null)} onWheel={(event) => { if (seriesPoints.length < 3) return; event.preventDefault(); const bounds = event.currentTarget.getBoundingClientRect(); const base = chartRange ?? [0, seriesPoints.length - 1]; const span = base[1] - base[0] + 1; const nextSpan = Math.max(2, Math.min(seriesPoints.length, Math.round(span * (event.deltaY < 0 ? .8 : 1.25)))); const ratio = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)); const center = base[0] + ratio * Math.max(1, span - 1); const start = Math.max(0, Math.min(seriesPoints.length - nextSpan, Math.round(center - ratio * (nextSpan - 1)))); setChartRange(nextSpan >= seriesPoints.length ? null : [start, start + nextSpan - 1]) }} onPointerDown={(event) => { if (event.button !== 0 || seriesPoints.length < 3) return; dragRef.current = { x: event.clientX, range: chartRange ?? [0, seriesPoints.length - 1] }; event.currentTarget.setPointerCapture(event.pointerId) }} onPointerUp={(event) => { dragRef.current = null; event.currentTarget.releasePointerCapture?.(event.pointerId) }} onPointerCancel={() => { dragRef.current = null }} onPointerLeave={() => { if (!dragRef.current) setHoverIndex(null) }} onPointerMove={(event) => { const bounds = event.currentTarget.getBoundingClientRect(); const drag = dragRef.current; if (drag) { const span = drag.range[1] - drag.range[0]; if (span < seriesPoints.length - 1) { const shift = Math.round((drag.x - event.clientX) / Math.max(1, bounds.width) * span); const start = Math.max(0, Math.min(seriesPoints.length - span - 1, drag.range[0] + shift)); setChartRange([start, start + span]) } return } setHoverIndex(Math.round(Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)) * Math.max(0, values.length - 1))) }}>
          {values.length > 1 ? <svg viewBox={`0 0 ${chartWidth} ${chartHeight}`} preserveAspectRatio="none" role="img" aria-label={`${symbol} overview time series`}><defs><linearGradient id="overviewFlux" x1="0" x2="1"><stop stopColor="#3a2575"/><stop offset=".52" stopColor="#2929d1"/><stop offset="1" stopColor="#1f5fff"/></linearGradient><linearGradient id="overviewArea" x1="0" y1="0" x2="0" y2="1"><stop stopColor="#2d48c4" stopOpacity=".24"/><stop offset="1" stopColor="#050506" stopOpacity="0"/></linearGradient></defs><image {...optionMeshSvgWatermark(0, 0, chartWidth, chartHeight)} /><path className="overview-area" d={`${path} L ${chartWidth} ${chartHeight} L 0 ${chartHeight} Z`} /><path className="overview-line" d={path}/>{hoverIndex != null && selectedValue != null && <><line className="overview-crosshair" x1={selectedIndex / Math.max(1, values.length - 1) * chartWidth} x2={selectedIndex / Math.max(1, values.length - 1) * chartWidth} y1="0" y2={chartHeight}/><circle className="overview-point" cx={selectedIndex / Math.max(1, values.length - 1) * chartWidth} cy={chartHeight - (selectedValue - Math.min(...values)) / Math.max(1e-9, Math.max(...values) - Math.min(...values)) * chartHeight} r="5"/></>}</svg> : <p role="status" aria-live="polite">{overviewEmptyCopy(view, chartState, symbol, view === 'activity' ? candleResource.error : chainResource.error, activeSnapshot)}</p>}
        </div>
        <footer><span>{visiblePoints[0]?.timestamp ? new Date(visiblePoints[0].timestamp).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}</span><span>{view === 'activity' ? 'PRICE · USD' : view === 'volatility' ? 'IMPLIED VOLATILITY · %' : 'OPEN INTEREST · CONTRACTS'}</span><span>{visiblePoints.at(-1)?.timestamp ? new Date(visiblePoints.at(-1)!.timestamp).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}</span></footer>
      </article>
      <aside className="overview-structure">
        <header><h2>Market Structure</h2><span>CURRENT SNAPSHOT</span></header>
        <dl><div><dt>Call / Put volume</dt><dd>{stats.callVolume != null && stats.putVolume ? (stats.callVolume / stats.putVolume).toFixed(2) : '—'}</dd></div><div><dt>Call open interest</dt><dd className="is-call">{compactNullable(stats.callOi)}</dd></div><div><dt>Put open interest</dt><dd className="is-put">{compactNullable(stats.putOi)}</dd></div><div><dt>30D volatility index</dt><dd>{percent2Nullable(activeSnapshot?.analytics?.vix_style_30d)}</dd></div><div><dt>Gamma flip proxy</dt><dd>{gammaFlip == null ? '—' : `$${money(gammaFlip)}`}</dd></div></dl>
        <div className="overview-balance"><header><span>CALL FLOW</span><span>PUT FLOW</span></header>{callShare == null ? <p className="overview-balance-empty">FLOW BALANCE UNAVAILABLE</p> : <><i><b style={{ width: `${callShare}%`, background: signalColors.call }} /><em style={{ width: `${100 - callShare}%`, background: signalColors.put }} /></i><footer><strong className="is-call">{percentNullable(callShare)}</strong><strong className="is-put">{percentNullable(100 - callShare)}</strong></footer></>}</div>
        <nav><button type="button" onClick={() => onOptionsChain(symbol)}>OPEN OPTIONS CHAIN</button><button type="button" onClick={() => onGex(symbol)}>OPEN GEX WORKSPACE</button></nav>
      </aside>
    </section>
    <section className="overview-expiries"><header><div><h2>Expiry Structure</h2><p>Observed contract, volume and open-interest concentration.</p></div><span>{expiries.length} RETAINED EXPIRIES</span></header><table><thead><tr><th>EXPIRY</th><th>CONTRACTS</th><th>CALL VOLUME</th><th>PUT VOLUME</th><th>TOTAL VOLUME</th><th>OPEN INTEREST</th><th>CALL SHARE</th></tr></thead><tbody>{expiries.map(([expiry, row]) => <tr key={expiry}><td>{formatExpiry(expiry)}</td><td>{row.contracts.toLocaleString('en-US')}</td><td className="is-call">{compactNullable(row.call)}</td><td className="is-put">{compactNullable(row.put)}</td><td>{compactNullable(row.volume)}</td><td>{compactNullable(row.oi)}</td><td>{row.callShare == null ? '—' : <span className="overview-share"><i style={{ width: `${row.callShare}%` }} /></span>}</td></tr>)}</tbody></table>{!expiries.length && <p className="overview-empty" role="status" aria-live="polite">{overviewEmptyCopy('structure', overviewChartState('structure', [], { loading: chainResource.loading, error: chainResource.error, snapshot: activeSnapshot, hasValue: Boolean(activeSnapshot) }), symbol, chainResource.error, activeSnapshot)}</p>}</section>
  </main>
}
