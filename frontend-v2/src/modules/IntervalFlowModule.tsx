import { useUiState } from '../lib/uiSession'
import { venueLabels } from '../lib/venueLabel'
import { useCallback, useMemo, useState } from 'react'
import { type DataMode, type IntervalFlowRecord, type IntervalFlowSnapshot, type LiveFlowRecord } from '../lib/api'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { ContractDetail } from './ContractDetail'
import { TickerLogo } from '../components/TickerLogo'
import { coverageSentence, evidenceState, intervalMissingCellExplanation } from '../lib/chainCellEvidence'
import { intervalFlowResource } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import { customerReason } from '../lib/moduleStateEvidence'
import './interval-flow.css'

type IntervalFilter = 'ALL' | 'ASK' | 'BID' | 'ABOVE_AVG'
type Density = 'COMPACT' | 'FULL'
const INTERVAL_REFRESH_EVENTS = ['market_snapshot', 'market_delta'] as const

export type IntervalRow = {
  key: string
  bucket: Date
  venue: string
  ticker: string
  contract: string
  type: 'C' | 'P' | '—'
  dte: number | null
  strike: number | null
  spot: number | null
  intervalVolume: number | null
  netPremium: number | null
  totalPremium: number | null
  askVolume: number | null
  bidVolume: number | null
  neutralVolume: number | null
  askPct: number | null
  bidPct: number | null
  neutralPct: number | null
  totalVolume: number | null
  oi: number | null
  totalVolOi: number | null
  intervalVolOi: number | null
  avgFill: number | null
  isAboveAverage: boolean
  record: LiveFlowRecord
}

const text = (value: unknown, fallback = '—') => typeof value === 'string' && value.trim() ? value.trim() : fallback
export const numeric = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : typeof value === 'string' && value.trim() && Number.isFinite(Number(value)) ? Number(value) : null
const typeOf = (row: LiveFlowRecord): IntervalRow['type'] => { const value = text(row.option_type, '').toUpperCase(); return value === 'C' || value === 'CALL' ? 'C' : value === 'P' || value === 'PUT' ? 'P' : '—' }
const cash = (value: number | null) => { if (value == null) return '—'; const absolute = Math.abs(value); const prefix = value < 0 ? '−' : value > 0 ? '+' : ''; if (absolute >= 1_000_000) return `${prefix}$${(absolute / 1_000_000).toFixed(2)}M`; if (absolute >= 1_000) return `${prefix}$${(absolute / 1_000).toFixed(1)}K`; return `${prefix}$${absolute.toLocaleString('en-US', { maximumFractionDigits: 2 })}` }
const amount = (value: number | null) => value == null ? '—' : value.toLocaleString('en-US', { maximumFractionDigits: 2 })
const ratio = (value: number | null) => value == null ? '—' : value.toFixed(2)
const percent = (value: number | null) => value == null ? null : Math.round(Math.max(0, Math.min(1, value)) * 100)
const missing = (snapshot: IntervalFlowSnapshot | null | undefined, label: string) => {
  const explanation = intervalMissingCellExplanation(snapshot, label)
  return <span title={explanation} aria-label={explanation}>—</span>
}
const showDate = (date: Date) => new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date).toUpperCase()
const showBucket = (date: Date) => { const end = new Date(date.getTime() + 5 * 60_000); const format = (entry: Date) => new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' }).format(entry); return `${format(date)}–${format(end)} UTC` }

function Asset({ symbol }: { symbol: string }) { return <TickerLogo symbol={symbol} size={16} /> }

function sumKnown(values: Array<number | null>) {
  const known = values.filter((value): value is number => value != null && Number.isFinite(value))
  return known.length ? known.reduce((total, value) => total + value, 0) : null
}

function SideBalance({ askPct, bidPct, neutralPct }: { askPct: number | null; bidPct: number | null; neutralPct: number | null }) {
  const ask = percent(askPct)
  const bid = percent(bidPct)
  const neutral = percent(neutralPct)
  if (ask == null || bid == null) return <span className="interval-balance is-empty">—</span>
  const visibleNeutral = neutral ?? Math.max(0, 100 - ask - bid)
  return <span className="interval-balance" aria-label={`${ask}% ask side, ${bid}% bid side, ${visibleNeutral}% neutral volume`}>
    <b style={{ width: `${bid}%` }}>{bid >= 50 ? `${bid}%` : ''}</b>
    <em style={{ width: `${visibleNeutral}%` }}>{visibleNeutral >= 50 ? `${visibleNeutral}%` : ''}</em>
    <i style={{ width: `${ask}%` }}>{ask > 50 ? `${ask}%` : ''}</i>
  </span>
}

export function intervalRows(records: IntervalFlowRecord[]) {
  const raw = records.flatMap((record) => {
    const date = new Date(text(record.bucket ?? record.timestamp, ''))
    if (Number.isNaN(date.getTime())) return []
    const bucket = new Date(date)
    const aggregateVenues = Array.isArray(record.venues) ? record.venues.filter((value): value is string => typeof value === 'string' && Boolean(value.trim())) : []
    const venue = text(record.exchange, aggregateVenues.join(' + ')).toUpperCase()
    const ticker = text(record.underlying ?? record.symbol).toUpperCase()
    const optionType = typeOf(record)
    const aggregateContract = [ticker, text(record.expiry, ''), numeric(record.strike), optionType === '—' ? '' : optionType].filter((value) => value !== '' && value != null).join('-')
    const contract = text(record.instrument ?? record.instrument_name, aggregateContract)
    const row: Omit<IntervalRow, 'isAboveAverage'> = {
      key: `${bucket.toISOString()}|${venue}|${contract}`,
      bucket,
      venue,
      ticker,
      contract,
      type: optionType,
      dte: numeric(record.dte),
      strike: numeric(record.strike),
      spot: numeric(record.underlying_price),
      intervalVolume: numeric(record.volume),
      netPremium: numeric(record.net_premium_usd),
      totalPremium: numeric(record.premium_usd),
      askVolume: numeric(record.ask_volume),
      bidVolume: numeric(record.bid_volume),
      neutralVolume: numeric(record.neutral_volume),
      askPct: numeric(record.ask_volume_pct),
      bidPct: numeric(record.bid_volume_pct),
      neutralPct: numeric(record.neutral_volume_pct),
      totalVolume: numeric(record.volume_24h),
      oi: numeric(record.open_interest_underlying ?? record.open_interest),
      totalVolOi: numeric(record.total_vol_oi),
      intervalVolOi: numeric(record.interval_vol_oi),
      avgFill: numeric(record.avg_fill),
      record,
    }
    return [row]
  })
  const contractAverage = new Map<string, { total: number; count: number }>()
  raw.forEach((row) => {
    if (row.intervalVolume == null) return
    const current = contractAverage.get(row.contract) ?? { total: 0, count: 0 }
    current.total += row.intervalVolume
    current.count += 1
    contractAverage.set(row.contract, current)
  })
  return raw.map((row) => {
    const average = contractAverage.get(row.contract)
    return { ...row, isAboveAverage: row.intervalVolume != null && average != null && row.intervalVolume > average.total / average.count }
  }).sort((left, right) => right.bucket.getTime() - left.bucket.getTime())
}

export function intervalFlowRecovery(snapshot: IntervalFlowSnapshot | null | undefined, loading: boolean, error?: string | null) {
  const state = evidenceState(snapshot, loading)
  if (error) return { heading: 'Interval Flow is temporarily unavailable', body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: 'Updating Interval Flow', body: 'The latest available intervals remain visible while new prints load.', action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { heading: 'Interval Flow not supported for this scope', body: coverageSentence(snapshot, 'venues'), action: 'Retry scope' }
  if (state === 'PARTIAL') return { heading: 'Interval Flow: limited data', body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
  if (state === 'STALE') return { heading: 'Showing last available Interval Flow', body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
  if (state === 'ERROR') return { heading: 'Interval Flow is temporarily unavailable', body: coverageSentence(snapshot, 'venues'), action: 'Try again' }
  return { heading: 'No Interval Flow data available', body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
}

export function intervalShouldShowStateNote({ loading, error, state, retainedRows }: { loading: boolean; error: string | null | undefined; state: string; retainedRows: number }) {
  return loading || error != null || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED'].includes(state) || retainedRows === 0
}

export function previousIntervalDate(activeDate: string | null, candidate: string | null) {
  return candidate && (!activeDate || candidate < activeDate) ? candidate : null
}

export function nextIntervalDate(activeDate: string | null, candidate: string | null) {
  return candidate && activeDate && candidate > activeDate ? candidate : null
}

export function IntervalFlowModule({ mode, sessionId, rawVenues, onLiveFlow }: { mode: DataMode; sessionId: string; rawVenues: string[]; onLiveFlow: () => void }) {
  const [selectedDate, setSelectedDate] = useUiState<string | null>('selectedDate', null)
  const descriptor = useMemo(() => intervalFlowResource(mode, sessionId, 'ALL', 24, 1_000, rawVenues, selectedDate), [mode, rawVenues, selectedDate, sessionId])
  const resource = useTerminalResource(descriptor, { enabled: Boolean(sessionId) })
  const snapshot = resource.value
  const loading = resource.loading
  const refreshing = resource.refreshing && snapshot != null
  const error = resource.error
  const [filter, setFilter] = useUiState<IntervalFilter>('filter', 'ALL')
  const [query, setQuery] = useUiState('query', '')
  const [density, setDensity] = useUiState<Density>('density', 'COMPACT')
  const [activeContract, setActiveContract] = useState<LiveFlowRecord | null>(null)
  const closeContract = useCallback(() => setActiveContract(null), [])
  const refresh = useCallback(async () => { await resource.refresh().catch(() => undefined) }, [resource.refresh])
  useMarketUpdateRefresh(refresh, 2_000, INTERVAL_REFRESH_EVENTS)

  const allRows = useMemo(() => intervalRows(snapshot?.rows ?? []), [snapshot?.rows])
  const rows = useMemo(() => {
    const search = query.trim().toLowerCase()
    return allRows.filter((row) => {
      if (filter === 'ASK' && (row.askVolume == null || row.bidVolume == null || row.askVolume <= row.bidVolume)) return false
      if (filter === 'BID' && (row.askVolume == null || row.bidVolume == null || row.bidVolume <= row.askVolume)) return false
      if (filter === 'ABOVE_AVG' && !row.isAboveAverage) return false
      return !search || `${row.ticker} ${row.venue} ${row.contract}`.toLowerCase().includes(search)
    })
  }, [allRows, filter, query])
  const latest = snapshot?.updated_at ? new Date(snapshot.updated_at) : null
  const activeDate = selectedDate
  const previous = previousIntervalDate(activeDate, snapshot?.previous_date ?? null)
  const next = nextIntervalDate(activeDate, snapshot?.next_date ?? null)
  const totalPremium = sumKnown(rows.map((row) => row.totalPremium))
  const state = evidenceState(snapshot ?? undefined, loading)
  const recovery = intervalFlowRecovery(snapshot, loading, error)
  const showStateNote = intervalShouldShowStateNote({ loading, error, state, retainedRows: allRows.length })

  return <><main className="interval-flow-page">
    <header className="interval-flow-heading">
      <div><h1>Interval Flow</h1><p>Five-minute aggregates calculated from observed public prints.</p></div>
      <dl><div><dt>ACTIVE DATE</dt><dd>{activeDate ? showDate(new Date(`${activeDate}T00:00:00Z`)) : 'ROLLING 24H'}</dd></div><div><dt>INTERVALS</dt><dd>{rows.length.toLocaleString('en-US')}</dd></div><div><dt>LAST PRINT</dt><dd>{latest && !Number.isNaN(latest.getTime()) ? new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(latest) : '—'}</dd></div></dl>
    </header>
    <nav className="interval-flow-mode" aria-label="Flow views"><b>FLOW INTERVALS</b><button type="button" onClick={onLiveFlow}>LIVE FLOW</button><button type="button" className="is-active">INTERVAL</button><span>0DTE</span><em>CONTRACT INTERVALS · {mode} PRINTS{loading ? ' · LOADING DATE' : refreshing ? ' · UPDATING' : ''}</em></nav>
    <section className="interval-flow-toolbar">
      <label className="interval-search"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="4.5"/><path d="m12 12 4 4"/></svg><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filter ticker, venue or contract" /></label>
      <div className="interval-actions"><button type="button" className={filter === 'ALL' ? 'is-active' : ''} onClick={() => setFilter('ALL')}>ALL</button><button type="button" className={filter === 'ASK' ? 'is-active' : ''} onClick={() => setFilter('ASK')}>ASK-SIDE</button><button type="button" className={filter === 'BID' ? 'is-active' : ''} onClick={() => setFilter('BID')}>BID-SIDE</button><button type="button" className={filter === 'ABOVE_AVG' ? 'is-active' : ''} onClick={() => setFilter('ABOVE_AVG')}>ABOVE AVG VOL</button><button type="button" onClick={() => void refresh()} disabled={loading || refreshing}>{loading || refreshing ? 'SYNC' : 'REFRESH'}</button></div>
      <div className="interval-actions interval-actions-right"><button type="button" disabled={!previous || loading} onClick={() => previous && setSelectedDate(previous)}>PREVIOUS</button><label className="interval-date"><span aria-hidden="true">{activeDate ? showDate(new Date(`${activeDate}T00:00:00Z`)) : 'ROLLING 24H'}</span><svg viewBox="0 0 20 20" aria-hidden="true"><rect x="3" y="5" width="14" height="12" rx="2"/><path d="M6 3v4M14 3v4M3 9h14"/></svg><input aria-label="Interval date" title="Choose interval date" type="date" value={selectedDate ?? ''} min={snapshot?.available_date_start ?? undefined} max={snapshot?.available_date_end ?? undefined} onChange={(event) => setSelectedDate(event.target.value || null)} /></label><button type="button" disabled={!next || loading} onClick={() => next && setSelectedDate(next)}>NEXT</button><button type="button" className={density === 'COMPACT' ? 'is-active' : ''} onClick={() => setDensity((value) => value === 'COMPACT' ? 'FULL' : 'COMPACT')}>{density === 'COMPACT' ? 'COMPACT' : 'FULL'}</button></div>
    </section>
    {showStateNote && <section className="interval-state" aria-live="polite"><b>{recovery.heading}</b><span>{recovery.body}</span><button type="button" onClick={() => void refresh()} disabled={loading || refreshing}>{loading || refreshing ? 'UPDATING…' : recovery.action}</button></section>}
    <div className={`interval-table-edge interval-table-wrap is-${density.toLowerCase()}`}>
      <table className="interval-table"><thead><tr><th>INTERVAL</th><th>VENUE</th><th>TICKER</th><th>CONTRACT</th><th>DTE</th><th>TYPE</th><th>INTERVAL VOL</th><th>NET PREMIUM</th><th>ASK %</th><th>BID %</th><th>INTERVAL B / A</th><th>TOTAL PREMIUM</th><th>OI</th><th>TOTAL VOL / OI</th>{density === 'FULL' && <><th>STRIKE</th><th>SPOT</th><th>AVG FILL</th><th>INT / TOTAL</th><th>INTERVAL VOL / OI</th></>}</tr></thead><tbody>{rows.map((row) => { const askPct = percent(row.askPct); const bidPct = percent(row.bidPct); return <tr key={row.key}><td>{showBucket(row.bucket)}</td><td>{venueLabels(row.venue)}</td><td><span className="interval-ticker"><Asset symbol={row.ticker}/><b>{row.ticker}</b></span></td><td><button type="button" className="interval-contract" aria-label={`Open contract detail for ${row.contract}`} onClick={() => setActiveContract(row.record)}>{row.contract}</button></td><td>{row.dte == null ? missing(snapshot, 'DTE') : `${row.dte.toFixed(1)}D`}</td><td className={row.type === 'C' ? 'is-call' : row.type === 'P' ? 'is-put' : ''}>{row.type}</td><td>{row.intervalVolume == null ? missing(snapshot, 'interval volume') : amount(row.intervalVolume)}</td><td className={(row.netPremium ?? 0) > 0 ? 'is-positive' : (row.netPremium ?? 0) < 0 ? 'is-negative' : ''}>{row.netPremium == null ? missing(snapshot, 'net premium') : cash(row.netPremium)}</td><td>{askPct == null ? missing(snapshot, 'ask-side share') : `${askPct}%`}</td><td>{bidPct == null ? missing(snapshot, 'bid-side share') : `${bidPct}%`}</td><td><SideBalance askPct={row.askPct} bidPct={row.bidPct} neutralPct={row.neutralPct}/></td><td>{row.totalPremium == null ? missing(snapshot, 'total premium') : cash(row.totalPremium).replace('+', '')}</td><td>{row.oi == null ? missing(snapshot, 'open interest') : amount(row.oi)}</td><td>{row.totalVolOi == null ? missing(snapshot, 'total volume / open interest') : ratio(row.totalVolOi)}</td>{density === 'FULL' && <><td>{row.strike == null ? missing(snapshot, 'strike') : amount(row.strike)}</td><td>{row.spot == null ? missing(snapshot, 'spot') : `$${amount(row.spot)}`}</td><td>{row.avgFill == null ? missing(snapshot, 'average fill') : `$${row.avgFill.toFixed(4)}`}</td><td>{row.intervalVolume != null && row.totalVolume != null && row.totalVolume > 0 ? `${Math.min(999, row.intervalVolume / row.totalVolume * 100).toFixed(1)}%` : missing(snapshot, 'interval / total volume')}</td><td>{row.intervalVolOi == null ? missing(snapshot, 'interval volume / open interest') : ratio(row.intervalVolOi)}</td></>}</tr> })}</tbody></table>
      {!showStateNote && !rows.length && <div className="interval-empty">NO OBSERVED INTERVAL MATCHES THE ACTIVE FILTER</div>}
    </div>
    <footer className="interval-footer"><span>DISPLAYING <b>{rows.length.toLocaleString('en-US')}</b> LOCAL FIVE-MINUTE INTERVALS</span><span>OBSERVED PREMIUM <b>{cash(totalPremium).replace('+', '')}</b> · {density} SCHEMA</span></footer>
  </main>{activeContract && <ContractDetail
    record={activeContract}
    trades={(snapshot?.rows ?? []) as LiveFlowRecord[]}
    sessionId={sessionId}
    mode={mode}
    venues={mode === 'RAW' ? rawVenues : undefined}
    returnLabel="INTERVAL FLOW"
    onBack={closeContract}
  />}</>
}
