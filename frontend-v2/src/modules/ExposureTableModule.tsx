import { useUiState, validUiExpiry } from '../lib/uiSession'
import { venueLabel, venueLabels } from '../lib/venueLabel'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { type DataMode, type ExposureGreek, type ExposureTableCell, type ExposureTableSnapshot, type InstrumentCatalog } from '../lib/api'
import { UnderlyingSelect, normalizeUnderlying, underlyingsFromCatalog } from '../components/UnderlyingSelect'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { exposureTableResource } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import { compact, money, terminalTime } from '../lib/format'
import { evidenceState, exposureRecovery, responseMissingExplanation } from '../lib/chainCellEvidence'
import { customerStateLabel } from '../lib/moduleStateEvidence'
import { finiteNumber } from '../lib/numeric'
import './exposure-table.css'

type ExposureTableProps = { mode: DataMode; sessionId: string; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; catalog?: InstrumentCatalog | null; initialSymbol?: string; onSymbolChange?: (symbol: string) => void }
type SelectOption = { value: string; label: string }
type OpenControl = 'expiry' | 'dte' | 'rows' | null

const greekLabels: Record<ExposureGreek, string> = { gamma: 'Gamma', delta: 'Delta', vanna: 'Vanna', charm: 'Charm' }
const greekUnits: Record<ExposureGreek, string> = { gamma: 'USD per 1% spot move', delta: 'USD delta notional', vanna: 'Modeled exposure proxy', charm: 'Modeled exposure proxy' }
const dteOptions: SelectOption[] = [{ value: '7', label: '7 days' }, { value: '30', label: '30 days' }, { value: '60', label: '60 days' }, { value: '90', label: '90 days' }, { value: '180', label: '180 days' }, { value: '365', label: '365 days' }, { value: '3650', label: 'All expiries' }]
const rowOptions: SelectOption[] = [{ value: '25', label: '25 nearest' }, { value: '50', label: '50 nearest' }, { value: '80', label: '80 nearest' }, { value: '120', label: '120 nearest' }, { value: 'all', label: 'All strikes' }]
const numeric = finiteNumber
const formatStrike = (value: number | null | undefined) => { const next = numeric(value); return next == null ? '—' : next.toLocaleString('en-US', { maximumFractionDigits: 0 }) }
export const formatExpiry = (value: string) => {
  const date = new Date(value)
  return Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date).toUpperCase() : '—'
}
const signedCompact = (value: number | null | undefined) => compact(value)
const formatDte = (value: unknown) => { const next = numeric(value); return next == null ? '—' : next.toFixed(0) }
const formatContracts = (value: unknown) => { const next = numeric(value); return next == null ? '—' : next.toLocaleString('en-US') }

function matrixExtent(cells: ExposureTableCell[]) {
  return cells.reduce((extent, cell) => Math.max(extent, Math.abs(numeric(cell.value) ?? 0)), 0)
}

function nearestStrikes(cells: ExposureTableCell[], spot: number | null, limit: number | null) {
  const strikes = [...new Set(cells.map((cell) => numeric(cell.strike)).filter((value): value is number => value != null))]
  if (spot == null || limit == null || limit >= strikes.length) return strikes.sort((a, b) => b - a)
  return strikes.sort((a, b) => Math.abs(a - spot) - Math.abs(b - spot) || b - a).slice(0, limit).sort((a, b) => b - a)
}

function heatClass(value: number | null, extent: number) {
  if (value == null || !Number.isFinite(value)) return 'is-empty'
  if (!extent || value === 0) return 'heat-neutral'
  const level = Math.max(1, Math.min(10, Math.ceil(Math.abs(value) / extent * 10)))
  return `${value > 0 ? 'heat-call' : 'heat-put'}-${level}`
}

export function toggleExposureTableSource(rawVenues: string[], availableVenues: string[], venue: string) {
  const selected = rawVenues.length ? rawVenues : availableVenues
  const next = selected.includes(venue) ? selected.filter((item) => item !== venue) : [...selected, venue]
  return next.length === availableVenues.length ? [] : next.length ? next : [venue]
}

export function exposureTableCoverage(snapshot: ExposureTableSnapshot | null | undefined) {
  const coverage = snapshot?.meta?.exposure_coverage
  const venues = (values: string[] | undefined) => [...new Set((values ?? []).map((venue) => venue.trim().toUpperCase()).filter(Boolean))]
  const connected = coverage ? venues(coverage.connected_venues) : venues(snapshot?.venues)
  const contributors = coverage ? venues(coverage.contributor_venues) : []
  const excludedRows = coverage?.excluded_by_venue ?? {}
  const excluded = connected.filter((venue) => !contributors.includes(venue)).map((venue) => {
    const rows = excludedRows[venue.toLowerCase()] ?? excludedRows[venue] ?? 0
    return `${venueLabel(venue)}: ${rows > 0 ? `${rows} ${rows === 1 ? 'row' : 'rows'} excluded; ` : ''}no eligible contracts with complete public OI, IV, spot and multiplier inputs.`
  })
  return { connected, contributors, excluded }
}

function MatrixSelect({ label, value, options, open, onOpenChange, onChange }: { label: string; value: string; options: SelectOption[]; open: boolean; onOpenChange: (open: boolean) => void; onChange: (value: string) => void }) {
  const current = options.find((option) => option.value === value) ?? options[0]
  const trigger = useRef<HTMLButtonElement>(null)
  const optionButtons = useRef<Array<HTMLButtonElement | null>>([])
  const currentIndex = Math.max(0, options.findIndex((option) => option.value === current.value))
  const focusOption = (index: number) => window.requestAnimationFrame(() => optionButtons.current[(index + options.length) % options.length]?.focus())
  const openAt = (index: number) => { onOpenChange(true); focusOption(index) }
  const close = (returnFocus = false) => { onOpenChange(false); if (returnFocus) window.requestAnimationFrame(() => trigger.current?.focus()) }
  const select = (option: SelectOption) => { onChange(option.value); close(true) }
  return <div className={`exposure-select ${open ? 'is-open' : ''}`}>
    <span>{label}</span>
    <button ref={trigger} type="button" className="exposure-select-trigger" aria-haspopup="listbox" aria-expanded={open} onClick={() => onOpenChange(!open)} onKeyDown={(event) => {
      if (event.key === 'ArrowDown') { event.preventDefault(); openAt(currentIndex + 1) }
      else if (event.key === 'ArrowUp') { event.preventDefault(); openAt(currentIndex - 1) }
      else if (event.key === 'Home') { event.preventDefault(); openAt(0) }
      else if (event.key === 'End') { event.preventDefault(); openAt(options.length - 1) }
      else if (event.key === 'Enter') { event.preventDefault(); if (open) close(); else openAt(currentIndex) }
      else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true) }
    }}>{current.label}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg></button>
    {open && <div className="exposure-select-menu" role="listbox" aria-label={label}>{options.map((option, index) => <button ref={(element) => { optionButtons.current[index] = element }} type="button" role="option" aria-selected={option.value === value} className={option.value === value ? 'is-selected' : ''} key={option.value} onClick={() => select(option)} onKeyDown={(event) => {
      if (event.key === 'ArrowDown') { event.preventDefault(); focusOption(index + 1) }
      else if (event.key === 'ArrowUp') { event.preventDefault(); focusOption(index - 1) }
      else if (event.key === 'Home') { event.preventDefault(); focusOption(0) }
      else if (event.key === 'End') { event.preventDefault(); focusOption(options.length - 1) }
      else if (event.key === 'Enter') { event.preventDefault(); select(option) }
      else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true) }
    }}>{option.label}</button>)}</div>}
  </div>
}

function CellDetail({ cell, greek, updatedAt, snapshot, onClose }: { cell: ExposureTableCell; greek: ExposureGreek; updatedAt: string | null; snapshot: ExposureTableSnapshot | null | undefined; onClose: () => void }) {
  const dte = numeric(cell.dte)
  const contracts = numeric(cell.contracts)
  const value = numeric(cell.value)
  const dteTitle = dte == null ? responseMissingExplanation(snapshot, 'DTE') : `${dte.toFixed(0)} days to expiry`
  const contractTitle = contracts == null ? responseMissingExplanation(snapshot, 'Contracts') : `${contracts.toLocaleString('en-US')} retained contracts`
  const callPutTitle = numeric(cell.call) == null || numeric(cell.put) == null ? responseMissingExplanation(snapshot, 'Call / put exposure') : undefined
  return <aside className="exposure-cell-detail" aria-live="polite">
    <header><div><small>SELECTED EXPOSURE BUCKET</small><h2>{formatStrike(cell.strike)} · {formatExpiry(cell.expiry)}</h2></div><button type="button" aria-label="Close exposure detail" onClick={onClose}>×</button></header>
    <dl>
      <div><dt>GREEK</dt><dd>{greekLabels[greek]}</dd></div>
      <div><dt>UNIT</dt><dd>{greekUnits[greek]}</dd></div>
      <div><dt>NET EXPOSURE</dt><dd className={value == null ? 'is-missing' : value < 0 ? 'is-put' : 'is-call'} title={value == null ? responseMissingExplanation(snapshot, greekLabels[greek]) : undefined}>{signedCompact(cell.value)}</dd></div>
      <div><dt>CALL / PUT</dt><dd title={callPutTitle}>{signedCompact(cell.call)} / {signedCompact(cell.put)}</dd></div>
      <div><dt>DTE</dt><dd title={dteTitle}>{dte == null ? '—' : `${dte.toFixed(0)} DAYS`}</dd></div>
      <div><dt>CONTRACTS</dt><dd title={contractTitle}>{formatContracts(cell.contracts)}</dd></div>
      <div><dt>VENUES</dt><dd>{venueLabels(cell.venues) || 'UNKNOWN'}</dd></div>
    </dl>
    <footer>SNAPSHOT · {updatedAt ? terminalTime(updatedAt) : 'AWAITING DATA'} LOCAL</footer>
  </aside>
}

export function ExposureTableModule({ mode, sessionId, rawVenues, availableVenues, onRawVenuesChange, catalog, initialSymbol, onSymbolChange }: ExposureTableProps) {
  const [symbol, setSymbol] = useState(() => normalizeUnderlying(initialSymbol ?? '') || 'BTC')
  const appliedInitialSymbol = useRef(initialSymbol)
  const [greek, setGreek] = useUiState<ExposureGreek>('greek', 'gamma')
  const [expiry, setExpiry] = useUiState('expiry', '')
  const [dteMin, setDteMin] = useUiState('dteMin', 0)
  const [dteMax, setDteMax] = useUiState('dteMax', '3650')
  const [rows, setRows] = useUiState('rows', '80')
  const [selected, setSelected] = useState<ExposureTableCell | null>(null)
  const [openControl, setOpenControl] = useState<OpenControl>(null)
  const viewportRef = useRef<HTMLDivElement>(null)
  const [matrixWidth, setMatrixWidth] = useState(1024)
  const [expiryPage, setExpiryPage] = useState(0)
  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return
    const observer = new ResizeObserver(([entry]) => setMatrixWidth(entry.contentRect.width))
    observer.observe(viewport)
    return () => observer.disconnect()
  }, [])
  const selectedTrigger = useRef<HTMLButtonElement | null>(null)
  const underlyings = useMemo(() => underlyingsFromCatalog(catalog, [symbol]), [catalog, symbol])
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const descriptor = useMemo(() => exposureTableResource(mode, sessionId, rawVenues, symbol, { greek, expiry, dteMin, dteMax: Number(dteMax) }), [dteMax, dteMin, expiry, greek, mode, rawVenues, sessionId, symbol])
  const resource = useTerminalResource(descriptor, { forceOnMount: true })
  const snapshot = resource.value
  const loading = resource.loading
  const refreshing = resource.refreshing
  const error = resource.error
  const refresh = useCallback(() => { void resource.refresh().catch(() => undefined) }, [resource.refresh])

  useMarketUpdateRefresh(refresh, 1_000, undefined, 15_000)
  useEffect(() => { window.scrollTo(0, 0) }, [])
  useEffect(() => {
    if (initialSymbol === appliedInitialSymbol.current) return
    appliedInitialSymbol.current = initialSymbol
    const next = normalizeUnderlying(initialSymbol ?? '')
    if (next && next !== symbol) { setSymbol(next); setExpiry(''); setSelected(null); setOpenControl(null) }
  }, [initialSymbol, symbol])
  useEffect(() => {
    const close = (event: PointerEvent) => { if (!(event.target instanceof Element) || !event.target.closest('.exposure-select')) setOpenControl(null) }
    const closeDetail = (event: KeyboardEvent) => { if (event.key === 'Escape' && selected) { setSelected(null); window.requestAnimationFrame(() => selectedTrigger.current?.focus()) } }
    window.addEventListener('pointerdown', close)
    window.addEventListener('keydown', closeDetail)
    return () => { window.removeEventListener('pointerdown', close); window.removeEventListener('keydown', closeDetail) }
  }, [selected])

  const cells = snapshot?.cells ?? []
  const expiries = useMemo(() => [...new Set(cells.map((cell) => cell.expiry).filter(Boolean))].sort(), [cells])
  const expiryPageSize = Math.max(1, Math.floor((matrixWidth - 122) / 100))
  const lastExpiryPage = Math.max(0, Math.ceil(expiries.length / expiryPageSize) - 1)
  const currentExpiryPage = Math.min(expiryPage, lastExpiryPage)
  const firstExpiry = currentExpiryPage * expiryPageSize
  const visibleExpiries = expiries.slice(firstExpiry, firstExpiry + expiryPageSize)
  const spot = numeric(snapshot?.spot)
  const strikeLimit = rows === 'all' ? null : Number(rows)
  const strikes = useMemo(() => nearestStrikes(cells, spot, strikeLimit), [cells, spot, strikeLimit])
  const visibleCells = useMemo(() => {
    const visibleStrikes = new Set(strikes)
    return cells.filter((cell) => visibleStrikes.has(cell.strike))
  }, [cells, strikes])
  const lookup = useMemo(() => new Map(cells.map((cell) => [`${cell.strike}|${cell.expiry}`, cell])), [cells])
  const extent = useMemo(() => matrixExtent(visibleCells), [visibleCells])
  const spotStrike = useMemo(() => spot == null || !strikes.length ? null : strikes.reduce((nearest, strike) => Math.abs(strike - spot) < Math.abs(nearest - spot) ? strike : nearest), [spot, strikes])
  const minimum = useMemo(() => visibleCells.filter((cell) => numeric(cell.value) != null).reduce<ExposureTableCell | null>((result, cell) => result == null || (numeric(cell.value) ?? Infinity) < (numeric(result.value) ?? Infinity) ? cell : result, null), [visibleCells])
  const maximum = useMemo(() => visibleCells.filter((cell) => numeric(cell.value) != null).reduce<ExposureTableCell | null>((result, cell) => result == null || (numeric(cell.value) ?? -Infinity) > (numeric(result.value) ?? -Infinity) ? cell : result, null), [visibleCells])
  const expiryOptions: SelectOption[] = [{ value: '', label: 'All expiries' }, ...(snapshot?.available_expiries ?? expiries).map((value) => ({ value, label: formatExpiry(value) }))]
  if (expiry && !expiryOptions.some(option => option.value === expiry)) expiryOptions.push({ value: expiry, label: formatExpiry(expiry) })
  useEffect(() => { const choices = snapshot?.available_expiries ?? expiries; if (choices.length) { const next = validUiExpiry(expiry, choices, ''); if (next !== expiry) setExpiry(next) } }, [snapshot?.available_expiries, expiry, expiries])
  const recovery = exposureRecovery(snapshot, loading, symbol, error)
  const stateLabel = evidenceState(snapshot, loading)
  const showStatePanel = !cells.length && (loading || Boolean(error) || ['ERROR', 'NO_DATA', 'STALE', 'NOT_SUPPORTED'].includes(stateLabel))
  const coverage = exposureTableCoverage(snapshot)
  const usableCells = snapshot?.coverage?.usable_cells ?? cells.filter((cell) => numeric(cell.value) != null).length
  const discoveredCells = snapshot?.coverage?.discovered_cells ?? cells.length
  const coverageText = `${coverage.contributors.length}/${coverage.connected.length} SOURCES CONTRIBUTING · ${usableCells}/${discoveredCells} EXPOSURE VALUES AVAILABLE`
  const displayedUpdate = snapshot?.meta?.generated_at ?? snapshot?.published_at ?? snapshot?.updated_at

  const scrollToStrike = (strike: number | null) => {
    if (strike == null) return
    const viewport = viewportRef.current
    const row = viewport?.querySelector<HTMLElement>(`tr[data-strike="${strike}"]`)
    if (viewport && row) row.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' })
  }
  const scrollHorizontally = (direction: -1 | 1) => setExpiryPage(Math.max(0, Math.min(lastExpiryPage, currentExpiryPage + direction)))
  const selectSummaryCell = (cell: ExposureTableCell | null, trigger?: HTMLButtonElement) => { selectedTrigger.current = trigger ?? null; setSelected(cell); if (cell) setExpiryPage(Math.max(0, Math.floor(expiries.indexOf(cell.expiry) / expiryPageSize))); scrollToStrike(cell?.strike ?? null) }
  const closeCellDetail = () => { setSelected(null); window.requestAnimationFrame(() => selectedTrigger.current?.focus()) }
  const selectSymbol = (next: string) => {
    const normalized = normalizeUnderlying(next)
    if (!normalized || normalized === symbol) return
    setSymbol(normalized)
    onSymbolChange?.(normalized)
    setExpiry('')
    setSelected(null)
    setOpenControl(null)
  }
  const toggleVenue = useCallback((venue: string) => {
    onRawVenuesChange(toggleExposureTableSource(rawVenues, availableVenues, venue))
  }, [availableVenues, onRawVenuesChange, rawVenues])

  return <main className="exposure-table-page">
    <header className="exposure-heading"><div><h1>Net {greekLabels[greek]} Heat Map · {symbol}</h1><p>Estimated {greekLabels[greek]} exposure ({greekUnits[greek]}) by strike and expiry. Unavailable values remain clearly identified.</p></div><span aria-live="polite" title={snapshot?.updated_at ? `Market data observed ${terminalTime(snapshot.updated_at)}` : undefined}>{mode === 'RAW' ? 'RAW SOURCES' : 'AGGREGATED SOURCES'} · {refreshing ? 'UPDATING' : customerStateLabel(stateLabel)} · {displayedUpdate ? `UPDATED ${terminalTime(displayedUpdate)}` : 'WAITING FOR DATA'}</span></header>
    <section className="exposure-summary"><div className="exposure-summary-strip"><UnderlyingSelect value={symbol} options={underlyings} onChange={selectSymbol} label="TICKER" /><b className="exposure-summary-title">{greekLabels[greek].toUpperCase()} MATRIX</b><button type="button" className="exposure-summary-action" onClick={() => scrollToStrike(spotStrike)} title={spot == null ? responseMissingExplanation(snapshot, 'Spot') : 'Jump to nearest spot strike'}>SPOT <strong>{spot == null ? '—' : money(spot)}</strong></button><button type="button" className="exposure-summary-action is-put" onClick={(event) => selectSummaryCell(minimum, event.currentTarget)} title={minimum == null ? responseMissingExplanation(snapshot, 'Minimum exposure') : 'Select minimum retained exposure cell'}>MIN <strong>{signedCompact(minimum?.value ?? null)}</strong></button><button type="button" className="exposure-summary-action is-call" onClick={(event) => selectSummaryCell(maximum, event.currentTarget)} title={maximum == null ? responseMissingExplanation(snapshot, 'Maximum exposure') : 'Select maximum retained exposure cell'}>MAX <strong>{signedCompact(maximum?.value ?? null)}</strong></button></div><span title={coverageText}>{coverageText}</span></section>
    <section className="exposure-toolbar" aria-label="Exposure table controls">
      <div className="exposure-greek-tabs" role="tablist" aria-label="Exposure Greek">{(Object.entries(greekLabels) as Array<[ExposureGreek, string]>).map(([value, label]) => <button key={value} type="button" role="tab" aria-selected={greek === value} className={greek === value ? 'is-active' : ''} onClick={() => { setGreek(value); setSelected(null) }}>{label}</button>)}</div>
      <MatrixSelect label="EXPIRY" value={expiry} options={expiryOptions} open={openControl === 'expiry'} onOpenChange={(open) => setOpenControl(open ? 'expiry' : null)} onChange={(value) => { setExpiry(value); setSelected(null) }} />
      <label className="exposure-number"><span>DTE FROM</span><input type="number" min="0" max={Number(dteMax)} value={dteMin} onChange={(event) => setDteMin(Math.max(0, Math.min(Number(dteMax), Number(event.target.value) || 0)))} /></label>
      <MatrixSelect label="DTE TO" value={dteMax} options={dteOptions} open={openControl === 'dte'} onOpenChange={(open) => setOpenControl(open ? 'dte' : null)} onChange={(value) => { setDteMax(value); setDteMin((current) => Math.min(current, Number(value))) }} />
      <MatrixSelect label="STRIKES" value={rows} options={rowOptions} open={openControl === 'rows'} onOpenChange={(open) => setOpenControl(open ? 'rows' : null)} onChange={setRows} />
      {mode === 'RAW' && <div className="exposure-raw-sources"><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills" role="group" aria-label="Exposure table raw sources">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></div>}
      <div className="exposure-navigation" aria-label="Matrix navigation"><button type="button" disabled={currentExpiryPage === 0} onClick={() => scrollHorizontally(-1)} aria-label="Earlier expiries">‹</button><button type="button" onClick={() => scrollToStrike(spotStrike)}>JUMP TO ATM</button><button type="button" disabled={currentExpiryPage === lastExpiryPage} onClick={() => scrollHorizontally(1)} aria-label="Later expiries">›</button></div>
      <button className="exposure-refresh" type="button" onClick={() => void refresh()} disabled={refreshing}>{refreshing ? 'UPDATING' : 'REFRESH'}</button>
    </section>
    <details className="exposure-source-coverage"><summary>EXPOSURE COVERAGE · {coverage.contributors.length} CONTRIBUTING / {coverage.connected.length} CONNECTED</summary><p><b>Contributing sources:</b> {coverage.contributors.length ? coverage.contributors.map(venueLabel).join(', ') : 'not reported'}</p><p><b>Connected sources:</b> {coverage.connected.length ? coverage.connected.map(venueLabel).join(', ') : 'not reported'}</p>{coverage.excluded.map((reason) => <p key={reason}>{reason}</p>)}</details>
    {showStatePanel && <section className="exposure-state" aria-live="polite"><div><b>{recovery.heading}</b><span>{recovery.body}</span></div><button type="button" onClick={() => void refresh()} disabled={refreshing}>{refreshing ? 'UPDATING' : recovery.action}</button></section>}
    <section className="exposure-heat-legend" aria-label="Exposure intensity legend"><span>NEGATIVE {signedCompact(minimum?.value ?? null)}</span><i className="negative" /><i className="neutral" /><i className="positive" /><span>POSITIVE {signedCompact(maximum?.value ?? null)}</span></section>
    <section className="exposure-table-edge">
      <div className="exposure-matrix-viewport" ref={viewportRef} tabIndex={0} aria-label={`${symbol} ${greekLabels[greek]} exposure matrix`}>
        <table className="exposure-matrix-table"><thead><tr><th className="matrix-strike">STRIKE</th>{visibleExpiries.map((date) => { const dte = numeric(cells.find((cell) => cell.expiry === date)?.dte); return <th key={date}>{formatExpiry(date)}<small title={dte == null ? responseMissingExplanation(snapshot, 'DTE') : `${dte.toFixed(0)} days to expiry`}>{dte == null ? '— DTE' : `${formatDte(dte)} DTE`}</small></th> })}</tr></thead><tbody>{strikes.map((strike) => <tr key={strike} data-strike={strike} className={strike === spotStrike ? 'is-spot' : ''}><th className="matrix-strike">{formatStrike(strike)}{strike === spotStrike && <small title={spot == null ? responseMissingExplanation(snapshot, 'Spot') : 'Nearest retained strike to spot'}>SPOT {spot == null ? '—' : money(spot)}</small>}</th>{visibleExpiries.map((date) => { const cell = lookup.get(`${strike}|${date}`); const value = numeric(cell?.value); const explanation = cell && value == null ? responseMissingExplanation(snapshot, greekLabels[greek]) : !cell ? responseMissingExplanation(snapshot, 'Exposure cell') : undefined; return <td key={date} className={`${heatClass(value, extent)} ${selected === cell ? 'is-selected' : ''}`}>{cell && value != null ? <button type="button" onClick={(event) => selectSummaryCell(cell, event.currentTarget)} aria-label={`${greekLabels[greek]} ${signedCompact(value)} at ${formatStrike(strike)}, ${formatExpiry(date)}`}>{signedCompact(value)}</button> : <span title={explanation} aria-label={explanation}>—</span>}</td> })}</tr>)}</tbody></table>
        {!cells.length && <div className="exposure-table-empty">{loading || refreshing ? `UPDATING ${symbol} EXPOSURE DATA…` : recovery.heading.toUpperCase()}</div>}
      </div>
      <footer className="exposure-scroll-footer"><button type="button" disabled={currentExpiryPage === 0} onClick={() => scrollHorizontally(-1)}>← EARLIER EXPIRIES</button><span aria-live="polite">EXPIRIES {expiries.length ? firstExpiry + 1 : 0}–{firstExpiry + visibleExpiries.length} / {expiries.length}</span><button type="button" disabled={currentExpiryPage === lastExpiryPage} onClick={() => scrollHorizontally(1)}>LATER EXPIRIES →</button></footer>
    </section>
    {selected && <CellDetail cell={selected} greek={greek} updatedAt={snapshot?.updated_at ?? null} snapshot={snapshot} onClose={closeCellDetail} />}
  </main>
}
