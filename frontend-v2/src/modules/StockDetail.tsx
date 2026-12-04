import { useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { TickerLogo } from '../components/TickerLogo'
import { type Candle, type LiveFlowRecord } from '../lib/api'
import { optionMeshSvgWatermark } from '../lib/chartWatermark'
import { candlesResource } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import { useModalOverlay } from '../lib/useModalOverlay'
import './stock-detail.css'

const text = (value: unknown, fallback = '—') => typeof value === 'string' && value.trim() ? value : fallback
const numeric = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : typeof value === 'string' && value.trim() && Number.isFinite(Number(value)) ? Number(value) : null
const cash = (value: unknown) => { const number = numeric(value); if (number == null) return '—'; const absolute = Math.abs(number); if (absolute >= 1_000_000) return `$${(number / 1_000_000).toFixed(2)}M`; if (absolute >= 1_000) return `$${(number / 1_000).toFixed(1)}K`; return `$${number.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` }
const quantity = (value: unknown) => { const number = numeric(value); return number == null ? '—' : number.toLocaleString('en-US', { maximumFractionDigits: 2 }) }
const dateLabel = (value: string) => new Intl.DateTimeFormat(undefined, { day: '2-digit', month: 'short' }).format(new Date(value))

type StockDetailProps = { record: LiveFlowRecord; trades: LiveFlowRecord[]; onClose: () => void }
type FlowOptionType = 'C' | 'P'
type SummaryState = 'KNOWN_EMPTY' | 'KNOWN' | 'PARTIAL' | 'UNAVAILABLE'
type MetricSummary = { value: number | null; measured: number; missing: number; total: number; state: SummaryState; reason: string }
type CandleRange = '1D' | '1W' | '1M' | '3M' | '1Y'
const candleRangeConfig: Record<CandleRange, { interval: string; limit: number }> = {
  '1D': { interval: '5m', limit: 288 },
  '1W': { interval: '1h', limit: 168 },
  '1M': { interval: '1d', limit: 31 },
  '3M': { interval: '1d', limit: 93 },
  '1Y': { interval: '1d', limit: 365 },
}

export function stockTicker(value: unknown) { return text(value, '').toUpperCase() }

export function stockOptionType(row: LiveFlowRecord): FlowOptionType | null {
  const value = text(row.option_type, '').toUpperCase()
  if (value === 'C' || value === 'CALL') return 'C'
  if (value === 'P' || value === 'PUT') return 'P'
  return null
}

export function stockObservedTrades(rows: LiveFlowRecord[], ticker: string) {
  const symbol = stockTicker(ticker)
  return rows.filter((trade) => stockTicker(trade.underlying ?? trade.symbol) === symbol)
}

export function summarizeMetric(rows: LiveFlowRecord[], field: string, label: string): MetricSummary {
  if (!rows.length) return { value: 0, measured: 0, missing: 0, total: 0, state: 'KNOWN_EMPTY', reason: `No ${label} observations are available for this asset.` }
  const measured = rows.map((row) => numeric(row[field])).filter((value): value is number => value != null && (!['size', 'premium_usd'].includes(field) || value >= 0))
  const missing = rows.length - measured.length
  if (!measured.length) return { value: null, measured: 0, missing, total: rows.length, state: 'UNAVAILABLE', reason: `${missing} retained prints are missing ${label}.` }
  return { value: measured.reduce((sum, value) => sum + value, 0), measured: measured.length, missing, total: rows.length, state: missing ? 'PARTIAL' : 'KNOWN', reason: missing ? `${measured.length} of ${rows.length} retained prints include ${label}; ${missing} are unavailable.` : `${rows.length} retained prints include ${label}.` }
}

export function summarizeTypedPremium(rows: LiveFlowRecord[], side: FlowOptionType): MetricSummary {
  if (!rows.length) return { value: 0, measured: 0, missing: 0, total: 0, state: 'KNOWN_EMPTY', reason: 'No option prints are available for this asset.' }
  const matching = rows.filter((row) => stockOptionType(row) === side)
  const unknownType = rows.filter((row) => stockOptionType(row) == null)
  if (!matching.length) {
    if (unknownType.length) return { value: null, measured: 0, missing: unknownType.length, total: unknownType.length, state: 'UNAVAILABLE', reason: `${unknownType.length} retained prints have unknown option type and cannot be assigned to calls or puts.` }
    return { value: 0, measured: 0, missing: 0, total: 0, state: 'KNOWN_EMPTY', reason: `No ${side === 'C' ? 'call' : 'put'} prints are available for this asset.` }
  }
  const summary = summarizeMetric(matching, 'premium_usd', `${side === 'C' ? 'call' : 'put'} premium`)
  if (!unknownType.length) return summary
  return { ...summary, missing: summary.missing + unknownType.length, total: summary.total + unknownType.length, state: summary.measured ? 'PARTIAL' : 'UNAVAILABLE', reason: `${summary.reason} ${unknownType.length} retained prints have unknown option type and are not assigned to either side.` }
}

export function premiumBars(rows: LiveFlowRecord[], limit = 80) {
  const window = rows.slice(0, limit)
  const bars = window.flatMap((trade, index) => {
    const value = numeric(trade.premium_usd)
    return value == null || value < 0 ? [] : [{ trade, value, index }]
  })
  return { bars, missing: window.length - bars.length, total: window.length }
}

export function premiumBarHeight(value: number, maximum: number) {
  if (value <= 0) return 0
  return Math.max(1, Math.abs(value) / Math.max(maximum, 1) * 100)
}

export function validStockCandle(row: Partial<Record<keyof Candle, unknown>>): Candle | null {
  const timestamp = text(row.timestamp, '')
  if (!Number.isFinite(Date.parse(timestamp))) return null
  const open = numeric(row.open), high = numeric(row.high), low = numeric(row.low), close = numeric(row.close), volume = numeric(row.volume)
  if (open == null || high == null || low == null || close == null || volume == null) return null
  if (open <= 0 || high <= 0 || low <= 0 || close <= 0 || volume < 0 || high < low || high < Math.max(open, close) || low > Math.min(open, close)) return null
  return { timestamp, open, high, low, close, volume }
}

export function stockTooltipPlacement(pointX: number, pointY: number, width = 760, height = 246): { left: number; top: number; placement: 'above' | 'below' } {
  const left = Math.min(82, Math.max(18, pointX / width * 100))
  const below = pointY < height * 0.32
  const top = below ? Math.min(88, (pointY + 24) / height * 100) : Math.max(12, (pointY - 10) / height * 100)
  return { left, top, placement: below ? 'below' : 'above' }
}

function summaryLabel(summary: MetricSummary, formatter: (value: unknown) => string) {
  if (summary.value == null) return '—'
  return summary.state === 'PARTIAL' ? `${formatter(summary.value)}*` : formatter(summary.value)
}

function linePath(values: number[], width = 760, height = 246, inset = 14) {
  if (!values.length) return ''
  const min = Math.min(...values), max = Math.max(...values), spread = Math.max(max - min, Math.max(Math.abs(max) * .015, .0001))
  return values.map((value, index) => {
    const x = values.length === 1 ? width / 2 : inset + index / (values.length - 1) * (width - inset * 2)
    const y = height - inset - (value - min) / spread * (height - inset * 2)
    return `${index ? 'L' : 'M'}${x.toFixed(2)} ${y.toFixed(2)}`
  }).join(' ')
}

function SpotChart({ candles, range, loading, refreshing, error, onRefresh, onRangeChange }: { candles: Candle[]; range: CandleRange; loading: boolean; refreshing: boolean; error: string | null; onRefresh: () => void; onRangeChange: (range: CandleRange) => void }) {
  const [hover, setHover] = useState<number | null>(null)
  const closes = candles.map((candle) => candle.close)
  const volumes = candles.map((candle) => candle.volume)
  const maximum = Math.max(...volumes, 1)
  const path = linePath(closes)
  const first = candles[0]?.close
  const last = candles.at(-1)?.close
  const move = first && last ? (last - first) / first * 100 : null
  const minimum = closes.length ? Math.min(...closes) : 0
  const spread = Math.max((closes.length ? Math.max(...closes) : 0) - minimum, Math.max(Math.abs(last ?? 0) * .015, .0001))
  const point = hover == null ? null : candles[hover]
  const pointX = hover == null || candles.length < 2 ? 380 : 14 + hover / (candles.length - 1) * 732
  const pointY = point ? 246 - 14 - (point.close - minimum) / spread * 218 : 0
  const tooltip = point ? stockTooltipPlacement(pointX, pointY) : null
  const emptyCopy = loading ? 'LOADING PUBLIC PRICE DATA…' : error ? 'PUBLIC CANDLE HISTORY UNAVAILABLE' : 'NO PUBLIC PRICE HISTORY AVAILABLE FOR THIS RANGE'
  const statusLabel = error && candles.length ? 'last available range · update failed' : refreshing ? 'updating range' : 'observed range'
  return <section className="stock-surface stock-chart-surface">
    <header><div><h2>Spot chart</h2><p>{last ? <><b>{cash(last)}</b><strong className={move == null ? '' : move >= 0 ? 'positive' : 'negative'}>{move == null ? '—' : `${move >= 0 ? '+' : ''}${move.toFixed(2)}%`}</strong><span>{statusLabel}</span></> : emptyCopy}</p></div><em>{error && candles.length ? 'LAST AVAILABLE · UPDATE FAILED' : refreshing && candles.length ? 'UPDATING RANGE' : 'PUBLIC CANDLES'}</em></header>
    <div className="stock-chart" onMouseLeave={() => setHover(null)}><svg viewBox="0 0 760 246" role="img" aria-label="Public spot price and volume history">
      {path && <image {...optionMeshSvgWatermark(14, 14, 732, 218)} />}
      <path className="stock-grid" d="M0 46H760M0 102H760M0 158H760M0 214H760" />
      {volumes.map((volume, index) => <rect key={`${index}-${volume}`} className="stock-volume" x={14 + index / Math.max(volumes.length, 1) * 732} y={224 - volume / maximum * 50} width={Math.max(2, 692 / Math.max(volumes.length, 1))} height={volume / maximum * 50} />)}
      {path ? <path className="stock-line" d={path} /> : <text className="stock-empty" x="380" y="123" textAnchor="middle">{emptyCopy}</text>}
      {point && <><line className="stock-crosshair" x1={pointX} x2={pointX} y1="14" y2="232"/><circle className="stock-hover-marker" cx={pointX} cy={pointY} r="3.5"/></>}
      {candles.map((candle, index) => { const x = candles.length < 2 ? 380 : 14 + index / (candles.length - 1) * 732; const y = 246 - 14 - (candle.close - minimum) / spread * 218; return <circle key={`hit-${candle.timestamp}`} className="stock-data-point" tabIndex={0} aria-label={`${dateLabel(candle.timestamp)} spot ${cash(candle.close)} volume ${quantity(candle.volume)}`} cx={x} cy={y} r="7" onMouseMove={() => setHover(index)} onFocus={() => setHover(index)} onBlur={() => setHover(null)} /> })}
    </svg>
    {point && tooltip && <span className={`stock-chart-tooltip is-${tooltip.placement}`} role="tooltip" style={{ left: `${tooltip.left}%`, top: `${tooltip.top}%` }}><b>{new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(point.timestamp))}</b><span>Spot {cash(point.close)}</span><span>Volume {quantity(point.volume)}</span></span>}
    <div className="stock-axis"><span>{candles[0] ? dateLabel(candles[0].timestamp) : '—'}</span><span>{candles.at(-1) ? dateLabel(candles.at(-1)!.timestamp) : '—'}</span></div></div>
    <footer>{(['1D', '1W', '1M', '3M', '1Y'] as CandleRange[]).map((item) => <button type="button" key={item} className={range === item ? 'is-active' : ''} aria-pressed={range === item} onClick={() => onRangeChange(item)}>{item}</button>)}<button type="button" className="stock-refresh" disabled={loading || refreshing} aria-label={loading ? 'Loading market history' : refreshing ? 'Updating market history' : 'Refresh market history'} onClick={onRefresh}>{loading ? 'LOADING' : refreshing ? 'UPDATING' : 'REFRESH'}</button></footer>
  </section>
}

export function StockDetail({ record, trades, onClose }: StockDetailProps) {
  const ticker = stockTicker(record.underlying ?? record.symbol)
  const [range, setRange] = useState<CandleRange>('1Y')
  const [premiumHover, setPremiumHover] = useState<number | null>(null)
  const layerRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const config = candleRangeConfig[range]
  const candleDescriptor = useMemo(() => candlesResource(ticker, config.interval, config.limit), [config.interval, config.limit, ticker])
  const candleResource = useTerminalResource(candleDescriptor)
  const observed = useMemo(() => stockObservedTrades(trades, ticker), [ticker, trades])
  const premium = useMemo(() => summarizeMetric(observed, 'premium_usd', 'premium USD'), [observed])
  const calls = useMemo(() => summarizeTypedPremium(observed, 'C'), [observed])
  const puts = useMemo(() => summarizeTypedPremium(observed, 'P'), [observed])
  const printSize = useMemo(() => summarizeMetric(observed, 'size', 'print size'), [observed])
  const premiumSeries = useMemo(() => premiumBars(observed), [observed])
  const premiumMax = Math.max(...premiumSeries.bars.map((item) => Math.abs(item.value)), 1)
  const history = useMemo(() => (candleResource.value?.records ?? []).flatMap((row) => validStockCandle(row) ?? []), [candleResource.value?.records])
  const candleError = candleResource.error

  useModalOverlay({ active: true, rootRef: layerRef, initialFocusRef: closeRef, onDismiss: onClose })

  return createPortal(<div ref={layerRef} className="stock-modal-layer" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <main className="stock-detail" role="dialog" aria-modal="true" aria-label={`${ticker} option-flow context`} onMouseDown={(event) => event.stopPropagation()}>
      <header className="stock-detail-head"><span>{ticker} / OPTION FLOW CONTEXT</span><h1><TickerLogo symbol={ticker} size={22} treatment="market" /><span>{ticker}</span></h1><button ref={closeRef} type="button" aria-label="Close option-flow context" title="Close option-flow context" onClick={onClose}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 3 10 10M13 3 3 13" /></svg></button></header>
      <section className="stock-detail-grid"><article className="stock-surface stock-flow-surface"><header><div><h2>Observed option flow</h2><p>Observed public option prints for {ticker}</p></div><em>{observed.length} PRINTS</em></header><div className="stock-premium"><b title={premium.reason} aria-label={`Total observed premium ${summaryLabel(premium, cash)}. ${premium.reason}`}>{summaryLabel(premium, cash)}</b><span>{premium.state === 'KNOWN_EMPTY' ? 'no option prints available' : premium.state === 'UNAVAILABLE' ? 'premium unavailable' : premium.state === 'PARTIAL' ? 'limited premium data' : 'total observed premium'}</span></div><dl><div><dt>CALL PREMIUM</dt><dd title={calls.reason} aria-label={`Call premium ${summaryLabel(calls, cash)}. ${calls.reason}`}>{summaryLabel(calls, cash)}</dd></div><div><dt>PUT PREMIUM</dt><dd title={puts.reason} aria-label={`Put premium ${summaryLabel(puts, cash)}. ${puts.reason}`}>{summaryLabel(puts, cash)}</dd></div><div><dt>PRINT SIZE</dt><dd title={printSize.reason} aria-label={`Print size ${summaryLabel(printSize, quantity)}. ${printSize.reason}`}>{summaryLabel(printSize, quantity)}</dd></div></dl>
        <div className="stock-premium-bars" aria-label={`Observed premium per retained option print. ${premiumSeries.missing} of ${premiumSeries.total} premiums unavailable.`} onMouseLeave={() => setPremiumHover(null)}>{premiumSeries.bars.length ? premiumSeries.bars.map((item, index) => <i key={`${item.index}-${item.value}`} tabIndex={0} role="img" aria-label={`${stockOptionType(item.trade) ?? 'unknown type'} option premium ${cash(item.value)}`} style={{ height: `${premiumBarHeight(item.value, premiumMax)}%` }} onMouseEnter={() => setPremiumHover(index)} onFocus={() => setPremiumHover(index)} onBlur={() => setPremiumHover(null)} />) : <span>{observed.length ? 'PREMIUMS UNAVAILABLE FOR THESE PRINTS' : 'NO PRINTS AVAILABLE'}</span>}{premiumHover != null && premiumSeries.bars[premiumHover] && <span className="stock-premium-tooltip" role="tooltip" style={{ left: `${Math.min(92, Math.max(8, premiumHover / Math.max(premiumSeries.bars.length - 1, 1) * 100))}%` }}><b>{text(premiumSeries.bars[premiumHover].trade.instrument)}</b><span>{stockOptionType(premiumSeries.bars[premiumHover].trade) ?? 'UNKNOWN TYPE'} · {text(premiumSeries.bars[premiumHover].trade.side).toUpperCase()}</span><span>Premium {cash(premiumSeries.bars[premiumHover].value)}</span></span>}</div>
        <footer>{premiumSeries.missing ? `${premiumSeries.missing} PREMIUM VALUES UNAVAILABLE · ` : ''}OBSERVED PUBLIC OPTION DATA · NO POSITIONING INFERENCE</footer></article><SpotChart candles={history} range={range} loading={candleResource.loading} refreshing={candleResource.refreshing && Boolean(candleResource.value)} error={candleError} onRefresh={() => { void candleResource.refresh().catch(() => undefined) }} onRangeChange={setRange} /></section>{candleError && !history.length && <p className="stock-detail-error">{candleError}</p>}
    </main>
  </div>, document.body)
}
