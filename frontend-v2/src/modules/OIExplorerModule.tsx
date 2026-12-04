import { useTableReadingAnchor } from '../lib/useTableReadingAnchor'
import { useUiState } from '../lib/uiSession'
import { venueLabel, venueLabels } from '../lib/venueLabel'
import { ResourceWaitNotice } from '../components/ResourceWaitNotice'
import { toggleRawVenueSelection } from '../lib/rawVenueSelection'
export { toggleRawVenueSelection } from '../lib/rawVenueSelection'
import { useCallback, useMemo, useRef, useState } from 'react'
import { compact, money, terminalTime } from '../lib/format'
import { type ChainRecord, type ChainSnapshot, type DataMode, type OiTickerSection } from '../lib/api'
import { TickerLogo } from '../components/TickerLogo'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { finiteNumber } from '../lib/numeric'
import { chainCompletenessDetail } from '../lib/chainCompleteness'
import { dataStateRecovery, evidenceState, missingCellExplanation } from '../lib/chainCellEvidence'
import { marketChainResource } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import './gex-module.css'
import './oi-explorer.css'

const viewPublications = ['market-chain']

type ViewMode = 'TICKER' | 'CONTRACT'
type Preset = 'CUSTOM' | 'ASK' | 'BID' | 'CARRYOVER'
type SortKey = 'CHANGE' | 'OI' | 'VOLUME'
type TickerSortKey = 'TICKER' | 'PREVIOUS_OI' | 'OI' | 'CHANGE' | 'CHANGE_PCT' | 'PREVIOUS_VOLUME' | 'VOLUME' | 'CALL_PREVIOUS_OI' | 'CALL_OI' | 'PUT_PREVIOUS_OI' | 'PUT_OI'
type ColumnKey = 'ticker' | 'strike' | 'type' | 'expiry' | 'dte' | 'spot' | 'otm' | 'volume' | 'prevVolume' | 'oi' | 'prevOi' | 'change' | 'changePct' | 'volOi' | 'notional' | 'venue'
export type OptionKind = 'CALL' | 'PUT'
type AverageVolumeState = 'READY' | 'WARMING' | 'STALE' | null
export type OiRow = { id: string; ticker: string; contract: string; venue: string; timestamp: string | null; strike: number; type: OptionKind; expiry: string; dte: number | null; spot: number | null; otm: number | null; volume: number | null; previousVolume: number | null; averageVolume: number | null; tickerAverageVolume: number | null; callAverageVolume: number | null; putAverageVolume: number | null; averageVolumeSamples: number | null; averageVolumeState: AverageVolumeState; bidVolume: number | null; askVolume: number | null; oi: number; previousOi: number | null; change: number | null; changePct: number | null; volOi: number | null; notional: number | null }
type TickerOiRow = { ticker: string; venue: string | null; latestTimestamp: string | null; volumeTimestamp: string | null; previousOi: number | null; oi: number | null; change: number | null; changePct: number | null; previousVolume: number | null; volume: number | null; volumeAvailableContracts: number | null; volumeContracts: number | null; averageVolumeDelta: number | null; averageVolumeSamples: number | null; averageVolumeState: AverageVolumeState; referenceAsOf?: string | null; referenceReason?: string | null; comparisonVenues?: string; calls: OiTotals; puts: OiTotals }
type OiTotals = { previousOi: number | null; oi: number | null; change: number | null; changePct: number | null; volume: number | null; volumeAvailableContracts: number | null; volumeContracts: number | null; averageVolumeDelta: number | null; volumeSides: { bid: number; ask: number } | null }

const primaryTickerOrder = new Map([['BTC', 0], ['ETH', 1], ['SOL', 2]])

const columns: Array<{ key: ColumnKey; label: string }> = [
  { key: 'ticker', label: 'TICKER' }, { key: 'strike', label: 'STRIKE' }, { key: 'type', label: 'TYPE' }, { key: 'expiry', label: 'EXPIRY' }, { key: 'dte', label: 'DTE' }, { key: 'spot', label: 'SPOT' }, { key: 'otm', label: '% OTM' }, { key: 'volume', label: 'VOL' }, { key: 'prevVolume', label: 'PREV VOL' }, { key: 'oi', label: 'OI' }, { key: 'prevOi', label: 'PREV OI' }, { key: 'change', label: 'OI Δ' }, { key: 'changePct', label: '% OI Δ' }, { key: 'volOi', label: 'VOL / OI' }, { key: 'notional', label: 'OI NOTIONAL' }, { key: 'venue', label: 'VENUE' },
]

function numberOf(record: ChainRecord, ...keys: string[]) { for (const key of keys) { const value = finiteNumber(record[key]); if (value != null) return value } return null }
function textOf(record: ChainRecord, ...keys: string[]) { for (const key of keys) { const value = record[key]; if (typeof value === 'string' && value.trim()) return value.trim() } return '' }
function amount(value: number | null | undefined) { return compact(value).replace(/^\+/, '') }
function signed(value: number | null | undefined) { return value == null || !Number.isFinite(value) ? '—' : compact(value) }
export function optionType(value: unknown): OptionKind | null {
  const normalized = String(value ?? '').trim().toUpperCase()
  if (normalized === 'C' || normalized === 'CALL') return 'CALL'
  if (normalized === 'P' || normalized === 'PUT') return 'PUT'
  return null
}
export function oiShouldShowStateNote({ loading, error, state, displayedResultCount }: { loading: boolean; error: string | null | undefined; state: string; displayedResultCount: number }) {
  return loading || error != null || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED'].includes(state) || displayedResultCount === 0
}
function expiryLabel(value: string) { const date = new Date(value); return Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).format(date).toUpperCase() : '—' }
function Asset({ symbol }: { symbol: string }) { return <span className="oi-asset"><TickerLogo symbol={symbol}/><b>{symbol}</b></span> }
function unavailable(reason: string) { return <span title={reason} aria-label={reason}>—</span> }
function sumKnown(values: Array<number | null>) { const known = values.filter((value): value is number => value != null && Number.isFinite(value)); return known.length ? known.reduce((total, value) => total + value, 0) : null }
function signedAmount(value: number | null) { return value == null ? '—' : `${value >= 0 ? '+' : ''}${amount(value)}` }
function signedPercent(value: number | null) { return value == null ? '—' : `${value >= 0 ? '+' : ''}${value.toFixed(1)}%` }
function OiChip({ value, observed, total }: { value: number | null; observed?: number | null; total?: number | null }) {
  if (value == null) return <>—</>
  const partial = observed != null && total != null && observed < total
  const explanation = partial ? `Complete volume coverage: ${observed} of ${total} listed contracts. Displayed volume is a measured subtotal; missing source values are not counted as zero.` : undefined
  return <span className="oi-value-chip" title={explanation} tabIndex={partial ? 0 : undefined} aria-label={explanation}>{amount(value)}{partial && <small aria-hidden="true">*</small>}</span>
}
function SideBalance({ value }: { value: { bid: number; ask: number } | null }) {
  if (value == null || value.bid + value.ask <= 0) return <span className="oi-volume-sides" title="No bid/ask-attributed option prints were retained for these contracts." aria-label="No bid or ask-attributed option prints available">—</span>
  const total = value.bid + value.ask; const bid = Math.round(value.bid / total * 100); const ask = 100 - bid
  return <span className="oi-side-balance"><i className="oi-side-bid" style={{ width: `${bid}%` }}>{bid >= 34 ? `${bid}%` : ''}</i><i className="oi-side-ask" style={{ width: `${ask}%` }}>{ask >= 34 ? `${ask}%` : ''}</i></span>
}
function AverageDelta({ value, state, latestTimestamp, referenceAsOf, venues = '', reason }: { value: number | null; state: AverageVolumeState; latestTimestamp: string | null; referenceAsOf?: string | null; venues?: string; reason?: string | null }) {
  if (state === 'STALE') {
    const explanation = reason || 'Comparison paused: one or more option records are older than the current market snapshot.'
    return <span className="oi-average-warming" title={explanation} aria-label={explanation}>—</span>
  }
  const outdated = latestTimestamp != null && Date.now() - Date.parse(latestTimestamp) > 30 * 60_000
  if (outdated) {
    const explanation = `Comparison paused: the latest factual contract observation is from ${latestTimestamp}. Refreshing cannot replace a missing venue update.`
    return <span className="oi-average-warming" title={explanation} aria-label={explanation}>SOURCE OUTDATED</span>
  }
  if (state == null) return <span title="Comparison requires the full unfiltered ticker scope.">—</span>
  if (state !== 'READY' || value == null) {
    const explanation = reason || 'Waiting for a prior factual volume snapshot of the same ticker, venue and measured-data coverage.'
    return <span className="oi-average-warming" title={explanation} aria-label={explanation}>—</span>
  }
  const width = Math.max(14, Math.min(45, Math.log10(Math.abs(value) + 1) * 12))
  const explanation = `Change in reported rolling option volume since the previous comparable snapshot${referenceAsOf ? ` (${referenceAsOf})` : ''}${venues ? ` on ${venues}` : ''}: ${signedAmount(value)}. The listed option universe may change between snapshots. Unavailable venue volumes are excluded; VOL remains the separately reported current volume. ${reason || ''}`
  return <span className={`oi-average-delta ${value >= 0 ? 'is-positive' : 'is-negative'}`} title={explanation} aria-label={explanation}><b>{signedAmount(value)}</b><i style={{ width: `${width}px` }}/></span>
}
function TickerSortHeader({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) { return <button type="button" className={active ? 'is-sorted' : ''} onClick={onClick}>{label}<svg viewBox="0 0 8 11" aria-hidden="true"><path d="m1 4 3-3 3 3M7 7 4 10 1 7"/></svg></button> }

export function oiRowsFromRecords(records: ChainRecord[]): OiRow[] {
  return records.flatMap((record, index) => {
    const strike = numberOf(record, 'strike'); const oi = numberOf(record, 'open_interest_underlying', 'open_interest')
    if (strike == null || oi == null || strike <= 0 || oi < 0) return []
    const ticker = textOf(record, 'underlying', 'base_currency').toUpperCase()
    const type = optionType(record.option_type)
    if (!ticker || type == null) return []
    const expiry = textOf(record, 'expiry'); const venue = textOf(record, 'exchange', 'venue', 'venues').toUpperCase() || 'PUBLIC VENUE'
    const spot = numberOf(record, 'underlying_price'); const previousOi = numberOf(record, 'previous_open_interest_underlying', 'previous_open_interest'); const listedChange = numberOf(record, 'oi_change_underlying', 'oi_change'); const change = previousOi == null ? listedChange : oi - previousOi
    const volume = numberOf(record, 'volume_underlying', 'volume_24h', 'volume'); const previousVolume = numberOf(record, 'previous_volume_underlying', 'previous_volume_24h'); const averageVolume = numberOf(record, 'average_volume_underlying', 'average_volume', 'avg_volume'); const bidVolume = numberOf(record, 'bid_volume', 'bid_size', 'bid_amount'); const askVolume = numberOf(record, 'ask_volume', 'ask_size', 'ask_amount'); const contract = textOf(record, 'instrument', 'instrument_name', 'symbol', 'contract') || `${ticker}-${expiry.slice(0, 10).replaceAll('-', '')}-${money(strike)}-${type[0]}`
    const otm = spot != null && spot > 0 ? (type === 'CALL' ? strike - spot : spot - strike) / spot * 100 : null
    const averageVolumeState = textOf(record, 'average_volume_state').toUpperCase()
    return [{ id: `${venue}:${contract}:${index}`, ticker, contract, venue, timestamp: textOf(record, 'timestamp') || null, strike, type, expiry, dte: numberOf(record, 'dte'), spot, otm, volume, previousVolume, averageVolume, tickerAverageVolume: numberOf(record, 'average_volume_ticker'), callAverageVolume: numberOf(record, 'call_average_volume_ticker'), putAverageVolume: numberOf(record, 'put_average_volume_ticker'), averageVolumeSamples: numberOf(record, 'average_volume_samples'), averageVolumeState: averageVolumeState === 'READY' || averageVolumeState === 'WARMING' || averageVolumeState === 'STALE' ? averageVolumeState : null, bidVolume, askVolume, oi, previousOi, change, changePct: change != null && previousOi != null && previousOi > 0 ? change / previousOi * 100 : null, volOi: volume != null && oi > 0 ? volume / oi : null, notional: numberOf(record, 'oi_notional_usd') }]
  })
}

export function tickerRowsFromSummaries(summaries: NonNullable<ChainSnapshot['ticker_summaries']>): TickerOiRow[] {
  const totals = (section: OiTickerSection, reference: number | null | undefined, comparable: number | null | undefined): OiTotals => {
    const oi = section.oi
    const change = oi == null ? null : section.previous_oi == null ? section.listed_change : oi - section.previous_oi
    return {
      previousOi: section.previous_oi,
      oi,
      change,
      changePct: change != null && section.previous_oi != null && section.previous_oi > 0 ? change / section.previous_oi * 100 : null,
      volume: section.volume,
      volumeAvailableContracts: section.volume_available_contracts ?? null,
      volumeContracts: section.volume_contracts ?? null,
      averageVolumeDelta: comparable != null && reference != null ? comparable - reference : null,
      volumeSides: section.bid_volume != null && section.ask_volume != null ? { bid: section.bid_volume, ask: section.ask_volume } : null,
    }
  }
  return summaries.map((summary) => {
    const all = totals(summary.all, summary.reference_volume_ticker, summary.reference_current_volume_ticker)
    return {
      ticker: summary.underlying,
      venue: summary.venue ?? null,
      latestTimestamp: summary.timestamp,
      volumeTimestamp: summary.volume_as_of ?? summary.timestamp,
      previousOi: all.previousOi,
      oi: all.oi,
      change: all.change,
      changePct: all.changePct,
      previousVolume: summary.all.previous_volume,
      volume: all.volume,
      volumeAvailableContracts: all.volumeAvailableContracts,
      volumeContracts: all.volumeContracts,
      averageVolumeDelta: all.averageVolumeDelta,
      averageVolumeSamples: summary.average_volume_samples,
      averageVolumeState: summary.reference_state ?? 'WARMING',
      referenceAsOf: summary.reference_as_of,
      referenceReason: summary.reference_reason,
      comparisonVenues: summary.reference_venues ?? '',
      calls: totals(summary.calls, summary.call_reference_volume_ticker, summary.call_reference_current_volume_ticker),
      puts: totals(summary.puts, summary.put_reference_volume_ticker, summary.put_reference_current_volume_ticker),
    }
  })
}

export function sortTickerRows(rows: TickerOiRow[], mode: DataMode, sort: TickerSortKey, direction: 'ASC' | 'DESC'): TickerOiRow[] {
  const value = (row: TickerOiRow) => {
    switch (sort) { case 'TICKER': return row.ticker; case 'PREVIOUS_OI': return row.previousOi ?? Number.NEGATIVE_INFINITY; case 'OI': return row.oi ?? Number.NEGATIVE_INFINITY; case 'CHANGE': return row.change ?? Number.NEGATIVE_INFINITY; case 'CHANGE_PCT': return row.changePct ?? Number.NEGATIVE_INFINITY; case 'PREVIOUS_VOLUME': return row.previousVolume ?? Number.NEGATIVE_INFINITY; case 'VOLUME': return row.volume ?? Number.NEGATIVE_INFINITY; case 'CALL_PREVIOUS_OI': return row.calls.previousOi ?? Number.NEGATIVE_INFINITY; case 'CALL_OI': return row.calls.oi ?? Number.NEGATIVE_INFINITY; case 'PUT_PREVIOUS_OI': return row.puts.previousOi ?? Number.NEGATIVE_INFINITY; case 'PUT_OI': return row.puts.oi ?? Number.NEGATIVE_INFINITY }
  }
  return [...rows].sort((left, right) => {
    const leftPriority = primaryTickerOrder.get(left.ticker.toUpperCase()) ?? Number.MAX_SAFE_INTEGER
    const rightPriority = primaryTickerOrder.get(right.ticker.toUpperCase()) ?? Number.MAX_SAFE_INTEGER
    if (leftPriority !== rightPriority) return leftPriority - rightPriority
    if (mode === 'RAW' && left.ticker !== right.ticker) return left.ticker.localeCompare(right.ticker)
    const a = value(left); const b = value(right)
    const comparison = typeof a === 'string' ? a.localeCompare(String(b)) : Number(a) - Number(b)
    return (direction === 'ASC' ? comparison : -comparison) || (left.venue ?? '').localeCompare(right.venue ?? '')
  })
}

function OiColumns({ visible, onChange }: { visible: Set<ColumnKey>; onChange: (key: ColumnKey) => void }) {
  const [open, setOpen] = useState(false)
  return <div className="oi-columns"><button type="button" aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen((value) => !value)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3h10M3 8h10M3 13h10"/></svg>Columns</button>{open && <div className="oi-columns-menu" role="listbox" aria-label="Visible columns">{columns.map((column) => <label key={column.key}><input type="checkbox" checked={visible.has(column.key)} disabled={visible.size === 1 && visible.has(column.key)} onChange={() => onChange(column.key)}/><span>{column.label}</span></label>)}</div>}</div>
}

export function OIExplorerModule({ snapshot: _seed, mode, sessionId, rawVenues, availableVenues, onRawVenuesChange }: { snapshot?: ChainSnapshot; mode: DataMode; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void }) {
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const tableRef = useRef<HTMLElement>(null)
  const [view, setView] = useUiState<ViewMode>('view', 'TICKER')
  const descriptor = useMemo(() => marketChainResource(mode, sessionId, rawVenues, 'OI', view === 'TICKER'), [mode, rawVenues, sessionId, view])
  const resource = useTerminalResource(descriptor, { enabled: Boolean(sessionId) })
  const snapshot = resource.value
  const loading = resource.loading
  const refreshing = resource.refreshing && snapshot != null
  const error = resource.error
  const refresh = useCallback(async () => {
    await resource.refresh().catch(() => undefined)
  }, [resource.refresh])
  const toggleVenue = (venue: string) => onRawVenuesChange(toggleRawVenueSelection(rawVenues, availableVenues, venue))
  useMarketUpdateRefresh(refresh, 5_000, undefined, 15_000, viewPublications)
  const [preset, setPreset] = useUiState<Preset>('preset', 'CUSTOM')
  const [query, setQuery] = useUiState('query', '')
  const [limit, setLimit] = useUiState('limit', 100)
  const [sort, setSort] = useUiState<SortKey>('sort', 'CHANGE')
  const [tickerSort, setTickerSort] = useUiState<TickerSortKey>('tickerSort', 'CALL_OI')
  const [tickerSortDirection, setTickerSortDirection] = useUiState<'ASC' | 'DESC'>('tickerSortDirection', 'DESC')
  const [visibleColumns, setVisibleColumns] = useUiState('visibleColumns', () => new Set<ColumnKey>(columns.map((column) => column.key)))
  const records = snapshot?.records ?? []
  const useCompleteSummaries = Boolean(snapshot?.ticker_summaries?.length) && preset === 'CUSTOM' && !query.trim()
  const excludedOptionTypeCount = useMemo(() => records.filter((record) => optionType(record.option_type) == null).length, [records])
  const contractRows = useMemo<OiRow[]>(() => view === 'CONTRACT' || !useCompleteSummaries ? oiRowsFromRecords(records) : [], [records, view, useCompleteSummaries])
  const filteredRows = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const filtered = contractRows.filter((row) => {
      if (needle && !`${row.ticker} ${row.contract} ${row.expiry} ${row.venue} ${row.strike}`.toLowerCase().includes(needle)) return false
      if (preset === 'ASK') return row.change != null && row.change > 0
      if (preset === 'BID') return row.change != null && row.change < 0
      if (preset === 'CARRYOVER') return row.volume != null && row.previousVolume != null && row.volume > row.previousVolume
      return true
    })
    return filtered.sort((left, right) => sort === 'OI' ? right.oi - left.oi : sort === 'VOLUME' ? (right.volume ?? -1) - (left.volume ?? -1) : (right.change ?? Number.NEGATIVE_INFINITY) - (left.change ?? Number.NEGATIVE_INFINITY))
  }, [contractRows, preset, query, sort])
  const tickerRows = useMemo<TickerOiRow[]>(() => {
    if (useCompleteSummaries) return sortTickerRows(tickerRowsFromSummaries(snapshot!.ticker_summaries!), mode, tickerSort, tickerSortDirection)
    const groups = new Map<string, OiRow[]>()
    filteredRows.forEach((row) => {
      const key = mode === 'RAW' ? `${row.ticker}:${row.venue}` : row.ticker
      const group = groups.get(key)
      if (group) group.push(row)
      else groups.set(key, [row])
    })
    const totals = (source: OiRow[]): OiTotals => {
      const previousOi = source.every((row) => row.previousOi != null) ? sumKnown(source.map((row) => row.previousOi)) : null
      const oi = source.reduce((total, row) => total + row.oi, 0)
      const listedChange = source.every((row) => row.change != null) ? sumKnown(source.map((row) => row.change)) : null
      const change = previousOi == null ? listedChange : oi - previousOi
      const volume = sumKnown(source.map((row) => row.volume))
      const averageVolume = sumKnown(source.map((row) => row.averageVolume))
      const bid = sumKnown(source.map((row) => row.bidVolume))
      const ask = sumKnown(source.map((row) => row.askVolume))
      return { previousOi, oi, change, changePct: change != null && previousOi != null && previousOi > 0 ? change / previousOi * 100 : null, volume, volumeAvailableContracts: source.filter((row) => row.volume != null).length, volumeContracts: source.length, averageVolumeDelta: volume != null && averageVolume != null ? volume - averageVolume : null, volumeSides: bid != null && ask != null ? { bid, ask } : null }
    }
    const localRows = [...groups.values()].map((source) => {
      const ticker = source[0].ticker
      const venue = mode === 'RAW' ? source[0].venue : null
      const all = totals(source); const calls = totals(source.filter((row) => row.type === 'CALL')); const puts = totals(source.filter((row) => row.type === 'PUT'))
      const averageVolumeSamples = source.find((row) => row.averageVolumeSamples != null)?.averageVolumeSamples ?? null
      return {
        ticker,
        venue,
        latestTimestamp: source.map((row) => row.timestamp).filter((value): value is string => value != null).sort().at(-1) ?? null,
        volumeTimestamp: source.map((row) => row.timestamp).filter((value): value is string => value != null).sort().at(-1) ?? null,
        previousOi: all.previousOi,
        oi: all.oi,
        change: all.change,
        changePct: all.changePct,
        previousVolume: sumKnown(source.map((row) => row.previousVolume)),
        volume: all.volume,
        volumeAvailableContracts: all.volumeAvailableContracts,
        volumeContracts: all.volumeContracts,
        averageVolumeDelta: null,
        averageVolumeSamples,
        averageVolumeState: null,
        calls: { ...calls, averageVolumeDelta: null },
        puts: { ...puts, averageVolumeDelta: null },
      }
    })
    return sortTickerRows(localRows, mode, tickerSort, tickerSortDirection)
  }, [filteredRows, snapshot, useCompleteSummaries, tickerSort, tickerSortDirection, mode])
  const rows = filteredRows.slice(0, limit)
  const visibleTickerRows = tickerRows.slice(0, limit)
  useTableReadingAnchor(tableRef, view === 'TICKER' ? tickerRows : filteredRows, JSON.stringify([view, query, limit, sort, tickerSort, tickerSortDirection, [...visibleColumns]]))
  const displayedResultCount = view === 'TICKER' ? visibleTickerRows.length : rows.length
  const shownColumns = columns.filter((column) => visibleColumns.has(column.key))
  const toggleColumn = (key: ColumnKey) => setVisibleColumns((current) => {
    if (current.has(key) && current.size === 1) return current
    const next = new Set(current)
    if (next.has(key)) next.delete(key); else next.add(key)
    return next
  })
  const toggleTickerSort = (next: TickerSortKey) => { if (tickerSort === next) setTickerSortDirection((value) => value === 'ASC' ? 'DESC' : 'ASC'); else { setTickerSort(next); setTickerSortDirection('DESC') } }
  const changeTone = (value: number | null) => value == null ? 'oi-muted' : value >= 0 ? 'oi-positive' : 'oi-negative'
  const completenessDetail = chainCompletenessDetail(snapshot)
  const oiCoverage = snapshot?.oi_source_coverage
  const oiVenueCount = oiCoverage
    ? oiCoverage.filter((source) => source.oi_supported && source.oi_available > 0).length
    : new Set(records.filter((record) => numberOf(record, 'open_interest_underlying', 'open_interest') != null)
      .map((record) => textOf(record, 'exchange').toUpperCase()).filter(Boolean)).size
  const supportedOiContracts = oiCoverage?.filter((source) => source.oi_supported).reduce((sum, source) => sum + source.contracts, 0)
  const observedOiContracts = oiCoverage?.filter((source) => source.oi_supported).reduce((sum, source) => sum + source.oi_available, 0)
  const freshOiContracts = oiCoverage?.filter((source) => source.oi_supported).reduce((sum, source) => sum + source.oi_fresh, 0)
  const retainedOiContracts = observedOiContracts != null && freshOiContracts != null ? observedOiContracts - freshOiContracts : null
  const observedVolumeContracts = oiCoverage?.filter((source) => source.oi_supported).reduce((sum, source) => sum + source.volume_available, 0)
  const completenessSummary = snapshot
    ? `OI DATA · ${oiVenueCount} venues with contract OI · ${snapshot.source_count ?? snapshot.venues.length} connected`
    : 'UPDATING OPEN INTEREST'
  const coverageDetail = `${completenessDetail}. On the full RAW chain, ${observedOiContracts ?? '—'} of ${supportedOiContracts ?? '—'} contracts from OI-capable venues have observed OI; ${freshOiContracts ?? '—'} have OI observed within 30 minutes; ${observedVolumeContracts ?? '—'} have reported 24-hour volume. Older OI remains visible in the ticker rows but is excluded from the recent total. The contract table is a bounded selection; ticker totals use the full factual chain.${excludedOptionTypeCount ? ` ${excludedOptionTypeCount} records excluded because option_type is missing or unsupported.` : ''}`
  const emptyState = dataStateRecovery(snapshot, loading, error)
  const state = evidenceState(snapshot, loading)
  const showStateNote = oiShouldShowStateNote({ loading, error, state, displayedResultCount })
  const cell = (row: OiRow, key: ColumnKey) => {
    switch (key) {
      case 'ticker': return <Asset symbol={row.ticker}/>
      case 'strike': return money(row.strike)
      case 'type': return <span className={row.type === 'CALL' ? 'oi-call' : 'oi-put'}>{row.type}</span>
      case 'expiry': return <button className="oi-contract" type="button">{expiryLabel(row.expiry)}</button>
      case 'dte': return row.dte == null ? unavailable('DTE unavailable in the retained open-interest record') : `${Math.ceil(row.dte)}d`
      case 'spot': return row.spot == null ? unavailable('Underlying spot unavailable in the retained open-interest record') : `$${money(row.spot)}`
      case 'otm': return row.otm == null ? unavailable('Moneyness unavailable because spot or strike is missing') : `${row.otm >= 0 ? '' : '−'}${Math.abs(row.otm).toFixed(1)}%`
      case 'volume': return row.volume == null ? unavailable(missingCellExplanation(snapshot, 'volume')) : amount(row.volume)
      case 'prevVolume': return row.previousVolume == null ? unavailable('Previous volume unavailable in the available venue history') : amount(row.previousVolume)
      case 'oi': return amount(row.oi)
      case 'prevOi': return row.previousOi == null ? unavailable('Previous open interest unavailable in the available venue history') : amount(row.previousOi)
      case 'change': return <span className={changeTone(row.change)}>{signed(row.change)}</span>
      case 'changePct': return <span className={changeTone(row.changePct)}>{row.changePct == null ? '—' : `${row.changePct >= 0 ? '+' : ''}${row.changePct.toFixed(1)}%`}</span>
      case 'volOi': return row.volOi == null ? unavailable('Volume/OI unavailable because observed volume or OI is missing') : row.volOi.toFixed(2)
      case 'notional': return row.notional == null ? unavailable(missingCellExplanation(snapshot, 'oi_notional')) : `$${amount(row.notional)}`
      case 'venue': return venueLabels(row.venue)
    }
  }
  return <main className="oi-workbench"><ResourceWaitNotice waiting={resource.waitExceeded} />
    <header className="oi-head"><div><h1>Open Interest</h1><span>Current public-OI comparison</span><small title={coverageDetail} aria-label={`Open interest coverage: ${coverageDetail}`}>{completenessSummary}</small></div><p>OPEN INTEREST VALUES AS OF: <b>{snapshot?.updated_at ? `${new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).format(new Date(snapshot.updated_at)).toUpperCase()} · ${terminalTime(snapshot.updated_at)} LOCAL` : 'WAITING FOR SNAPSHOT'}</b></p></header>
    <section className="oi-toolbar" aria-label="Open interest controls"><div className="oi-view-tabs"><button type="button" className={view === 'TICKER' ? 'is-current' : ''} onClick={() => { setQuery(''); setPreset('CUSTOM'); setView('TICKER') }}>Ticker OI</button><button type="button" className={view === 'CONTRACT' ? 'is-current' : ''} onClick={() => setView('CONTRACT')}>Contract OI</button></div>{mode === 'RAW' && <><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></>}<button type="button" className="oi-results" title={`Display cap: ${limit}`} aria-label={`Results displayed: ${displayedResultCount}. Display cap: ${limit}.`} onClick={() => setLimit((value) => value === 50 ? 100 : value === 100 ? 250 : 50)}>Results <b>{displayedResultCount}</b></button><button type="button" className="oi-refresh" onClick={() => void refresh()} disabled={loading || refreshing}>{loading || refreshing ? 'Updating' : 'Refresh'}</button>{view === 'CONTRACT' && <><div className="oi-presets"><button type="button" className={preset === 'CUSTOM' ? 'is-current' : ''} onClick={() => setPreset('CUSTOM')}>Custom</button><button type="button" className={preset === 'ASK' ? 'is-current' : ''} onClick={() => setPreset('ASK')}>OI increasing</button><button type="button" className={preset === 'BID' ? 'is-current' : ''} onClick={() => setPreset('BID')}>OI decreasing</button><button type="button" className={preset === 'CARRYOVER' ? 'is-current' : ''} onClick={() => setPreset('CARRYOVER')}>High volume carryover</button></div><OiColumns visible={visibleColumns} onChange={toggleColumn}/></>}</section>
    {view === 'CONTRACT' && <section className="oi-filter-row"><label><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="4.5"/><path d="m12 12 4 4"/></svg><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filter tickers or contracts" aria-label="Filter tickers or contracts"/></label><span><b>{mode}</b> · {snapshot?.scope ?? 'WAITING FOR SNAPSHOT'} · {snapshot?.venues.length ?? 0} observed venues</span></section>}
    {showStateNote && <section className="oi-state-note" aria-live="polite"><b>{emptyState.heading}</b><span>{emptyState.body}</span><button type="button" onClick={() => void refresh()} disabled={loading || refreshing}>{loading || refreshing ? 'Updating…' : emptyState.action}</button></section>}
    <section ref={tableRef} className="oi-table-shell" data-ui-scroll-key="oi-table">{view === 'TICKER' ? <table className={`oi-table oi-ticker-summary ${mode === 'RAW' ? 'is-raw' : ''}`}><thead><tr><th><TickerSortHeader label="TICKER" active={tickerSort === 'TICKER'} onClick={() => toggleTickerSort('TICKER')}/></th>{mode === 'RAW' && <th>VENUE</th>}<th><TickerSortHeader label="PREV OI" active={tickerSort === 'PREVIOUS_OI'} onClick={() => toggleTickerSort('PREVIOUS_OI')}/></th><th><TickerSortHeader label="OI" active={tickerSort === 'OI'} onClick={() => toggleTickerSort('OI')}/></th><th><TickerSortHeader label="OI CHG" active={tickerSort === 'CHANGE'} onClick={() => toggleTickerSort('CHANGE')}/></th><th><TickerSortHeader label="OI CHG %" active={tickerSort === 'CHANGE_PCT'} onClick={() => toggleTickerSort('CHANGE_PCT')}/></th><th><TickerSortHeader label="PREV VOL" active={tickerSort === 'PREVIOUS_VOLUME'} onClick={() => toggleTickerSort('PREVIOUS_VOLUME')}/></th><th><TickerSortHeader label="VOL" active={tickerSort === 'VOLUME'} onClick={() => toggleTickerSort('VOLUME')}/></th><th>VOL Δ VS PREV</th><th className="oi-group-start"><TickerSortHeader label="C PREV OI" active={tickerSort === 'CALL_PREVIOUS_OI'} onClick={() => toggleTickerSort('CALL_PREVIOUS_OI')}/></th><th><TickerSortHeader label="C OI" active={tickerSort === 'CALL_OI'} onClick={() => toggleTickerSort('CALL_OI')}/></th><th>C OI CHG</th><th>C CHG %</th><th>CALL VOL SIDES</th><th>C VOL Δ VS PREV</th><th className="oi-group-start"><TickerSortHeader label="P PREV OI" active={tickerSort === 'PUT_PREVIOUS_OI'} onClick={() => toggleTickerSort('PUT_PREVIOUS_OI')}/></th><th><TickerSortHeader label="P OI" active={tickerSort === 'PUT_OI'} onClick={() => toggleTickerSort('PUT_OI')}/></th><th>P OI CHG</th><th>P CHG %</th><th>PUT VOL SIDES</th><th>P VOL Δ VS PREV</th></tr></thead><tbody>{visibleTickerRows.map((row) => <tr key={`${row.ticker}:${row.venue ?? 'combined'}`} data-ui-row-key={`${row.ticker}:${row.venue ?? 'combined'}`}><td><Asset symbol={row.ticker}/></td>{mode === 'RAW' && <td className="oi-venue">{row.venue ? venueLabels(row.venue) : '—'}</td>}<td>{amount(row.previousOi)}</td><td><OiChip value={row.oi}/></td><td className={changeTone(row.change)}>{signedAmount(row.change)}</td><td className={changeTone(row.changePct)}>{signedPercent(row.changePct)}</td><td>{amount(row.previousVolume)}</td><td><OiChip value={row.volume} observed={row.volumeAvailableContracts} total={row.volumeContracts}/></td><td><AverageDelta value={row.averageVolumeDelta} state={row.averageVolumeState} latestTimestamp={row.volumeTimestamp} referenceAsOf={row.referenceAsOf} venues={row.comparisonVenues} reason={row.referenceReason}/></td><td className="oi-group-start">{amount(row.calls.previousOi)}</td><td><OiChip value={row.calls.oi}/></td><td className={changeTone(row.calls.change)}>{signedAmount(row.calls.change)}</td><td className={changeTone(row.calls.changePct)}>{signedPercent(row.calls.changePct)}</td><td><SideBalance value={row.calls.volumeSides}/></td><td><AverageDelta value={row.calls.averageVolumeDelta} state={row.averageVolumeState} latestTimestamp={row.volumeTimestamp} referenceAsOf={row.referenceAsOf} venues={row.comparisonVenues} reason={row.referenceReason}/></td><td className="oi-group-start">{amount(row.puts.previousOi)}</td><td><OiChip value={row.puts.oi}/></td><td className={changeTone(row.puts.change)}>{signedAmount(row.puts.change)}</td><td className={changeTone(row.puts.changePct)}>{signedPercent(row.puts.changePct)}</td><td><SideBalance value={row.puts.volumeSides}/></td><td><AverageDelta value={row.puts.averageVolumeDelta} state={row.averageVolumeState} latestTimestamp={row.volumeTimestamp} referenceAsOf={row.referenceAsOf} venues={row.comparisonVenues} reason={row.referenceReason}/></td></tr>)}{!tickerRows.length && <tr><td className="oi-empty" colSpan={mode === 'RAW' ? 21 : 20}>No current public OI record matches the selected filter.</td></tr>}</tbody></table> : <table className="oi-table"><thead><tr>{shownColumns.map((column) => <th key={column.key}><button type="button" className={sort === 'CHANGE' && column.key === 'change' || sort === 'OI' && column.key === 'oi' || sort === 'VOLUME' && column.key === 'volume' ? 'is-sorted' : ''} onClick={() => { if (column.key === 'change') setSort('CHANGE'); if (column.key === 'oi') setSort('OI'); if (column.key === 'volume') setSort('VOLUME') }}>{column.label}</button></th>)}</tr></thead><tbody>{rows.map((row) => <tr key={row.id} data-ui-row-key={row.id}>{shownColumns.map((column) => <td key={column.key} data-column={column.key}>{cell(row, column.key)}</td>)}</tr>)}{!rows.length && <tr><td className="oi-empty" colSpan={shownColumns.length}>No current public OI record matches the selected filter.</td></tr>}</tbody></table>}</section>
    <footer className="oi-foot"><span>DISPLAYING <b>{displayedResultCount}</b> OF <b>{view === 'TICKER' ? tickerRows.length : filteredRows.length}</b> {view === 'TICKER' ? 'TICKERS' : 'CONTRACTS'}</span><span title="Coverage counts contracts with observed OI; BTC, ETH and other underlying quantities are not added together. Fresh means observed within 30 minutes.">CONTRACTS WITH FRESH OI <b>{freshOiContracts ?? '—'} / {supportedOiContracts ?? '—'}</b>{retainedOiContracts != null && retainedOiContracts > 0 ? <> · OLDER OI RECORDS <b>{retainedOiContracts}</b></> : null}</span><span>SNAPSHOT · {terminalTime(snapshot?.updated_at)}</span></footer>
  </main>
}
