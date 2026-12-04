import { useUiState, useChangeEffect } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { useCallback, useEffect, useMemo } from 'react'
import { printingVenues, type ContractDataState, type FlowAlertRecord, type FlowAlertsSnapshot } from '../lib/api'
import { evidenceState } from '../lib/chainCellEvidence'
import { customerReason, customerStateLabel } from '../lib/moduleStateEvidence'
import { flowAlertsResource } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { TickerLogo } from '../components/TickerLogo'
import './flow-alerts.css'

type SortDirection = 'asc' | 'desc'
type FlowOptionType = 'C' | 'P'
type BalanceKind = 'volume' | 'premium'

const text = (value: unknown, fallback = '—') => typeof value === 'string' && value.trim() ? value : fallback
const numeric = (value: unknown) => {
  if (value == null || value === '') return null
  const amount = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : Number.NaN
  return Number.isFinite(amount) ? amount : null
}
const compact = (value: unknown) => {
  const amount = numeric(value)
  if (amount == null) return '—'
  const absolute = Math.abs(amount)
  if (absolute >= 1_000_000) return `$${(amount / 1_000_000).toFixed(2)}M`
  if (absolute >= 1_000) return `$${(amount / 1_000).toFixed(1)}K`
  return `$${amount.toLocaleString('en-US', { maximumFractionDigits: 2 })}`
}
const quantity = (value: unknown) => {
  const amount = numeric(value)
  return amount == null ? '—' : amount.toLocaleString('en-US', { maximumFractionDigits: 2 })
}
const price = (value: unknown) => {
  const amount = numeric(value)
  return amount == null ? '—' : `$${amount.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}
const compactPrice = (value: unknown) => {
  const amount = numeric(value)
  if (amount == null) return '—'
  const absolute = Math.abs(amount)
  if (absolute >= 10_000) return `$${(amount / 1_000).toFixed(1)}K`
  if (absolute >= 1_000) return `$${(amount / 1_000).toFixed(2)}K`
  return `$${amount.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}
const clock = (value: unknown) => {
  const date = new Date(text(value, ''))
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(date)
}

export function strictFlowOptionType(row: FlowAlertRecord): FlowOptionType | null {
  const value = text(row.option_type, '').toUpperCase()
  if (value === 'C' || value === 'CALL') return 'C'
  if (value === 'P' || value === 'PUT') return 'P'
  return null
}

const direction = (row: FlowAlertRecord) => text(row.side, '').toUpperCase()

export function flowAlertOtm(row: FlowAlertRecord): number | null {
  const type = strictFlowOptionType(row)
  const strike = numeric(row.strike)
  const spot = numeric(row.underlying_price)
  if (!type || strike == null || spot == null || spot <= 0) return null
  return ((type === 'C' ? strike - spot : spot - strike) / spot) * 100
}

export function flowAlertNativeVolOi(row: FlowAlertRecord): number | null {
  const volume = numeric(row.volume_24h)
  const openInterest = numeric(row.open_interest)
  if (volume == null || openInterest == null || openInterest <= 0) return null
  return volume / openInterest
}

export function flowAlertMarkIvPercent(value: unknown): number | null {
  const amount = numeric(value)
  if (amount == null) return null
  return Math.abs(amount) <= 1 ? amount * 100 : amount
}

function reasons(snapshot: FlowAlertsSnapshot | null | undefined) {
  return customerReason(snapshot?.meta?.missing_reasons?.[0])
}

function unavailable(label: string, snapshot: FlowAlertsSnapshot | null | undefined) {
  const state = evidenceState(snapshot, false)
  return `${label} is unavailable. ${reasons(snapshot)} · ${customerStateLabel(state)}`
}

function missing(title: string) {
  return <span className="alerts-missing" title={title} aria-label={title}>—</span>
}

function diagnosticNumber(diagnostics: Record<string, unknown> | undefined, key: string): number | null {
  return numeric(diagnostics?.[key])
}

function diagnosticArray(diagnostics: Record<string, unknown> | undefined, key: string): string[] {
  const value = diagnostics?.[key]
  if (!Array.isArray(value)) return []
  return value.map((item) => text(item, '')).filter(Boolean)
}

export function flowAlertsRecovery(
  snapshot: FlowAlertsSnapshot | null | undefined,
  loading: boolean,
  error: string | null | undefined,
): { state: ContractDataState | string; heading: string; body: string; action: string } {
  const state = evidenceState(snapshot, loading)
  const diagnostics = snapshot?.diagnostics
  const observed = diagnosticNumber(diagnostics, 'real_option_prints')
  const incoming = diagnosticNumber(diagnostics, 'incoming_prints')
  const qualifying = diagnosticNumber(diagnostics, 'qualifying_patterns') ?? snapshot?.alerts?.length ?? 0
  const coverage = snapshot?.meta?.sources?.requested?.length
    ? `${snapshot.meta.sources.succeeded.length}/${snapshot.meta.sources.requested.length} requested venues represented`
    : `${snapshot?.venues?.length ?? diagnosticArray(diagnostics, 'venues').length} venues available`
  if (error) return { state, heading: 'Flow Alerts is temporarily unavailable', body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { state, heading: 'Updating Flow Alerts', body: 'The latest available alerts remain visible while new prints load.', action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { state, heading: 'Flow Alerts not supported for this scope', body: coverage, action: 'Retry scope' }
  if (state === 'PARTIAL') return { state, heading: 'Flow Alerts: limited data', body: `${coverage} · ${reasons(snapshot)}`, action: 'Refresh' }
  if (state === 'STALE') return { state, heading: 'Showing last available Flow Alerts', body: `${coverage} · ${reasons(snapshot)}`, action: 'Refresh' }
  if (state === 'ERROR') return { state, heading: 'Flow Alerts is temporarily unavailable', body: `${coverage} · ${reasons(snapshot)}`, action: 'Try again' }
  if ((observed ?? incoming ?? 0) > 0 && qualifying === 0) return { state, heading: 'No matching alerts', body: `${(observed ?? incoming ?? 0).toLocaleString('en-US')} observed option prints did not meet the alert criteria.`, action: 'Refresh' }
  return { state, heading: 'No option prints available', body: 'No public option prints are currently available for this source selection.', action: 'Refresh' }
}

export function sideBalance(row: FlowAlertRecord, kind: BalanceKind) {
  const bid = kind === 'volume' ? numeric(row.bid_volume) : numeric(row.bid_premium_usd)
  const ask = kind === 'volume' ? numeric(row.ask_volume) : numeric(row.ask_premium_usd)
  const neutral = kind === 'volume' ? numeric(row.neutral_volume) : numeric(row.neutral_premium_usd)
  if (bid == null || ask == null) return null
  const total = bid + ask + (neutral ?? 0)
  if (total <= 0) return null
  const bidPct = Math.round((bid / total) * 100)
  const askPct = Math.round((ask / total) * 100)
  const neutralPct = Math.max(0, 100 - bidPct - askPct)
  return {
    bidPct,
    askPct,
    neutralPct,
    dominant: bidPct >= askPct ? 'bid' : 'ask',
    label: `Observed ${kind} bid ${bidPct}%, ask ${askPct}%${neutral != null && neutral > 0 ? `, neutral ${neutralPct}% excluded from side allocation` : ''}`,
  }
}

export function alertPage<T>(rows: T[], page: number, limit: number) {
  return rows.slice(page * limit, (page + 1) * limit)
}

function Balance({ row, kind }: { row: FlowAlertRecord; kind: BalanceKind }) {
  const balance = sideBalance(row, kind)
  if (!balance) {
    const title = `${kind === 'volume' ? 'Observed bid/ask volume' : 'Observed bid/ask premium'} unavailable: one or both sides are missing from observed prints`
    return <span className="alerts-balance is-unavailable" title={title} aria-label={title}>—</span>
  }
  return (
    <span className={`alerts-balance is-${balance.dominant}`} aria-label={balance.label} title={balance.label}>
      <b style={{ width: `${balance.bidPct}%` }}>{balance.dominant === 'bid' ? `${balance.bidPct}%` : ''}</b>
      <i style={{ width: `${balance.askPct}%` }}>{balance.dominant === 'ask' ? `${balance.askPct}%` : ''}</i>
    </span>
  )
}

export function FlowAlertsModule({ sessionId, rawVenues }: { sessionId: string; rawVenues: string[] }) {
  const [query, setQuery] = useUiState('query', '')
  const [limit, setLimit] = useUiState('limit', 50)
  const [sortDirection, setSortDirection] = useUiState<SortDirection>('sortDirection', 'desc')
  const [page, setPage] = useUiState('page', 0)

  const descriptor = useMemo(() => flowAlertsResource(sessionId, 'ALL', 500, rawVenues), [rawVenues, sessionId])
  const resource = useTerminalResource(descriptor, { enabled: Boolean(sessionId) })
  const refresh = useCallback(() => { void resource.refresh().catch(() => undefined) }, [resource])
  useMarketUpdateRefresh(refresh, 2_000)

  const snapshot = resource.value
  const loading = resource.loading
  const refreshing = resource.refreshing && Boolean(snapshot)
  const error = resource.error
  const state = evidenceState(snapshot, loading)
  const recovery = flowAlertsRecovery(snapshot, loading, error)
  const unfilteredAlertCount = snapshot?.alerts?.length ?? 0

  const alerts = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return [...(snapshot?.alerts ?? [])].filter((row) => {
      return !needle || [row.underlying, row.instrument, row.exchange, row.expiry, row.strike, row.side].some((field) => text(field, '').toLowerCase().includes(needle))
    }).sort((left, right) => {
      const leftTime = new Date(text(left.timestamp, '')).getTime() || 0
      const rightTime = new Date(text(right.timestamp, '')).getTime() || 0
      return sortDirection === 'desc' ? rightTime - leftTime : leftTime - rightTime
    })
  }, [query, snapshot?.alerts, sortDirection])
  const totalPages = Math.max(1, Math.ceil(alerts.length / limit))
  const rows = alertPage(alerts, page, limit)
  useChangeEffect(() => setPage(0), [query, limit])
  useEffect(() => { if (snapshot) setPage((current) => Math.min(current, totalPages - 1)) }, [snapshot, totalPages])
  const diagnostics = snapshot?.diagnostics
  const actualPrints = diagnosticNumber(diagnostics, 'real_option_prints')
  const printingVenueNames = printingVenues(snapshot, snapshot?.alerts ?? [])
  const visibleStart = rows.length ? page * limit + 1 : 0
  const visibleEnd = page * limit + rows.length
  const showStatePanel = Boolean(error) || (loading && !snapshot) || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED'].includes(state) || unfilteredAlertCount === 0

  const downloadCsv = () => {
    const headers = ['Time', 'Ticker', 'Side', 'Bid USD', 'Ask USD', 'Strike', 'Type', 'Contract', 'DTE', 'Spot', 'Fill USD', 'Source', 'Premium USD']
    const rowsCsv = alerts.map((row) => [
      clock(row.timestamp),
      text(row.underlying).toUpperCase(),
      direction(row),
      price(row.bid_usd),
      price(row.ask_usd),
      quantity(row.strike),
      strictFlowOptionType(row) ?? '—',
      text(row.instrument),
      numeric(row.dte) == null ? '—' : `${quantity(row.dte)}D`,
      price(row.underlying_price),
      price(row.price_usd),
      venueLabel(text(row.exchange)),
      compact(row.premium_usd),
    ].map((field) => `"${field.replaceAll('"', '""')}"`).join(','))
    const blob = new Blob([[headers.join(','), ...rowsCsv].join('\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'optionmesh-flow-alerts.csv'
    anchor.click()
    URL.revokeObjectURL(url)
  }

  return <main className="flow-alerts-page">
    <header className="alerts-heading"><div><h1>Flow Alerts</h1><p>Observed multi-print option activity retained from public venue data.</p></div><dl><div><dt>ALERTS / 24H</dt><dd>{unfilteredAlertCount.toLocaleString('en-US')}</dd></div><div><dt>OBSERVED PRINTS</dt><dd>{actualPrints?.toLocaleString('en-US') ?? '—'}</dd></div><div><dt>PRINTING VENUES</dt><dd>{printingVenueNames.length || '—'}</dd></div></dl></header>
    <section className="alerts-surface" aria-label="Flow alerts workspace">
      <div className="alerts-surface-title"><strong>FLOW ALERTS</strong><span>RAW PRINTS · {customerStateLabel(state)}{refreshing ? ' · UPDATING' : ''}</span></div>
      <div className="alerts-toolbar">
        <label className="alerts-search"><span>FILTER</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Ticker, venue or contract" /></label>
        <div className="alerts-toolbar-actions"><button type="button" onClick={() => setPage((current) => Math.max(0, current - 1))} disabled={page === 0}>PREV</button><button type="button" onClick={() => setPage((current) => Math.min(totalPages - 1, current + 1))} disabled={page + 1 >= totalPages}>NEXT</button><label className="alerts-row-count"><span>ROWS</span><select value={limit} onChange={(event) => setLimit(Number(event.target.value))} aria-label="Rows per page"><option value={25}>25</option><option value={50}>50</option><option value={100}>100</option></select></label><button type="button" onClick={() => setSortDirection((current) => current === 'desc' ? 'asc' : 'desc')}>TIME {sortDirection === 'desc' ? 'DESC' : 'ASC'}</button><button type="button" onClick={refresh}>{refreshing ? 'REFRESHING' : 'RETRY'}</button><button type="button" onClick={downloadCsv}>CSV</button></div>
      </div>
      {showStatePanel && <div className="alerts-state" aria-live="polite"><strong>{recovery.heading}</strong><span>{recovery.body}</span><button type="button" onClick={refresh}>{recovery.action}</button></div>}
      <div className="alerts-table-wrap"><table className="alerts-table"><thead><tr><th>TIME</th><th>TICKER</th><th>SIDE</th><th>BID/ASK<br />USD</th><th>STRIKE</th><th>TYPE</th><th>DTE</th><th>UNDERLYING</th><th>FILL<br />USD</th><th>SOURCE</th><th>% OTM</th><th>SIZE</th><th>PREMIUM</th><th>OBSERVED<br />BID/ASK</th><th>SIDE<br />PREMIUM</th><th>VOLUME</th><th>OI</th><th>VOL/OI</th><th>MARK IV</th><th>PRINTS</th><th>VENUE</th></tr></thead><tbody>{rows.map((row, index) => {
        const ticker = text(row.underlying ?? row.symbol).toUpperCase()
        const type = strictFlowOptionType(row)
        const bidUsd = numeric(row.bid_usd)
        const askUsd = numeric(row.ask_usd)
        const fillUsd = numeric(row.price_usd)
        const volume = numeric(row.volume_24h)
        const openInterest = numeric(row.open_interest)
        const ratio = flowAlertNativeVolOi(row)
        const missingBidAsk = [bidUsd == null ? unavailable('Bid USD', snapshot) : '', askUsd == null ? unavailable('Ask USD', snapshot) : ''].filter(Boolean).join(' · ')
        const key = `${text(row.exchange)}-${text(row.instrument)}-${text(row.timestamp)}-${index}`
        const markIv = flowAlertMarkIvPercent(row.mark_iv)
        return <tr key={key}><td>{clock(row.timestamp)}</td><td><span className="alerts-ticker"><TickerLogo symbol={ticker} size={14} /><b>{ticker}</b></span></td><td className={direction(row) === 'ASK' ? 'is-ask' : direction(row) === 'BID' ? 'is-bid' : ''}>{direction(row)}</td><td title={missingBidAsk || undefined} aria-label={missingBidAsk || undefined}>{compactPrice(row.bid_usd)} · {compactPrice(row.ask_usd)}</td><td className="alerts-strike">{numeric(row.strike) == null ? missing(unavailable('Strike', snapshot)) : quantity(row.strike)}</td><td className={type === 'C' ? 'is-call' : type === 'P' ? 'is-put' : ''}>{type ?? missing(unavailable('Option type', snapshot))}</td><td>{numeric(row.dte) == null ? missing(unavailable('DTE', snapshot)) : `${quantity(row.dte)}D`}</td><td>{numeric(row.underlying_price) == null ? missing(unavailable('Underlying price', snapshot)) : compactPrice(row.underlying_price)}</td><td>{fillUsd == null ? missing(unavailable('Fill USD', snapshot)) : compactPrice(row.price_usd)}</td><td>{venueLabel(text(row.exchange))}</td><td>{flowAlertOtm(row) == null ? missing(unavailable('% OTM', snapshot)) : `${flowAlertOtm(row)?.toFixed(1)}%`}</td><td>{numeric(row.size) == null ? missing(unavailable('Print size', snapshot)) : quantity(row.size)}</td><td>{numeric(row.premium_usd) == null ? missing(unavailable('Premium USD', snapshot)) : compact(row.premium_usd)}</td><td><Balance row={row} kind="volume" /></td><td><Balance row={row} kind="premium" /></td><td>{volume == null ? missing(unavailable('24h volume', snapshot)) : quantity(volume)}</td><td>{openInterest == null ? missing(unavailable('Open interest', snapshot)) : quantity(openInterest)}</td><td>{ratio == null ? missing(unavailable('Native volume/open interest', snapshot)) : ratio.toFixed(2)}</td><td>{markIv == null ? missing(unavailable('Mark IV', snapshot)) : `${quantity(markIv)}%`}</td><td>{quantity(row.count)}</td><td>{venueLabel(text(row.exchange))}</td></tr>
      })}</tbody></table>{!rows.length && <div className="alerts-empty">{loading && !snapshot ? 'LOADING OPTION PRINTS…' : alerts.length ? 'NO ROWS MATCH THE ACTIVE FLOW ALERT FILTER' : recovery.heading.toUpperCase()}</div>}</div>
      <footer className="alerts-footer"><span>TOTAL RESULTS <b>{alerts.length.toLocaleString('en-US')}</b></span><span>VISIBLE <b>{visibleStart}–{visibleEnd}</b></span><span>PAGES <b>{page + 1} / {totalPages}</b></span><span>{snapshot?.updated_at ? `LAST UPDATE · ${clock(snapshot.updated_at)}` : 'AWAITING SNAPSHOT'}</span></footer>
    </section>
  </main>
}
