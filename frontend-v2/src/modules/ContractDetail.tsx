import { venueLabel } from '../lib/venueLabel'
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { TickerLogo } from '../components/TickerLogo'
import { type Candle, type ChainRecord, type DataMode, type LiveFlowRecord, type OptionMetricPoint, type OptionVolumeBucket, type OptionVolumeHistory } from '../lib/api'
import { optionMeshSvgWatermark } from '../lib/chartWatermark'
import { copyText } from '../lib/clipboard'
import { candlesResource, contractLookupContractPrintsResource, liveFlowResource, optionVolumeHistoryResource, volatilityChainResource, type ContractPrintIdentity } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import { customerReason, customerStateLabel } from '../lib/moduleStateEvidence'
import { useModalOverlay } from '../lib/useModalOverlay'
import './contract-detail.css'
import './contract-detail-extra.css'

const text = (value: unknown, fallback = '—') => typeof value === 'string' && value.trim() ? value : fallback
const numeric = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : typeof value === 'string' && value.trim() && Number.isFinite(Number(value)) ? Number(value) : null
const amount = (value: unknown, digits = 2) => { const number = numeric(value); return number == null ? '—' : number.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }) }
const whole = (value: unknown) => { const number = numeric(value); return number == null ? '—' : number.toLocaleString('en-US', { maximumFractionDigits: 0 }) }
const strikeLabel = (value: unknown) => { const number = numeric(value); if (number == null) return '—'; const absolute = Math.abs(number); const digits = absolute >= 1_000 ? 0 : absolute >= 10 ? 2 : 4; return number.toLocaleString('en-US', { minimumFractionDigits: absolute < 10 ? 2 : 0, maximumFractionDigits: digits }).replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1') }
const compact = (value: unknown) => { const number = numeric(value); if (number == null) return '—'; const absolute = Math.abs(number); if (absolute >= 1_000_000_000) return `${(number / 1_000_000_000).toFixed(absolute >= 10_000_000_000 ? 1 : 2)}B`; if (absolute >= 1_000_000) return `${(number / 1_000_000).toFixed(absolute >= 10_000_000 ? 1 : 2)}M`; if (absolute >= 1_000) return `${(number / 1_000).toFixed(absolute >= 10_000 ? 0 : 1)}K`; return whole(number) }
const usd = (value: unknown) => { const number = numeric(value); if (number == null) return '—'; const absolute = Math.abs(number); if (absolute >= 1_000_000) return `$${(number / 1_000_000).toFixed(2)}M`; if (absolute >= 1_000) return `$${(number / 1_000).toFixed(1)}K`; return `$${amount(number)}` }
const dateTime = (value: unknown) => { const date = new Date(text(value, '')); return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(date) }
const sessionDate = (value: unknown) => { const date = new Date(text(value, '')); return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).format(date) }
const sessionKey = (value: unknown) => { const date = new Date(text(value, '')); return Number.isNaN(date.getTime()) ? '' : date.toISOString().slice(0, 10) }
const percent = (numerator: number, denominator: number) => denominator > 0 ? `${(numerator / denominator * 100).toFixed(1)}%` : '—'
const contractName = (row: LiveFlowRecord) => text(row.instrument ?? row.instrument_name)
const sideOf = (row: LiveFlowRecord) => text(row.side, '').toUpperCase()
export type ContractOptionSide = 'C' | 'P'
export type ContractMetricState = 'KNOWN_EMPTY' | 'KNOWN' | 'PARTIAL' | 'UNAVAILABLE'
export type ContractMetricSummary = { value: number | null; state: ContractMetricState; total: number; measured: number; missing: number; reason: string }

export function contractOptionSide(row: Pick<LiveFlowRecord, string>): ContractOptionSide | null {
  const raw = text(row.option_type, '').toUpperCase()
  if (raw === 'C' || raw === 'CALL') return 'C'
  if (raw === 'P' || raw === 'PUT') return 'P'
  return null
}

const finite = (value: unknown) => numeric(value)
const nonNegativeFinite = (value: unknown) => { const number = finite(value); return number != null && number >= 0 ? number : null }
const usdCanonical = (row: LiveFlowRecord, field: 'price_usd' | 'bid_usd' | 'ask_usd' | 'premium_usd') => nonNegativeFinite(row[field])
const rowPrintSize = (row: LiveFlowRecord) => nonNegativeFinite(row.size)
const rowPriceUsd = (row: LiveFlowRecord) => usdCanonical(row, 'price_usd')
const rowPremiumUsd = (row: LiveFlowRecord) => usdCanonical(row, 'premium_usd')
const metricValue = (row: LiveFlowRecord, field: string) => nonNegativeFinite(row[field])

export function summarizeContractMetric(rows: LiveFlowRecord[], field: string, label: string): ContractMetricSummary {
  if (!rows.length) return { value: 0, state: 'KNOWN_EMPTY', total: 0, measured: 0, missing: 0, reason: `No prints are available for ${label}.` }
  let value = 0
  let measured = 0
  for (const row of rows) {
    const number = metricValue(row, field)
    if (number == null) continue
    value += number
    measured += 1
  }
  const missing = rows.length - measured
  if (!measured) return { value: null, state: 'UNAVAILABLE', total: rows.length, measured, missing, reason: `${label} unavailable on retained prints.` }
  if (missing) return { value, state: 'PARTIAL', total: rows.length, measured, missing, reason: `${missing} retained prints missing ${label}.` }
  return { value, state: 'KNOWN', total: rows.length, measured, missing: 0, reason: `${label} measured on all retained prints.` }
}

function knownSummary(value: unknown, label: string): ContractMetricSummary | null {
  const number = nonNegativeFinite(value)
  return number == null ? null : { value: number, state: 'KNOWN', total: 1, measured: 1, missing: 0, reason: `${label} supplied by source snapshot.` }
}

export function summarizeAverageFillUsd(rows: LiveFlowRecord[]): ContractMetricSummary {
  if (!rows.length) return { value: null, state: 'UNAVAILABLE', total: 0, measured: 0, missing: 0, reason: 'No USD prints are available for average fill.' }
  let weighted = 0
  let weight = 0
  let measured = 0
  for (const row of rows) {
    const price = rowPriceUsd(row)
    const size = rowPrintSize(row)
    if (price == null || size == null || size <= 0) continue
    weighted += price * size
    weight += size
    measured += 1
  }
  const missing = rows.length - measured
  if (!measured || weight <= 0) return { value: null, state: 'UNAVAILABLE', total: rows.length, measured, missing: rows.length, reason: 'Average fill USD unavailable: no print has both price_usd and positive size.' }
  const value = weighted / weight
  return { value, state: missing ? 'PARTIAL' : 'KNOWN', total: rows.length, measured, missing, reason: missing ? `${missing} retained prints excluded from VWAP fill because price_usd or size is unavailable.` : 'Average fill USD weighted by observed print size.' }
}

function contractIdentity(row: LiveFlowRecord) {
  const exchange = text(row.exchange, '').toUpperCase()
  const instrument = text(row.contract_id ?? row.instrument ?? row.instrument_name, '')
  if (exchange && instrument) return `${exchange}|${instrument}`
  const underlying = text(row.underlying ?? row.symbol, '').toUpperCase()
  const expiry = text(row.expiry, '')
  const strike = numeric(row.strike)
  const side = contractOptionSide(row)
  return exchange && underlying && expiry && strike != null && side ? [exchange, underlying, expiry, strike, side].join('|') : null
}

export function summarizeLatestOpenInterest(rows: LiveFlowRecord[]): ContractMetricSummary {
  if (!rows.length) return { value: null, state: 'UNAVAILABLE', total: 0, measured: 0, missing: 0, reason: 'No contract observations are available for open interest.' }
  const latest = new Map<string, { row: LiveFlowRecord; time: number }>()
  let missing = 0
  for (const row of rows) {
    const identity = contractIdentity(row)
    const timestamp = new Date(text(row.timestamp, '')).getTime()
    const oi = nonNegativeFinite(row.open_interest_underlying ?? row.open_interest)
    if (!identity || !Number.isFinite(timestamp) || oi == null) { missing += 1; continue }
    const current = latest.get(identity)
    if (!current || timestamp > current.time || (timestamp === current.time && text(row.event_id, '') > text(current.row.event_id, ''))) latest.set(identity, { row, time: timestamp })
  }
  if (!latest.size) return { value: null, state: 'UNAVAILABLE', total: rows.length, measured: 0, missing: rows.length, reason: 'Open interest unavailable: no row has identity, timestamp and non-negative OI.' }
  let value = 0
  latest.forEach(({ row }) => {
    const oi = nonNegativeFinite(row.open_interest_underlying ?? row.open_interest)
    if (oi != null) value += oi
  })
  return { value, state: missing ? 'PARTIAL' : 'KNOWN', total: rows.length, measured: latest.size, missing, reason: missing ? `${missing} rows could not be deduplicated for open interest.` : 'Open interest deduplicated by venue and economic contract identity.' }
}

export function validContractCandle(row: Candle): Candle | null {
  const timestamp = new Date(row.timestamp).getTime()
  const open = nonNegativeFinite(row.open)
  const high = nonNegativeFinite(row.high)
  const low = nonNegativeFinite(row.low)
  const close = nonNegativeFinite(row.close)
  const volume = nonNegativeFinite(row.volume)
  if (!Number.isFinite(timestamp) || open == null || high == null || low == null || close == null || volume == null) return null
  if (open <= 0 || high <= 0 || low <= 0 || close <= 0 || high < Math.max(open, close) || low > Math.min(open, close)) return null
  return row
}

export function contractTooltipPlacement(x: number, y: number, width = 680, height = 214) {
  return { left: Math.min(82, Math.max(18, x / width * 100)), top: Math.min(82, Math.max(18, y / height * 100)) }
}

const tooltipStyle = (x: number, y: number, width = 680, height = 214) => {
  const placement = contractTooltipPlacement(x, y, width, height)
  return { left: `${placement.left}%`, top: `${placement.top}%` }
}

type DetailProps = {
  record: LiveFlowRecord
  trades: LiveFlowRecord[]
  onBack: () => void
  returnLabel?: string
  sessionId?: string
  mode?: DataMode
  venues?: string[]
  metricHistory?: OptionMetricPoint[]
}
type Hover = { label: string; value: string; lines?: string[]; x: number; y: number } | null
type DetailTab = 'SUMMARY' | 'ANALYSIS' | 'TIME & SALES' | 'VOLUME' | 'MULTI-LEGS'
type UnderlyingView = 'OPTIONS VOL' | 'AVG VOL' | 'NET PREM' | 'STRIKES' | 'STOCK'
export type UnderlyingPanelState = { state: 'NO_BUCKETS' | 'UNAVAILABLE' | 'KNOWN_ZERO' | 'KNOWN'; message: string }

function sameContract(left: LiveFlowRecord, right: LiveFlowRecord) {
  const leftContractId = text(left.contract_id, '')
  const rightContractId = text(right.contract_id, '')
  if (leftContractId && rightContractId) return leftContractId === rightContractId
  const leftInstrument = contractName(left)
  const rightInstrument = contractName(right)
  if (leftInstrument !== '—' && rightInstrument !== '—') {
    return leftInstrument === rightInstrument && text(left.exchange).toUpperCase() === text(right.exchange).toUpperCase()
  }
  return text(left.underlying ?? left.symbol).toUpperCase() === text(right.underlying ?? right.symbol).toUpperCase()
    && text(left.expiry, '') === text(right.expiry, '')
    && numeric(left.strike) === numeric(right.strike)
    && contractOptionSide(left) === contractOptionSide(right)
}

const rowVolume = rowPrintSize
const rowPrice = rowPriceUsd
const rowPremium = rowPremiumUsd
const isObservedPrint = (row: LiveFlowRecord) => Boolean(sessionKey(row.timestamp) && rowPrintSize(row) != null && rowPriceUsd(row) != null)

function mergeRows(...sources: LiveFlowRecord[][]) {
  const unique = new Map<string, LiveFlowRecord>()
  sources.flat().forEach((row) => {
    const eventId = text(row.event_id, '')
    const key = eventId || [
      text(row.exchange),
      text(row.contract_id, '') || contractName(row),
      text(row.trade_id, ''),
      text(row.timestamp),
      row.size,
      row.price_usd,
      sideOf(row),
      row.open_interest,
    ].join('|')
    unique.set(key, row)
  })
  return [...unique.values()]
}

function ContractChart({ points }: { points: LiveFlowRecord[] }) {
  const [hover, setHover] = useState<Hover>(null)
  const buckets = new Map<number, { timestamp: string; bid: number; mid: number; ask: number; priceTotal: number; priceWeight: number }>()
  points.forEach((point, index) => {
    const parsed = new Date(text(point.timestamp, '')).getTime()
    const timestamp = Number.isFinite(parsed) ? Math.floor(parsed / 60_000) * 60_000 : index
    const bucket = buckets.get(timestamp) ?? { timestamp: text(point.timestamp), bid: 0, mid: 0, ask: 0, priceTotal: 0, priceWeight: 0 }
    const size = rowVolume(point)
    const side = sideOf(point)
    if (size != null) {
      if (side === 'BID' || side === 'SELL') bucket.bid += size
      else if (side === 'ASK' || side === 'BUY') bucket.ask += size
      else bucket.mid += size
    }
    const price = rowPrice(point)
    if (price != null && size != null && size > 0) {
      const weight = size
      bucket.priceTotal += price * weight
      bucket.priceWeight += weight
    }
    buckets.set(timestamp, bucket)
  })
  const rows = [...buckets.entries()].sort(([left], [right]) => left - right).map(([timestamp, bucket]) => ({
    ...bucket,
    timestamp,
    total: bucket.bid + bucket.mid + bucket.ask,
    price: bucket.priceWeight ? bucket.priceTotal / bucket.priceWeight : null,
  }))
  const prices = rows.flatMap((row) => row.price == null ? [] : [row.price])
  const plotLeft = 46, plotRight = 632, plotTop = 26, plotBottom = 190
  const minPrice = prices.length ? Math.min(...prices) : 0
  const maxPrice = prices.length ? Math.max(...prices) : 0
  const priceSpread = Math.max(maxPrice - minPrice, Math.max(Math.abs(maxPrice) * .015, .0001))
  const xAt = (index: number) => rows.length <= 1 ? (plotLeft + plotRight) / 2 : plotLeft + index / (rows.length - 1) * (plotRight - plotLeft)
  const priceY = (value: number) => plotBottom - .08 * (plotBottom - plotTop) - (value - minPrice) / priceSpread * .84 * (plotBottom - plotTop)
  let started = false
  const path = rows.map((row, index) => {
    if (row.price == null) return ''
    const command = started ? 'L' : 'M'
    started = true
    return `${command}${xAt(index).toFixed(2)} ${priceY(row.price).toFixed(2)}`
  }).filter(Boolean).join(' ')
  const maximum = Math.max(...rows.map((row) => row.total), 1)
  const barWidth = Math.max(3, Math.min(14, 480 / Math.max(rows.length, 1)))
  return <div className="contract-plot" onMouseLeave={() => setHover(null)}>
    <svg viewBox="0 0 680 214" role="img" aria-label="Observed contract price and size history">
      <defs>
        <linearGradient id="contractAvgFillFlux" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stopColor="#c7ceff" />
          <stop offset="44%" stopColor="#8fa2ff" />
          <stop offset="100%" stopColor="#5275ff" />
        </linearGradient>
      </defs>
      {path && <image {...optionMeshSvgWatermark(plotLeft, plotTop, plotRight - plotLeft, plotBottom - plotTop)} />}
      <path className="contract-grid" d="M42 28H640M42 68H640M42 108H640M42 148H640M42 190H640" />
      {rows.map((row, index) => {
        const x = xAt(index) - barWidth / 2
        const bidHeight = row.bid / maximum * 132
        const midHeight = row.mid / maximum * 132
        const askHeight = row.ask / maximum * 132
        return <g key={`${row.timestamp}-${index}`}>
          {bidHeight > 0 && <rect className="contract-volume-bid" x={x} y={plotBottom - bidHeight} width={barWidth} height={bidHeight} />}
          {midHeight > 0 && <rect className="contract-volume-mid" x={x} y={plotBottom - bidHeight - midHeight} width={barWidth} height={midHeight} />}
          {askHeight > 0 && <rect className="contract-volume-ask" x={x} y={plotBottom - bidHeight - midHeight - askHeight} width={barWidth} height={askHeight} />}
        </g>
      })}
      {path ? <path className="contract-price-line" d={path} /> : <text className="contract-chart-empty" x="340" y="110" textAnchor="middle">NO CONTRACT PRINT HISTORY AVAILABLE</text>}
      {hover && <><line className="contract-crosshair" x1={hover.x} x2={hover.x} y1={plotTop} y2={plotBottom} /><circle className="contract-hover-marker" cx={hover.x} cy={hover.y} r="3.5" /></>}
      {rows.map((row, index) => {
        if (row.price == null) return null
        const x = xAt(index)
        const y = priceY(row.price)
        const label = `${dateTime(row.timestamp)} fill ${usd(row.price)} with ${whole(row.total)} contracts`
        return <circle key={`point-${index}`} className="contract-data-point" cx={x} cy={y} r="5" tabIndex={0} role="img" aria-label={label} onMouseMove={() => setHover({ label: dateTime(row.timestamp), value: `${usd(row.price)} · ${whole(row.total)} contracts`, x, y })} onFocus={() => setHover({ label: dateTime(row.timestamp), value: `${usd(row.price)} · ${whole(row.total)} contracts`, x, y })} onBlur={() => setHover(null)} />
      })}
      {[0, 1, 2, 3].map((index) => <text key={`contract-volume-${index}`} className="contract-y-axis contract-volume-axis" x="8" y={31 + index * 52} textAnchor="start">{compact(maximum * (3 - index) / 3)}</text>)}
      {[0, 1, 2, 3].map((index) => <text key={`contract-price-${index}`} className="contract-y-axis" x="675" y={31 + index * 52} textAnchor="end">{usd(maxPrice - (maxPrice - minPrice) * index / 3)}</text>)}
    </svg>
    <div className="contract-axis-labels"><span>{rows[0] ? dateTime(rows[0].timestamp) : '—'}</span><span>{rows.at(-1) ? dateTime(rows.at(-1)?.timestamp) : '—'}</span></div>
    {hover && <span className="contract-chart-tooltip" style={tooltipStyle(hover.x, hover.y)}><b>{hover.label}</b>{hover.value}</span>}
  </div>
}

export type NullableBucket = { call: number | null; put: number | null; premium: number | null; missing: number; reason?: string }
export type StrikeBucket = { strike: number; call: number | null; put: number | null; missing: number }
const addNullable = (current: number | null, value: number) => current == null ? value : current + value
const nullableSum = (...values: Array<number | null>) => {
  const observed = values.filter((value): value is number => value != null)
  return observed.length ? observed.reduce((sum, value) => sum + value, 0) : null
}

export function contractFlowBucket(rows: LiveFlowRecord[]): NullableBucket {
  const bucket: NullableBucket = { call: null, put: null, premium: null, missing: 0 }
  rows.forEach((flow) => {
    const volume = rowVolume(flow)
    const premium = rowPremium(flow)
    const side = contractOptionSide(flow)
    if (side === 'P') {
      if (volume == null) bucket.missing += 1
      else bucket.put = addNullable(bucket.put, volume)
    } else if (side === 'C') {
      if (volume == null) bucket.missing += 1
      else bucket.call = addNullable(bucket.call, volume)
    } else if (volume != null) {
      bucket.missing += 1
    }
    const tradeSide = sideOf(flow)
    if (premium == null) bucket.missing += 1
    else if (tradeSide === 'BID' || tradeSide === 'SELL') bucket.premium = addNullable(bucket.premium, -premium)
    else if (tradeSide === 'ASK' || tradeSide === 'BUY') bucket.premium = addNullable(bucket.premium, premium)
    else if (tradeSide === 'MID' || tradeSide === 'NEUTRAL') bucket.premium = addNullable(bucket.premium, 0)
    else bucket.missing += 1
  })
  return bucket
}

export function contractOptionVolumeBucket(bucket: OptionVolumeBucket): NullableBucket {
  const call = nonNegativeFinite(bucket.call_volume)
  const put = nonNegativeFinite(bucket.put_volume)
  const premium = numeric(bucket.net_premium_usd)
  const missing = Math.max(0,
    Math.trunc(numeric(bucket.call_volume_missing) ?? 0)
    + Math.trunc(numeric(bucket.put_volume_missing) ?? 0)
    + Math.trunc(numeric(bucket.net_premium_usd_missing) ?? 0),
  )
  const reason = [bucket.call_volume_reason, bucket.put_volume_reason, bucket.net_premium_usd_reason]
    .filter((value): value is string => typeof value === 'string' && value.trim().length > 0)
    .join(' ')
  return { call, put, premium, missing, reason: reason || undefined }
}

const optionHistoryViews = new Set<UnderlyingView>(['OPTIONS VOL', 'AVG VOL', 'NET PREM'])

export function contractOptionVolumeStatus(
  view: UnderlyingView,
  snapshot: OptionVolumeHistory | null | undefined,
  flags: { loading?: boolean; refreshing?: boolean; error?: unknown } = {},
) {
  if (!optionHistoryViews.has(view)) return null
  const retained = snapshot?.records?.length ?? 0
  const state = snapshot?.meta?.data_state
  const statePrefix = state && state !== 'READY' ? `${customerStateLabel(state)} ` : ''
  const reasons = snapshot?.meta?.missing_reasons?.length
    ? snapshot.meta.missing_reasons
    : snapshot?.window?.missing_reasons ?? []
  const reasonText = reasons.length ? ` · ${customerReason(reasons[0])}` : ''
  if (flags.error) return retained ? `LAST AVAILABLE ${statePrefix}OPTION VOLUME HISTORY · UPDATE FAILED${reasonText}` : `OPTION VOLUME HISTORY UNAVAILABLE${reasonText}`
  if (flags.loading && !retained) return 'LOADING OPTION VOLUME HISTORY'
  if (flags.refreshing && retained) return `UPDATING ${statePrefix}OPTION VOLUME HISTORY${reasonText}`
  if (retained) return `${statePrefix}OPTION VOLUME HISTORY${reasonText}`
  if (state === 'NOT_SUPPORTED') return `OPTION VOLUME HISTORY NOT SUPPORTED${reasonText}`
  if (state === 'PARTIAL' || state === 'STALE' || state === 'ERROR' || state === 'SYNCHRONIZING') return `${customerStateLabel(state)} OPTION VOLUME HISTORY · NO DATA POINTS AVAILABLE${reasonText}`
  return 'NO OPTION VOLUME HISTORY AVAILABLE'
}

export function contractUnderlyingPanelState(view: UnderlyingView, buckets: Array<NullableBucket | null>): UnderlyingPanelState {
  const retained = buckets.filter((bucket): bucket is NullableBucket => bucket != null)
  if (!retained.length) return { state: 'NO_BUCKETS', message: 'NO OPTION DATA POINTS IN THIS WINDOW' }
  const values = view === 'NET PREM'
    ? retained.map((bucket) => bucket.premium).filter((value): value is number => value != null)
    : retained.flatMap((bucket) => [bucket.call, bucket.put]).filter((value): value is number => value != null)
  if (!values.length) return { state: 'UNAVAILABLE', message: view === 'NET PREM' ? 'PREMIUM IS NOT AVAILABLE FOR THESE DATA POINTS' : 'CALL/PUT VOLUME IS NOT AVAILABLE FOR THESE DATA POINTS' }
  if (values.every((value) => value === 0)) return { state: 'KNOWN_ZERO', message: view === 'NET PREM' ? 'NET PREMIUM IS ZERO' : 'CALL/PUT VOLUME IS ZERO' }
  return { state: 'KNOWN', message: 'OPTION VOLUME DATA AVAILABLE' }
}

export function contractStrikeVolumeBuckets(rows: ChainRecord[]): StrikeBucket[] {
  const buckets = new Map<number, StrikeBucket>()
  rows.forEach((row) => {
    const strike = numeric(row.strike)
    if (strike == null) return
    const current = buckets.get(strike) ?? { strike, call: null, put: null, missing: 0 }
    const value = nonNegativeFinite(row.volume_24h)
    const side = contractOptionSide(row)
    if (!side) return
    if (side === 'P') {
      if (value == null) current.missing += 1
      else current.put = addNullable(current.put, value)
    } else if (side === 'C') {
      if (value == null) current.missing += 1
      else current.call = addNullable(current.call, value)
    }
    buckets.set(strike, current)
  })
  return [...buckets.values()]
}

export function contractBalanceParts(row: LiveFlowRecord) {
  const bid = nonNegativeFinite(row.bid_volume)
  const ask = nonNegativeFinite(row.ask_volume)
  const neutral = nonNegativeFinite(row.neutral_volume)
  if (bid == null || ask == null) return { state: 'UNAVAILABLE' as const, reason: 'Bid/ask volume unavailable on this observed print.' }
  if (neutral == null) return { state: 'PARTIAL' as const, reason: 'Neutral volume unavailable; bid/ask denominator is incomplete.' }
  const total = bid + ask + neutral
  if (!total) return { state: 'UNAVAILABLE' as const, reason: 'No measured bid, ask or neutral volume for this print.' }
  return { state: 'KNOWN' as const, bidPct: Math.round(bid / total * 100), askPct: Math.round(ask / total * 100), neutral }
}

function UnderlyingChart({ candles, chain, optionHistory, view, contract }: { candles: Candle[]; chain: ChainRecord[]; optionHistory: OptionVolumeBucket[]; view: UnderlyingView; contract: LiveFlowRecord }) {
  const [hover, setHover] = useState<Hover>(null)
  const [stockRange, setStockRange] = useState('1Y')
  const [showImpliedMoves, setShowImpliedMoves] = useState(true)
  const impliedHoverTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => {
    if (impliedHoverTimer.current) clearTimeout(impliedHoverTimer.current)
  }, [])
  const closes = candles.map((candle) => candle.close)
  const optionBuckets = new Map<number, NullableBucket>()
  optionHistory.forEach((bucket) => {
    const timestamp = new Date(text(bucket.timestamp, '')).getTime()
    if (!Number.isFinite(timestamp)) return
    optionBuckets.set(Math.floor(timestamp / 300_000) * 300_000, contractOptionVolumeBucket(bucket))
  })
  const optionVolumes = candles.map((candle) => {
    const exact = optionBuckets.get(Math.floor(new Date(candle.timestamp).getTime() / 300_000) * 300_000)
    // Keep the option-volume history tied to its explicit bucket. Repeating
    // buckets into empty candle slots would fabricate volume observations.
    return exact ?? null
  })
  const hasOptionVolume = optionVolumes.some((volume) => volume?.call != null || volume?.put != null)
  const panelState = contractUnderlyingPanelState(view, optionVolumes)
  const totalVolumes = optionVolumes.map((volume) => volume ? nullableSum(volume.call, volume.put) : null)
  const volumes = totalVolumes
  const premiums = optionVolumes.map((bucket) => bucket?.premium ?? null)
  const rolling = totalVolumes.map((_, index) => {
    const window = totalVolumes.slice(Math.max(0, index - 6), index + 1).filter((value): value is number => value != null)
    return window.length ? window.reduce((sum, value) => sum + value, 0) / window.length : null
  })
  const plotLeft = 48, plotRight = 632, plotTop = 26, plotBottom = 190
  const minimumClose = closes.length ? Math.min(...closes) : 0
  const maximumClose = closes.length ? Math.max(...closes) : 0
  const closeSpread = Math.max(maximumClose - minimumClose, Math.max(Math.abs(maximumClose) * .015, .0001))
  const xAt = (index: number, length = closes.length) => length <= 1 ? (plotLeft + plotRight) / 2 : plotLeft + index / (length - 1) * (plotRight - plotLeft)
  const priceY = (value: number) => plotBottom - (value - minimumClose) / closeSpread * (plotBottom - plotTop)
  const path = closes.map((value, index) => `${index ? 'L' : 'M'}${xAt(index).toFixed(2)} ${priceY(value).toFixed(2)}`).join(' ')
  const observedRolling = rolling.filter((value): value is number => value != null)
  const averagePath = observedRolling.length ? rolling.map((value, index) => {
    if (value == null) return ''
    const min = Math.min(...observedRolling), max = Math.max(...observedRolling), spread = Math.max(max - min, 1)
    const y = 184 - (value - min) / spread * 132
    return `${index ? 'L' : 'M'}${xAt(index, rolling.length).toFixed(2)} ${y.toFixed(2)}`
  }).filter(Boolean).join(' ') : ''
  const maxVolume = Math.max(...(view === 'NET PREM' ? premiums : view === 'AVG VOL' ? [...volumes, ...rolling] : volumes).filter((value): value is number => value != null).map(Math.abs), 1)
  const strikeRows = [...chain].filter((row) => numeric(row.strike) != null)
  const spot = candles.at(-1)?.close ?? numeric(chain[0]?.underlying_price)
  const spotReference = spot != null ? spot : 0
  const nearestStrikes = contractStrikeVolumeBuckets(strikeRows).sort((left, right) => Math.abs(left.strike - spotReference) - Math.abs(right.strike - spotReference)).slice(0, 12).sort((left, right) => right.strike - left.strike)
  if (view === 'STRIKES') {
    const maximum = Math.max(...nearestStrikes.flatMap((row) => [row.call, row.put]).filter((value): value is number => value != null), 1)
    const zeroX = 354, barSpan = 250, rowTop = 28, rowBottom = 181
    const rowStep = nearestStrikes.length > 1 ? (rowBottom - rowTop) / (nearestStrikes.length - 1) : 0
    const closestToSpot = nearestStrikes.reduce<StrikeBucket | null>((nearest, row) => !nearest || Math.abs(row.strike - spotReference) < Math.abs(nearest.strike - spotReference) ? row : nearest, null)
    return <div className="contract-plot contract-strike-plot" onMouseLeave={() => setHover(null)}>
      <div className="contract-strike-legend"><span className="is-put">PUT VOLUME</span><span className="is-call">CALL VOLUME</span><b>SPOT {amount(spot)} QUOTE</b></div>
      <svg viewBox="0 0 680 214" role="img" aria-label="Observed option volume by strike">
        {nearestStrikes.length > 0 && <image {...optionMeshSvgWatermark(76, 18, 550, 172)} />}
        <path className="contract-grid contract-strike-grid" d="M104 18V190M229 18V190M354 18V190M479 18V190M604 18V190" />
        <line className="contract-strike-zero" x1={zeroX} x2={zeroX} y1="18" y2="190" />
        {nearestStrikes.length ? nearestStrikes.map((row, index) => {
          const y = rowTop + index * rowStep
          const callWidth = (row.call == null ? 0 : row.call) / maximum * barSpan
          const putWidth = (row.put == null ? 0 : row.put) / maximum * barSpan
          const isSpot = closestToSpot?.strike === row.strike
          return <g key={row.strike}>
            {isSpot && <line className="contract-strike-spot" x1="76" x2="626" y1={y} y2={y} />}
            <text className={isSpot ? 'contract-strike-label is-spot' : 'contract-strike-label'} x="67" y={y + 3} textAnchor="end">{strikeLabel(row.strike)}</text>
            {row.put != null && <rect className="contract-strike-put" x={zeroX - putWidth} y={y - 4} width={putWidth} height="8" rx="1" />}
            {row.call != null && <rect className="contract-strike-call" x={zeroX} y={y - 4} width={callWidth} height="8" rx="1" />}
            {row.put != null && putWidth > 34 && <text className="contract-strike-value" x={zeroX - putWidth - 5} y={y + 3} textAnchor="end">{compact(row.put)}</text>}
            {row.call != null && callWidth > 34 && <text className="contract-strike-value" x={zeroX + callWidth + 5} y={y + 3}>{compact(row.call)}</text>}
            <rect className="contract-strike-hit" x="72" y={y - Math.max(7, rowStep / 2)} width="558" height={Math.max(14, rowStep)} tabIndex={0} role="img" aria-label={`Strike ${strikeLabel(row.strike)} put volume ${row.put == null ? 'unavailable' : compact(row.put)} call volume ${row.call == null ? 'unavailable' : compact(row.call)}${row.missing ? `; ${row.missing} metric fields unavailable` : ''}`} onMouseMove={() => setHover({ label: `STRIKE ${strikeLabel(row.strike)}`, value: `Put ${row.put == null ? 'unavailable' : compact(row.put)} · Call ${row.call == null ? 'unavailable' : compact(row.call)}${row.missing ? ` · ${row.missing} metric fields missing` : ''}`, x: zeroX, y })} onFocus={() => setHover({ label: `STRIKE ${strikeLabel(row.strike)}`, value: `Put ${row.put == null ? 'unavailable' : compact(row.put)} · Call ${row.call == null ? 'unavailable' : compact(row.call)}${row.missing ? ` · ${row.missing} metric fields missing` : ''}`, x: zeroX, y })} onBlur={() => setHover(null)} />
          </g>
        }) : <text className="contract-chart-empty" x="340" y="110" textAnchor="middle">NO SOURCE-PROVIDED STRIKE SNAPSHOT</text>}
        {[-1, -.5, 0, .5, 1].map((ratio) => <text key={ratio} className="contract-strike-axis" x={zeroX + ratio * barSpan} y="207" textAnchor="middle">{ratio === 0 ? '0' : `${ratio < 0 ? '−' : '+'}${compact(Math.abs(ratio) * maximum)}`}</text>)}
      </svg>
      {hover && <span className="contract-chart-tooltip" style={tooltipStyle(hover.x, hover.y)}><b>{hover.label}</b>{hover.value}</span>}
    </div>
  }
  if (view === 'STOCK') {
    const now = candles.at(-1) ? new Date(candles.at(-1)!.timestamp) : new Date()
    const yearStart = new Date(now.getFullYear(), 0, 1).getTime()
    const rangeSizes: Record<string, number> = { '1D': 2, '1W': 7, '1M': 30, '3M': 90, YTD: candles.filter((candle) => new Date(candle.timestamp).getTime() >= yearStart).length, '1Y': 365, '5Y': 1825, '10Y': 3650 }
    const stockCandles = candles.slice(-Math.max(2, rangeSizes[stockRange] ?? 365))
    const stockCloses = stockCandles.map((candle) => candle.close)
    const latest = stockCandles.at(-1)
    const contractExpiry = text(contract.expiry, '')
    const contractStrike = numeric(contract.strike)
    const contractKind = contractOptionSide(contract)
    const matchingContract = chain.find((row) => {
      const rowExpiry = text(row.expiry, '')
      const rowKind = text(row.option_type, '').toUpperCase().charAt(0)
      return Boolean(contractExpiry && rowExpiry === contractExpiry)
        && (contractStrike == null || numeric(row.strike) === contractStrike)
        && (!contractKind || rowKind === contractKind)
    })
    const fallbackContract = [...chain].filter((row) => (numeric(row.dte) ?? -1) >= 0).sort((left, right) => (numeric(left.dte) ?? 9999) - (numeric(right.dte) ?? 9999))[0]
    const selectedContract = matchingContract ?? fallbackContract
    const dte = Math.max(1, numeric(contract.dte) ?? numeric(selectedContract?.dte) ?? 30)
    const rawIv = numeric(contract.mark_iv ?? contract.iv ?? selectedContract?.mark_iv ?? selectedContract?.iv) ?? null
    const normalizedIv = rawIv == null ? null : rawIv > 3 ? rawIv / 100 : rawIv
    const impliedMove = latest && normalizedIv != null ? latest.close * normalizedIv * Math.sqrt(dte / 365) : null
    const upper = latest && impliedMove != null ? latest.close + impliedMove : null
    const lower = latest && impliedMove != null ? latest.close - impliedMove : null
    const scaleValues = [...stockCloses, ...(showImpliedMoves && upper != null && lower != null ? [upper, lower] : [])]
    const stockMinimum = scaleValues.length ? Math.min(...scaleValues) : 0
    const stockMaximum = scaleValues.length ? Math.max(...scaleValues) : 0
    const stockPadding = Math.max((stockMaximum - stockMinimum) * .08, stockMaximum * .005, .01)
    const stockMin = stockMinimum - stockPadding
    const stockMax = stockMaximum + stockPadding
    const stockSpread = Math.max(stockMax - stockMin, .01)
    const firstTimestamp = stockCandles[0] ? new Date(stockCandles[0].timestamp).getTime() : 0
    const latestTimestamp = latest ? new Date(latest.timestamp).getTime() : firstTimestamp
    const parsedExpiry = new Date(contractExpiry || text(selectedContract?.expiry, '')).getTime()
    const expiryTimestamp = Number.isFinite(parsedExpiry) && parsedExpiry > latestTimestamp
      ? parsedExpiry
      : latestTimestamp + dte * 86_400_000
    const timeSpan = Math.max(expiryTimestamp - firstTimestamp, 1)
    const timeX = (timestamp: number) => plotLeft + (timestamp - firstTimestamp) / timeSpan * (plotRight - plotLeft)
    const historyRight = timeX(latestTimestamp)
    const stockX = (index: number) => {
      const timestamp = stockCandles[index] ? new Date(stockCandles[index].timestamp).getTime() : latestTimestamp
      return timeX(Number.isFinite(timestamp) ? timestamp : latestTimestamp)
    }
    const stockY = (value: number) => plotBottom - (value - stockMin) / stockSpread * (plotBottom - plotTop)
    const stockPath = stockCloses.map((value, index) => `${index ? 'L' : 'M'}${stockX(index).toFixed(2)} ${stockY(value).toFixed(2)}`).join(' ')
    const predictionX = timeX(expiryTimestamp)
    const expiry = contractExpiry || text(selectedContract?.expiry, '—')
    const rangeLabels = ['1D', '1W', '1M', '3M', 'YTD', '1Y', '5Y', '10Y']
    const clearImpliedHover = () => {
      if (impliedHoverTimer.current) clearTimeout(impliedHoverTimer.current)
      impliedHoverTimer.current = null
      setHover(null)
    }
    const queueImpliedHover = () => {
      if (impliedMove == null) return
      if (impliedHoverTimer.current) clearTimeout(impliedHoverTimer.current)
      impliedHoverTimer.current = setTimeout(() => {
        setHover({
          label: `Expiry · ${expiry}`,
          value: '',
          lines: [
            `IV ${normalizedIv == null ? '—' : `${(normalizedIv * 100).toFixed(2)}%`}`,
            `Implied move ± ${((impliedMove / Math.max(latest?.close ?? 1, 1)) * 100).toFixed(2)}% (${amount(impliedMove)})`,
            `Range ${amount(lower)} – ${amount(upper)}`,
          ],
          x: Math.min(Math.max(historyRight + 22, plotLeft + 150), plotRight - 150),
          y: Math.max(plotTop + 74, Math.min(stockY(upper ?? latest?.close ?? stockMin), plotBottom - 18)),
        })
        impliedHoverTimer.current = null
      }, 220)
    }
    return <div className="contract-plot contract-stock-plot" onMouseLeave={() => setHover(null)}>
      <div className="contract-stock-summary"><b>{latest ? amount(latest.close) : '—'}</b>{stockCandles.length > 1 && <span className={latest!.close >= stockCandles[0].close ? 'is-positive' : 'is-negative'}>{latest!.close >= stockCandles[0].close ? '+' : ''}{amount(latest!.close - stockCandles[0].close)} ({((latest!.close / stockCandles[0].close - 1) * 100).toFixed(2)}%)</span>}<small>{stockRange === '1Y' ? 'Past year' : stockRange}</small></div>
      <svg viewBox="0 0 680 214" role="img" aria-label="Observed stock price with implied move">
        {stockPath && <image {...optionMeshSvgWatermark(plotLeft, plotTop, plotRight - plotLeft, plotBottom - plotTop)} />}
        <path className="contract-grid" d="M42 28H640M42 68H640M42 108H640M42 148H640M42 190H640" />
        {stockPath ? <path className="contract-stock-line" d={stockPath} /> : <text className="contract-chart-empty" x="340" y="110" textAnchor="middle">NO PUBLIC STOCK HISTORY AVAILABLE</text>}
        {latest && <line className="contract-stock-current" x1={plotLeft} x2={plotRight} y1={stockY(latest.close)} y2={stockY(latest.close)} />}
        {showImpliedMoves && latest && upper != null && lower != null && <>
          <line className="contract-stock-expiry-guide" x1={historyRight} x2={historyRight} y1={plotTop} y2={plotBottom} />
          <line className="contract-stock-implied-up" x1={historyRight} x2={predictionX} y1={stockY(latest.close)} y2={stockY(upper)} />
          <line className="contract-stock-implied-down" x1={historyRight} x2={predictionX} y1={stockY(latest.close)} y2={stockY(lower)} />
          <line className="contract-stock-implied-hit" x1={historyRight} x2={predictionX} y1={stockY(latest.close)} y2={stockY(upper)} onMouseEnter={queueImpliedHover} onMouseLeave={clearImpliedHover} />
          <line className="contract-stock-implied-hit" x1={historyRight} x2={predictionX} y1={stockY(latest.close)} y2={stockY(lower)} onMouseEnter={queueImpliedHover} onMouseLeave={clearImpliedHover} />
          <circle className="contract-stock-implied-marker-up" cx={historyRight} cy={stockY(latest.close) - 4} r="4" onMouseEnter={queueImpliedHover} onMouseLeave={clearImpliedHover} />
          <circle className="contract-stock-implied-marker-down" cx={historyRight} cy={stockY(latest.close) + 4} r="4" onMouseEnter={queueImpliedHover} onMouseLeave={clearImpliedHover} />
          <circle className="contract-stock-implied-focus" cx={predictionX} cy={stockY(latest.close)} r="8" tabIndex={0} role="img" aria-label={`Implied move to ${expiry}: ${amount(lower)} to ${amount(upper)} quote range`} onFocus={queueImpliedHover} onBlur={clearImpliedHover} />
        </>}
        {hover && !hover.lines && <>
          <line className="contract-crosshair" x1={hover.x} x2={hover.x} y1={plotTop} y2={plotBottom} />
          <line className="contract-crosshair" x1={plotLeft} x2={plotRight} y1={hover.y} y2={hover.y} />
          <circle className="contract-hover-marker contract-stock-hover-marker" cx={hover.x} cy={hover.y} r="3.2" />
        </>}
        {stockCandles.map((candle, index) => { const x = stockX(index), y = stockY(candle.close); const label = `${dateTime(candle.timestamp)} spot close ${amount(candle.close)}`; return <circle key={candle.timestamp} className="underlying-data-point" cx={x} cy={y} r="5" tabIndex={0} role="img" aria-label={label} onMouseMove={() => setHover({ label: dateTime(candle.timestamp), value: `Close ${amount(candle.close)}`, x, y })} onFocus={() => setHover({ label: dateTime(candle.timestamp), value: `Close ${amount(candle.close)}`, x, y })} onBlur={() => setHover(null)} /> })}
        {[0, 1, 2, 3, 4].map((index) => <text key={`stock-price-${index}`} className="contract-y-axis" x="675" y={31 + index * 40} textAnchor="end">{amount(stockMax - stockSpread * index / 4)}</text>)}
        {[0, .25, .5, .75, 1].map((ratio) => { const timestamp = firstTimestamp + timeSpan * ratio; return <text key={`stock-time-${ratio}`} className="contract-x-axis" x={plotLeft + ratio * (plotRight - plotLeft)} y="211" textAnchor={ratio === 0 ? 'start' : ratio === 1 ? 'end' : 'middle'}>{new Intl.DateTimeFormat('en-GB', { month: 'short', year: '2-digit' }).format(new Date(timestamp))}</text> })}
      </svg>
      <div className="contract-stock-ranges">{rangeLabels.map((label) => <button key={label} type="button" aria-pressed={stockRange === label} className={stockRange === label ? 'is-active' : ''} onClick={() => setStockRange(label)}>{label}</button>)}<button type="button" aria-pressed={showImpliedMoves} className={showImpliedMoves ? 'is-active show-moves' : 'show-moves'} onClick={() => setShowImpliedMoves((value) => !value)}>● SHOW IMPLIED MOVES</button></div>
      {hover && <span className={`contract-chart-tooltip${hover.lines ? ' contract-stock-tooltip' : ''}`} style={tooltipStyle(hover.x, hover.y)}><b>{hover.label}</b>{hover.value}{hover.lines?.map((line) => <span key={line}>{line}</span>)}</span>}
    </div>
  }
  const chartLegend = view === 'OPTIONS VOL' ? [['CALL VOL', 'is-call'], ['PUT VOL', 'is-put'], ['SPOT', 'is-spot']] : view === 'AVG VOL' ? [['VOLUME', 'is-call'], ['AVG 30D', 'is-average'], ['SPOT', 'is-spot']] : view === 'NET PREM' ? [['POSITIVE', 'is-call'], ['NEGATIVE', 'is-put'], ['SPOT', 'is-spot']] : [['VOLUME', 'is-call'], ['SPOT', 'is-spot']]
  return <div className="contract-plot contract-underlying-plot" onMouseLeave={() => setHover(null)}>
    <div className="contract-underlying-legend">{chartLegend.map(([label, className]) => <span className={className} key={label}>{label}</span>)}</div>
    <svg viewBox="0 0 680 214" role="img" aria-label="Observed underlying close and volume history">
      {path && <image {...optionMeshSvgWatermark(plotLeft, plotTop, plotRight - plotLeft, plotBottom - plotTop)} />}
      <path className="contract-grid" d="M42 28H640M42 68H640M42 108H640M42 148H640M42 190H640" />
      {panelState.state !== 'KNOWN' && <text className="contract-chart-empty" x="340" y="110" textAnchor="middle">{panelState.message}</text>}
      {view === 'NET PREM' && panelState.state === 'KNOWN' ? premiums.map((premium, index) => {
        if (premium == null || premium === 0) return null
        const height = Math.abs(premium) / maxVolume * 72
        const x = xAt(index, premiums.length)
        return <rect key={`${index}-${premium}`} className={premium >= 0 ? 'contract-premium-positive' : 'contract-premium-negative'} x={x} y={premium >= 0 ? 112 - height : 112} width={Math.max(1.5, 560 / Math.max(premiums.length, 1))} height={height} />
      }) : view === 'OPTIONS VOL' && panelState.state === 'KNOWN' && hasOptionVolume ? optionVolumes.map((volume, index) => {
        if (!volume) return null
        const x = xAt(index, optionVolumes.length)
        const slot = (plotRight - plotLeft) / Math.max(optionVolumes.length, 1)
        const width = Math.max(2.4, Math.min(5.5, slot * .43))
        return <g key={`${index}-${volume.call}-${volume.put}`}>
          {volume.call != null && volume.call > 0 && <rect className="underlying-call-volume-bar" x={x - width} y={190 - volume.call / maxVolume * 142} width={width} height={volume.call / maxVolume * 142} />}
          {volume.put != null && volume.put > 0 && <rect className="underlying-put-volume-bar" x={x} y={190 - volume.put / maxVolume * 142} width={width} height={volume.put / maxVolume * 142} />}
        </g>
      }) : view === 'AVG VOL' && panelState.state === 'KNOWN' ? volumes.map((volume, index) => volume != null && volume > 0 ? <rect key={`${index}-${volume}`} className="underlying-volume-bar" x={xAt(index, volumes.length)} y={190 - volume / maxVolume * 142} width={Math.max(1.5, 560 / Math.max(volumes.length, 1))} height={volume / maxVolume * 142} /> : null) : null}
      {view === 'AVG VOL' && panelState.state === 'KNOWN' && hasOptionVolume && averagePath && <path className="contract-average-line" d={averagePath} />}
      {path ? <path className="underlying-price-line" d={path} /> : <text className="contract-chart-empty" x="340" y="110" textAnchor="middle">NO PUBLIC CANDLE HISTORY AVAILABLE</text>}
      {hover && <><line className="contract-crosshair" x1={hover.x} x2={hover.x} y1={plotTop} y2={plotBottom} /><circle className="contract-hover-marker" cx={hover.x} cy={hover.y} r="3.5" /></>}
      {candles.map((candle, index) => {
        if (!closes.length) return null
        const x = xAt(index)
        const y = priceY(candle.close)
        const optionVolume = optionVolumes[index]
        const volumeLabel = view === 'NET PREM'
          ? (premiums[index] == null ? 'Net premium unavailable' : `Net premium ${usd(premiums[index])}`)
          : view === 'AVG VOL'
            ? `Volume ${totalVolumes[index] == null ? 'unavailable' : whole(totalVolumes[index])} · Avg ${rolling[index] == null ? 'unavailable' : whole(rolling[index])}`
            : hasOptionVolume
              ? `Call ${optionVolume?.call == null ? 'unavailable' : whole(optionVolume.call)} · Put ${optionVolume?.put == null ? 'unavailable' : whole(optionVolume.put)}${optionVolume?.missing ? ` · ${optionVolume.missing} metric fields missing` : ''}`
              : `Volume ${whole(candle.volume)}`
        const label = `${dateTime(candle.timestamp)} close ${amount(candle.close)} · ${volumeLabel}`
        return <circle key={candle.timestamp} className="underlying-data-point" cx={x} cy={y} r="5" tabIndex={0} role="img" aria-label={label} onMouseMove={() => setHover({ label: dateTime(candle.timestamp), value: `Close ${amount(candle.close)} · ${volumeLabel}`, x, y })} onFocus={() => setHover({ label: dateTime(candle.timestamp), value: `Close ${amount(candle.close)} · ${volumeLabel}`, x, y })} onBlur={() => setHover(null)} />
      })}
      {[0, 1, 2, 3].map((index) => <text key={`volume-axis-${index}`} className="contract-y-axis contract-volume-axis" x="8" y={31 + index * 52} textAnchor="start">{compact(maxVolume * (3 - index) / 3)}</text>)}
      {[0, 1, 2, 3].map((index) => <text key={`price-axis-${index}`} className="contract-y-axis" x="675" y={31 + index * 52} textAnchor="end">{amount(maximumClose - (maximumClose - minimumClose) * index / 3)}</text>)}
      {[0, .25, .5, .75, 1].map((ratio) => { const candle = candles[Math.min(candles.length - 1, Math.round((candles.length - 1) * ratio))]; return candle ? <text key={`time-${ratio}`} className="contract-x-axis" x={plotLeft + ratio * (plotRight - plotLeft)} y="211" textAnchor={ratio === 0 ? 'start' : ratio === 1 ? 'end' : 'middle'}>{new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(candle.timestamp))}</text> : null })}
    </svg>
    {hover && <span className="contract-chart-tooltip" style={tooltipStyle(hover.x, hover.y)}><b>{hover.label}</b>{hover.value}</span>}
  </div>
}

function Balance({ row }: { row: LiveFlowRecord }) {
  const balance = contractBalanceParts(row)
  if (balance.state !== 'KNOWN') return <span title={balance.reason} aria-label={balance.reason}>—</span>
  return <span className="contract-balance" title={balance.neutral ? `Neutral volume retained in denominator: ${whole(balance.neutral)}.` : undefined} aria-label={`Bid ${balance.bidPct} percent, ask ${balance.askPct} percent${balance.neutral ? ', neutral volume retained' : ''}`}><b style={{ width: `${balance.bidPct}%` }}>{balance.bidPct}%</b><i style={{ width: `${balance.askPct}%` }}>{balance.askPct}%</i></span>
}

function Unavailable({ reason }: { reason: string }) {
  return <span className="contract-unavailable" title={reason} aria-label={reason}>—</span>
}

const usdOrDash = (value: unknown, reason: string) => nonNegativeFinite(value) == null ? <Unavailable reason={reason} /> : usd(value)

function sideVolumeTotals(rows: LiveFlowRecord[]) {
  const total = { ask: 0, bid: 0, mid: 0, askMissing: false, bidMissing: false, midMissing: false, askObserved: 0, bidObserved: 0, midObserved: 0 }
  const note = (bucket: 'ask' | 'bid' | 'mid', size: number | null) => {
    if (bucket === 'ask') { total.askObserved += 1; if (size == null) total.askMissing = true; else total.ask += size }
    else if (bucket === 'bid') { total.bidObserved += 1; if (size == null) total.bidMissing = true; else total.bid += size }
    else { total.midObserved += 1; if (size == null) total.midMissing = true; else total.mid += size }
  }
  rows.forEach((row) => {
    const side = sideOf(row)
    const size = rowPrintSize(row)
    const bucket = side === 'ASK' || side === 'BUY' ? 'ask' : side === 'BID' || side === 'SELL' ? 'bid' : 'mid'
    note(bucket, size)
  })
  const bidAskObserved = total.askObserved + total.bidObserved
  return {
    ask: total.askMissing || (!total.askObserved && !bidAskObserved) ? null : total.ask,
    bid: total.bidMissing || (!total.bidObserved && !bidAskObserved) ? null : total.bid,
    mid: total.midMissing || (!total.midObserved && !bidAskObserved) ? null : total.mid,
  }
}

function renderSummary(summary: ContractMetricSummary, formatter: (value: number) => string = whole) {
  return summary.value == null ? <Unavailable reason={summary.reason} /> : <span title={summary.state === 'PARTIAL' ? summary.reason : undefined}>{formatter(summary.value)}</span>
}

export function ContractDetail({ record, trades, onBack, returnLabel = 'FLOW TAPE', sessionId, mode = 'AGGREGATED', venues, metricHistory = [] }: DetailProps) {
  const [tab, setTab] = useState<DetailTab>('SUMMARY')
  const [watchlisted, setWatchlisted] = useState(false)
  const [underlyingView, setUnderlyingView] = useState<UnderlyingView>('OPTIONS VOL')
  const [copyMessage, setCopyMessage] = useState<string | null>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const modalLayerRef = useRef<HTMLDivElement>(null)
  const contract = contractName(record)
  const ticker = text(record.underlying ?? record.symbol).toUpperCase()
  const venueKey = venues?.join('|') ?? ''
  const rawVenues = useMemo(() => venues ?? [], [venueKey])
  const dailyDescriptor = useMemo(() => candlesResource(ticker, '1d', 365), [ticker])
  const intradayDescriptor = useMemo(() => candlesResource(ticker, '5m', 288), [ticker])
  const flowDescriptor = useMemo(() => liveFlowResource(sessionId ?? '', ticker, 1, 5_000, rawVenues), [rawVenues, sessionId, ticker])
  const optionVolumeDescriptor = useMemo(() => optionVolumeHistoryResource(sessionId ?? '', ticker, 1, 5, rawVenues), [rawVenues, sessionId, ticker])
  const chainDescriptor = useMemo(() => volatilityChainResource(mode, sessionId ?? '', rawVenues, ticker), [mode, rawVenues, sessionId, ticker])
  const contractPrintIdentity = useMemo<ContractPrintIdentity | null>(() => {
    const expiry = text(record.expiry, '')
    const strike = numeric(record.strike)
    const side = contractOptionSide(record)
    return expiry && strike != null && side ? { symbol: ticker, expiry, strike, optionType: side } : null
  }, [record, ticker])
  const contractPrintDescriptor = useMemo(() => contractLookupContractPrintsResource(sessionId ?? '', contractPrintIdentity, rawVenues, 30), [contractPrintIdentity, rawVenues, sessionId])
  const dailyResource = useTerminalResource(dailyDescriptor, { enabled: ticker !== '—' })
  const intradayResource = useTerminalResource(intradayDescriptor, { enabled: ticker !== '—' })
  const flowResource = useTerminalResource(flowDescriptor, { enabled: Boolean(sessionId && ticker !== '—') })
  const optionVolumeResource = useTerminalResource(optionVolumeDescriptor, { enabled: Boolean(sessionId && ticker !== '—') })
  const chainResource = useTerminalResource(chainDescriptor, { enabled: Boolean(sessionId && ticker !== '—') })
  const contractPrintResource = useTerminalResource(contractPrintDescriptor, { enabled: Boolean(sessionId && contractPrintIdentity) })
  const remoteTrades = flowResource.value?.trades ?? []
  const remoteContractHistory = contractPrintResource.value?.trades ?? []
  const remoteMetrics = chainResource.value?.metric_history ?? []
  const remoteChain = chainResource.value?.records ?? []
  const optionVolumeRecords = optionVolumeResource.value?.records ?? []
  const candleError = dailyResource.error || intradayResource.error ? 'Public candle context unavailable; retained data shown when present.' : null
  const optionVolumeStatus = contractOptionVolumeStatus(underlyingView, optionVolumeResource.value, {
    loading: optionVolumeResource.loading,
    refreshing: optionVolumeResource.refreshing,
    error: optionVolumeResource.error,
  })
  const historyLoading = contractPrintResource.loading || flowResource.loading || chainResource.loading || optionVolumeResource.loading
  const allTrades = useMemo(() => mergeRows(trades, remoteTrades), [remoteTrades, trades])
  const metrics = remoteMetrics.length ? remoteMetrics : metricHistory
  const contractRows = useMemo(() => mergeRows(
    allTrades.filter((trade) => sameContract(trade, record) && isObservedPrint(trade)),
    remoteContractHistory.filter(isObservedPrint),
  ).sort((a, b) => new Date(text(a.timestamp, '')).getTime() - new Date(text(b.timestamp, '')).getTime()).slice(-120), [allTrades, record, remoteContractHistory])
  const historicalRows = useMemo(() => contractRows.length ? [...contractRows].reverse().slice(0, 8) : [record], [contractRows, record])
  const contractChartRows = useMemo(() => contractRows.length ? contractRows : rowPrice(record) != null ? [record] : [], [contractRows, record])
  const history = dailyResource.value?.records.flatMap((row) => validContractCandle(row) ?? []) ?? []
  // Keep the complete retained five-minute session in the modal. Limiting the
  // plot to 96 candles hid most of the factual option-print buckets and made
  // the volume panel look as if it only contained the latest observation.
  const intradayHistory = intradayResource.value?.records.flatMap((row) => validContractCandle(row) ?? []) ?? history
  const contractPremiumSummary = useMemo(() => summarizeContractMetric(contractRows.length ? contractRows : [record], 'premium_usd', 'premium USD'), [contractRows, record])
  const averageFillSummary = useMemo(() => summarizeAverageFillUsd(contractRows.length ? contractRows : [record]), [contractRows, record])
  const openInterestSummary = useMemo(() => summarizeLatestOpenInterest(contractRows.length ? contractRows : [record]), [contractRows, record])
  const contractPremium = contractPremiumSummary.value
  const averageFill = averageFillSummary.value
  const tickerRows = useMemo(() => allTrades.filter((trade) => text(trade.underlying ?? trade.symbol).toUpperCase() === ticker), [allTrades, ticker])
  const callVolumeSummary = useMemo(() => summarizeContractMetric(tickerRows.filter((trade) => contractOptionSide(trade) === 'C'), 'size', 'call volume'), [tickerRows])
  const putVolumeSummary = useMemo(() => summarizeContractMetric(tickerRows.filter((trade) => contractOptionSide(trade) === 'P'), 'size', 'put volume'), [tickerRows])
  const multiRows = useMemo(() => contractRows.filter((row) => (numeric(row.leg_count) ?? 1) > 1), [contractRows])
  const sideTotals = useMemo(() => sideVolumeTotals(contractRows), [contractRows])
  const sideTotalValue = sideTotals.ask == null || sideTotals.bid == null || sideTotals.mid == null ? null : sideTotals.ask + sideTotals.bid + sideTotals.mid
  const contractHistory = useMemo(() => historicalRows.map((row, index) => {
    const previous = historicalRows[index + 1]
    const oi = nonNegativeFinite(row.open_interest_underlying ?? row.open_interest)
    const previousOi = nonNegativeFinite(previous?.open_interest_underlying ?? previous?.open_interest)
    const dte = numeric(row.dte)
    const strike = numeric(row.strike)
    const spot = numeric(row.underlying_price)
    const multi = numeric(row.leg_count)
    return { row, oiChange: oi != null && previousOi != null ? oi - previousOi : null, otm: strike != null && spot != null && spot > 0 ? Math.abs(strike / spot - 1) * 100 : null, multi: multi != null ? multi > 1 ? 'YES' : '—' : '—', dte }
  }), [historicalRows])
  const tickerSessions = useMemo(() => history.slice(-8).reverse().map((candle, index, source) => {
    const key = sessionKey(candle.timestamp)
    const sessionTrades = tickerRows.filter((trade) => sessionKey(trade.timestamp) === key)
    const sessionMetric = [...metrics].reverse().find((metric) => sessionKey(metric.timestamp) === key)
    const calls = sessionTrades.filter((trade) => contractOptionSide(trade) === 'C')
    const puts = sessionTrades.filter((trade) => contractOptionSide(trade) === 'P')
    const callVol = knownSummary(sessionMetric?.call_volume, 'Call volume') ?? summarizeContractMetric(calls, 'size', 'call volume')
    const putVol = knownSummary(sessionMetric?.put_volume, 'Put volume') ?? summarizeContractMetric(puts, 'size', 'put volume')
    const callOi = knownSummary(sessionMetric?.call_open_interest, 'Call open interest') ?? summarizeLatestOpenInterest(calls)
    const putOi = knownSummary(sessionMetric?.put_open_interest, 'Put open interest') ?? summarizeLatestOpenInterest(puts)
    const ask = summarizeContractMetric(sessionTrades.filter((trade) => sideOf(trade) === 'ASK' || sideOf(trade) === 'BUY'), 'size', 'ask-side size')
    const bid = summarizeContractMetric(sessionTrades.filter((trade) => sideOf(trade) === 'BID' || sideOf(trade) === 'SELL'), 'size', 'bid-side size')
    const neutral = summarizeContractMetric(sessionTrades.filter((trade) => !(sideOf(trade) === 'ASK' || sideOf(trade) === 'BUY' || sideOf(trade) === 'BID' || sideOf(trade) === 'SELL')), 'size', 'neutral-side size')
    const previous = source[index + 1]?.close
    const total = callVol.value != null && putVol.value != null ? callVol.value + putVol.value : null
    return { candle, callVol, putVol, callOi, putOi, ask, bid, neutral, total, oiChangePct: numeric(sessionMetric?.oi_change_pct), change: previous ? (candle.close - previous) / previous * 100 : null }
  }), [history, metrics, tickerRows])

  useModalOverlay({ active: true, rootRef: modalLayerRef, initialFocusRef: closeButton, onDismiss: onBack })

  const candlesLast = history.at(-1)
  const underlyingViews: UnderlyingView[] = ['OPTIONS VOL', 'AVG VOL', 'NET PREM', 'STRIKES', 'STOCK']
  const viewControls: Record<UnderlyingView, string[]> = {
    'OPTIONS VOL': ['CALL + PUT VOLUME', '1D', '5 MIN'],
    'AVG VOL': ['VOLUME', 'P/C', 'AVG 30D', '5 MIN'],
    'NET PREM': ['1D', '5 MIN'],
    STRIKES: ['MOST VOLUME', '1D'],
    STOCK: ['COMPARE'],
  }
  const tabs: DetailTab[] = ['SUMMARY', 'ANALYSIS', 'TIME & SALES', 'VOLUME', 'MULTI-LEGS']
  const tapeRows = tab === 'MULTI-LEGS' ? multiRows : contractRows
  const content = <div ref={modalLayerRef} className="contract-modal-layer" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onBack() }}>
  <main className="contract-detail" role="dialog" aria-modal="true" aria-labelledby="contract-detail-title" onMouseDown={(event) => event.stopPropagation()}>
    <header className="contract-detail-head">
      <div><button type="button" className="contract-back" onClick={onBack}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="m9.5 3-5 5 5 5" /></svg>{returnLabel}</button><span> / </span><TickerLogo symbol={ticker} treatment="market" size={18} /><b>{ticker}</b><span> / </span><strong>CONTRACT DETAIL</strong></div>
      <div className="contract-actions"><button type="button" onClick={() => { void copyText(contract).then((ok) => setCopyMessage(ok ? 'Contract copied.' : 'Copy unavailable. Select the contract text manually.')) }}>COPY CONTRACT</button><button type="button" className={watchlisted ? 'is-flux' : ''} onClick={() => setWatchlisted((value) => !value)}>{watchlisted ? 'WATCHLISTED' : 'WATCHLIST'}</button></div>
      <button ref={closeButton} type="button" className="contract-close" aria-label="Close contract detail" title="Close contract detail" onClick={onBack}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 3 10 10M13 3 3 13" /></svg></button>
    </header>
    <nav className="contract-detail-tabs" aria-label="Contract detail views">{tabs.map((item) => <button key={item} type="button" className={tab === item ? 'is-active' : ''} onClick={() => setTab(item)}>{item}</button>)}</nav>
    {copyMessage && <p className="contract-detail-disclaimer" role="status">{copyMessage}</p>}
    <section className="contract-identity"><div><span>CONTRACT</span><h1 id="contract-detail-title">{contract}</h1></div><div><span>{contractRows.length ? 'LATEST OBSERVED PRINT' : 'CHAIN SNAPSHOT'}</span><b>{dateTime(contractRows.at(-1)?.timestamp ?? record.timestamp)}</b></div><div><span>VENUE</span><b>{venueLabel(text(record.exchange))}</b></div><div><span>UNDERLYING SPOT</span><b>{ticker} · {amount(record.underlying_price)}</b></div><div><span>STATUS</span><b className="contract-observed">{contractRows.length ? 'OBSERVED PUBLIC PRINTS' : chainResource.refreshing ? 'UPDATING' : 'CURRENT PUBLIC SNAPSHOT'}</b></div></section>
    {tab === 'SUMMARY' && <><section className="contract-chart-grid">
      <article className="contract-panel"><header><div><h2>Contract: {contract}</h2><p>{contractRows.length ? `${contractRows.length} observed public prints for this economic contract across available venues` : historyLoading ? 'Loading public print history…' : 'No matching print history available · current public chain data'}</p></div><span>{contractRows.length ? 'RAW PRINTS' : 'CHAIN SNAPSHOT'}</span></header><div className="contract-statline"><span>VOL <b>{whole(rowVolume(record))}</b></span><span>OI <b title={openInterestSummary.reason}>{whole(openInterestSummary.value)}</b></span><span>% OTM <b>{contractHistory[0]?.otm == null ? '—' : `${amount(contractHistory[0].otm, 1)}%`}</b></span><span>AVG FILL <b title={averageFillSummary.reason}>{averageFill == null ? <Unavailable reason={averageFillSummary.reason} /> : usd(averageFill)}</b></span><span>PREM <b title={contractPremiumSummary.reason}>{contractPremium == null ? <Unavailable reason={contractPremiumSummary.reason} /> : usd(contractPremium)}</b></span></div><div className="contract-v1-legend"><span className="is-bid">BID</span><span className="is-mid">MID</span><span className="is-ask">ASK</span><span className="is-fill">AVG FILL</span></div><ContractChart points={contractChartRows} /></article>
      <article className="contract-panel contract-underlying-panel">
        <header>
          <div className="contract-underlying-head">
            <h2>{ticker}</h2>
            <nav className="contract-underlying-tabs" aria-label="Underlying chart views">
              {underlyingViews.map((item) => <button key={item} type="button" className={underlyingView === item ? 'is-active' : ''} onClick={() => setUnderlyingView(item)}>{item}</button>)}
            </nav>
          </div>
          <div className="contract-view-controls">{viewControls[underlyingView].map((item) => <span key={item}>{item}</span>)}</div>
        </header>
        <div className="contract-statline">
          <span>CALL VOL <b>{knownSummary(metrics.at(-1)?.call_volume, 'Call volume') ? whole(metrics.at(-1)?.call_volume) : renderSummary(callVolumeSummary)}</b></span>
          <span>PUT VOL <b>{knownSummary(metrics.at(-1)?.put_volume, 'Put volume') ? whole(metrics.at(-1)?.put_volume) : renderSummary(putVolumeSummary)}</b></span>
          <span>NET PREM <b className={numeric(metrics.at(-1)?.net_premium_proxy) == null ? '' : numeric(metrics.at(-1)?.net_premium_proxy)! >= 0 ? 'is-positive' : 'is-negative'}>{usd(metrics.at(-1)?.net_premium_proxy)}</b></span>
          <span>SPOT <b>{candlesLast ? amount(candlesLast.close) : '—'}</b></span>
        </div>
        {optionVolumeStatus && <p className="contract-detail-disclaimer" role="status" aria-live="polite">{optionVolumeStatus}</p>}
        <UnderlyingChart candles={underlyingView === 'STOCK' ? history : intradayHistory} chain={remoteChain} optionHistory={optionVolumeRecords} view={underlyingView} contract={record} />
      </article>
    </section>
    <section className="contract-table-grid">
      <article className="contract-table-panel contract-rich-table contract-volume-history"><header><h2>Contract Volume / OI: {contract}</h2><span>{contractRows.length ? `${historicalRows.length} OBSERVED PRINTS` : 'CURRENT CHAIN SNAPSHOT'}</span></header><table><thead><tr><th>DATE</th><th>VOL</th><th>OI</th><th>Δ OI</th><th>FILL USD</th><th>AVG FILL</th><th>VOL<br/>(30M)</th><th>BID / ASK</th><th>IV</th><th>FLOOR</th><th>SWEEP</th><th>MULTI</th><th>TOTAL PREM</th><th>% TOTAL</th></tr></thead><tbody>{contractHistory.length ? contractHistory.map(({ row, oiChange, multi }, index) => { const suppliedOiChange = numeric(row.oi_change_underlying ?? row.oi_change); const displayedOiChange = suppliedOiChange ?? oiChange; const premium = rowPremium(row); const iv = numeric(row.iv ?? row.mark_iv); return <tr key={`${text(row.timestamp)}-${index}`}><td>{dateTime(row.timestamp)}</td><td>{whole(rowVolume(row))}</td><td>{whole(row.open_interest_underlying ?? row.open_interest)}</td><td className={displayedOiChange == null ? '' : displayedOiChange >= 0 ? 'is-positive' : 'is-negative'}>{displayedOiChange == null ? '—' : `${displayedOiChange >= 0 ? '+' : ''}${whole(displayedOiChange)}`}</td><td>{usdOrDash(rowPrice(row), 'price_usd unavailable for this print.')}</td><td>{averageFill == null ? <Unavailable reason={averageFillSummary.reason} /> : usd(averageFill)}</td><td title={numeric(row.volume_30m) == null ? 'No 30-minute contract-volume observation was supplied.' : undefined}>{whole(row.volume_30m)}</td><td><Balance row={row} /></td><td>{iv == null ? '—' : `${amount(iv * (iv <= 1 ? 100 : 1), 1)}%`}</td><td>{text(row.floor, '—')}</td><td>{text(row.sweep, '—')}</td><td>{multi}</td><td>{usdOrDash(premium, 'premium_usd unavailable for this print.')}</td><td>{premium == null || contractPremium == null ? '—' : percent(premium, contractPremium)}</td></tr> }) : <tr><td colSpan={14} className="contract-no-row">NO OBSERVATIONS AVAILABLE FOR THIS CONTRACT</td></tr>}</tbody></table></article>
      <article className="contract-table-panel contract-rich-table contract-underlying-history"><header><h2>Historical {ticker} Data</h2><span>{history.length} PUBLIC CANDLE SESSIONS · {metrics.length} OPTION SNAPSHOTS</span></header><table><thead><tr><th>DATE</th><th>OPEN</th><th>HIGH</th><th>LOW</th><th>CLOSE</th><th>% CHG</th><th>P / C</th><th>VOLUME</th><th>C VOL</th><th>P VOL</th><th>VOL / 30D</th><th>BEAR / BULL</th><th>TOTAL OI</th><th>Δ OI%</th><th>C OI</th><th>P OI</th></tr></thead><tbody>{tickerSessions.length ? tickerSessions.map(({ candle, callVol: sessionCallVol, putVol: sessionPutVol, callOi, putOi, ask, bid, neutral, oiChangePct, change }) => { const rolling = history.reduce((sum, item) => sum + item.volume, 0) / Math.max(history.length, 1); const totalOi = callOi.value != null && putOi.value != null ? callOi.value + putOi.value : null; const flowDenominator = bid.value != null && ask.value != null && neutral.value != null ? bid.value + ask.value + neutral.value : null; const hasFlowBalance = flowDenominator != null && flowDenominator > 0; return <tr key={candle.timestamp}><td>{sessionDate(candle.timestamp)}</td><td>{amount(candle.open)}</td><td>{amount(candle.high)}</td><td>{amount(candle.low)}</td><td>{amount(candle.close)}</td><td className={change == null ? '' : change >= 0 ? 'is-positive' : 'is-negative'}>{change == null ? '—' : `${change >= 0 ? '+' : ''}${amount(change, 2)}%`}</td><td title={sessionCallVol.value != null && sessionPutVol.value != null && sessionCallVol.value > 0 ? 'Put volume divided by call volume.' : 'Call/put volume incomplete for this session.'}>{sessionCallVol.value != null && sessionPutVol.value != null && sessionCallVol.value > 0 ? (sessionPutVol.value / sessionCallVol.value).toFixed(2) : '—'}</td><td>{whole(candle.volume)}</td><td>{renderSummary(sessionCallVol)}</td><td>{renderSummary(sessionPutVol)}</td><td>{rolling ? (candle.volume / rolling).toFixed(2) : '—'}</td><td>{hasFlowBalance ? <span className="contract-bear-bull" title={neutral.value ? `Neutral volume retained in denominator: ${whole(neutral.value)}.` : undefined}><b style={{ width: `${bid.value! / flowDenominator * 100}%` }} /><i style={{ width: `${ask.value! / flowDenominator * 100}%` }} /></span> : <Unavailable reason="Bid/ask/neutral session volume unavailable or only neutral prints retained." />}</td><td>{totalOi == null ? <Unavailable reason="Open interest incomplete for this session." /> : whole(totalOi)}</td><td className={oiChangePct == null ? '' : oiChangePct >= 0 ? 'is-positive' : 'is-negative'}>{oiChangePct == null ? '—' : `${oiChangePct >= 0 ? '+' : ''}${amount(oiChangePct, 2)}%`}</td><td>{renderSummary(callOi)}</td><td>{renderSummary(putOi)}</td></tr> }) : <tr><td colSpan={16} className="contract-no-row">{candleError ? candleError.toUpperCase() : 'LOADING PUBLIC CANDLE HISTORY…'}</td></tr>}</tbody></table></article>
    </section></>}
    {tab === 'ANALYSIS' && <section className="contract-chart-grid">
      <article className="contract-panel"><header><div><h2>Contract analytics</h2><p>Venue fields and observed prints for the selected contract.</p></div><span>OBSERVED ONLY</span></header><dl className="contract-analysis-list"><div><dt>Instrument</dt><dd>{contract}</dd></div><div><dt>Venue</dt><dd>{venueLabel(text(record.exchange))}</dd></div><div><dt>Side totals</dt><dd><span className="is-negative">Bid {whole(sideTotals.bid)}</span> / Mid {whole(sideTotals.mid)} / <span className="is-positive">Ask {whole(sideTotals.ask)}</span></dd></div><div><dt>Bid / ask USD</dt><dd>{usdOrDash(record.bid_usd, 'bid_usd unavailable for this contract.')} / {usdOrDash(record.ask_usd, 'ask_usd unavailable for this contract.')}</dd></div><div><dt>IV</dt><dd>{numeric(record.iv ?? record.mark_iv) == null ? '—' : `${amount((numeric(record.iv ?? record.mark_iv) ?? 0) * ((numeric(record.iv ?? record.mark_iv) ?? 0) <= 1 ? 100 : 1), 2)}%`}</dd></div><div><dt>Observed premium</dt><dd>{contractPremium == null ? <Unavailable reason={contractPremiumSummary.reason} /> : usd(contractPremium)}</dd></div></dl></article>
      <article className="contract-panel"><header><div><h2>Contract print path</h2><p>Fill price and size sequence with point tooltips.</p></div><span>PRICE + SIZE</span></header><ContractChart points={contractChartRows} /></article>
    </section>}
    {tab === 'VOLUME' && <section className="contract-chart-grid">
      <article className="contract-panel"><header><div><h2>Contract volume</h2><p>{contractRows.length} observed prints · Bid/Mid/Ask split.</p></div><span>CONTRACT</span></header><div className="contract-statline"><span>BID <b>{whole(sideTotals.bid)}</b></span><span>MID <b>{whole(sideTotals.mid)}</b></span><span>ASK <b>{whole(sideTotals.ask)}</b></span><span>TOTAL <b>{whole(sideTotalValue)}</b></span></div><ContractChart points={contractChartRows} /></article>
      <article className="contract-panel"><header><div><h2>{ticker} public flow</h2><p>{history.length ? `${history.length} candle sessions · ${tickerRows.filter(isObservedPrint).length} observed option prints` : candleError ?? 'Loading public candle context…'}</p></div><span>UNDERLYING</span></header><div className="contract-statline"><span>CALL VOL <b>{knownSummary(metrics.at(-1)?.call_volume, 'Call volume') ? whole(metrics.at(-1)?.call_volume) : renderSummary(callVolumeSummary)}</b></span><span>PUT VOL <b>{knownSummary(metrics.at(-1)?.put_volume, 'Put volume') ? whole(metrics.at(-1)?.put_volume) : renderSummary(putVolumeSummary)}</b></span><span>SPOT <b>{candlesLast ? amount(candlesLast.close) : '—'}</b></span><span>PRINTS <b>{tickerRows.filter(isObservedPrint).length}</b></span></div>{optionVolumeStatus && <p className="contract-detail-disclaimer" role="status" aria-live="polite">{optionVolumeStatus}</p>}<UnderlyingChart candles={intradayHistory} chain={remoteChain} optionHistory={optionVolumeRecords} view="OPTIONS VOL" contract={record} /></article>
    </section>}
    {(tab === 'TIME & SALES' || tab === 'MULTI-LEGS') && <section className="contract-table-grid contract-table-grid-single">
      <article className="contract-table-panel contract-rich-table"><header><h2>{tab === 'MULTI-LEGS' ? 'Observed Multi-Leg Prints' : 'Time & Sales'}: {contract}</h2><span>{tapeRows.length} OBSERVED PRINTS</span></header><table><thead><tr><th>TIME</th><th>VENUE</th><th>SIDE</th><th>FILL USD</th><th>SIZE</th><th>PREMIUM USD</th><th>BID USD</th><th>ASK USD</th><th>OI</th><th>LEGS</th><th>IV</th><th>SPOT</th></tr></thead><tbody>{tapeRows.length ? [...tapeRows].reverse().map((row, index) => <tr key={`${text(row.timestamp)}-${index}`}><td>{dateTime(row.timestamp)}</td><td>{venueLabel(text(row.exchange))}</td><td className={sideOf(row) === 'ASK' || sideOf(row) === 'BUY' ? 'is-positive' : sideOf(row) === 'BID' || sideOf(row) === 'SELL' ? 'is-negative' : ''}>{sideOf(row) || '—'}</td><td>{usdOrDash(row.price_usd, 'price_usd unavailable for this print.')}</td><td>{whole(rowPrintSize(row))}</td><td>{usdOrDash(row.premium_usd, 'premium_usd unavailable for this print.')}</td><td>{usdOrDash(row.bid_usd, 'bid_usd unavailable for this print.')}</td><td>{usdOrDash(row.ask_usd, 'ask_usd unavailable for this print.')}</td><td>{whole(nonNegativeFinite(row.open_interest_underlying ?? row.open_interest))}</td><td>{whole(nonNegativeFinite(row.leg_count))}</td><td>{numeric(row.iv ?? row.mark_iv) == null ? '—' : `${amount((numeric(row.iv ?? row.mark_iv) ?? 0) * ((numeric(row.iv ?? row.mark_iv) ?? 0) <= 1 ? 100 : 1), 1)}%`}</td><td>{amount(row.underlying_price)}</td></tr>) : <tr><td colSpan={12} className="contract-no-row">{tab === 'MULTI-LEGS' ? 'NO MULTI-LEG PRINTS AVAILABLE FOR THIS CONTRACT' : 'NO TIME & SALES PRINTS AVAILABLE FOR THIS CONTRACT'}</td></tr>}</tbody></table></article>
    </section>}
    <p className="contract-detail-disclaimer">This view keeps only observed public prints, public candles and source-provided fields. It does not infer dealer positioning or create trade recommendations.</p>
  </main>
  </div>
  return createPortal(content, document.body)
}
