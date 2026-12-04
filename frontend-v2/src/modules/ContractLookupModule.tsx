import { useUiState } from '../lib/uiSession'
import { venueLabel, venueLabels } from '../lib/venueLabel'
import Highcharts from '../lib/highcharts'
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { type Candle, type ChainSnapshot, type DataMode, type InstrumentCatalog, type LiveFlowRecord, type OptionMetricPoint, type OptionVolumeBucket } from '../lib/api'
import { setDesktopBackedLocalStorage } from '../lib/desktopPreferences'
import { TickerLogo } from '../components/TickerLogo'
import { candlesResource, catalogResource, contractLookupContractPrintsResource, optionVolumeHistoryResource, volatilityChainResource, type ContractPrintIdentity } from '../lib/marketResources'
import { abortResource, useTerminalResource } from '../lib/terminalStore'
import { useNearViewport } from '../lib/useNearViewport'
import { normalizeUnderlying, sameUnderlying } from '../lib/underlyings'
import { copyText } from '../lib/clipboard'
import './contract-lookup.css'

export type ContractLookupRange = '1D' | '7D' | '30D'
type ChartKind = 'contract' | 'underlying'
type ChartState = 'chart' | 'syncing' | 'error' | 'empty' | 'single'

const number = (value: unknown) => value == null || value === '' ? null : Number.isFinite(Number(value)) ? Number(value) : null
const text = (value: unknown) => String(value ?? '').trim()
const contractName = (row: Record<string, unknown>) => text(row.instrument ?? row.instrument_name)
const contractKey = (row: Record<string, unknown>) => `${text(row.exchange).toLowerCase()}|${contractName(row)}`
const optionSide = (row: Record<string, unknown>) => text(row.option_type).toUpperCase().startsWith('C') ? 'CALL' : 'PUT'
const compact = (value: number | null) => value == null ? '—' : Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(value)
const money = (value: number | null, digits = 2) => value == null ? '—' : `$${value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`
const browserTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
const dateTime = (value: unknown) => {
  const date = new Date(text(value))
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(date)
}
const optionTypeCode = (value: unknown) => {
  const code = text(value).toUpperCase().charAt(0)
  return code === 'C' || code === 'P' ? code : ''
}

function ContractDataHint({ label, children }: { label: string; children: ReactNode }) {
  const id = useId()
  const [point, setPoint] = useState<{ left: number; top: number } | null>(null)
  const show = (element: HTMLElement) => {
    const bounds = element.getBoundingClientRect()
    setPoint({ left: Math.max(130, Math.min(window.innerWidth - 130, bounds.left + bounds.width / 2)), top: Math.max(80, bounds.top - 8) })
  }
  return <span className="contract-data-hint" tabIndex={0} aria-describedby={point ? id : undefined} onPointerEnter={(event) => show(event.currentTarget)} onPointerLeave={() => setPoint(null)} onFocus={(event) => show(event.currentTarget)} onBlur={() => setPoint(null)}>{children}{point && createPortal(<span id={id} className="contract-data-tooltip" role="tooltip" style={point}><b>OPTIONMESH DATA</b><span>{label}</span></span>, document.body)}</span>
}

export function contractLookupRangeRecords<T>(rows: T[], range: ContractLookupRange, timestampOf: (row: T) => unknown, now = Date.now()) {
  const days = range === '1D' ? 1 : range === '7D' ? 7 : 30
  const cutoff = now - days * 24 * 60 * 60_000
  return rows
    .filter((row) => { const timestamp = Date.parse(text(timestampOf(row))); return Number.isFinite(timestamp) && timestamp >= cutoff })
    .sort((left, right) => Date.parse(text(timestampOf(left))) - Date.parse(text(timestampOf(right))))
}
const expiryKey = (value: unknown) => {
  const raw = text(value).toUpperCase()
  if (/^\d{4}-\d{2}-\d{2}/.test(raw)) return raw.slice(0, 10)
  const compactDate = /^(\d{1,2})([A-Z]{3})(\d{2})$/.exec(raw)
  if (!compactDate) return raw
  const month = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'].indexOf(compactDate[2]) + 1
  return month ? `20${compactDate[3]}-${String(month).padStart(2, '0')}-${compactDate[1].padStart(2, '0')}` : raw
}

export function contractLookupIdentity(row: Record<string, unknown> | undefined, fallbackSymbol: string): ContractPrintIdentity | null {
  if (!row) return null
  const symbol = normalizeUnderlying(row.underlying ?? row.symbol ?? fallbackSymbol)
  const expiry = expiryKey(row.expiry)
  const strike = number(row.strike)
  const optionType = optionTypeCode(row.option_type)
  if (!symbol || !expiry || strike == null || !optionType) return null
  return { symbol, expiry, strike, optionType }
}

function sameEconomicContract(row: LiveFlowRecord, identity: ContractPrintIdentity) {
  const symbol = text(row.underlying ?? row.symbol)
  if (symbol && !sameUnderlying(identity.symbol, symbol)) return false
  const expiry = expiryKey(row.expiry)
  if (expiry && expiry !== expiryKey(identity.expiry)) return false
  const strike = number(row.strike)
  if (strike != null && Math.abs(strike - identity.strike) > 1e-9) return false
  const optionType = optionTypeCode(row.option_type)
  if (optionType && optionType !== identity.optionType) return false
  if (symbol || expiry || strike != null || optionType) return true

  const instrument = contractName(row).toUpperCase()
  const normalizedStrike = String(identity.strike).replace(/\.0+$/, '')
  return instrument === `${identity.symbol}-${identity.expiry}-${normalizedStrike}-${identity.optionType}`
}

export function contractLookupChartPrints(trades: LiveFlowRecord[] | undefined, identity: ContractPrintIdentity | null) {
  if (!identity) return []
  return (trades ?? []).filter((row) => sameEconomicContract(row, identity))
}

export function contractLookupExecutionBuckets(rows: LiveFlowRecord[], range: ContractLookupRange) {
  const interval = range === '1D' ? 5 * 60_000 : range === '7D' ? 15 * 60_000 : 60 * 60_000
  const volumes = new Map<number, { bid: number; ask: number; mid: number; noSide: number; fillTotal: number; fillCount: number }>()
  rows.forEach((row) => {
    const observed = Date.parse(text(row.timestamp)); if (!Number.isFinite(observed)) return
    const timestamp = Math.floor(observed / interval) * interval
    const point = volumes.get(timestamp) ?? { bid: 0, ask: 0, mid: 0, noSide: 0, fillTotal: 0, fillCount: 0 }
    const size = Math.max(0, number(row.size) ?? 0); const side = text(row.side).toUpperCase()
    if (side === 'BID' || side === 'SELL') point.bid += size; else if (side === 'ASK' || side === 'BUY') point.ask += size; else if (side === 'MID') point.mid += size; else point.noSide += size
    const fill = number(row.price_usd ?? row.price); if (fill != null) { point.fillTotal += fill; point.fillCount += 1 }
    volumes.set(timestamp, point)
  })
  return [...volumes.entries()].sort(([left], [right]) => left - right)
}

export function contractLookupMatches(contracts: Record<string, unknown>[], query: string, limit = 14) {
  const terms = query.trim().toUpperCase().split(/\s+/).filter(Boolean)
  return contracts.filter((row) => {
    if (!terms.length) return true
    const searchable = `${contractName(row)} ${text(row.underlying)} ${text(row.exchange)} ${String(row.strike ?? '')}`.toUpperCase()
    return terms.every((term) => searchable.includes(term))
  }).slice(0, limit)
}

export function contractLookupChartState(kind: ChartKind, options: { valueAvailable: boolean; loading: boolean; error?: string | null; pointCount: number }): ChartState {
  if (!options.valueAvailable && options.loading) return 'syncing'
  if (!options.valueAvailable && options.error) return 'error'
  if (kind === 'contract') {
    if (options.pointCount <= 0) return 'empty'
    if (options.pointCount === 1) return 'single'
    return 'chart'
  }
  return options.pointCount > 0 ? 'chart' : 'empty'
}

function chartStateCopy(kind: ChartKind, state: ChartState) {
  if (kind === 'contract') {
    if (state === 'syncing') return 'LOADING PRINT HISTORY…'
    if (state === 'error') return 'PRINT HISTORY IS TEMPORARILY UNAVAILABLE'
    if (state === 'single') return 'ONE PRINT AVAILABLE · TWO ARE REQUIRED TO DRAW THE SERIES'
    return 'NO PRINTS AVAILABLE FOR THIS EXACT CONTRACT'
  }
  if (state === 'syncing') return 'LOADING PUBLIC PRICE HISTORY…'
  if (state === 'error') return 'PUBLIC PRICE HISTORY IS TEMPORARILY UNAVAILABLE'
  return 'NO PUBLIC PRICE HISTORY AVAILABLE'
}

export function observedDefaultContract(
  contracts: Record<string, unknown>[],
  prints: LiveFlowRecord[],
  fallbackSymbol: string,
) {
  for (const print of [...prints].sort((left, right) => Date.parse(text(right.timestamp)) - Date.parse(text(left.timestamp)))) {
    const contract = contracts.find((candidate) => {
      const identity = contractLookupIdentity(candidate, fallbackSymbol)
      return identity ? sameEconomicContract(print, identity) : false
    })
    if (contract) return contract
  }
  return undefined
}

function QuoteChart({ kind, candles, prints, volumeBuckets, range, valueAvailable, loading, error }: { kind: ChartKind; candles: Candle[]; prints?: LiveFlowRecord[]; volumeBuckets?: OptionVolumeBucket[]; range: ContractLookupRange; valueAvailable: boolean; loading: boolean; error?: string | null }) {
  const visibility = useNearViewport<HTMLDivElement>()
  const root = useRef<HTMLDivElement>(null)
  const displayedCandles = useMemo(() => contractLookupRangeRecords(candles, range, (row) => row.timestamp), [candles, range])
  const displayedPrints = useMemo(() => contractLookupRangeRecords(prints ?? [], range, (row) => row.timestamp), [prints, range])
  const displayedVolumeBuckets = useMemo(() => contractLookupRangeRecords(volumeBuckets ?? [], range, (row) => row.timestamp), [range, volumeBuckets])
  const candleValues = useMemo(() => displayedCandles.map((point) => [Date.parse(point.timestamp), point.close] as [number, number]).filter(([time, value]) => Number.isFinite(time) && Number.isFinite(value)), [displayedCandles])

  useEffect(() => {
    if (!visibility.near || !root.current) return
    const buckets = contractLookupExecutionBuckets(displayedPrints, range)
    const seriesData = (key: 'bid' | 'ask' | 'mid' | 'noSide') => buckets.flatMap(([time, value]) => value[key] > 0 ? [[time, value[key]] as [number, number]] : [])
    const optionVolumeData = (key: 'call_volume' | 'put_volume') => displayedVolumeBuckets.flatMap((row) => {
      const value = number(row[key]); const timestamp = Date.parse(row.timestamp)
      return value != null && value > 0 && Number.isFinite(timestamp) ? [[timestamp, value] as [number, number]] : []
    })
    const avgFill = buckets.filter(([, value]) => value.fillCount > 0).map(([time, value]) => [time, value.fillTotal / value.fillCount] as [number, number])
    const chart = Highcharts.chart(root.current, {
      time: { timezone: browserTimeZone() },
      chart: { backgroundColor: 'transparent', animation: false, height: 276, marginTop: 14, marginRight: 52, marginBottom: 30, marginLeft: 45, spacing: [0, 0, 0, 0], panning: { enabled: false }, zooming: { type: undefined, mouseWheel: false, singleTouch: false } },
      accessibility: { enabled: true }, credits: { enabled: false }, exporting: { enabled: false }, title: { text: undefined }, legend: { enabled: false },
      tooltip: { shared: true, backgroundColor: '#09090d', borderColor: '#4a4c58', borderRadius: 6, shadow: false, style: { color: '#f0f0ec', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '10px' }, xDateFormat: '%d %b · %H:%M' },
      xAxis: { type: 'datetime', lineColor: '#3a3b42', tickColor: '#3a3b42', labels: { style: { color: '#898b93', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, format: '{value:%H:%M}' } },
      yAxis: [
        { min: 0, gridLineColor: 'rgba(255,255,255,.10)', gridLineWidth: 1, lineColor: '#3a3b42', lineWidth: 1, tickWidth: 0, labels: { style: { color: '#b8bac2', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return compact(this.value as number) } }, title: { text: kind === 'contract' ? 'VOLUME' : 'OPTIONS VOLUME', style: { color: '#9da0aa', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } } },
        { opposite: true, gridLineWidth: 0, lineColor: '#3a3b42', lineWidth: 1, tickWidth: 0, labels: { style: { color: '#d7d9df', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px' }, formatter: function () { return `$${Highcharts.numberFormat(this.value as number, kind === 'contract' ? 2 : 0)}` } }, title: { text: kind === 'contract' ? 'OPTION PRICE' : 'SPOT', style: { color: '#9da0aa', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: '9px', fontWeight: '700' } } },
      ],
      plotOptions: { series: { animation: false, marker: { enabled: false }, states: { hover: { enabled: true, lineWidthPlus: 0 } } }, column: { pointPadding: .04, groupPadding: .04, borderWidth: 0, maxPointWidth: 8, minPointLength: 2 } },
      series: kind === 'underlying' ? [
        { name: 'Put volume', type: 'column', yAxis: 0, data: optionVolumeData('put_volume'), color: '#ff5574', zIndex: 1 },
        { name: 'Call volume', type: 'column', yAxis: 0, data: optionVolumeData('call_volume'), color: '#35e6a3', zIndex: 2 },
        { name: 'Spot', type: 'spline', yAxis: 1, data: candleValues, color: '#778dff', lineWidth: 2.1, zIndex: 4 },
      ] : [
        { name: 'Bid', type: 'column', yAxis: 0, data: seriesData('bid'), color: '#ff5574', zIndex: 1 },
        { name: 'Mid', type: 'column', yAxis: 0, data: seriesData('mid'), color: '#4d8de0', zIndex: 1 },
        { name: 'Ask', type: 'column', yAxis: 0, data: seriesData('ask'), color: '#35e6a3', zIndex: 2 },
        { name: 'No side', type: 'column', yAxis: 0, data: seriesData('noSide'), color: '#787b85', zIndex: 1 },
        { name: 'Avg fill', type: 'spline', yAxis: 1, data: avgFill, color: '#8f92ff', lineWidth: 2.1, zIndex: 5 },
      ],
    })
    return () => { chart.destroy() }
  }, [candleValues, displayedPrints, displayedVolumeBuckets, kind, visibility.near])

  const state = contractLookupChartState(kind, { valueAvailable, loading, error, pointCount: kind === 'contract' ? displayedPrints.length : Math.max(displayedVolumeBuckets.length, candleValues.length) })
  if (state !== 'chart') return <div className={`contract-lookup-chart is-empty is-${state}`} role="status" aria-live="polite"><p>{chartStateCopy(kind, state)}</p>{state === 'error' && error ? <small>{error}</small> : null}</div>
  return <div ref={visibility.ref} className="contract-lookup-chart">{visibility.near && <div ref={root} aria-label={kind === 'contract' ? 'Observed contract quote history' : 'Public underlying candle history'} />}</div>
}

function RangeControl({ kind, range, setRange }: { kind: string; range: ContractLookupRange; setRange: (value: ContractLookupRange) => void }) {
  return <div className="contract-range-control"><span>{kind}</span>{(['1D', '7D', '30D'] as ContractLookupRange[]).map((item) => <button key={item} type="button" className={range === item ? 'is-active' : ''} aria-pressed={range === item} onClick={() => setRange(item)}>{item}</button>)}</div>
}

function historyAvailability(rows: Array<{ timestamp: string }>, range: ContractLookupRange, unit = 'INTERVALS') {
  const visible = contractLookupRangeRecords(rows, range, (row) => row.timestamp)
  const first = visible[0]?.timestamp
  return first ? `${visible.length.toLocaleString('en-US')} ${unit} · AVAILABLE SINCE ${dateTime(first).toUpperCase()}` : `NO OBSERVED ${unit}`
}

function HistoricalOptionsMetrics({ symbol, rows }: { symbol: string; rows: OptionMetricPoint[] }) {
  const fields: Array<keyof OptionMetricPoint> = ['call_volume', 'put_volume', 'total_open_interest', 'call_open_interest', 'put_open_interest', 'call_premium_proxy', 'put_premium_proxy', 'net_premium_proxy']
  const history = [...rows]
    .filter((row) => Number.isFinite(Date.parse(row.timestamp)) && fields.some((field) => number(row[field]) != null))
    .sort((left, right) => Date.parse(right.timestamp) - Date.parse(left.timestamp))
    .slice(0, 8)
  return <article className="contract-table-surface contract-history-metrics">
    <header><h2>Historical {symbol} Options Market</h2><span>{history.length} FACTUAL SNAPSHOTS · UNDERLYING</span></header>
    <div className="contract-history-table"><table><thead><tr><th>DATE</th><th>PUT/CALL</th><th>C VOL</th><th>P VOL</th><th>TOTAL OI</th><th><ContractDataHint label="Open-interest change from the immediately preceding snapshot only when both snapshots contain exactly the same venue-contract coverage.">Δ OI · PRIOR</ContractDataHint></th><th><ContractDataHint label="Observed venue-contract open-interest cells divided by the cells expected in this snapshot. A complete ratio means the snapshot coverage is internally consistent; it does not mean every exchange lists every contract.">OI COVERAGE</ContractDataHint></th><th>CALL OI</th><th>PUT OI</th><th>CALL PREMIUM</th><th>PUT PREMIUM</th><th>NET PREMIUM</th></tr></thead><tbody>{history.map((row) => {
      const callVolume = number(row.call_volume)
      const putVolume = number(row.put_volume)
      const ratio = callVolume != null && callVolume > 0 && putVolume != null ? putVolume / callVolume : null
      const oiChange = row.oi_comparison_state === 'COMPARABLE' ? number(row.historical_oi_change_pct) : null
      const observed = number(row.oi_observed_cells)
      const expected = number(row.oi_expected_cells)
      const comparison = row.oi_comparison_state === 'BASELINE' ? 'INITIAL' : row.oi_comparison_state === 'COVERAGE_CHANGED' ? 'NO COMPARISON' : 'NOT RECORDED'
      const comparisonHelp = row.oi_comparison_state === 'BASELINE'
        ? 'This is the first snapshot for this exact coverage. The next snapshot with the same coverage can produce a delta.'
        : row.oi_comparison_state === 'COVERAGE_CHANGED'
          ? 'The venue-contract coverage differs from the preceding snapshot. No percentage is shown because it could confuse a coverage change with a market move.'
        : 'Exact venue-contract coverage was not recorded for this historical snapshot, so no safe comparison can be calculated.'
      const coverageHelp = observed != null && expected != null
        ? `${observed} of ${expected} expected venue-contract OI cells were observed.${row.contributing_venues ? ` Contributing venues: ${venueLabels(row.contributing_venues)}.` : ''}`
        : 'Exact venue-contract coverage was not recorded for this historical snapshot.'
      return <tr key={row.timestamp}><td>{dateTime(row.timestamp)}</td><td>{ratio == null ? '—' : ratio.toFixed(2)}</td><td>{compact(callVolume)}</td><td>{compact(putVolume)}</td><td>{compact(number(row.total_open_interest))}</td><td className={oiChange == null ? 'contract-coverage-note' : oiChange >= 0 ? 'is-call' : 'is-put'}>{oiChange == null ? <ContractDataHint label={comparisonHelp}>{comparison}</ContractDataHint> : `${oiChange >= 0 ? '+' : ''}${oiChange.toFixed(2)}%`}</td><td><ContractDataHint label={coverageHelp}>{observed != null && expected != null ? `${observed}/${expected}` : 'NOT RECORDED'}</ContractDataHint></td><td>{compact(number(row.call_open_interest))}</td><td>{compact(number(row.put_open_interest))}</td><td>{money(number(row.call_premium_proxy), 0)}</td><td>{money(number(row.put_premium_proxy), 0)}</td><td className={(number(row.net_premium_proxy) ?? 0) >= 0 ? 'is-call' : 'is-put'}>{money(number(row.net_premium_proxy), 0)}</td></tr>
    })}</tbody></table>{!history.length && <p>NO OPTION HISTORY IS AVAILABLE YET.</p>}</div>
  </article>
}

export function ContractLookupModule({ mode, snapshot: seedSnapshot, catalog, sessionId, rawVenues, initialQuery, initialUnderlying, selectionToken, onSymbolChange }: { mode: DataMode; snapshot: ChainSnapshot; catalog?: InstrumentCatalog | null; sessionId: string; rawVenues: string[]; initialQuery?: string; initialUnderlying?: string; selectionToken?: number; onSymbolChange?: (symbol: string) => void }) {
  const catalogDescriptor = useMemo(() => catalogResource(sessionId), [sessionId])
  const catalogState = useTerminalResource(catalogDescriptor)
  const activeCatalog = catalogState.value ?? catalog
  const contracts = useMemo(() => {
    const records = new Map<string, Record<string, unknown>>()
    activeCatalog?.instruments.forEach((row) => { const name = contractName(row); if (name) records.set(contractKey(row), row) })
    seedSnapshot.records.forEach((row) => { const name = contractName(row); if (name) records.set(contractKey(row), row) })
    return [...records.values()].sort((left, right) => (number(right.volume_24h) ?? 0) - (number(left.volume_24h) ?? 0))
  }, [activeCatalog, seedSnapshot.records])
  const [query, setQuery] = useUiState('query', '')
  const [selectedKey, setSelectedKey] = useState('')
  const [range, setRange] = useUiState<ContractLookupRange>('range', '7D')
  const [showResults, setShowResults] = useState(false)
  const [showCharts, setShowCharts] = useUiState('showCharts', true)
  const [bookmarks, setBookmarks] = useState<string[]>(() => {
    try { return JSON.parse(window.localStorage.getItem('optionmesh.contract-bookmarks') ?? '[]') as string[] } catch { return [] }
  })
  const [showBookmarks, setShowBookmarks] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (!contracts.length) return
    if (!contracts.some((row) => contractKey(row) === selectedKey)) {
      const requested = normalizeUnderlying(initialUnderlying ?? seedSnapshot.symbol)
      const next = contracts.find((row) => sameUnderlying(text(row.underlying), requested)) ?? contracts[0]
      setSelectedKey(contractKey(next)); setQuery(contractName(next))
    }
  }, [contracts, initialUnderlying, seedSnapshot.symbol, selectedKey])
  useEffect(() => {
    const target = initialQuery?.trim().toUpperCase()
    if (!target || !contracts.length) return
    const next = contracts.find((row) => contractName(row).toUpperCase() === target)
      ?? contracts.find((row) => contractName(row).toUpperCase().includes(target))
    if (!next) return
    const name = contractName(next)
    setSelectedKey(contractKey(next))
    setQuery(name)
    setShowResults(false)
  }, [contracts, initialQuery, selectionToken])
  useEffect(() => {
    const serialized = JSON.stringify(bookmarks)
    window.localStorage.setItem('optionmesh.contract-bookmarks', serialized)
    void setDesktopBackedLocalStorage('optionmesh.contract-bookmarks', serialized)
  }, [bookmarks])

  const selected = contracts.find((row) => contractKey(row) === selectedKey) ?? contracts[0]
  const selectedSymbol = normalizeUnderlying(selected?.underlying ?? initialUnderlying ?? seedSnapshot.symbol) || seedSnapshot.symbol
  const selectedIdentity = useMemo(() => contractLookupIdentity(selected, selectedSymbol), [selected, selectedSymbol])
  const activeVenues = rawVenues
  const chainDescriptor = useMemo(() => volatilityChainResource(mode, sessionId, rawVenues, selectedSymbol), [mode, rawVenues, selectedSymbol, sessionId])
  const chainResource = useTerminalResource(chainDescriptor, { enabled: Boolean(selectedSymbol) })
  const candleDescriptor = useMemo(() => candlesResource(selectedSymbol, '1h', 720), [selectedSymbol])
  const candleResource = useTerminalResource(candleDescriptor, { enabled: Boolean(selectedSymbol) })
  const historyDays = range === '1D' ? 1 : range === '7D' ? 7 : 30
  const volumeIntervalMinutes = range === '1D' ? 15 : range === '7D' ? 60 : 240
  const volumeDescriptor = useMemo(() => optionVolumeHistoryResource(sessionId, selectedSymbol, historyDays, volumeIntervalMinutes, activeVenues), [activeVenues, historyDays, selectedSymbol, sessionId, volumeIntervalMinutes])
  const volumeResource = useTerminalResource(volumeDescriptor, { enabled: Boolean(selectedSymbol), forceOnMount: true })
  const contractPrintDescriptor = useMemo(() => contractLookupContractPrintsResource(sessionId, selectedIdentity, activeVenues, historyDays), [activeVenues, historyDays, selectedIdentity, sessionId])
  const contractPrintResource = useTerminalResource(contractPrintDescriptor, { enabled: Boolean(selectedIdentity), forceOnMount: true })
  const retainedVolume = useRef<{ key: string; value: NonNullable<typeof volumeResource.value> } | null>(null)
  const retainedPrints = useRef<{ key: string; value: NonNullable<typeof contractPrintResource.value> } | null>(null)
  if (volumeResource.value && (retainedVolume.current?.key !== volumeDescriptor.key || !retainedVolume.current || volumeResource.value.window?.complete === true || volumeResource.value.window?.completeness_scope === 'stale_retained_event_journal_plus_hot_tape')) {
    retainedVolume.current = { key: volumeDescriptor.key, value: volumeResource.value }
  }
  if (contractPrintResource.value && (retainedPrints.current?.key !== contractPrintDescriptor.key || !retainedPrints.current || contractPrintResource.value.window?.complete === true || contractPrintResource.value.window?.completeness_scope === 'stale_retained_event_journal_plus_hot_tape')) {
    retainedPrints.current = { key: contractPrintDescriptor.key, value: contractPrintResource.value }
  }
  const volumeHistory = retainedVolume.current?.key === volumeDescriptor.key ? retainedVolume.current.value : volumeResource.value
  const contractHistory = retainedPrints.current?.key === contractPrintDescriptor.key ? retainedPrints.current.value : contractPrintResource.value
  const historyPending = !volumeResource.value || volumeResource.value.window?.complete === false || contractPrintResource.value?.window?.complete === false
  useEffect(() => {
    const timer = window.setInterval(() => {
      void volumeResource.refresh().catch(() => undefined)
      void contractPrintResource.refresh().catch(() => undefined)
    }, historyPending ? 5_000 : 15_000)
    return () => window.clearInterval(timer)
  }, [contractPrintResource.refresh, historyPending, volumeResource.refresh])
  const candleHistory = candleResource.value ?? null
  const candles = candleHistory?.records ?? []
  const candleError = candleHistory ? null : candleResource.error
  const selectedPrints = useMemo(() => contractLookupChartPrints(contractHistory?.trades, selectedIdentity), [contractHistory?.trades, selectedIdentity])
  const dataMessage = candleResource.error || volumeResource.error || chainResource.error || contractPrintResource.error ? 'Some historical context is unavailable; the venue snapshot remains current.' : ''
  useEffect(() => () => { abortResource(contractPrintDescriptor.key) }, [contractPrintDescriptor.key])
  const activeSnapshot = chainResource.value ?? (sameUnderlying(seedSnapshot.symbol, selectedSymbol) ? seedSnapshot : null)
  const selectedRows = useMemo(() => {
    const rows = activeSnapshot?.records.filter((row) => selectedIdentity && sameEconomicContract(row, selectedIdentity)) ?? []
    return rows.length ? rows : selected ? [selected] : []
  }, [activeSnapshot, selected, selectedIdentity])
  const matches = useMemo(() => contractLookupMatches(contracts, query), [contracts, query])
  if (!selected) return <main className="contract-lookup-page"><p className="contract-lookup-empty">NO LISTED CONTRACT IS AVAILABLE IN THE CURRENT SNAPSHOT.</p></main>
  const selectContract = (row: Record<string, unknown>) => {
    setSelectedKey(contractKey(row)); setQuery(contractName(row)); setShowResults(false)
    const symbol = normalizeUnderlying(row.underlying)
    if (symbol) onSymbolChange?.(symbol)
  }
  const selectedContractName = contractName(selected)
  const isBookmarked = bookmarks.includes(selectedContractName)
  const toggleBookmark = () => {
    setBookmarks((current) => current.includes(selectedContractName) ? current.filter((name) => name !== selectedContractName) : [selectedContractName, ...current].slice(0, 12))
    if (!isBookmarked) setShowBookmarks(true)
  }
  const spot = number(selectedRows.find((row) => number(row.underlying_price) != null)?.underlying_price ?? selected?.underlying_price ?? candles.at(-1)?.close)
  const totalNotional = selectedRows.reduce((sum, row) => sum + (number(row.volume_notional_usd) ?? 0), 0)
  const quoteRows = selectedRows.slice(0, 10)
  const selectedQuote = selectedRows.find((row) => number(row.volume_24h) != null || number(row.open_interest) != null) ?? selected
  const scope = activeSnapshot?.scope ?? `${activeCatalog?.state?.toUpperCase() ?? 'LOADING'} CATALOG · ${activeCatalog?.venues.length ?? 0} PUBLIC VENUES`
  const updatedAt = activeSnapshot?.updated_at ?? activeCatalog?.updated_at

  return <main className="contract-lookup-page">
    <header className="contract-lookup-heading"><div><h1>Contract Look-Up</h1><p>Inspect contract-level venue quotes, public prints and underlying market context.</p></div><span>{scope} · {updatedAt ? `UPDATED ${dateTime(updatedAt).toUpperCase()}` : 'WAITING FOR DATA'}</span></header>
    <nav className="contract-lookup-mode"><span>WATCHLISTS</span><i>›</i><span>STOCK WATCHLIST</span><i>›</i><span>OPTIONS WATCHLIST</span><i>›</i><b>CONTRACT LOOK-UP</b><em>{mode === 'RAW' ? 'RAW SNAPSHOT · VENUE QUOTES' : 'AGGREGATED SNAPSHOT · ECONOMIC CONTRACTS'}</em></nav>
    <section className="contract-lookup-workspace">
      <section className="contract-lookup-main">
        <div className="contract-lookup-toolbar"><div className="contract-search"><label htmlFor="contract-search">SEARCH CONTRACT</label><input id="contract-search" value={query} onFocus={() => setShowResults(true)} onChange={(event) => { setQuery(event.target.value); setShowResults(true) }} onKeyDown={(event) => { if (event.key === 'Enter' && matches[0]) selectContract(matches[0]) }} />{showResults && <div className="contract-search-menu">{matches.length ? matches.map((row) => <button type="button" key={contractKey(row)} onMouseDown={(event) => event.preventDefault()} onClick={() => selectContract(row)}><b className={optionSide(row) === 'CALL' ? 'is-call' : 'is-put'}>{contractName(row)}</b><span>{text(row.underlying).toUpperCase()} · {venueLabel(text(row.exchange))} · {String(row.expiry ?? '—')}</span></button>) : <p>{catalogState.loading ? 'LOADING ALL LISTED CONTRACTS…' : 'NO MATCHING LISTED CONTRACT'}</p>}</div>}</div><button type="button" className={showCharts ? 'is-active' : ''} onClick={() => setShowCharts((value) => !value)}>SHOW CHARTS</button><button type="button" className={isBookmarked ? 'is-active' : ''} onClick={toggleBookmark}>{isBookmarked ? 'WATCHLISTED' : 'ADD TO WATCHLIST'}</button><button type="button" className={showBookmarks ? 'is-active' : ''} aria-expanded={showBookmarks} onClick={() => setShowBookmarks((value) => !value)}>BOOKMARKS {bookmarks.length}</button><button type="button" onClick={() => { void copyText(contractName(selected)).then((copied) => setMessage(copied ? 'Contract identifier copied to your clipboard.' : 'Clipboard permission was denied. Select and copy the contract identifier manually.')) }}>COPY CONTRACT</button><span>{contracts.length.toLocaleString('en-US')} LISTED CONTRACTS · {activeCatalog?.venues.length ?? 0} SOURCES</span></div>
        {showBookmarks && <section className="contract-bookmarks-drawer" aria-label="Saved contracts"><header><h2>Bookmarks <small>{bookmarks.length}</small></h2><span>LOCAL STORAGE</span></header><div>{bookmarks.length ? bookmarks.map((name) => { const row = contracts.find((item) => contractName(item) === name); return <article key={name} className={name === selectedContractName ? 'is-active' : ''}><button type="button" onClick={() => { if (row) selectContract(row); setShowBookmarks(false) }}><i>{row ? `${text(row.underlying).toUpperCase()} · ${venueLabel(text(row.exchange))}` : 'SAVED'}</i><b>{name}</b></button><button type="button" aria-label={`Remove ${name} from bookmarks`} onClick={() => setBookmarks((current) => current.filter((item) => item !== name))}>×</button></article> }) : <p>No saved contracts. Add the selected contract to keep it here.</p>}</div><footer>Bookmarks are retained locally on this device.</footer></section>}
        {(message || dataMessage) && <p className="contract-lookup-notice" role="status" aria-live="polite">{message || dataMessage}</p>}
        {showCharts && <section className="contract-chart-grid"><article className="contract-surface"><header><div><h2>Contract: <b className={optionSide(selectedQuote) === 'CALL' ? 'is-call' : 'is-put'}>{contractName(selected)}</b> <span>({Math.round(number(selectedQuote.dte) ?? 0)}D)</span></h2><p>{String(selectedQuote.expiry ?? '—')} · VOL {compact(number(selectedQuote.volume_24h))} · OI {compact(number(selectedQuote.open_interest))} · IV {number(selectedQuote.mark_iv) == null ? '—' : `${(number(selectedQuote.mark_iv)! * (number(selectedQuote.mark_iv)! <= 1 ? 100 : 1)).toFixed(1)}%`}</p></div><RangeControl kind="EXECUTIONS" range={range} setRange={setRange} /></header><div className="contract-chart-meta"><span className="is-put">■ BID / SELL</span><span className="is-call">■ ASK / BUY</span><span className="is-mid">■ MID</span><span>— AVG FILL</span><b>VOLUME NOTIONAL {money(totalNotional, 0)}</b></div><QuoteChart kind="contract" candles={candles} prints={selectedPrints} range={range} valueAvailable={Boolean(contractHistory)} loading={contractPrintResource.loading} error={contractPrintResource.error} /><footer>OBSERVED PUBLIC EXECUTIONS · {historyAvailability(selectedPrints as Array<{ timestamp: string }>, range, 'PRINTS')}</footer></article><article className="contract-surface"><header><div><h2><TickerLogo symbol={selectedSymbol} size={17} /> {selectedSymbol} <b>Options Volume</b></h2><p>Public underlying prices and observed option volume for {selectedSymbol}.</p></div><RangeControl kind="CALL + PUT VOLUME" range={range} setRange={setRange} /></header><div className="contract-chart-meta"><span className="is-put">■ PUT VOLUME</span><span className="is-call">■ CALL VOLUME</span><span>— {selectedSymbol} SPOT</span><b>SPOT {money(spot, 2)}</b></div><QuoteChart kind="underlying" candles={candles} volumeBuckets={volumeHistory?.records} range={range} valueAvailable={Boolean(candleHistory || volumeHistory)} loading={candleResource.loading || volumeResource.loading} error={candleError || volumeResource.error} /><footer>OBSERVED OPTION VOLUME · {historyAvailability(volumeHistory?.records ?? [], range)} · {Number(volumeHistory?.window?.print_count ?? 0).toLocaleString('en-US')} PRINTS</footer></article></section>}
        <section className="contract-table-grid"><article className="contract-table-surface"><header><h2>Venue Quote Snapshot: <b className={optionSide(selected) === 'CALL' ? 'is-call' : 'is-put'}>{contractName(selected)}</b></h2><span>{quoteRows.length} OBSERVED VENUES</span></header><table><thead><tr><th>VENUE</th><th>EXPIRY</th><th>STRIKE</th><th>TYPE</th><th title="Public option volume reported by this venue for the contract.">VOL</th><th title="Current contract open interest reported by this venue.">OI</th><th title="Open-interest change since the last comparable snapshot from the same venue.">Δ OI · LAST</th><th>MARK</th><th>BID / ASK</th><th>IV</th><th>NOTIONAL</th></tr></thead><tbody>{quoteRows.map((row, index) => {
          const crossed = row.bbo_crossed === true || text(row.quality_flags).toLowerCase().includes('crossed')
          const volume = number(row.volume_24h)
          const oi = number(row.open_interest)
          const oiChange = number(row.oi_change)
          return <tr key={`${text(row.exchange)}-${index}`}><td>{venueLabel(text(row.exchange))}</td><td>{String(row.expiry ?? '—')}</td><td>{money(number(row.strike), 0)}</td><td className={optionSide(row) === 'CALL' ? 'is-call' : 'is-put'}>{optionSide(row)}</td><td title={volume === 0 ? 'No public option volume was reported for this contract over the venue window.' : volume == null ? 'This venue did not provide comparable contract volume.' : undefined}>{compact(volume)}</td><td title={oi === 0 ? 'The venue currently reports zero open interest for this contract.' : oi == null ? 'This venue did not provide contract open interest.' : undefined}>{compact(oi)}</td><td className={oiChange == null ? '' : oiChange >= 0 ? 'is-call' : 'is-put'} title={oiChange === 0 ? 'No open-interest change was observed since the preceding comparable venue snapshot.' : oiChange == null ? 'No comparable preceding venue snapshot is available.' : undefined}>{oiChange == null ? '—' : `${oiChange >= 0 ? '+' : ''}${compact(oiChange)}`}</td><td>{money(number(row.mark_price ?? row.mark_usd ?? row.mark), 4)}</td><td title={crossed ? 'The source reported a crossed quote.' : undefined}>{money(number(row.bid_usd ?? row.bid), 4)} / {money(number(row.ask_usd ?? row.ask), 4)}{crossed ? <small className="contract-data-warning">CROSSED</small> : null}</td><td>{number(row.mark_iv) == null ? '—' : `${(number(row.mark_iv)! * (number(row.mark_iv)! <= 1 ? 100 : 1)).toFixed(1)}%`}</td><td title={number(row.volume_notional_usd) === 0 && volume === 0 ? 'Zero notional follows the venue-reported zero contract volume.' : undefined}>{money(number(row.volume_notional_usd), 0)}</td></tr>
        })}</tbody></table></article></section>
        <HistoricalOptionsMetrics symbol={selectedSymbol} rows={activeSnapshot?.metric_history ?? []} />
      </section>
    </section>
  </main>
}
