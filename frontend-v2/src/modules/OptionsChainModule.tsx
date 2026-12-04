import { useTableReadingAnchor } from '../lib/useTableReadingAnchor'
import { useUiState, useChangeEffect, validUiExpiry } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { ResourceWaitNotice } from '../components/ResourceWaitNotice'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { compact, money } from '../lib/format'
import type { ChainRecord, ChainSnapshot, DataMode, InstrumentCatalog } from '../lib/api'
import { optionChainQuotesResource } from '../lib/marketResources'
import { quotePrices } from '../lib/optionsChainQuote'
import { useTerminalResource } from '../lib/terminalStore'
import { UnderlyingContextBar, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { missingCellExplanation, optionChainRecovery, responseMissingExplanation, type ChainEvidenceField } from '../lib/chainCellEvidence'
import { customerReason, customerStateLabel } from '../lib/moduleStateEvidence'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import './options-chain.css'

const viewPublications = ['chain-quotes', 'chain']

export type OptionPair = { id: string; strike: number; venue: string; call?: ChainRecord; put?: ChainRecord }
type ColumnMode = 'CORE' | 'FULL'
type Density = 'COMFORTABLE' | 'COMPACT'
type Filter = 'ALL' | 'PREMIUM' | 'DIRECTIONAL' | 'LEAPS'
type OptionSide = 'call' | 'put'
type ControlId = 'proximity' | 'columns' | 'density' | 'contractFamily'

const dash = '—'
const coreCall = ['delta', 'iv', 'quote', 'oi', 'volume'] as const
const corePut = ['volume', 'oi', 'quote', 'iv', 'delta'] as const
const fullCall = ['charm', 'vanna', 'vega', 'theo', 'gamma', 'theta', 'delta', 'iv', 'quote', 'last', 'oi', 'volume'] as const
const fullPut = ['volume', 'oi', 'last', 'quote', 'iv', 'delta', 'theta', 'gamma', 'theo', 'vega', 'vanna', 'charm'] as const
type Column = typeof fullCall[number]

export function numeric(record: ChainRecord | undefined, ...keys: string[]) {
  if (!record) return Number.NaN
  for (const key of keys) {
    const raw = record[key]
    if (raw == null || (typeof raw === 'string' && raw.trim() === '')) continue
    const value = Number(raw)
    if (Number.isFinite(value)) return value
  }
  return Number.NaN
}

function midpoint(values: number[]) {
  const usable = values.filter(Number.isFinite).sort((a, b) => a - b)
  return usable.length ? usable[Math.floor(usable.length / 2)] : Number.NaN
}

function optionSide(record: ChainRecord) {
  const value = String(record.option_type ?? '').toUpperCase()
  return value.startsWith('C') ? 'call' : value.startsWith('P') ? 'put' : null
}

function keyPart(value: unknown) {
  return String(value ?? '').trim().toUpperCase()
}

function numericKey(record: ChainRecord, ...keys: string[]) {
  const value = numeric(record, ...keys)
  return Number.isFinite(value) ? String(value) : ''
}

function contractFamilyKey(record: ChainRecord) {
  return [keyPart(record.pricing_basis) || 'SPOT_PREMIUM', keyPart(record.aggregation_contract_terms)].join('|')
}

function contractFamilyLabel(record: ChainRecord) {
  const basis = keyPart(record.pricing_basis) || 'SPOT_PREMIUM'
  if (basis === 'SPOT_PREMIUM') return 'Upfront premium'
  const terms = keyPart(record.aggregation_contract_terms).split('|')
  const label = basis === 'FORWARD_PREMIUM' ? 'Futures-style' : basis.replaceAll('_', ' ')
  const style = terms[2] && terms[2] !== 'FUTURES_STYLE_MARGINED_OPTION' ? ` · ${terms[2].replaceAll('_', ' ')}` : ''
  return `${label}${terms[0] || terms[1] ? ` · ${terms[0] || dash} / ${terms[1] || dash}` : ''}${style}`
}

export function optionFamilyKey(record: ChainRecord, mode: DataMode) {
  const strike = numericKey(record, 'strike')
  if (mode !== 'RAW') return [strike, contractFamilyKey(record)].join('|')
  return [
    keyPart(record.exchange),
    keyPart(record.underlying),
    keyPart(record.expiry),
    strike,
    keyPart(record.quote_currency),
    keyPart(record.settlement_currency),
    numericKey(record, 'contract_multiplier', 'contract_size', 'multiplier'),
    keyPart(record.settlement_type ?? record.settlement_style ?? record.settlement),
    keyPart(record.exercise_type ?? record.exercise_style ?? record.exercise),
  ].join('|')
}

function recordTieBreakIdentity(record: ChainRecord) {
  return [
    keyPart(record.exchange),
    keyPart(record.instrument ?? record.contract_id ?? record.canonical_instrument_id),
    keyPart(record.option_type),
    keyPart(record.settlement_currency),
    keyPart(record.expiry),
    numericKey(record, 'strike'),
  ].join('|')
}

function maxFinite(...values: number[]) {
  const finite = values.filter(Number.isFinite)
  return finite.length ? Math.max(...finite) : Number.NaN
}

export function buildOptionPairs(records: ChainRecord[], expiry: string, mode: DataMode): OptionPair[] {
  const grouped = new Map<string, { strike: number; venue: string; calls: ChainRecord[]; puts: ChainRecord[] }>()
  records.filter((record) => record.expiry === expiry).forEach((record) => {
    const strike = numeric(record, 'strike')
    const side = optionSide(record)
    if (!Number.isFinite(strike) || !side) return
    const venue = mode === 'RAW' ? String(record.exchange ?? 'UNKNOWN').toUpperCase() : 'AGGREGATED'
    const baseId = optionFamilyKey(record, mode)
    const family = grouped.get(baseId) ?? { strike, venue, calls: [], puts: [] }
    if (side === 'call') family.calls.push(record)
    else family.puts.push(record)
    grouped.set(baseId, family)
  })
  return [...grouped.entries()].sort(([left], [right]) => left.localeCompare(right)).flatMap(([baseId, family]) => {
    const calls = family.calls.toSorted((left, right) => recordTieBreakIdentity(left).localeCompare(recordTieBreakIdentity(right)))
    const puts = family.puts.toSorted((left, right) => recordTieBreakIdentity(left).localeCompare(recordTieBreakIdentity(right)))
    const count = Math.max(calls.length, puts.length)
    return Array.from({ length: count }, (_, index) => ({
      id: count === 1 ? baseId : `${baseId}|${index + 1}`,
      strike: family.strike,
      venue: family.venue,
      call: calls[index],
      put: puts[index],
    }))
  })
}

const sortedVenues = (venues: unknown[] | null | undefined) => [...(venues ?? [])].map((venue) => String(venue).trim().toUpperCase()).filter(Boolean).sort()
const sameVenueSet = (left: unknown[] | null | undefined, right: unknown[] | null | undefined) => {
  const a = sortedVenues(left); const b = sortedVenues(right)
  return a.length === b.length && a.every((venue, index) => venue === b[index])
}

export function optionChainSnapshotMatchesScope(snapshot: ChainSnapshot | null | undefined, symbol: string, mode: DataMode, rawVenues: string[]) {
  if (!snapshot || normalizeUnderlying(snapshot.symbol) !== normalizeUnderlying(symbol)) return false
  const scope = String(snapshot.scope ?? snapshot.sync_state ?? snapshot.state ?? '').toUpperCase()
  return mode === 'RAW'
    ? scope.includes('RAW') && (!rawVenues.length || sameVenueSet(snapshot.requested_venues ?? snapshot.meta?.sources?.requested ?? snapshot.venues, rawVenues))
    : scope.includes('AGGREGATED')
}

function expiryLabel(expiry: string) {
  const date = new Date(`${expiry.slice(0, 10)}T12:00:00Z`)
  return Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date).toUpperCase()
    : expiry || dash
}

function settlementTime(expiry: string) {
  // Native YYMMDD aliases are not ISO dates (Date.parse treats them as years).
  if (!/^\d{4}-\d{2}-\d{2}(?:T.*)?$/.test(expiry)) return Number.NaN
  return Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(expiry) ? `${expiry}T08:00:00Z` : expiry)
}

export function unexpiredOptionChainRecords(records: ChainRecord[], now = Date.now()) {
  return records.filter((record) => {
    const native = settlementTime(String(record.source_expiry ?? ''))
    const settlement = Number.isFinite(native) ? native : settlementTime(String(record.expiry ?? ''))
    return Number.isFinite(settlement) ? settlement > now : !(numeric(record, 'dte') <= 0)
  })
}

function daysToExpiry(expiry: string, rows: ChainRecord[], observedAt: string | null | undefined) {
  const observed = midpoint(rows.map((record) => numeric(record, 'dte')))
  if (Number.isFinite(observed)) return Math.max(0, observed)
  const until = settlementTime(expiry) - Date.parse(observedAt ?? '')
  return Number.isFinite(until) ? Math.max(0, until / 86_400_000) : null
}

function dteLabel(value: number | null | undefined) {
  if (!Number.isFinite(value)) return dash
  const dte = Math.max(0, Number(value))
  if (dte < 1) return `${valueLabel(dte, 2)} DTE`
  return `${valueLabel(dte, dte < 10 && !Number.isInteger(dte) ? 1 : 0)} DTE`
}

function valueLabel(value: number, digits = 2) {
  return Number.isFinite(value) ? new Intl.NumberFormat('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value) : dash
}

function columnLabel(column: Column) {
  return ({ charm: 'Charm', vanna: 'Vanna', vega: 'Vega', theo: 'Theo', gamma: 'Gamma', theta: 'Theta', delta: 'Delta', iv: 'IV', quote: 'Bid/Ask', last: 'Last', oi: 'OI', volume: 'Volume' } as const)[column]
}

function cellValue(record: ChainRecord | undefined, column: Column) {
  switch (column) {
    case 'charm': return valueLabel(numeric(record, 'charm'), 4)
    case 'vanna': return valueLabel(numeric(record, 'vanna'), 4)
    case 'vega': return valueLabel(numeric(record, 'vega'), 4)
    case 'theo': return valueLabel(numeric(record, 'theo'), 2)
    case 'gamma': return valueLabel(numeric(record, 'gamma'), 4)
    case 'theta': return valueLabel(numeric(record, 'theta'), 4)
    case 'delta': return valueLabel(numeric(record, 'delta'), 2)
    case 'iv': return Number.isFinite(numeric(record, 'mark_iv', 'iv')) ? `${valueLabel(numeric(record, 'mark_iv', 'iv'), 1)}%` : dash
    case 'quote': return dash
    case 'last': return valueLabel(numeric(record, 'last_usd', 'last_price', 'last'), 2)
    case 'oi': return Number.isFinite(numeric(record, 'open_interest_underlying', 'open_interest')) ? compact(numeric(record, 'open_interest_underlying', 'open_interest')) : dash
    case 'volume': return Number.isFinite(numeric(record, 'volume_underlying', 'volume_24h', 'volume')) ? compact(numeric(record, 'volume_underlying', 'volume_24h', 'volume')) : dash
  }
}

function missingExplanation(snapshot: ChainSnapshot | null | undefined, column: Column) {
  const fields: Partial<Record<Column, ChainEvidenceField>> = {
    delta: 'delta',
    iv: 'iv',
    oi: 'open_interest',
    volume: 'volume',
  }
  const field = fields[column]
  return field ? missingCellExplanation(snapshot, field) : responseMissingExplanation(snapshot, column === 'quote' ? 'Bid / ask quote' : columnLabel(column))
}

function QuoteGauge({ record, snapshot }: { record?: ChainRecord; snapshot?: ChainSnapshot | null }) {
  const { bid, ask } = quotePrices(record)
  const hasBid = Number.isFinite(bid)
  const hasAsk = Number.isFinite(ask)

  if (!hasBid && !hasAsk) {
    const explanation = missingExplanation(snapshot, 'quote')
    return <span className="chain-gauge-unavailable" title={explanation} aria-label={explanation}>{dash}</span>
  }

  return <span className="chain-quote-gauge chain-quote-values" aria-label={`Bid ${hasBid ? valueLabel(bid ?? Number.NaN, 2) : dash} · Ask ${hasAsk ? valueLabel(ask ?? Number.NaN, 2) : dash}`}>
    <b className="chain-gauge-bid">{hasBid ? valueLabel(bid ?? Number.NaN, 2) : dash}</b>
    <i>/</i>
    <b className="chain-gauge-ask">{hasAsk ? valueLabel(ask ?? Number.NaN, 2) : dash}</b>
  </span>
}

function Cell({ record, column, side, snapshot }: { record?: ChainRecord; column: Column; side: OptionSide; snapshot?: ChainSnapshot | null }) {
  const value = column === 'quote' ? null : cellValue(record, column)
  const explanation = value === dash ? missingExplanation(snapshot, column) : undefined
  return <td className={`chain-${side}-cell chain-cell-${column}`}>{column === 'quote' ? <QuoteGauge record={record} snapshot={snapshot} /> : explanation ? <span title={explanation} aria-label={explanation}>{dash}</span> : value}</td>
}

function ChainSelect<T extends string | number>({ label, value, options, open, onOpenChange, onChange }: {
  label: string
  value: T
  options: Array<{ value: T; label: string }>
  open: boolean
  onOpenChange: (open: boolean) => void
  onChange: (value: T) => void
}) {
  const current = options.find((option) => option.value === value) ?? options[0]
  return <div className={`chain-control ${open ? 'is-open' : ''}`}>
    <span>{label}</span>
    <button className="chain-control-trigger" type="button" aria-haspopup="listbox" aria-expanded={open} onClick={() => onOpenChange(!open)}>
      {current.label}<svg aria-hidden="true" viewBox="0 0 12 12"><path d="m3 4.5 3 3 3-3" /></svg>
    </button>
    {open && <div className="chain-control-menu" role="listbox" aria-label={label}>
      {options.map((option) => <button className={option.value === value ? 'is-selected' : ''} type="button" role="option" aria-selected={option.value === value} key={String(option.value)} onClick={() => { onChange(option.value); onOpenChange(false) }}>{option.label}</button>)}
    </div>}
  </div>
}

export function OptionsChainModule({ snapshot, mode, sessionId, rawVenues = [], availableVenues = [], onRawVenuesChange, initialSymbol, catalog, onSymbolChange }: { snapshot: ChainSnapshot; mode: DataMode; sessionId?: string; rawVenues?: string[]; availableVenues?: string[]; onRawVenuesChange?: (venues: string[]) => void; initialSymbol?: string; catalog?: InstrumentCatalog | null; onSymbolChange?: (symbol: string) => void }) {
  const [requestedSymbol, setRequestedSymbol] = useState(() => normalizeUnderlying(initialSymbol || snapshot.symbol) || 'BTC')
  const lastInitialSymbol = useRef(initialSymbol)
  const [expiry, setExpiry] = useUiState('expiry', '')
  const [proximity, setProximity] = useUiState('proximity', 25)
  const [priceTarget, setPriceTarget] = useUiState('priceTarget', '')
  const [columns, setColumns] = useUiState<ColumnMode>('columns', 'FULL')
  const [density, setDensity] = useUiState<Density>('density', 'COMFORTABLE')
  const [filter, setFilter] = useUiState<Filter>('filter', 'ALL')
  const [contractFamily, setContractFamily] = useUiState('contractFamily', '')
  const [showAllExpiries, setShowAllExpiries] = useUiState('showAllExpiries', false)
  const [openControl, setOpenControl] = useState<ControlId | null>(null)
  const tableRef = useRef<HTMLDivElement>(null)
  const selectSymbol = (value: string) => {
    const next = normalizeUnderlying(value) || 'BTC'
    if (next !== requestedSymbol) {
      setRequestedSymbol(next)
      onSymbolChange?.(next)
    }
  }
  useEffect(() => {
    if (initialSymbol === lastInitialSymbol.current) return
    lastInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol)
    if (next) setRequestedSymbol(next)
  }, [initialSymbol])
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const chainDescriptor = useMemo(() => optionChainQuotesResource(mode, sessionId ?? 'missing-session', rawVenues, requestedSymbol), [mode, requestedSymbol, rawVenues, sessionId])
  const chainResource = useTerminalResource(chainDescriptor, { enabled: Boolean(sessionId) })
  const seedSnapshot = optionChainSnapshotMatchesScope(snapshot, requestedSymbol, mode, selectedRawVenues) ? snapshot : null
  const resourceSnapshot = optionChainSnapshotMatchesScope(chainResource.value, requestedSymbol, mode, selectedRawVenues) ? chainResource.value : null
  const activeSnapshot = resourceSnapshot ?? seedSnapshot
  const loading = Boolean(sessionId) && chainResource.loading && !activeSnapshot
  const refreshing = Boolean(sessionId) && chainResource.refreshing && Boolean(activeSnapshot)
  const error = chainResource.error ? String(chainResource.error) : null
  const retryChain = useCallback(() => {
    if (!sessionId) return
    void chainResource.refresh().catch(() => undefined)
  }, [chainResource.refresh, sessionId])
  useMarketUpdateRefresh(retryChain, 5_000, undefined, 30_000, viewPublications)
  useChangeEffect(() => { setExpiry('') }, [requestedSymbol, mode])
  const records = useMemo(() => activeSnapshot && normalizeUnderlying(activeSnapshot.symbol) === requestedSymbol
    ? unexpiredOptionChainRecords(activeSnapshot.records) : [], [activeSnapshot, requestedSymbol])
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [snapshot.symbol, activeSnapshot?.symbol ?? '', ...(activeSnapshot?.records ?? []).map((record) => String(record.underlying ?? ''))]), [activeSnapshot?.records, activeSnapshot?.symbol, catalog, snapshot.symbol])
  const expiries = useMemo(() => [...new Set(records.map((record) => String(record.expiry ?? '')).filter(Boolean))].sort(), [records])

  useEffect(() => {
    if (!activeSnapshot) return
    if (!expiry || !expiries.includes(expiry)) {
      setExpiry(validUiExpiry(expiry, expiries, expiries[0] ?? ''))
    }
  }, [activeSnapshot, expiry, expiries])

  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpenControl(null) }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [])

  const spot = useMemo(() => midpoint(records.map((record) => numeric(record, 'underlying_price')).filter((value) => value > 0)), [records])
  const target = Number(priceTarget) > 0 ? Number(priceTarget) : spot
  const pairs = useMemo(() => buildOptionPairs(records, expiry, mode), [records, expiry, mode])
  const contractFamilies = useMemo(() => {
    if (mode === 'RAW') return []
    const families = new Map<string, string>()
    for (const pair of pairs) {
      const record = pair.call ?? pair.put
      if (record) families.set(contractFamilyKey(record), contractFamilyLabel(record))
    }
    return [...families].sort(([left], [right]) => Number(right === 'SPOT_PREMIUM|') - Number(left === 'SPOT_PREMIUM|') || left.localeCompare(right))
      .map(([value, label]) => ({ value, label }))
  }, [mode, pairs])
  const selectedContractFamily = contractFamilies.find(({ value }) => value === contractFamily)?.value ?? contractFamilies[0]?.value ?? ''
  const expiryMeta = useMemo(() => new Map(expiries.map((date) => {
    const scoped = records.filter((record) => record.expiry === date && (mode === 'RAW' || contractFamilyKey(record) === selectedContractFamily))
    const dte = daysToExpiry(date, scoped, activeSnapshot?.updated_at)
    const iv = midpoint(scoped.map((record) => numeric(record, 'mark_iv', 'iv')).filter((value) => value > 0))
    const expectedMove = Number.isFinite(spot) && Number.isFinite(iv) && dte != null ? spot * (iv / 100) * Math.sqrt(Math.max(dte, 1 / 24) / 365) : Number.NaN
    return [date, { dte, iv, expectedMove }]
  })), [activeSnapshot?.updated_at, expiries, mode, records, selectedContractFamily, spot])

  const visibleRows = useMemo(() => {
    const scopedPairs = mode === 'RAW' ? pairs : pairs.filter((pair) => {
      const record = pair.call ?? pair.put
      return record && contractFamilyKey(record) === selectedContractFamily
    })
    const nearest = [...new Set(scopedPairs.map((pair) => pair.strike))]
      .sort((a, b) => Math.abs(a - target) - Math.abs(b - target))
      .slice(0, proximity)
    const allowed = new Set(nearest)
    let result = scopedPairs.filter((pair) => allowed.has(pair.strike))
    const ivMedian = midpoint(result.flatMap((pair) => [numeric(pair.call, 'mark_iv', 'iv'), numeric(pair.put, 'mark_iv', 'iv')]))
    if (filter === 'PREMIUM' && Number.isFinite(ivMedian)) result = result.filter((pair) => maxFinite(numeric(pair.call, 'mark_iv', 'iv'), numeric(pair.put, 'mark_iv', 'iv')) >= ivMedian)
    if (filter === 'DIRECTIONAL') result = result.filter((pair) => maxFinite(Math.abs(numeric(pair.call, 'delta')), Math.abs(numeric(pair.put, 'delta'))) >= .4)
    if (filter === 'LEAPS' && (expiryMeta.get(expiry)?.dte ?? 0) < 180) result = []
    return result.sort((a, b) => a.strike - b.strike)
  }, [expiry, expiryMeta, filter, mode, pairs, proximity, selectedContractFamily, target])

  useTableReadingAnchor(tableRef, visibleRows, JSON.stringify([requestedSymbol, mode, expiry, selectedContractFamily, proximity, priceTarget, columns, density, filter]))
  const callColumns = columns === 'CORE' ? coreCall : fullCall
  const putColumns = columns === 'CORE' ? corePut : fullPut
  const visibleExpiries = showAllExpiries ? expiries : expiries.slice(0, 7)
  const visibleStrikeCount = new Set(visibleRows.map((pair) => pair.strike)).size
  const atmStrike = visibleRows.reduce<number | null>((best, row) => best == null || Math.abs(row.strike - target) < Math.abs(best - target) ? row.strike : best, null)
  const chainState = optionChainRecovery(activeSnapshot, loading, requestedSymbol, error)
  const contextState = loading ? `UPDATING ${requestedSymbol}` : refreshing ? `UPDATING ${requestedSymbol} · ${mode}` : `${mode} · ${customerStateLabel(activeSnapshot?.sync_state ?? activeSnapshot?.state ?? 'NO_DATA')}`
  const rawSourceSelector = mode === 'RAW' && <div className="chain-source-bar" role="group" aria-label="Option Chain raw sources"><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills">{availableVenues.map((venue) => {
    const selected = selectedRawVenues.includes(venue)
    return <button type="button" key={venue} className={selected ? 'selected' : ''} aria-pressed={selected} onClick={() => {
      if (!onRawVenuesChange) return
      const next = selected ? selectedRawVenues.filter((item) => item !== venue) : [...selectedRawVenues, venue]
      onRawVenuesChange(next.length === availableVenues.length ? [] : next.length ? next : [venue])
    }}>{venueLabel(venue)}</button>
  })}</div></div>

  if (!records.length) return <main className="chain-workbench"><ResourceWaitNotice waiting={chainResource.waitExceeded} /><header className="chain-heading"><div><h1>{requestedSymbol} — Options Chain</h1><p>{chainState.heading}</p></div></header><UnderlyingContextBar value={requestedSymbol} options={underlyings} onChange={selectSymbol} ariaLabel="Options chain underlying" className="chain-underlying-bar">{rawSourceSelector}<span className="chain-context-state">{contextState}</span></UnderlyingContextBar><section className="chain-empty" aria-live="polite"><h1>{chainState.heading}</h1><p title={chainState.body}>{chainState.body}</p><button type="button" onClick={retryChain} disabled={loading}>{loading ? 'Loading…' : chainState.action}</button></section></main>

  return <main className={`chain-workbench ${density === 'COMPACT' ? 'is-compact' : ''}`}>
    <header className="chain-heading">
      <div><h1>{requestedSymbol} — Options Chain</h1><p>Observed public option quotes and open interest. Missing fields remain unavailable.</p>{error && <small className="chain-inline-error" aria-live="polite">{customerReason(error)}<button type="button" onClick={retryChain} disabled={loading}>{loading ? 'Loading…' : 'Retry'}</button></small>}</div>
      <div className="chain-heading-tools"><dl><div><dt>SPOT</dt><dd>{Number.isFinite(spot) ? `$${money(spot)}` : dash}</dd></div><div><dt>CONTRACTS</dt><dd>{records.length.toLocaleString('en-US')}</dd></div><div><dt>EXPIRIES</dt><dd>{expiries.length}</dd></div></dl></div>
    </header>
    <UnderlyingContextBar value={requestedSymbol} options={underlyings} onChange={selectSymbol} ariaLabel="Options chain underlying" className="chain-underlying-bar">{rawSourceSelector}<span className="chain-context-state">{contextState}</span></UnderlyingContextBar>
    <section className="chain-layout">
      <aside className="chain-expiry-rail">
        <header><span>EXPIRY</span><small>{expiries.length} LISTED</small></header>
        <div className="chain-expiry-list">{visibleExpiries.map((date) => {
          const meta = expiryMeta.get(date)
          return <button type="button" key={date} className={date === expiry ? 'is-selected' : ''} onClick={() => setExpiry(date)}><b>{expiryLabel(date)}</b><span>{dteLabel(meta?.dte)} {Number.isFinite(meta?.expectedMove) ? `· ±$${compact(meta!.expectedMove)}` : ''}</span></button>
        })}</div>
        {expiries.length > 7 && <button type="button" className="chain-more-expiries" onClick={() => setShowAllExpiries((current) => !current)}>{showAllExpiries ? 'SHOW LESS' : `SHOW ${expiries.length - 7} MORE`}</button>}
        <footer><span>IV EXPECTED MOVE</span><b>{Number.isFinite(expiryMeta.get(expiry)?.expectedMove) ? `$${compact(expiryMeta.get(expiry)!.expectedMove)}` : dash}</b></footer>
      </aside>
      <section className="chain-matrix">
        <div className="chain-controls">
          {contractFamilies.length > 1 && <ChainSelect label="CONTRACT TYPE" value={selectedContractFamily} options={contractFamilies} open={openControl === 'contractFamily'} onOpenChange={(open) => setOpenControl(open ? 'contractFamily' : null)} onChange={setContractFamily} />}
          <ChainSelect label="STRIKE PROXIMITY" value={proximity} options={[{ value: 10, label: '10 nearest' }, { value: 25, label: '25 nearest' }, { value: 50, label: '50 nearest' }]} open={openControl === 'proximity'} onOpenChange={(open) => setOpenControl(open ? 'proximity' : null)} onChange={setProximity} />
          <label className="chain-control chain-control-target"><span>PRICE TARGET</span><input value={priceTarget} inputMode="decimal" placeholder={Number.isFinite(spot) ? money(spot) : dash} onFocus={() => setOpenControl(null)} onChange={(event) => setPriceTarget(event.target.value)} aria-label="Price target" /></label>
          <ChainSelect label="COLUMNS" value={columns} options={[{ value: 'FULL', label: 'Full detail' }, { value: 'CORE', label: 'Core market' }]} open={openControl === 'columns'} onOpenChange={(open) => setOpenControl(open ? 'columns' : null)} onChange={setColumns} />
          <ChainSelect label="DENSITY" value={density} options={[{ value: 'COMFORTABLE', label: 'Comfortable' }, { value: 'COMPACT', label: 'Compact' }]} open={openControl === 'density'} onOpenChange={(open) => setOpenControl(open ? 'density' : null)} onChange={setDensity} />
        </div>
        <nav className="chain-filter-row" aria-label="Option chain filters"><span>FILTER</span>{([['ALL', 'All contracts'], ['PREMIUM', 'Sell premium'], ['DIRECTIONAL', 'Directional'], ['LEAPS', 'LEAPs']] as const).map(([id, label]) => <button type="button" key={id} className={filter === id ? 'is-active' : ''} onClick={() => setFilter(id)}>{label}</button>)}</nav>
        <div ref={tableRef} className="chain-table-scroll" data-ui-scroll-key="chain-table"><table>
          <colgroup>{callColumns.map((column) => <col key={`call-col-${column}`} className={`chain-col-${column}`} />)}<col className="chain-col-strike" />{putColumns.map((column) => <col key={`put-col-${column}`} className={`chain-col-${column}`} />)}</colgroup>
          <thead><tr className="chain-side-head"><th colSpan={callColumns.length}>CALLS</th><th className="chain-strike-head">STRIKE</th><th colSpan={putColumns.length}>PUTS</th></tr><tr>{callColumns.map((column) => <th key={`call-${column}`} title={column === 'quote' ? 'Bid / Ask price' : undefined}>{columnLabel(column)}</th>)}<th className="chain-strike-head">USD</th>{putColumns.map((column) => <th key={`put-${column}`} title={column === 'quote' ? 'Bid / Ask price' : undefined}>{columnLabel(column)}</th>)}</tr></thead>
          <tbody>{visibleRows.map((pair) => <tr key={pair.id} data-ui-row-key={pair.id} className={pair.strike === atmStrike ? 'is-atm' : ''}>{callColumns.map((column) => <Cell key={`call-${column}`} record={pair.call} column={column} side="call" snapshot={activeSnapshot} />)}<th scope="row" className="chain-strike"><b>{money(pair.strike)}</b>{pair.strike === atmStrike && <em>ATM</em>}{mode === 'RAW' && <small>{venueLabel(pair.venue)}</small>}</th>{putColumns.map((column) => <Cell key={`put-${column}`} record={pair.put} column={column} side="put" snapshot={activeSnapshot} />)}</tr>)}{!visibleRows.length && <tr><td className="chain-no-results" colSpan={callColumns.length + putColumns.length + 1}>No contracts match the current expiry and filter.</td></tr>}</tbody>
        </table></div>
        <footer className="chain-status"><span>DISPLAYING <b>{visibleRows.length}</b> ROWS · <b>{visibleStrikeCount}</b> STRIKES</span><span>EXPIRY <b>{expiryLabel(expiry)}</b></span><span>{contextState}</span></footer>
      </section>
    </section>
  </main>
}
