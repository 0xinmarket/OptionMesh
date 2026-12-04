import { useTableReadingAnchor } from '../lib/useTableReadingAnchor'
import { useUiState, useChangeEffect, useDebouncedSearch } from '../lib/uiSession'
import { venueLabel, venueLabels } from '../lib/venueLabel'
import { ResourceWaitNotice } from '../components/ResourceWaitNotice'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { TickerLogo } from '../components/TickerLogo'
import { type ChainRecord, type ChainSnapshot, type DataMode, type LiveFlowRecord } from '../lib/api'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { compact, money, terminalTime } from '../lib/format'
import { ContractDetail } from './ContractDetail'
import { screenerPageResource } from '../lib/marketResources'
import { toggleRawVenueSelection } from '../lib/rawVenueSelection'
import { loadResource, useTerminalResource } from '../lib/terminalStore'
import { finiteNumber } from '../lib/numeric'
import { coverageSentence, deltaEvidence, evidenceState, formatDelta, missingCellExplanation } from '../lib/chainCellEvidence'
import { customerReason } from '../lib/moduleStateEvidence'
import './options-screener.css'
import './gex-module.css'

const viewPublications = ['market-chain']

type Props = { mode: DataMode; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void }
type ScreenerOptionKind = 'CALL' | 'PUT'
type SortKey = 'ticker' | 'expiry' | 'strike' | 'volume' | 'oi' | 'iv' | 'premium'
type SortDirection = 'asc' | 'desc'

const volumeOptions = [
  { value: 0, label: 'Any volume' },
  { value: 10, label: '10+' },
  { value: 100, label: '100+' },
  { value: 1000, label: '1,000+' },
]

function VolumeSelect({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const current = volumeOptions.find((option) => option.value === value) ?? volumeOptions[0]

  useEffect(() => {
    if (!open) return
    const close = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [open])

  return <div ref={root} className={`screener-volume-select${open ? ' is-open' : ''}`}>
    <button type="button" className="screener-volume-trigger" aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen((currentOpen) => !currentOpen)} onKeyDown={(event) => { if (event.key === 'Escape') setOpen(false) }}>
      {current.label}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg>
    </button>
    {open && <div className="screener-volume-menu" role="listbox" aria-label="Minimum volume">
      {volumeOptions.map((option) => <button type="button" role="option" aria-selected={option.value === value} className={option.value === value ? 'is-selected' : ''} key={option.value} onClick={() => { onChange(option.value); setOpen(false) }}>{option.label}</button>)}
    </div>}
  </div>
}

const text = (value: unknown) => String(value ?? '')
const tickerOf = (row: ChainRecord) => text(row.underlying ?? row.symbol ?? row.instrument).split(/[-_]/)[0].toUpperCase() || '—'
const underlyingQuantity = (value: unknown) => {
  const quantity = finiteNumber(value)
  return quantity != null && quantity >= 0 ? quantity : null
}
export const volumeOf = (row: ChainRecord) => underlyingQuantity(row.volume_underlying)
export const oiOf = (row: ChainRecord) => underlyingQuantity(row.open_interest_underlying)
const premiumOf = (row: ChainRecord) => finiteNumber(row.volume_notional_usd ?? row.premium_notional_usd)
const ivOf = (row: ChainRecord) => finiteNumber(row.mark_iv ?? row.iv)
export function screenerOptionType(value: unknown): ScreenerOptionKind | null {
  const normalized = text(value).trim().toUpperCase()
  if (normalized === 'C' || normalized === 'CALL') return 'CALL'
  if (normalized === 'P' || normalized === 'PUT') return 'PUT'
  return null
}
export function screenerRowsFromRecords(records: ChainRecord[]): ChainRecord[] {
  return records.filter((row) => screenerOptionType(row.option_type) != null)
}
export function screenerShouldShowStateNote({ loading, error, state, factualRecordCount }: { loading: boolean; error: string | null | undefined; state: string; factualRecordCount: number }) {
  return loading || error != null || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED'].includes(state) || factualRecordCount === 0
}
export function screenerRecovery(snapshot: ChainSnapshot | null | undefined, loading: boolean, error?: string | null) {
  const state = evidenceState(snapshot, loading)
  if (error) return { heading: 'Options Screener is temporarily unavailable', body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: 'Updating Options Screener', body: 'The latest available contracts remain visible while the update completes.', action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { heading: 'Options Screener not supported for this scope', body: coverageSentence(snapshot, 'venues'), action: 'Retry scope' }
  if (state === 'PARTIAL') return { heading: 'Options Screener: limited data', body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
  if (state === 'STALE') return { heading: 'Showing last available Options Screener data', body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
  if (state === 'ERROR') return { heading: 'Options Screener is temporarily unavailable', body: coverageSentence(snapshot, 'venues'), action: 'Try again' }
  return { heading: 'No option contracts available for this selection', body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
}
function unavailable(reason: string) { return <span title={reason} aria-label={reason}>—</span> }
function expiryLabel(value: unknown) {
  const raw = text(value)
  if (!raw) return '—'
  const parsed = new Date(`${raw.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(parsed.getTime()) ? raw : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(parsed).toUpperCase()
}

export function OptionsScreenerModule({ mode, sessionId, rawVenues, availableVenues, onRawVenuesChange }: Props) {
  const [query, setQuery] = useUiState('query', '')
  const [contractType, setContractType] = useUiState<'ALL' | 'C' | 'P'>('contractType', 'ALL')
  const [minimumVolume, setMinimumVolume] = useUiState('minimumVolume', 0)
  const [sortKey, setSortKey] = useUiState<SortKey>('sortKey', 'volume')
  const [direction, setDirection] = useUiState<SortDirection>('direction', 'desc')
  const [page, setPage] = useUiState('page', 0)
  const [activeContract, setActiveContract] = useState<ChainRecord | null>(null)
  const tableRef = useRef<HTMLElement>(null)
  const { search, flush: flushSearch } = useDebouncedSearch(query)
  const criteria = JSON.stringify([search, contractType, minimumVolume, sortKey, direction])
  const previousCriteria = useRef(criteria)
  const requestedPage = previousCriteria.current === criteria ? page : 0
  const descriptor = useMemo(() => screenerPageResource(mode, sessionId, rawVenues, { page: requestedPage, search, optionType: contractType,
    minimumVolume, sortBy: sortKey, direction }), [mode, rawVenues, sessionId, requestedPage, search, contractType, minimumVolume, sortKey, direction])
  const resource = useTerminalResource(descriptor)
  const commitSearch = () => {
    if (query === search) return
    flushSearch()
    // Start before navigation unmounts the input; the shared request survives it.
    void loadResource(screenerPageResource(mode, sessionId, rawVenues, { page: 0, search: query, optionType: contractType,
      minimumVolume, sortBy: sortKey, direction })).catch(() => undefined)
  }
  const snapshot = resource.value
  const loading = resource.loading
  const refreshing = resource.refreshing && snapshot != null
  const error = resource.error
  const refresh = useCallback(() => {
    void resource.refresh().catch(() => undefined)
  }, [resource.refresh])
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const toggleVenue = (venue: string) => onRawVenuesChange(toggleRawVenueSelection(rawVenues, availableVenues, venue))

  useMarketUpdateRefresh(refresh, 5_000, undefined, 15_000, viewPublications)

  const records = snapshot?.records ?? []
  const factualRows = useMemo(() => screenerRowsFromRecords(records), [records])
  const rows = factualRows
  const resultCount = snapshot?.pagination?.total ?? rows.length
  useChangeEffect(() => { previousCriteria.current = criteria; setPage(0) }, [criteria])
  useEffect(() => {
    if (snapshot?.pagination && !loading) setPage((current) => Math.min(current, Math.max(0, Math.ceil(snapshot.pagination!.total / 100) - 1)))
  }, [snapshot?.pagination, loading])
  const totalPages = Math.max(1, Math.ceil(resultCount / 100))
  const activePage = snapshot?.pagination?.page ?? Math.min(page, totalPages - 1)
  const pageStart = activePage * 100
  const visibleRows = rows
  useTableReadingAnchor(tableRef, visibleRows, JSON.stringify([criteria, activePage]))
  const goToPage = (next: number) => { setPage(next); tableRef.current?.scrollIntoView({ block: 'start' }) }

  const sort = (key: SortKey) => { if (sortKey === key) setDirection((current) => current === 'asc' ? 'desc' : 'asc'); else { setSortKey(key); setDirection('desc') } }
  const heading = (key: SortKey, label: string) => <button type="button" onClick={() => sort(key)} title={key === 'volume' || key === 'oi' ? 'Quantity in units of the contract underlying' : undefined}>{key === 'volume' || key === 'oi' ? `${label} · BASE` : label}<span>{sortKey === key ? direction === 'asc' ? '↑' : '↓' : '↕'}</span></button>
  const state = evidenceState(snapshot as ChainSnapshot | null | undefined, loading)
  const recovery = screenerRecovery(snapshot as ChainSnapshot | null | undefined, loading, error)
  const showStateNote = screenerShouldShowStateNote({ loading, error, state, factualRecordCount: factualRows.length })
  const searchPending = query !== search || loading || refreshing || snapshot?.updating === true || snapshot?.meta?.data_state === 'SYNCHRONIZING' || state === 'SYNCHRONIZING'

  return <>
  <main className="screener-page"><ResourceWaitNotice waiting={resource.waitExceeded} />
    <header className="screener-heading"><div><h1>Options Screener</h1><p>Search and rank public crypto-option contracts.</p></div><span>{mode} · {state === 'PARTIAL' ? 'LIMITED MARKET DATA' : state === 'STALE' ? 'LAST AVAILABLE MARKET DATA' : 'MARKET DATA'} · AS OF {terminalTime(snapshot?.updated_at)}{loading || refreshing ? ' · REFRESHING' : ''}</span></header>
    <section className="screener-toolbar" aria-label="Options screener filters">
      <label className="screener-search"><span>SEARCH</span><input maxLength={128} value={query} onBlur={commitSearch} onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); commitSearch() } }} onChange={(event) => setQuery(event.target.value)} placeholder="Ticker, contract, expiry or venue" /></label>
      <div className="screener-segment" aria-label="Contract type">{(['ALL', 'C', 'P'] as const).map((value) => <button type="button" className={contractType === value ? 'is-active' : ''} key={value} onClick={() => setContractType(value)}>{value === 'C' ? 'CALLS' : value === 'P' ? 'PUTS' : value}</button>)}</div>
      <div className="screener-volume"><span title="Quantity in units of the contract underlying">MIN VOLUME · BASE</span><VolumeSelect value={minimumVolume} onChange={setMinimumVolume} /></div>
      {mode === 'RAW' && <><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></>}
      <button type="button" className="screener-refresh" onClick={() => void refresh()} disabled={loading || refreshing}>{loading || refreshing ? 'UPDATING' : 'REFRESH'}</button>
      <b role="status">{searchPending ? 'UPDATING SEARCH' : `${resultCount.toLocaleString('en-US')} RESULTS`}</b>
    </section>
    {showStateNote && <section className="screener-state" aria-live="polite"><b>{recovery.heading}</b><span>{recovery.body}</span><button type="button" onClick={() => void refresh()} disabled={loading || refreshing}>{loading || refreshing ? 'UPDATING…' : recovery.action}</button></section>}
    <section ref={tableRef} className="screener-table-edge" data-ui-scroll-key="screener-table" aria-busy={searchPending} data-ui-search={search} data-ui-ready={Boolean(snapshot) && !searchPending && !error}>{query !== search && <p className="resource-wait-notice" role="status">{rows.length ? 'Previous results · updating search.' : 'Updating search.'}</p>}<table className="screener-table"><thead><tr><th>{heading('ticker', 'TICKER')}</th><th>CONTRACT</th><th>TYPE</th><th>{heading('strike', 'STRIKE')}</th><th>{heading('expiry', 'EXPIRY')}</th><th>DTE</th><th>{heading('iv', 'MARK IV')}</th><th>DELTA</th><th>{heading('volume', 'VOLUME')}</th><th>{heading('oi', 'OPEN INTEREST')}</th><th>{heading('premium', 'NOTIONAL')}</th><th>VENUE</th></tr></thead><tbody>{visibleRows.map((row) => { const ticker = tickerOf(row); const optionType = screenerOptionType(row.option_type); const strike = finiteNumber(row.strike); const dte = finiteNumber(row.dte); const iv = ivOf(row); const delta = finiteNumber(row.delta); const deltaInfo = deltaEvidence(row.delta_source, delta, snapshot as ChainSnapshot | null | undefined); const volume = volumeOf(row); const oi = oiOf(row); const premium = premiumOf(row); const venue = text(row.venues ?? row.exchange).toUpperCase(); const contract = text(row.instrument) || `${ticker}-${text(row.expiry)}-${money(strike)}-${optionType?.[0] ?? '?'}`; const key = `${venue}|${contract}|${text(row.expiry)}|${text(row.strike)}|${optionType}`; return <tr key={key} data-ui-row-key={key}><td><span className="screener-ticker"><TickerLogo symbol={ticker} size={17} /><b>{ticker}</b></span></td><td><button type="button" className="screener-contract" aria-label={`Open contract detail for ${contract}`} onClick={() => setActiveContract(row)}>{contract}</button></td><td className={optionType === 'CALL' ? 'is-call' : 'is-put'}>{optionType}</td><td>{strike == null ? unavailable('Strike unavailable in the retained screener record') : money(strike)}</td><td>{text(row.expiry) ? expiryLabel(row.expiry) : unavailable('Expiry unavailable in the retained screener record')}</td><td>{dte == null ? unavailable('DTE unavailable in the retained screener record') : dte.toFixed(1)}</td><td>{iv == null ? unavailable(missingCellExplanation(snapshot as ChainSnapshot | null | undefined, 'iv')) : `${iv.toFixed(1)}%`}</td><td><span tabIndex={0} className={`screener-delta is-${deltaInfo.quality}`} data-tooltip={deltaInfo.title} aria-label={deltaInfo.ariaLabel}><b>{delta == null ? '—' : formatDelta(delta)}</b><small>{deltaInfo.badge}</small></span></td><td className="is-volume">{volume == null ? unavailable(missingCellExplanation(snapshot as ChainSnapshot | null | undefined, 'volume')) : compact(volume)}</td><td className="is-oi">{oi == null ? unavailable(missingCellExplanation(snapshot as ChainSnapshot | null | undefined, 'open_interest')) : compact(oi)}</td><td>{premium == null ? unavailable(missingCellExplanation(snapshot as ChainSnapshot | null | undefined, 'premium_notional')) : `$${compact(premium).replace('+', '')}`}</td><td>{venueLabels(venue) || unavailable('Venue unavailable in the retained screener record')}</td></tr> })}</tbody></table>{!showStateNote && !rows.length && <div className="screener-empty">NO OBSERVED CONTRACTS MATCH THIS FILTER.</div>}</section>
    {rows.length > 0 && <nav className="screener-pagination" aria-label="Options Screener pages"><span>{(pageStart + 1).toLocaleString('en-US')}–{(pageStart + visibleRows.length).toLocaleString('en-US')} OF {resultCount.toLocaleString('en-US')}</span><button type="button" onClick={() => goToPage(Math.max(0, activePage - 1))} disabled={activePage === 0}>PREVIOUS</button><span aria-live="polite">PAGE {activePage + 1} / {totalPages}</span><button type="button" onClick={() => goToPage(Math.min(totalPages - 1, activePage + 1))} disabled={activePage + 1 >= totalPages}>NEXT</button></nav>}
  </main>
  {activeContract && <ContractDetail
    record={activeContract as LiveFlowRecord}
    trades={(snapshot?.records ?? []) as LiveFlowRecord[]}
    metricHistory={snapshot?.metric_history ?? []}
    sessionId={sessionId}
    mode={mode}
    venues={mode === 'RAW' ? rawVenues : undefined}
    returnLabel="OPTIONS SCREENER"
    onBack={() => setActiveContract(null)}
  />}
  </>
}
