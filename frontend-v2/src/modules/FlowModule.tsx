import { useUiState } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { printingVenues, type ContractDataState, type LiveFlowRecord, type LiveFlowSnapshot, type LiveFlowSummary } from '../lib/api'
import { evidenceState } from '../lib/chainCellEvidence'
import { customerReason, customerStateLabel } from '../lib/moduleStateEvidence'
import { liveFlowResource } from '../lib/marketResources'
import { retainResourceValue, useTerminalResource } from '../lib/terminalStore'
import { MARKET_UPDATE_EVENT, useMarketUpdateRefresh, type MarketUpdateMessage } from '../lib/useMarketUpdates'
import { TradeDeltaStore, tradeDeltaKey } from '../lib/tradeDeltaStore'
import { useTableReadingAnchor } from '../lib/useTableReadingAnchor'
import { ContractDetail } from './ContractDetail'
import { StockDetail } from './StockDetail'
import { TickerLogo } from '../components/TickerLogo'
import './flow-module.css'

type FlowFilter = 'ALL' | 'ASK' | 'BID' | 'CALLS' | 'PUTS' | 'LARGE'
type FlowOptionType = 'C' | 'P'
const LIVE_FLOW_REFRESH_EVENTS = ['market_snapshot', 'market_delta'] as const

const text = (value: unknown, fallback = '—') => typeof value === 'string' && value.trim() ? value : fallback
const numeric = (value: unknown) => {
  if (value == null || value === '') return null
  const amount = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : Number.NaN
  return Number.isFinite(amount) ? amount : null
}

export function liveFlowOptionType(row: LiveFlowRecord): FlowOptionType | null {
  const value = text(row.option_type, '').toUpperCase()
  if (value === 'C' || value === 'CALL') return 'C'
  if (value === 'P' || value === 'PUT') return 'P'
  return null
}

const isLarge = (row: LiveFlowRecord) => (numeric(row.premium_usd) ?? 0) >= 100_000
const flowRowKey = tradeDeltaKey
const quantities = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })
const prices = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const times = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })

function cash(value: unknown) { const amount = numeric(value); if (amount == null) return '—'; const absolute = Math.abs(amount); if (absolute >= 1_000_000) return `$${(amount / 1_000_000).toFixed(1)}M`; if (absolute >= 1_000) return `$${(amount / 1_000).toFixed(1)}K`; return `$${quantities.format(amount)}` }
function quantity(value: unknown) { const amount = numeric(value); return amount == null ? '—' : quantities.format(amount) }
function price(value: unknown) { const amount = numeric(value); return amount == null ? '—' : `$${prices.format(amount)}` }
function clock(value: unknown) { const date = new Date(text(value, '')); return Number.isNaN(date.getTime()) ? '—' : times.format(date) }
function fresh(value: string | null) { const date = value ? new Date(value) : null; return !date || Number.isNaN(date.getTime()) ? 'AWAITING' : times.format(date) }

export function liveFlowMarkIvPercent(value: unknown): number | null {
  const amount = numeric(value)
  if (amount == null || amount < 0) return null
  return Math.abs(amount) <= 1 ? amount * 100 : amount
}

export function liveFlowObservationMillis(snapshot: LiveFlowSnapshot | null | undefined) {
  const value = snapshot?.updated_at ?? snapshot?.meta?.observed_at ?? null
  const millis = value ? Date.parse(value) : Number.NaN
  return Number.isFinite(millis) ? millis : 0
}

export function maxTradeObservationIso(rows: LiveFlowRecord[]): string | null {
  let latest = 0
  for (const row of rows) {
    const timestamp = Date.parse(text(row.timestamp, ''))
    if (Number.isFinite(timestamp) && timestamp > latest) latest = timestamp
  }
  return latest > 0 ? new Date(latest).toISOString() : null
}

export function shouldAcceptRestSnapshot(latestAcceptedSnapshotObservation: number, next: LiveFlowSnapshot) {
  return liveFlowObservationMillis(next) >= latestAcceptedSnapshotObservation
}

export function liveFlowPrintCount(snapshot: LiveFlowSnapshot | null | undefined): number | null {
  const summaryCount = numeric(snapshot?.summary?.prints)
  if (summaryCount != null) return summaryCount
  const metaCount = numeric(snapshot?.meta?.record_count)
  if (metaCount != null) return metaCount
  const complete = snapshot?.has_more !== true && (snapshot?.meta?.completeness?.complete === true || snapshot?.window?.complete === true)
  return complete ? snapshot?.trades.length ?? 0 : null
}

function newestIso(left: string | null | undefined, right: string | null | undefined): string | null {
  const leftMs = left ? Date.parse(left) : Number.NaN
  const rightMs = right ? Date.parse(right) : Number.NaN
  if (!Number.isFinite(leftMs)) return Number.isFinite(rightMs) ? right! : null
  if (!Number.isFinite(rightMs)) return left ?? null
  return leftMs >= rightMs ? left! : right!
}

function markSummaryDeltaPending(summary: LiveFlowSummary | undefined): LiveFlowSummary | undefined {
  if (!summary) return summary
  return {
    ...summary,
    delta_pending_consolidation: true,
    size_state: 'PARTIAL',
    premium_usd_state: 'PARTIAL',
  }
}

function missingReasons(snapshot: LiveFlowSnapshot | null | undefined) {
  return customerReason(snapshot?.meta?.missing_reasons?.[0])
}

function unavailable(label: string, snapshot: LiveFlowSnapshot | null | undefined) {
  return `${label} is unavailable. ${missingReasons(snapshot)} · ${customerStateLabel(liveFlowState(snapshot))}`
}

export function liveFlowState(snapshot: LiveFlowSnapshot | null | undefined, loading = false, now = Date.now()): string {
  const state = evidenceState(snapshot, loading)
  const latest = snapshot?.updated_at ? Date.parse(snapshot.updated_at) : Number.NaN
  const published = snapshot?.meta?.observed_at ? Date.parse(snapshot.meta.observed_at) : 0
  // A newer observed WS print updates the tape, not the older REST totals.
  if (['STALE', 'SYNCHRONIZING'].includes(state) && latest > published && now >= latest && now - latest <= 120_000) return 'PARTIAL'
  return state
}

export function liveFlowPrintFreshness(snapshot: LiveFlowSnapshot | null | undefined, now = Date.now()): string {
  const observed = snapshot?.updated_at ? Date.parse(snapshot.updated_at) : Number.NaN
  if (!Number.isFinite(observed) || observed > now) return 'AWAITING'
  const age = now - observed
  return age <= 120_000 ? 'LIVE' : age <= 600_000 ? 'DELAYED' : 'LAST AVAILABLE'
}

export function premiumUnavailable(row: LiveFlowRecord, snapshot?: LiveFlowSnapshot | null): string {
  if (row.pricing_basis === 'FORWARD_PREMIUM') return 'Forward-valued option: no upfront paid premium. Forward value is not counted as premium.'
  if (!text(row.price_currency, '')) return 'Premium USD unavailable: the native price currency is not verified yet.'
  if (numeric(row.contract_multiplier) == null || Number(row.contract_multiplier) <= 0) return 'Premium USD unavailable: the contract quantity conversion is not verified yet.'
  if (row.price_currency === 'UNDERLYING' && numeric(row.underlying_price) == null) return 'Premium USD unavailable: no verified spot at or before this trade.'
  return unavailable('Premium USD', snapshot)
}

function Missing({ title }: { title: string }) {
  return <span className="flow-missing" title={title} aria-label={title}>—</span>
}

function flowTooltipPosition(target: HTMLElement, x: number, y: number) {
  const host = target.closest<HTMLElement>('.flow-tape') ?? target
  const scale = host.offsetWidth ? host.getBoundingClientRect().width / host.offsetWidth : 1
  return { x: Math.min(window.innerWidth / scale - 124, Math.max(124, x / scale)), y: y / scale }
}

function FlowTooltip({ label, children }: { label: string; children: ReactNode }) {
  const [point, setPoint] = useState<{ x: number; y: number } | null>(null)
  const timer = useRef<number | null>(null)
  const clear = () => { if (timer.current != null) window.clearTimeout(timer.current); timer.current = null }
  const place = (target: HTMLElement, event?: ReactPointerEvent<HTMLSpanElement>) => {
    const rect = target.getBoundingClientRect()
    const nextPoint = flowTooltipPosition(target, event?.clientX ?? rect.left + rect.width / 2, event?.clientY ?? rect.top)
    clear()
    timer.current = window.setTimeout(() => setPoint(nextPoint), 420)
  }
  useEffect(() => () => clear(), [])
  return <span className="flow-hover-anchor" onPointerEnter={(event) => place(event.currentTarget, event)} onPointerMove={(event) => { setPoint(null); place(event.currentTarget, event) }} onPointerLeave={() => { clear(); setPoint(null) }} onFocus={(event) => { clear(); const rect = event.currentTarget.getBoundingClientRect(); setPoint(flowTooltipPosition(event.currentTarget, rect.left + rect.width / 2, rect.top)) }} onBlur={() => { clear(); setPoint(null) }}>{children}{point && <span className="flow-hover-tooltip" role="tooltip" style={{ left: point.x, top: point.y }}><b>OBSERVED FIELD</b><span>{label}</span></span>}</span>
}

export function fillMeterPosition(row: LiveFlowRecord): number | null {
  const bid = numeric(row.bid_usd)
  const ask = numeric(row.ask_usd)
  const fill = numeric(row.price_usd)
  if (bid == null || ask == null || fill == null || ask <= bid) return null
  return Math.max(0, Math.min(100, (fill - bid) / (ask - bid) * 100))
}

function FillMeter({ row }: { row: LiveFlowRecord }) {
  const progress = fillMeterPosition(row)
  if (progress == null) {
    return <span className="flow-fill-meter unavailable" title="Fill position unavailable: bid_usd, ask_usd and price_usd are required." aria-label="Fill position unavailable: bid_usd, ask_usd and price_usd are required.">—</span>
  }
  const side = text(row.side, '').toUpperCase()
  return <FlowTooltip label="Observed USD fill position within the contemporaneous USD bid / ask spread."><span className={`flow-fill-meter ${side === 'ASK' ? 'ask' : side === 'BID' ? 'bid' : ''}`}><i /><b style={{ left: `${progress}%` }} /></span></FlowTooltip>
}

export function quoteBalance(row: LiveFlowRecord) {
  const bid = numeric(row.bid_volume)
  const ask = numeric(row.ask_volume)
  const neutral = numeric(row.neutral_volume)
  if (bid == null || ask == null) return null
  if (bid < 0 || ask < 0 || (neutral != null && neutral < 0)) return null
  const total = bid + ask + (neutral ?? 0)
  if (total <= 0) return null
  const bidPct = Math.round(bid / total * 100)
  const askPct = Math.round(ask / total * 100)
  const neutralPct = Math.max(0, 100 - bidPct - askPct)
  return {
    bidPct,
    askPct,
    neutralPct,
    state: Math.abs(bidPct - askPct) <= 4 ? 'neutral' : bidPct > askPct ? 'bid' : 'ask',
    label: `Observed print volume bid ${quantity(bid)} / ask ${quantity(ask)}${neutral != null && neutral > 0 ? ` / neutral ${quantity(neutral)}. Neutral volume is included in the denominator and not redistributed.` : '.'}`,
  }
}

function QuoteBalance({ row }: { row: LiveFlowRecord }) {
  const balance = quoteBalance(row)
  if (!balance) return <span className="flow-balance unavailable" title="Observed bid/ask volume unavailable: bid_volume and ask_volume are required." aria-label="Observed bid/ask volume unavailable: bid_volume and ask_volume are required.">—</span>
  return <FlowTooltip label={balance.label}><span className={`flow-balance is-${balance.state}`} aria-label={balance.label}><b style={{ width: `${balance.bidPct}%` }}>{balance.state === 'bid' ? `${balance.bidPct}%` : null}</b><i style={{ width: `${balance.askPct}%` }}>{balance.state === 'ask' ? `${balance.askPct}%` : null}</i></span></FlowTooltip>
}

function BiasTag({ row }: { row: LiveFlowRecord }) {
  const option = liveFlowOptionType(row)
  const side = text(row.side, '').toUpperCase()
  if (!option || !['ASK', 'BID'].includes(side)) {
    return <FlowTooltip label="Bias unavailable: option type and observed aggressor side are required; no recommendation is inferred."><span className="flow-bias unknown">UNKNOWN</span></FlowTooltip>
  }
  const bullish = (option === 'C' && side === 'ASK') || (option === 'P' && side === 'BID')
  const bearish = (option === 'C' && side === 'BID') || (option === 'P' && side === 'ASK')
  const label = bullish ? 'BULLISH' : bearish ? 'BEARISH' : 'UNKNOWN'
  return <FlowTooltip label="Observed option type and aggressor-side heuristic; not a recommendation."><span className={`flow-bias ${bullish ? 'bullish' : bearish ? 'bearish' : 'unknown'}`}>{label}</span></FlowTooltip>
}

function legsLabel(row: LiveFlowRecord) {
  const count = numeric(row.leg_count)
  if (count == null) return 'SL'
  return count > 1 ? 'ML-O' : 'SL'
}

function AssetMark({ value }: { value: unknown }) {
  const symbol = text(value, '').toUpperCase()
  return <TickerLogo symbol={symbol} size={16} treatment="market" />
}

export function liveFlowRecovery(snapshot: LiveFlowSnapshot | null | undefined, loading: boolean, error?: string | null) : { state: ContractDataState | string; heading: string; body: string; action: string } {
  const state = liveFlowState(snapshot, loading)
  const windowComplete = snapshot?.window?.complete === true
  const printCount = liveFlowPrintCount(snapshot)
  if (error) return { state, heading: 'Live Flow is temporarily unavailable', body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { state, heading: 'Updating Live Flow', body: 'The latest available prints remain visible while the update completes.', action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { state, heading: 'Live Flow not supported for this scope', body: missingReasons(snapshot), action: 'Retry scope' }
  if (state === 'STALE') return { state, heading: 'Showing last available Live Flow data', body: missingReasons(snapshot), action: 'Refresh' }
  if (state === 'ERROR') return { state, heading: 'Live Flow is temporarily unavailable', body: missingReasons(snapshot), action: 'Try again' }
  if (state === 'PARTIAL' && windowComplete) return { state, heading: 'Live Flow: limited field coverage', body: 'The retained trade window is complete. Some conversion inputs or quote fields are unavailable; missing values are not estimated.', action: 'Refresh' }
  if (state === 'PARTIAL' || (snapshot != null && !windowComplete)) return { state: state === 'READY' ? 'PARTIAL' : state, heading: 'Live Flow is updating', body: `${printCount?.toLocaleString('en-US') ?? 'Available'} prints shown while full history loads.`, action: 'Refresh' }
  return { state, heading: 'No observed public prints available', body: 'No public option prints are available for this source selection.', action: 'Refresh' }
}

function measuredSummaryLabel(value: unknown, state: unknown, formatter: (value: unknown) => string) {
  if (numeric(value) == null) return '—'
  const suffix = text(state, '').toUpperCase()
  return suffix === 'PARTIAL' ? `${formatter(value)}*` : formatter(value)
}

export function FlowModule({ sessionId, rawVenues }: { sessionId: string; rawVenues: string[] }) {
  const [liveSnapshot, setLiveSnapshot] = useState<LiveFlowSnapshot | null>(null)
  const [liveTotalsAsOf, setTotalsAsOf] = useState<string | null>(null)
  const [paused, setPaused] = useState<{ snapshot: LiveFlowSnapshot; totalsAsOf: string | null; scope: string } | null>(null)
  const tableRef = useRef<HTMLDivElement>(null)
  const [filter, setFilter] = useUiState<FlowFilter>('filter', 'ALL')
  const [query, setQuery] = useUiState('query', '')
  const [selected, setSelected] = useUiState<string | null>('selected', null)
  const [selectedContract, setSelectedContract] = useState<string | null>(null)
  const [selectedStock, setSelectedStock] = useState<string | null>(null)
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null)
  const [underlying, setUnderlying] = useUiState('underlying', 'ALL')
  const pauseScope = JSON.stringify([underlying, [...rawVenues].sort()])
  const frozen = paused?.scope === pauseScope ? paused : null
  useEffect(() => setPaused(null), [pauseScope])
  const [availableUnderlyings, setAvailableUnderlyings] = useState<string[]>([])
  const [underlyingCounts, setUnderlyingCounts] = useState<Record<string, number>>({})
  const [activeContract, setActiveContract] = useState<LiveFlowRecord | null>(null)
  const [activeStock, setActiveStock] = useState<LiveFlowRecord | null>(null)
  const [legacyTooltip, setLegacyTooltip] = useState<{ label: string; x: number; y: number } | null>(null)
  const legacyTooltipTimer = useRef<number | null>(null)
  const deltaStore = useRef(new TradeDeltaStore(500))
  const deltaScope = useRef('')
  const pendingDelta = useRef<LiveFlowRecord[]>([])
  const pendingDeltaMeta = useRef<{ venues?: string[]; observedAt: string | null } | null>(null)
  const pendingDeltaTimer = useRef<number | null>(null)
  const latestAcceptedSnapshotObservation = useRef(0)

  const descriptor = useMemo(() => liveFlowResource(sessionId, underlying, 1, 300, rawVenues), [rawVenues, sessionId, underlying])
  const resource = useTerminalResource(descriptor, { enabled: Boolean(sessionId) })
  const snapshot = frozen?.snapshot ?? (deltaScope.current === pauseScope ? liveSnapshot : null) ?? resource.value
  const totalsAsOf = frozen ? frozen.totalsAsOf : (deltaScope.current === pauseScope ? liveTotalsAsOf : null) ?? resource.value?.updated_at ?? resource.value?.meta?.observed_at ?? null
  const refresh = useCallback(() => { void resource.refresh().catch(() => undefined) }, [resource.refresh])
  useMarketUpdateRefresh(refresh, 2_000, LIVE_FLOW_REFRESH_EVENTS)

  useEffect(() => {
    if (deltaScope.current !== pauseScope) {
      deltaStore.current.reset([])
      latestAcceptedSnapshotObservation.current = 0
      deltaScope.current = pauseScope
      setLiveSnapshot(null)
      setTotalsAsOf(null)
    }
  }, [pauseScope])

  useEffect(() => {
    const next = resource.value
    if (!next) return
    if (!shouldAcceptRestSnapshot(latestAcceptedSnapshotObservation.current, next)) return
    latestAcceptedSnapshotObservation.current = liveFlowObservationMillis(next)
    const discovered = next.available_underlyings ?? []
    if (next.symbol === 'ALL') {
      setAvailableUnderlyings(discovered)
      setUnderlyingCounts(next.underlying_counts ?? {})
    } else if (discovered.length) {
      setAvailableUnderlyings((current) => [...new Set([...current, ...discovered])])
      setUnderlyingCounts((current) => ({ ...current, ...next.underlying_counts }))
    }
    setTotalsAsOf(next.updated_at ?? next.meta?.observed_at ?? null)
    setLiveSnapshot({ ...next, trades: deltaStore.current.reconcile(next.trades) })
  }, [resource.value])

  useEffect(() => () => {
    if (deltaScope.current !== pauseScope || !deltaStore.current.snapshot().length) return
    retainResourceValue<LiveFlowSnapshot>(descriptor.key, (current) => ({
      ...current,
      symbol: current?.symbol ?? underlying,
      scope: current?.scope ?? 'RAW LIVE DELTA',
      venues: current?.venues ?? rawVenues,
      updated_at: current?.updated_at ?? maxTradeObservationIso(deltaStore.current.snapshot()),
      trades: deltaStore.current.reconcile(current?.trades ?? []),
    }))
  }, [descriptor.key, pauseScope])

  useEffect(() => {
    const venueSet = new Set(rawVenues.map((venue) => venue.toLowerCase()))
    const flushDelta = () => {
      pendingDeltaTimer.current = null
      const delta = pendingDelta.current
      const meta = pendingDeltaMeta.current
      pendingDelta.current = []
      pendingDeltaMeta.current = null
      if (!delta.length) return
      setLiveSnapshot((previous) => ({
        ...previous,
        symbol: previous?.symbol ?? 'ALL',
        scope: previous?.scope ?? 'RAW LIVE DELTA',
        venues: previous?.venues?.length ? previous.venues : meta?.venues ?? rawVenues,
        updated_at: newestIso(meta?.observedAt, previous?.updated_at),
        summary: markSummaryDeltaPending(previous?.summary),
        trades: deltaStore.current.add(delta),
      }))
    }
    const onUpdate = (event: Event) => {
      const message = (event as CustomEvent<MarketUpdateMessage>).detail
      if (!message || message.type !== 'market_delta') return
      const delta = Array.isArray(message.delta) ? message.delta : []
      const venueDelta = venueSet.size ? delta.filter((row) => venueSet.has(text(row.exchange, '').toLowerCase())) : delta
      const visibleDelta = underlying === 'ALL' ? venueDelta : venueDelta.filter((row) => text(row.underlying ?? row.symbol, '').toUpperCase() === underlying)
      if (!visibleDelta.length) return
      pendingDelta.current.push(...visibleDelta)
      const deltaObservedAt = maxTradeObservationIso(visibleDelta)
      pendingDeltaMeta.current = {
        venues: message.venues ?? pendingDeltaMeta.current?.venues,
        observedAt: newestIso(deltaObservedAt, pendingDeltaMeta.current?.observedAt),
      }
      if (pendingDeltaTimer.current == null) pendingDeltaTimer.current = window.setTimeout(flushDelta, 80)
    }
    window.addEventListener(MARKET_UPDATE_EVENT, onUpdate)
    return () => {
      window.removeEventListener(MARKET_UPDATE_EVENT, onUpdate)
      if (pendingDeltaTimer.current != null) window.clearTimeout(pendingDeltaTimer.current)
      pendingDeltaTimer.current = null
      pendingDelta.current = []
      pendingDeltaMeta.current = null
    }
  }, [rawVenues, underlying])
  useEffect(() => () => { if (legacyTooltipTimer.current != null) window.clearTimeout(legacyTooltipTimer.current) }, [])

  const loading = resource.loading
  const refreshing = resource.refreshing && Boolean(snapshot)
  const error = resource.error
  const rows = useMemo(() => { const search = query.trim().toLowerCase(); return (snapshot?.trades ?? []).filter((row) => { const option = liveFlowOptionType(row), side = text(row.side, '').toUpperCase(); if (underlying !== 'ALL' && text(row.underlying ?? row.symbol, '').toUpperCase() !== underlying) return false; if (filter === 'ASK' && side !== 'ASK') return false; if (filter === 'BID' && side !== 'BID') return false; if (filter === 'CALLS' && option !== 'C') return false; if (filter === 'PUTS' && option !== 'P') return false; if (filter === 'LARGE' && !isLarge(row)) return false; return !search || [row.underlying, row.symbol, row.exchange, row.instrument, row.instrument_name, row.strike, row.expiry, row.option_type].some((value) => text(value, '').toLowerCase().includes(search)) }) }, [filter, query, snapshot?.trades, underlying])
  useTableReadingAnchor(tableRef, rows, JSON.stringify([pauseScope, filter, query]))
  const summary = snapshot?.summary ?? {}
  const summaryDeltaPending = summary.delta_pending_consolidation === true
  const sizeSummaryState = summaryDeltaPending ? 'PARTIAL' : summary.size_state
  const premiumSummaryState = summaryDeltaPending ? 'PARTIAL' : summary.premium_usd_state
  const summaryStateTitle = summaryDeltaPending ? 'Totals are updating as new prints arrive.' : 'Totals from the latest completed update.'
  const sizeCoverage = `${numeric(summary.size_measured) ?? '—'} MEASURED / ${numeric(summary.size_missing) ?? '—'} MISSING`
  const premiumCoverage = `${numeric(summary.premium_usd_measured) ?? '—'} MEASURED / ${numeric(summary.premium_usd_missing) ?? '—'} MISSING`
  const summaryPrints = liveFlowPrintCount(snapshot)
  const summaryPrintLabel = summaryPrints?.toLocaleString('en-US') ?? '—'
  const windowComplete = snapshot?.window?.complete === true
  const state = liveFlowState(snapshot, loading)
  const recovery = liveFlowRecovery(snapshot, loading, error)
  const showStatePanel = Boolean(error) || (loading && !snapshot) || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED'].includes(state) || (snapshot != null && summaryPrints === 0)
  const activeVenues = printingVenues(snapshot, snapshot?.trades ?? [])
  const missingFields = Object.entries(snapshot?.field_coverage ?? {}).filter(([, coverage]) => coverage.missing > 0)
  const fieldCoverageTitle = missingFields.map(([field, coverage]) => `${field}: ${coverage.missing}/${coverage.total} unavailable`).join(' · ')
  const scheduleLegacyTooltip = (event: ReactPointerEvent<HTMLElement>) => {
    const target = (event.target as HTMLElement).closest<HTMLElement>('[title],[data-flow-tooltip]')
    if (!target) return
    const label = target.dataset.flowTooltip ?? target.getAttribute('title')
    if (!label) return
    target.dataset.flowTooltip = label
    target.removeAttribute('title')
    if (legacyTooltipTimer.current != null) window.clearTimeout(legacyTooltipTimer.current)
    setLegacyTooltip(null)
    const point = flowTooltipPosition(target, event.clientX, event.clientY)
    legacyTooltipTimer.current = window.setTimeout(() => setLegacyTooltip({ label, ...point }), 420)
  }
  const clearLegacyTooltip = () => { if (legacyTooltipTimer.current != null) window.clearTimeout(legacyTooltipTimer.current); legacyTooltipTimer.current = null; setLegacyTooltip(null) }

  return <>
    <main className="flow-tape" data-resource-key={descriptor.key} data-cached-prints={resource.value?.trades.length ?? 0} data-resource-source={resource.snapshot?.source} data-resource-updated-at={resource.snapshot?.updatedAt} onPointerOver={scheduleLegacyTooltip} onPointerMove={scheduleLegacyTooltip} onPointerOut={clearLegacyTooltip}>
    <div className="flow-mode-row"><nav aria-label="Flow views"><button className="is-active" type="button">LIVE FLOW</button><span>INTERVAL</span><span>0DTE</span><span>MULTI</span></nav><p>{frozen ? `PAUSED · AS OF ${fresh(totalsAsOf)}` : !windowComplete ? `UPDATING · ${snapshot?.returned_count ?? rows.length} PRINTS SHOWN` : snapshot?.has_more ? `LATEST ${snapshot.returned_count ?? rows.length} OF ${summaryPrintLabel} OBSERVED PUBLIC PRINTS` : `OBSERVED PUBLIC PRINTS · ${customerStateLabel(state)}${refreshing ? ' · UPDATING' : ''}`}</p></div>
    <header className="flow-control-row"><b>FILTERS</b><div className="flow-filter-set" aria-label="Observed flow filters">{(['ALL', 'ASK', 'BID', 'CALLS', 'PUTS', 'LARGE'] as FlowFilter[]).map((item) => <button type="button" key={item} className={filter === item ? 'is-active' : ''} onClick={() => setFilter(item)}>{item}</button>)}</div><label className="flow-underlying"><span>UNDERLYING</span><select value={underlying} onChange={(event) => setUnderlying(event.target.value)}><option value="ALL">ALL</option>{availableUnderlyings.map((value) => <option key={value} value={value}>{value}{underlyingCounts[value] != null ? ` (${underlyingCounts[value]})` : ''}</option>)}</select></label><label className="flow-search"><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search ticker, venue or contract" /><span>CTRL K</span></label><button type="button" className="flow-refresh" onClick={refresh} disabled={loading}>{loading ? 'LOADING' : refreshing ? 'UPDATING' : 'REFRESH'}</button><button type="button" className="flow-pause" aria-pressed={Boolean(frozen)} disabled={!snapshot?.trades.length} onClick={() => setPaused(frozen ? null : liveSnapshot ? { snapshot: liveSnapshot, totalsAsOf: liveTotalsAsOf, scope: pauseScope } : null)}>{frozen ? 'Resume live' : 'Pause display'}</button><button type="button" className="flow-reset" onClick={() => { setFilter('ALL'); setQuery(''); setUnderlying('ALL') }}>RESET</button></header>
    {showStatePanel && <div className="flow-state" aria-live="polite"><strong>{recovery.heading}</strong><span>{recovery.body}</span><button type="button" onClick={refresh}>{recovery.action}</button></div>}
<div className="flow-tape-status"><span>OBSERVED PRINTS <b>{summaryPrintLabel}</b></span><span>TOTAL SIZE <b title={`${summaryStateTitle} · ${sizeCoverage}`}>{measuredSummaryLabel(summary.size, sizeSummaryState, quantity)}</b></span><span>TOTAL PREMIUM <b title={`${summaryStateTitle} · ${premiumCoverage}`}>{measuredSummaryLabel(summary.premium_usd, premiumSummaryState, cash)}</b></span><span>TOTALS AS OF <b>{fresh(totalsAsOf)}</b></span><span>SIZE <b>{sizeCoverage}</b></span><span>PREMIUM <b>{premiumCoverage}</b></span><span>TOTALS <b>{frozen ? 'PAUSED' : summaryDeltaPending ? 'UPDATING TOTALS' : 'CONSOLIDATED'}</b></span><span>HISTORY <b>{windowComplete ? 'COMPLETE' : 'LOADING'}</b></span><span>PRINTING VENUES <b>{activeVenues.length || '—'}</b></span><span>PRINT FRESHNESS <b>{frozen ? 'PAUSED' : liveFlowPrintFreshness(snapshot)}</b></span>{snapshot?.field_coverage && <span>QUOTE / CONVERSION FIELDS <b title={`Latest consolidated page · ${fieldCoverageTitle || 'All checked fields populated.'}`}>{missingFields.length ? 'LIMITED' : 'AVAILABLE'}</b></span>}</div>
<div ref={tableRef} className="flow-tape-table" data-ui-scroll-key="flow-table"><table><thead><tr><th>TIME</th><th>TICKER</th><th>SIDE</th><th>STRIKE</th><th>TYPE</th><th>CONTRACT</th><th>DTE</th><th>STOCK</th><th>BID / ASK USD</th><th>FILL USD</th><th>FILL VS SPREAD</th><th>SIZE</th><th>PREMIUM</th><th>VOLUME</th><th>OI</th><th>CHAIN BID / ASK</th><th>LEGS</th><th>BIAS</th><th>SOURCE</th></tr></thead><tbody>{rows.map((row) => { const key = flowRowKey(row), option = liveFlowOptionType(row), side = text(row.side).toUpperCase(), ticker = text(row.underlying ?? row.symbol).toUpperCase(), contract = text(row.instrument), stock = numeric(row.underlying_price) == null ? null : price(row.underlying_price), bidUsd = numeric(row.bid_usd), askUsd = numeric(row.ask_usd), fillUsd = numeric(row.price_usd), volume = numeric(row.volume_24h); return <tr key={key} data-ui-row-key={key} className={selected === key ? 'is-selected' : ''} onClick={() => setSelected(key)}><td>{clock(row.timestamp)}</td><td className="ticker"><button type="button" className={selectedTicker === key ? 'flow-ticker is-selected' : 'flow-ticker'} aria-pressed={selectedTicker === key} title={`Select ${ticker}`} onClick={(event) => { event.stopPropagation(); setSelected(key); setSelectedTicker(key) }}><AssetMark value={ticker} /><span>{ticker}</span></button></td><td className={side === 'ASK' ? 'ask-side' : side === 'BID' ? 'bid-side' : ''}>{side || <Missing title={unavailable('Aggressor side', snapshot)} />}</td><td className="flow-strike">{numeric(row.strike) == null ? <Missing title={unavailable('Strike', snapshot)} /> : quantity(row.strike)}</td><td className={option === 'C' ? 'call' : option === 'P' ? 'put' : ''}>{option ?? <Missing title={unavailable('Option type', snapshot)} />}</td><td><button type="button" className={selectedContract === key ? 'flow-contract is-selected' : 'flow-contract'} aria-pressed={selectedContract === key} title={`Open contract detail for ${contract}`} onClick={(event) => { event.stopPropagation(); setSelected(key); setSelectedContract(key); setActiveContract(row) }}>{contract}</button></td><td>{numeric(row.dte) == null ? <Missing title={unavailable('DTE', snapshot)} /> : `${quantity(row.dte)}D`}</td><td><button type="button" className={selectedStock === key ? 'flow-stock is-selected' : 'flow-stock'} aria-pressed={selectedStock === key} title={stock == null ? unavailable(`${ticker} observed spot`, snapshot) : `Select ${ticker} observed spot`} onClick={(event) => { event.stopPropagation(); setSelected(key); setSelectedStock(key); setActiveStock(row) }}>{stock ?? <Missing title={unavailable(`${ticker} observed spot`, snapshot)} />}</button></td><td title={bidUsd == null || askUsd == null ? unavailable('USD bid/ask', snapshot) : undefined} aria-label={bidUsd == null || askUsd == null ? unavailable('USD bid/ask', snapshot) : undefined}>{price(row.bid_usd)} · {price(row.ask_usd)}</td><td>{fillUsd == null ? <Missing title={unavailable('Fill USD', snapshot)} /> : price(row.price_usd)}</td><td><FillMeter row={row} /></td><td>{numeric(row.size) == null ? <Missing title={unavailable('Print size', snapshot)} /> : quantity(row.size)}</td><td>{numeric(row.premium_usd) == null ? <Missing title={premiumUnavailable(row, snapshot)} /> : cash(row.premium_usd)}</td><td>{volume == null ? <Missing title={unavailable('24h volume', snapshot)} /> : quantity(volume)}</td><td>{numeric(row.open_interest) == null ? <Missing title={unavailable('Open interest', snapshot)} /> : quantity(row.open_interest)}</td><td><QuoteBalance row={row} /></td><td title={numeric(row.leg_count) == null ? 'Single-contract print.' : `Source-published multi-leg order: ${legsLabel(row)}`}>{legsLabel(row)}</td><td><BiasTag row={row} /></td><td>{venueLabel(text(row.exchange))}</td></tr> })}</tbody></table>{loading && !snapshot && <div className="flow-empty">COLLECTING OBSERVED PUBLIC PRINTS…</div>}{!loading && !error && !rows.length && <div className="flow-empty">{snapshot && summaryPrints === 0 ? recovery.heading.toUpperCase() : 'NO OBSERVED PRINT MATCHES THE ACTIVE FILTER'}</div>}</div>
      <p className="flow-disclaimer">BULLISH / BEARISH is a transparent option-type and observed aggressor-side heuristic when both inputs are present. It is not a market prediction or trading recommendation.</p>
      {legacyTooltip && <span className="flow-hover-tooltip" role="tooltip" style={{ left: legacyTooltip.x, top: legacyTooltip.y }}><b>TERMINAL ACTION</b><span>{legacyTooltip.label}</span></span>}
    </main>
    {activeContract && <ContractDetail record={activeContract} trades={snapshot?.trades ?? []} onBack={() => setActiveContract(null)} />}
    {activeStock && !activeContract && <StockDetail record={activeStock} trades={snapshot?.trades ?? []} onClose={() => setActiveStock(null)} />}
  </>
}
