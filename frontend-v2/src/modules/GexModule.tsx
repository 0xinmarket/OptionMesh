import { useUiState, validUiExpiry } from '../lib/uiSession'
import { venueLabel } from '../lib/venueLabel'
import { toggleRawVenueSelection } from '../lib/rawVenueSelection'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AxisBottom, AxisLeft, AxisRight } from '@visx/axis'
import { curveMonotoneX } from '@visx/curve'
import { LinePath } from '@visx/shape'
import { scaleLinear, scaleTime } from '@visx/scale'
import type { Candle, Candles, ChainRecord, ChainSnapshot, DataMode, InstrumentCatalog } from '../lib/api'
import type { CandleStreamState } from '../lib/realtimeCandles'
import { compact, money, terminalTime } from '../lib/format'
import { gexHeatDatasetKey, gexHeatPriceDomain, relativePricePadding } from '../lib/gexHeatDomain'
import { nextInitialTicker } from '../lib/gexTickerRouting'
import { optionMeshSvgWatermark } from '../lib/chartWatermark'
import { candlesResource, catalogResource, volatilityChainResource } from '../lib/marketResources'
import { useTerminalResource } from '../lib/terminalStore'
import { useRealtimeCandles } from '../lib/useRealtimeCandles'
import { useMarketUpdateRefresh } from '../lib/useMarketUpdates'
import { TickerLogo } from '../components/TickerLogo'
import './gex-module.css'

const viewPublications = ['chain']

type Greek = 'gamma' | 'delta' | 'vanna' | 'charm'
type Tab = 'summary' | 'spot' | Greek
type GexControl = 'expiry' | 'strikes' | 'columns' | 'density'
type GexColumns = 'FULL' | 'CORE'
type GexDensity = 'COMFORTABLE' | 'COMPACT'
type Exposure = { strike: number; expiry: string; dte: number; isCall: boolean; gex: number; dex: number; vex: number; cex: number; oiNotional: number | null; venues: string[]; staleVenues: string[]; observedAt: string | null }
type Bucket = { strike: number; call: number | null; put: number | null; net: number; oiNotional: number | null; oiNotionalPartial: boolean; venues: string[]; staleVenues: string[]; freshestAt: string | null }
type Level = { name: string; strike: number; value: number; tone: 'support' | 'resistance' | 'accel' | 'short' | 'absolute' | 'flip' | 'spot'; intensity: number }
type Size = { width: number; height: number }
type GexWarmup = Partial<{ raw: ChainSnapshot; aggregate: ChainSnapshot; candles: Candles }>
type Domain = [number, number]

const metricCopy: Record<Greek, string> = { gamma: 'Gamma', delta: 'Delta', vanna: 'Vanna', charm: 'Charm' }
const metricUnit: Record<Greek, string> = { gamma: 'USD Δ / 1% spot', delta: 'USD Δ', vanna: 'USD Δ / IV point', charm: 'USD Δ / day' }
const metricKey: Record<Greek, keyof Pick<Exposure, 'gex' | 'dex' | 'vex' | 'cex'>> = { gamma: 'gex', delta: 'dex', vanna: 'vex', charm: 'cex' }
const signal = { positive: '#35e6a3', negative: '#ff5574' }
const barchartExposure = { positive: signal.positive, negative: signal.negative, aggregate: '#607fff', flip: '#ff5574', lastPrice: '#5f75ec' }
const gexTickerPriority = ['BTC', 'ETH', 'SOL']
const normalizeGexTicker = (value: string) => value.toUpperCase().replace(/[^A-Z0-9]/g, '').replace(/^(1000|1M)/, '')
const hue: Record<Level['tone'], string> = { support: signal.positive, resistance: '#f5af00', accel: signal.negative, short: signal.negative, absolute: signal.negative, flip: '#9d7aff', spot: '#2f9dfb' }
const emptyCandles = (symbol: string, interval = '1d'): Candles => ({ symbol, interval, source: 'PUBLIC', records: [] })

export function gexFinite(value: unknown): number | null {
  if (value == null || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

function finite(value: unknown, fallback = Number.NaN) {
  return gexFinite(value) ?? fallback
}

export function gexOptionSide(record: Pick<ChainRecord, 'option_type'>): 'call' | 'put' | null {
  const value = String(record.option_type ?? '').trim().toUpperCase()
  if (value === 'C' || value === 'CALL') return 'call'
  if (value === 'P' || value === 'PUT') return 'put'
  return null
}

export function gexTickerCatalog(catalog: InstrumentCatalog | null | undefined) {
  const symbols = new Set<string>(gexTickerPriority)
  Object.keys(catalog?.coverage ?? {}).forEach((value) => {
    const symbol = normalizeGexTicker(value)
    if (symbol && !['USD', 'USDC', 'USDT'].includes(symbol) && /^[A-Z0-9]{2,12}$/.test(symbol)) symbols.add(symbol)
  })
  return [...symbols].sort((left, right) => {
    const leftPriority = gexTickerPriority.indexOf(left)
    const rightPriority = gexTickerPriority.indexOf(right)
    if (leftPriority >= 0 || rightPriority >= 0) return (leftPriority < 0 ? 99 : leftPriority) - (rightPriority < 0 ? 99 : rightPriority)
    return left.localeCompare(right)
  })
}

export function gexAge(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return 'age unknown'
  const seconds = Math.max(0, Math.round(value))
  if (seconds < 60) return `${seconds}s old`
  if (seconds < 3_600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s old`
  return `${Math.floor(seconds / 3_600)}h ${Math.floor(seconds % 3_600 / 60)}m old`
}

export function gexSnapshotTime(snapshot: ChainSnapshot | null | undefined) {
  const value = snapshot?.updated_at
  return value ? terminalTime(value) : 'time unknown'
}

export function gexExposureCoverage(snapshot: ChainSnapshot | null | undefined) {
  const coverage = snapshot?.meta?.exposure_coverage
  const venues = (values: string[] | undefined) => [...new Set((values ?? []).map((venue) => venue.trim().toUpperCase()).filter(Boolean))]
  const firstReported = (...values: Array<string[] | undefined>) => values.map(venues).find((value) => value.length) ?? []
  const connected = coverage ? venues(coverage.connected_venues) : firstReported(snapshot?.fresh_venues, snapshot?.venues)
  const contributors = coverage ? venues(coverage.contributor_venues) : firstReported(snapshot?.venues, snapshot?.fresh_venues)
  return { connected, contributors, count: contributors.length, totalRows: gexFinite(coverage?.total_rows), eligibleRows: gexFinite(coverage?.eligible_rows) }
}

export function gexPreferredSnapshot(candidate: ChainSnapshot | null, retained: ChainSnapshot | null) {
  if (!candidate || !retained) return candidate ?? retained
  // Missing optional fields must not freeze a newer factual observation.
  if (candidate.records?.length && Date.parse(candidate.updated_at ?? '') > Date.parse(retained.updated_at ?? '')) return candidate
  const state = (snapshot: ChainSnapshot) => String(snapshot.meta?.data_state ?? snapshot.sync_state ?? snapshot.state ?? '').toUpperCase()
  const isDegraded = (snapshot: ChainSnapshot) => !snapshot.records?.length || ['PARTIAL', 'STALE'].includes(state(snapshot)) || String(snapshot.freshness ?? '').toUpperCase() === 'CACHE_FALLBACK' || Boolean(snapshot.retained_venues?.length || snapshot.failed_venues?.length)
  const isLiveComplete = (snapshot: ChainSnapshot) => {
    const freshness = String(snapshot.freshness ?? '').toUpperCase()
    return (freshness === 'LIVE' || (!freshness && ['LIVE', 'READY'].includes(state(snapshot)))) && !isDegraded(snapshot)
  }
  return isDegraded(candidate) && isLiveComplete(retained) ? retained : candidate
}

export function gexCurrentAge(snapshot: ChainSnapshot | null | undefined, now = Date.now()) {
  const observedAt = Date.parse(snapshot?.updated_at ?? '')
  if (Number.isFinite(observedAt)) return Math.max(0, (now - observedAt) / 1_000)
  const publishedAt = Date.parse(snapshot?.published_at ?? '')
  if (Number.isFinite(publishedAt)) return Math.max(0, (now - publishedAt) / 1_000)
  const generatedAt = Date.parse(snapshot?.meta?.generated_at ?? '')
  if (Number.isFinite(generatedAt)) return Math.max(0, (now - generatedAt) / 1_000)
  const baseline = gexFinite(snapshot?.data_age_seconds)
  return baseline
}

function gexObservationAge(snapshot: ChainSnapshot | null | undefined, now = Date.now()) {
  const baseline = gexFinite(snapshot?.data_age_seconds)
  const publishedAt = Date.parse(snapshot?.published_at ?? '')
  if (baseline != null && Number.isFinite(publishedAt)) return Math.max(0, baseline + (now - publishedAt) / 1_000)
  return baseline
}

export function gexDataState(snapshot: ChainSnapshot | null | undefined, loading: boolean, _refreshing: boolean, error: string | null, now = Date.now()) {
  if (error && snapshot) return `LAST AVAILABLE · ${gexSnapshotTime(snapshot)} · UPDATE FAILED`
  if (error) return 'ERROR'
  const freshness = String(snapshot?.freshness ?? '').toUpperCase()
  const age = freshness === 'DELAYED' ? gexObservationAge(snapshot, now) : gexCurrentAge(snapshot, now)
  const dataState = String(snapshot?.meta?.data_state ?? snapshot?.sync_state ?? snapshot?.state ?? '').toUpperCase()
  if (freshness === 'CACHE_FALLBACK') return `LAST AVAILABLE · ${gexSnapshotTime(snapshot)}`
  if (freshness === 'DELAYED') return `LAST AVAILABLE · ${gexSnapshotTime(snapshot)}`
  if (freshness === 'PARTIAL' && Boolean(snapshot?.retained_venues?.length || snapshot?.failed_venues?.length)) return `LAST AVAILABLE · ${gexSnapshotTime(snapshot)}`
  if (['STALE', 'ERROR', 'FAILED'].includes(dataState)) return `LAST AVAILABLE · ${gexSnapshotTime(snapshot)}`
  if (_refreshing && snapshot) return 'UPDATING'
  if (snapshot && gexExposureCoverage(snapshot).count > 0 && age != null && age <= 120) return `LIVE · ${gexExposureCoverage(snapshot).count} EXPOSURE SOURCES`
  if (freshness === 'LIVE' && age != null) return `LAST AVAILABLE · ${gexSnapshotTime(snapshot)}`
  if (loading && !snapshot) return 'UPDATING'
  return snapshot ? `LAST AVAILABLE · ${gexSnapshotTime(snapshot)}` : 'UPDATING'
}

export function gexVisibleDataState(candidate: ChainSnapshot | null, displayed: ChainSnapshot | null, loading: boolean, refreshing: boolean, error: string | null, now = Date.now()) {
  if (candidate && displayed && candidate !== displayed) return `LAST AVAILABLE · ${gexSnapshotTime(displayed)}`
  return gexDataState(displayed, loading, refreshing, error, now)
}

export function gexPriceState(streamState: CandleStreamState, lastTickAt: number | null, now = Date.now()) {
  if (streamState === 'CLOSED' || streamState === 'RECONNECTING') return 'PRICE RECONNECTING'
  if (lastTickAt == null || !Number.isFinite(lastTickAt)) return 'PRICE CONNECTING'
  if (!['CONNECTED', 'LIVE', 'WAITING'].includes(streamState)) return `PRICE DELAYED · LAST TICK ${terminalTime(lastTickAt)}`
  if (now - lastTickAt <= 90_000) return 'PRICE LIVE'
  return `PRICE DELAYED · LAST TICK ${terminalTime(lastTickAt)}`
}

function gexStateClass(label: string) {
  if (label.includes('ERROR') || label.includes('FAILED')) return 'is-error'
  if (label.includes('LIMITED') || label.includes('DELAYED') || label.includes('LAST AVAILABLE') || label.includes('UPDATING')) return 'is-loading'
  return ''
}

function median(values: number[]) {
  const ordered = values.filter(Number.isFinite).sort((left, right) => left - right)
  return ordered.length ? ordered[Math.floor(ordered.length / 2)] : Number.NaN
}

function formatDate(value: Date) {
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short' }).format(value)
}

function formatChartMonth(value: Date) {
  return new Intl.DateTimeFormat('en-GB', { month: 'short', year: '2-digit' }).format(value).replace(' ', " '")
}

function priceLabel(value: number) {
  return new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)
}

function priceTagWidth(value: number) {
  return Math.max(58, Math.min(82, priceLabel(value).length * 5.8 + 14))
}

function formatOiUpdate(value?: string | null) {
  const date = value ? new Date(value) : null
  return date && Number.isFinite(date.getTime()) ? `${new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).format(date)} · ${terminalTime(date)}` : '—'
}

export function exposureRows(records: ChainRecord[]): Exposure[] {
  return records.flatMap((record) => {
    const side = gexOptionSide(record)
    if (!side) return []
    const strike = gexFinite(record.strike)
    if (!(strike != null && strike > 0)) return []
    const gex = gexFinite(record.gex) ?? Number.NaN
    const dex = gexFinite(record.dex) ?? Number.NaN
    const vex = gexFinite(record.vex) ?? Number.NaN
    const cex = gexFinite(record.cex) ?? Number.NaN
    if (![gex, dex, vex, cex].some(Number.isFinite)) return []
    const notional = gexFinite(record.oi_notional_usd)
    const venues = String(record.venues ?? record.all_venues ?? record.exchange ?? '').split(/[,:|]/).map((value) => value.trim().toUpperCase()).filter(Boolean)
    const aggregateStaleVenues = String(record.stale_venues ?? '').split(/[,:|]/).map((value) => value.trim().toUpperCase()).filter(Boolean)
    const rowFreshness = String(record.row_freshness ?? '').toUpperCase()
    const stale = record.is_stale === true || record.aggregate_is_stale === true || (Boolean(rowFreshness) && rowFreshness !== 'FRESH')
    const observed = [record.freshest_timestamp, record.observed_at, record.updated_at, record.timestamp].find((value) => typeof value === 'string' && Number.isFinite(Date.parse(value)))
    return [{ strike, expiry: String(record.expiry ?? ''), dte: gexFinite(record.dte) ?? Number.NaN, isCall: side === 'call', gex, dex, vex, cex, oiNotional: notional != null && notional >= 0 ? notional : null, venues, staleVenues: aggregateStaleVenues.length ? aggregateStaleVenues : stale ? venues : [], observedAt: typeof observed === 'string' ? observed : null }]
  })
}

export function bucketsFor(rows: Exposure[], metric: Greek) {
  const key = metricKey[metric]
  const grouped = new Map<number, Bucket>()
  rows.forEach((row) => {
    const value = row[key]
    if (!Number.isFinite(value)) return
    const current = grouped.get(row.strike) ?? { strike: row.strike, call: null, put: null, net: 0, oiNotional: null, oiNotionalPartial: false, venues: [], staleVenues: [], freshestAt: null }
    if (row.isCall) current.call = (current.call ?? 0) + value
    else current.put = (current.put ?? 0) + value
    current.net += value
    if (row.oiNotional == null || current.oiNotionalPartial) {
      current.oiNotional = null
      current.oiNotionalPartial = true
    } else {
      current.oiNotional = (current.oiNotional ?? 0) + row.oiNotional
    }
    current.venues = [...new Set([...current.venues, ...row.venues])]
    current.staleVenues = [...new Set([...current.staleVenues, ...row.staleVenues])]
    if (row.observedAt && (!current.freshestAt || Date.parse(row.observedAt) > Date.parse(current.freshestAt))) current.freshestAt = row.observedAt
    grouped.set(row.strike, current)
  })
  return [...grouped.values()].sort((left, right) => left.strike - right.strike)
}

function metricMethod(metric: Greek) {
  return `Modeled Black-Scholes ${metricCopy[metric]} exposure from public OI/IV · ${metricUnit[metric]} · calls + / puts − proxy.`
}

function bucketEvidence(row: Bucket) {
  const contributors = row.venues.length ? row.venues.map(venueLabel).join(', ') : 'venue unspecified'
  const retained = row.staleVenues.length ? ` · retained/stale: ${row.staleVenues.map(venueLabel).join(', ')}` : ''
  const timestamp = row.freshestAt ? ` · newest: ${terminalTime(row.freshestAt)}` : ''
  return `Contributors: ${contributors}${retained}${timestamp}`
}

function snapshotEvidence(snapshot: ChainSnapshot | null | undefined) {
  const fresh = snapshot?.fresh_venues?.map((venue) => venueLabel(venue)) ?? []
  const retained = snapshot?.retained_venues?.map((venue) => venueLabel(venue)) ?? []
  const failed = snapshot?.failed_venues?.map((venue) => venueLabel(venue)) ?? []
  return [fresh.length ? `Fresh: ${fresh.join(', ')}` : null, retained.length ? `Retained: ${retained.join(', ')}` : null, failed.length ? `Unavailable: ${failed.join(', ')}` : null].filter(Boolean).join(' · ')
}

function nearest(values: Bucket[], spot: number, count: number) {
  return [...values].sort((left, right) => Math.abs(left.strike - spot) - Math.abs(right.strike - spot)).slice(0, count).sort((left, right) => left.strike - right.strike)
}

function useSize<T extends HTMLElement>() {
  const [element, setElement] = useState<T | null>(null)
  const ref = useCallback((node: T | null) => setElement(node), [])
  const [size, setSize] = useState<Size>({ width: 0, height: 0 })
  useLayoutEffect(() => {
    if (!element) return undefined
    let frame = 0
    let settleFrames = 0
    const update = (rect?: DOMRectReadOnly) => {
      const width = Math.round(rect?.width ?? element.getBoundingClientRect().width)
      const height = Math.round(rect?.height ?? element.getBoundingClientRect().height)
      if (width <= 0 || height <= 0) return false
      setSize((current) => current.width === width && current.height === height ? current : { width, height })
      return true
    }
    const settle = () => {
      update()
      settleFrames += 1
      if (settleFrames < 120) frame = requestAnimationFrame(settle)
    }
    settle()
    const observer = new ResizeObserver(([entry]) => update(entry?.contentRect))
    observer.observe(element)
    const visibilityObserver = new IntersectionObserver(([entry]) => {
      if (entry?.isIntersecting) {
        settleFrames = 0
        cancelAnimationFrame(frame)
        frame = requestAnimationFrame(settle)
      }
    })
    visibilityObserver.observe(element)
    const onVisibility = () => {
      if (document.hidden) return
      settleFrames = 0
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(settle)
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      cancelAnimationFrame(frame)
      document.removeEventListener('visibilitychange', onVisibility)
      visibilityObserver.disconnect()
      observer.disconnect()
    }
  }, [element])
  return [ref, size] as const
}

function strongestLevels(buckets: Bucket[], spot: number, gammaFlip?: number | null): Level[] {
  const positive = buckets.filter((bucket) => bucket.net > 0)
  const negative = buckets.filter((bucket) => bucket.net < 0)
  const largest = (rows: Bucket[]) => [...rows].sort((left, right) => Math.abs(right.net) - Math.abs(left.net))[0]
  const call = largest(positive.filter((bucket) => bucket.strike >= spot)) ?? largest(positive)
  const put = largest(negative.filter((bucket) => bucket.strike <= spot)) ?? largest(negative)
  const accel = largest(negative.filter((bucket) => bucket.strike > spot && bucket.strike !== put?.strike))
  const maximum = Math.max(1, ...buckets.map((bucket) => Math.abs(bucket.net)))
  const withStrength = (bucket: Bucket | undefined, name: string, tone: Level['tone']) => bucket ? { name, strike: bucket.strike, value: bucket.net, tone, intensity: Math.max(.18, Math.abs(bucket.net) / maximum) } : null
  return [
    withStrength(put, 'Put Wall', 'support'),
    withStrength(call, 'Call Wall', 'resistance'),
    withStrength(accel, 'Accel', 'accel'),
    Number.isFinite(gammaFlip) ? { name: 'Gamma Flip', strike: Number(gammaFlip), value: 0, tone: 'flip' as const, intensity: .58 } : null,
    spot > 0 ? { name: 'Spot', strike: spot, value: 0, tone: 'spot' as const, intensity: 1 } : null,
  ].filter((level): level is Level => level != null)
}

function heatZoneLevels(buckets: Bucket[], spot: number, gammaFlip?: number | null): Level[] {
  const maximum = Math.max(1, ...buckets.map((bucket) => Math.abs(bucket.net)))
  const selected: Level[] = []
  const ranked = (rows: Bucket[]) => [...rows].sort((left, right) => Math.abs(right.net) - Math.abs(left.net))
  const positive = ranked(buckets.filter((bucket) => bucket.net > 0)).slice(0, 8)
  const negative = ranked(buckets.filter((bucket) => bucket.net < 0)).slice(0, 8)
  positive.forEach((bucket, index) => selected.push({ name: `Call Zone ${index + 1}`, strike: bucket.strike, value: bucket.net, tone: 'resistance', intensity: Math.max(.239, Math.abs(bucket.net) / maximum) }))
  negative.forEach((bucket, index) => selected.push({ name: `Short Zone ${index + 1}`, strike: bucket.strike, value: bucket.net, tone: index === 0 ? 'accel' : 'short', intensity: Math.max(.239, Math.abs(bucket.net) / maximum) }))
  const absolute = ranked(buckets)[0]
  const putWall = ranked(buckets.filter((bucket) => bucket.net < 0 && bucket.strike <= spot))[0]
  if (putWall) selected.push({ name: 'Put Wall', strike: putWall.strike, value: putWall.net, tone: 'support', intensity: Math.max(.72, Math.abs(putWall.net) / maximum) })
  if (absolute) selected.push({ name: 'Abs Gamma', strike: absolute.strike, value: absolute.net, tone: 'absolute', intensity: 1 })
  if (Number.isFinite(gammaFlip)) selected.push({ name: 'Gamma Flip', strike: Number(gammaFlip), value: 0, tone: 'flip', intensity: .58 })
  if (spot > 0) selected.push({ name: 'Spot', strike: spot, value: 0, tone: 'spot', intensity: 1 })
  return selected
}

function clamp(value: number, minimum: number, maximum: number) {
  return Math.min(maximum, Math.max(minimum, value))
}

function boundedDomain(domain: Domain, minimum: number, maximum: number, pivot: number, scale: number, minimumSpan: number): Domain {
  const allowedSpan = Math.max(.000_001, maximum - minimum)
  const span = clamp((domain[1] - domain[0]) * scale, Math.min(minimumSpan, allowedSpan), allowedSpan)
  let lower = pivot - (pivot - domain[0]) * (span / (domain[1] - domain[0]))
  let upper = lower + span
  if (lower < minimum) { upper += minimum - lower; lower = minimum }
  if (upper > maximum) { lower -= upper - maximum; upper = maximum }
  return [clamp(lower, minimum, maximum - span), clamp(upper, minimum + span, maximum)]
}

function scaledDomain(domain: Domain, pivot: number, scale: number, minimumSpan: number, maximumSpan: number): Domain {
  const currentSpan = Math.max(domain[1] - domain[0], Number.EPSILON)
  const span = clamp(currentSpan * scale, minimumSpan, maximumSpan)
  const ratio = clamp((pivot - domain[0]) / currentSpan, 0, 1)
  return [pivot - span * ratio, pivot + span * (1 - ratio)]
}

function translatedDomain(domain: Domain, minimum: number, maximum: number, amount: number): Domain {
  const span = domain[1] - domain[0]
  const lower = clamp(domain[0] + amount, minimum, maximum - span)
  return [lower, lower + span]
}

function pointerInSvg(event: React.PointerEvent<SVGSVGElement>, width: number, height: number) {
  const rect = event.currentTarget.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  return { x: (event.clientX - rect.left) * (width / rect.width), y: (event.clientY - rect.top) * (height / rect.height) }
}

function useYAxisDragScale(autoDomain: Domain) {
  const [manualDomain, setManualDomain] = useState<Domain | null>(null)
  const dragRef = useRef<{ clientY: number; domain: Domain } | null>(null)
  const [dragging, setDragging] = useState(false)
  const activeDomain = manualDomain ?? autoDomain

  const release = useCallback((event: React.PointerEvent<SVGRectElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
    dragRef.current = null
    setDragging(false)
  }, [])

  const bind = {
    onPointerDown: (event: React.PointerEvent<SVGRectElement>) => {
      event.preventDefault()
      event.stopPropagation()
      event.currentTarget.setPointerCapture(event.pointerId)
      dragRef.current = { clientY: event.clientY, domain: activeDomain }
      setDragging(true)
    },
    onPointerMove: (event: React.PointerEvent<SVGRectElement>) => {
      const drag = dragRef.current
      if (!drag) return
      event.preventDefault()
      event.stopPropagation()
      const autoSpan = Math.max(Math.abs(autoDomain[1] - autoDomain[0]), .000_001)
      const startSpan = Math.max(Math.abs(drag.domain[1] - drag.domain[0]), .000_001)
      const span = clamp(startSpan * Math.exp((event.clientY - drag.clientY) * .009), autoSpan * .055, autoSpan * 12)
      const center = (drag.domain[0] + drag.domain[1]) / 2
      setManualDomain([center - span / 2, center + span / 2])
    },
    onPointerUp: release,
    onPointerCancel: release,
    onDoubleClick: (event: React.MouseEvent<SVGRectElement>) => {
      event.preventDefault()
      event.stopPropagation()
      setManualDomain(null)
    },
  }

  const onWheel = useCallback((event: React.WheelEvent<SVGSVGElement>) => {
    event.preventDefault()
    event.stopPropagation()
    const autoSpan = Math.max(Math.abs(autoDomain[1] - autoDomain[0]), .000_001)
    const factor = Math.exp(clamp(event.deltaY, -160, 160) * .0027)
    setManualDomain((currentManual) => {
      const current = currentManual ?? autoDomain
      const center = (current[0] + current[1]) / 2
      return scaledDomain(current, center, factor, autoSpan * .055, autoSpan * 12)
    })
  }, [autoDomain])

  const onKeyDown = useCallback((event: React.KeyboardEvent<SVGRectElement>) => {
    if (event.key === 'Home' || event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      setManualDomain(null)
      return
    }
    const scale = event.key === 'ArrowUp' ? .85 : event.key === 'ArrowDown' ? 1.18 : null
    if (scale == null) return
    event.preventDefault()
    const autoSpan = Math.max(Math.abs(autoDomain[1] - autoDomain[0]), .000_001)
    setManualDomain((currentManual) => {
      const current = currentManual ?? autoDomain
      const center = (current[0] + current[1]) / 2
      return scaledDomain(current, center, scale, autoSpan * .055, autoSpan * 12)
    })
  }, [autoDomain])

  return { activeDomain, bind: { ...bind, tabIndex: 0, role: 'button', onKeyDown }, dragging, onWheel }
}

function GammaHeatMap({ candles, levels, symbol, controlsHost }: { candles: Candle[]; levels: Level[]; symbol: string; controlsHost?: HTMLElement | null }) {
  const [frame, size] = useSize<HTMLDivElement>()
  const svgRef = useRef<SVGSVGElement>(null)
  const dragRef = useRef<{ x: number; y: number; xDomain: Domain; yDomain: Domain } | null>(null)
  const axisDragRef = useRef<{ clientY: number; domain: Domain } | null>(null)
  const xAxisDragRef = useRef<{ clientX: number; domain: Domain } | null>(null)
  const [xDomain, setXDomain] = useState<Domain | null>(null)
  const [yDomain, setYDomain] = useState<Domain | null>(null)
  const [dragging, setDragging] = useState(false)
  const [tooltip, setTooltip] = useState<{ x: number; y: number; candle: Candle } | null>(null)
  const renderedSymbol = useRef(symbol)
  const valid = useMemo(() => candles.filter((candle) => Number.isFinite(Date.parse(candle.timestamp)) && Number.isFinite(candle.close)), [candles])
  const bounds = useMemo(() => {
    return {
      x: [Date.parse(valid[0]?.timestamp ?? ''), Date.parse(valid.at(-1)?.timestamp ?? '')] as Domain,
      y: gexHeatPriceDomain(valid, levels) as Domain,
    }
  }, [levels, valid])
  const datasetKey = useMemo(() => gexHeatDatasetKey(symbol, valid, levels), [levels, symbol, valid])
  const width = Math.max(size.width, 500)
  const height = Math.max(size.height, 380)
  const margin = { top: 18, right: 76, bottom: 38, left: 15 }
  const plotWidth = Math.max(1, width - margin.left - margin.right)
  const plotHeight = Math.max(1, height - margin.top - margin.bottom)
  const recentBounds = useMemo(() => {
    const sourceSpan = bounds.x[1] - bounds.x[0]
    const window = Math.min(45 * 86_400_000, sourceSpan)
    const start = Math.max(bounds.x[0], bounds.x[1] - window)
    const recent = valid.filter((candle) => Date.parse(candle.timestamp) >= start)
    const priceMin = Math.min(...recent.map((candle) => candle.close))
    const priceMax = Math.max(...recent.map((candle) => candle.close))
    const priceSpan = Math.max(1, priceMax - priceMin)
    const reference = Math.max(1, Math.abs(priceMax || priceMin || 1))
    const relevancePadding = relativePricePadding(priceSpan, reference, .22, .018)
    const retainedLevels = levels.filter((level) => level.strike >= priceMin - relevancePadding && level.strike <= priceMax + relevancePadding).map((level) => level.strike)
    const visibleMinimum = Math.min(priceMin, ...retainedLevels)
    const visibleMaximum = Math.max(priceMax, ...retainedLevels)
    const visibleSpan = Math.max(1, visibleMaximum - visibleMinimum)
    const axisPadding = relativePricePadding(visibleSpan, reference, .16, .018)
    return { x: [start, bounds.x[1]] as Domain, y: [visibleMinimum - axisPadding, visibleMaximum + axisPadding] as Domain }
  }, [bounds.x, levels, valid])
  const activeX = xDomain ?? recentBounds.x
  const activeY = yDomain ?? recentBounds.y
  const x = useMemo(() => scaleTime({ domain: [new Date(activeX[0]), new Date(activeX[1])], range: [margin.left, margin.left + plotWidth] }), [activeX, plotWidth])
  const y = useMemo(() => scaleLinear({ domain: activeY, range: [margin.top + plotHeight, margin.top] }), [activeY, plotHeight])
  const yBounds = useMemo<Domain>(() => { const span = bounds.y[1] - bounds.y[0]; return [bounds.y[0] - span * .65, bounds.y[1] + span * .65] }, [bounds.y])

  useEffect(() => {
    if (renderedSymbol.current === datasetKey) return
    renderedSymbol.current = datasetKey
    setXDomain(null)
    setYDomain(null)
    setTooltip(null)
  }, [datasetKey])
  const resetZoom = useCallback(() => { setXDomain(recentBounds.x); setYDomain(recentBounds.y); setTooltip(null) }, [recentBounds.x, recentBounds.y])
  const showFullHistory = useCallback(() => { setXDomain(bounds.x); setYDomain(bounds.y); setTooltip(null) }, [bounds.x, bounds.y])
  const pointFor = useCallback((clientX: number, clientY: number) => {
    const node = svgRef.current
    if (!node) return null
    const rect = node.getBoundingClientRect()
    if (!rect.width || !rect.height) return null
    return { x: (clientX - rect.left) * (width / rect.width), y: (clientY - rect.top) * (height / rect.height) }
  }, [height, width])
  const closestCandle = useCallback((time: number) => valid.reduce((best, candle) => Math.abs(Date.parse(candle.timestamp) - time) < Math.abs(Date.parse(best.timestamp) - time) ? candle : best, valid[0]), [valid])
  const handleWheel = useCallback((event: WheelEvent) => {
    const point = pointFor(event.clientX, event.clientY)
    if (!point || point.x < margin.left || point.x > margin.left + plotWidth || point.y < margin.top || point.y > margin.top + plotHeight) return
    event.preventDefault(); event.stopPropagation()
    const factor = event.deltaY > 0 ? 1.23 : .81
    const pivotX = x.invert(point.x).getTime(); const pivotY = y.invert(point.y)
    setXDomain((current) => boundedDomain(current ?? recentBounds.x, bounds.x[0], bounds.x[1], pivotX, factor, 3 * 86_400_000))
    setYDomain((current) => {
      const source = current ?? recentBounds.y
      const autoSpan = Math.max(recentBounds.y[1] - recentBounds.y[0], 1)
      return scaledDomain(source, pivotY, factor, Math.min(280, autoSpan), autoSpan * 12)
    })
  }, [bounds.x, margin.left, margin.top, plotHeight, plotWidth, pointFor, recentBounds.x, recentBounds.y, x, y])
  useEffect(() => { const node = svgRef.current; if (!node) return undefined; node.addEventListener('wheel', handleWheel, { passive: false }); return () => node.removeEventListener('wheel', handleWheel) }, [handleWheel])

  const handlePointerDown = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = pointFor(event.clientX, event.clientY)
    if (!point || point.x < margin.left || point.x > margin.left + plotWidth || point.y < margin.top || point.y > margin.top + plotHeight) return
    event.currentTarget.setPointerCapture(event.pointerId); dragRef.current = { x: point.x, y: point.y, xDomain: activeX, yDomain: activeY }; setDragging(true); setTooltip(null)
  }
  const handlePointerMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = pointFor(event.clientX, event.clientY); if (!point) return
    const drag = dragRef.current
    if (drag) { const deltaX = x.invert(point.x).getTime() - x.invert(drag.x).getTime(); const deltaY = y.invert(point.y) - y.invert(drag.y); setXDomain(translatedDomain(drag.xDomain, bounds.x[0], bounds.x[1], -deltaX)); setYDomain(translatedDomain(drag.yDomain, yBounds[0], yBounds[1], -deltaY)); return }
    if (point.x < margin.left || point.x > margin.left + plotWidth || point.y < margin.top || point.y > margin.top + plotHeight) { setTooltip(null); return }
    const candle = closestCandle(x.invert(point.x).getTime())
    const candleX = x(new Date(candle.timestamp)) ?? point.x
    const candleY = y(candle.close) ?? point.y
    setTooltip({ x: clamp(candleX + 11, margin.left + 4, margin.left + plotWidth - 132), y: clamp(candleY + 14, margin.top + 5, margin.top + plotHeight - 58), candle })
  }
  const releasePointer = (event: React.PointerEvent<SVGSVGElement>) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId); dragRef.current = null; setDragging(false) }
  const releaseAxisPointer = (event: React.PointerEvent<SVGRectElement>) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId); axisDragRef.current = null; setDragging(false) }
  const releaseXAxisPointer = (event: React.PointerEvent<SVGRectElement>) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId); xAxisDragRef.current = null; setDragging(false) }
  const axisScaleBind = {
    onPointerDown: (event: React.PointerEvent<SVGRectElement>) => { event.preventDefault(); event.stopPropagation(); event.currentTarget.setPointerCapture(event.pointerId); axisDragRef.current = { clientY: event.clientY, domain: activeY }; setDragging(true); setTooltip(null) },
    onPointerMove: (event: React.PointerEvent<SVGRectElement>) => { const drag = axisDragRef.current; if (!drag) return; event.preventDefault(); event.stopPropagation(); const baseSpan = Math.max(recentBounds.y[1] - recentBounds.y[0], 1); const span = clamp((drag.domain[1] - drag.domain[0]) * Math.exp((event.clientY - drag.clientY) * .009), baseSpan * .055, baseSpan * 12); const center = (drag.domain[0] + drag.domain[1]) / 2; setYDomain([center - span / 2, center + span / 2]) },
    onPointerUp: releaseAxisPointer,
    onPointerCancel: releaseAxisPointer,
    onDoubleClick: (event: React.MouseEvent<SVGRectElement>) => { event.preventDefault(); event.stopPropagation(); setYDomain(recentBounds.y) },
    onKeyDown: (event: React.KeyboardEvent<SVGRectElement>) => {
      if (event.key === 'Home' || event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setYDomain(recentBounds.y); return }
      const factor = event.key === 'ArrowUp' ? .85 : event.key === 'ArrowDown' ? 1.18 : null
      if (factor == null) return
      event.preventDefault()
      setYDomain((current) => {
        const source = current ?? recentBounds.y
        const span = Math.max(recentBounds.y[1] - recentBounds.y[0], 1)
        return scaledDomain(source, (source[0] + source[1]) / 2, factor, Math.min(280, span), span * 12)
      })
    },
  }
  const xAxisScaleBind = {
    onPointerDown: (event: React.PointerEvent<SVGRectElement>) => { event.preventDefault(); event.stopPropagation(); event.currentTarget.setPointerCapture(event.pointerId); xAxisDragRef.current = { clientX: event.clientX, domain: activeX }; setDragging(true); setTooltip(null) },
    onPointerMove: (event: React.PointerEvent<SVGRectElement>) => { const drag = xAxisDragRef.current; if (!drag) return; event.preventDefault(); event.stopPropagation(); const center = (drag.domain[0] + drag.domain[1]) / 2; setXDomain(boundedDomain(drag.domain, bounds.x[0], bounds.x[1], center, Math.exp(-(event.clientX - drag.clientX) * .006), 3 * 86_400_000)) },
    onPointerUp: releaseXAxisPointer,
    onPointerCancel: releaseXAxisPointer,
    onDoubleClick: (event: React.MouseEvent<SVGRectElement>) => { event.preventDefault(); event.stopPropagation(); setXDomain(recentBounds.x) },
    onKeyDown: (event: React.KeyboardEvent<SVGRectElement>) => {
      if (['Home', 'Enter', ' '].includes(event.key)) { event.preventDefault(); setXDomain(recentBounds.x); return }
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return
      event.preventDefault()
      const center = (activeX[0] + activeX[1]) / 2
      setXDomain(boundedDomain(activeX, bounds.x[0], bounds.x[1], center, event.key === 'ArrowRight' ? .9 : 1.1, 3 * 86_400_000))
    },
  }

  if (!valid.length) return <div className="chart-empty">No public price history is available for the selected range.</div>
  const isZoomed = Math.abs(activeX[0] - recentBounds.x[0]) > 1 || Math.abs(activeX[1] - recentBounds.x[1]) > 1 || Math.abs(activeY[0] - recentBounds.y[0]) > 1 || Math.abs(activeY[1] - recentBounds.y[1]) > 1
  const clipId = `heat-clip-${symbol}`
  const haloLevels = levels.filter((level) => !['Put Wall', 'Spot', 'Gamma Flip', 'Abs Gamma'].includes(level.name))
  const markers = ['Put Wall', 'Gamma Flip', 'Abs Gamma', 'Spot'].map((name) => levels.find((level) => level.name === name)).filter((level): level is Level => level != null)
  const absoluteGammaMarker = markers.find((level) => level.name === 'Abs Gamma')
  const tagMarkers = markers.filter((level) => level.name !== 'Put Wall' && level.name !== 'Spot')
  const spotMarker = markers.find((level) => level.name === 'Spot')
  const zoneLabels = [...haloLevels]
    .sort((left, right) => right.intensity - left.intensity)
    .filter((level, _index, retained) => retained.every((other) => other === level || other.intensity <= level.intensity || Math.abs(y(other.strike) - y(level.strike)) >= 12))
    .slice(0, 6)
  const haloScale = clamp(plotHeight / 494, 1, 1.65)

  return <div ref={frame} className="visx-heat-frame" role="group" aria-label={`${symbol} price with gamma heat zones`}>
    <svg ref={svgRef} className={`visx-chart heatmap-canvas${dragging ? ' is-dragging' : ''}`} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" onPointerDown={handlePointerDown} onPointerMove={handlePointerMove} onPointerUp={releasePointer} onPointerCancel={releasePointer} onDoubleClick={resetZoom} onPointerLeave={() => { if (!dragRef.current) setTooltip(null) }}>
      <defs>{haloLevels.map((level, index) => { const opacity = clamp(level.intensity, .239, 1); return <linearGradient key={level.name} id={`zoneGrad-${symbol}-${index}`} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor={hue[level.tone]} stopOpacity="0"/><stop offset="30%" stopColor={hue[level.tone]} stopOpacity={opacity * .5}/><stop offset="50%" stopColor={hue[level.tone]} stopOpacity={opacity}/><stop offset="70%" stopColor={hue[level.tone]} stopOpacity={opacity * .5}/><stop offset="100%" stopColor={hue[level.tone]} stopOpacity="0"/></linearGradient> })}<linearGradient id={`absGammaGrad-${symbol}`} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor={signal.negative} stopOpacity="0"/><stop offset="28%" stopColor={signal.negative} stopOpacity=".22"/><stop offset="50%" stopColor={signal.negative} stopOpacity=".72"/><stop offset="72%" stopColor={signal.negative} stopOpacity=".22"/><stop offset="100%" stopColor={signal.negative} stopOpacity="0"/></linearGradient><linearGradient id={`priceGrad-${symbol}`} x1="0" x2="1" y1="0" y2="0"><stop offset="0%" stopColor="#6a4ac6"/><stop offset="48%" stopColor="#3b46d4"/><stop offset="100%" stopColor="#2478d2"/></linearGradient><clipPath id={clipId}><rect x={margin.left} y={margin.top} width={plotWidth} height={plotHeight}/></clipPath></defs>
      <rect x={margin.left} y={margin.top} width={plotWidth} height={plotHeight} fill="none" stroke="#303137" strokeWidth="1"/>
      <g clipPath={`url(#${clipId})`}>
        <image {...optionMeshSvgWatermark(margin.left, margin.top, plotWidth, plotHeight)} />
        {haloLevels.map((level, index) => { const opacity = clamp(level.intensity, .239, 1); const bandHeight = (19 + 19.5 * opacity) * haloScale; const center = y(level.strike); return <rect key={level.name} x={margin.left} y={center - bandHeight / 2} width={plotWidth} height={bandHeight} fill={`url(#zoneGrad-${symbol}-${index})`}/> })}
        {absoluteGammaMarker && <rect x={margin.left} y={y(absoluteGammaMarker.strike) - 21 * haloScale} width={plotWidth} height={42 * haloScale} fill={`url(#absGammaGrad-${symbol})`}/>}
        <LinePath data={valid} x={(candle) => x(new Date(candle.timestamp)) ?? 0} y={(candle) => y(candle.close) ?? 0} stroke="#193d9e" strokeWidth={3.1} strokeOpacity=".28" fill="none" />
        <LinePath data={valid} x={(candle) => x(new Date(candle.timestamp)) ?? 0} y={(candle) => y(candle.close) ?? 0} stroke={`url(#priceGrad-${symbol})`} strokeWidth={1.55} fill="none" />
        {markers.map((level) => <line key={level.name} x1={margin.left} x2={margin.left + plotWidth} y1={y(level.strike)} y2={y(level.strike)} stroke={hue[level.tone]} strokeWidth={level.name === 'Abs Gamma' ? 1.7 : level.name === 'Spot' ? 1.5 : 1.25} strokeOpacity="1" strokeDasharray={level.name === 'Spot' ? '3 4' : level.name === 'Abs Gamma' ? '2 4' : '4 3'}/>) }
        {tooltip && <g className="heat-hover-guide"><line x1={x(new Date(tooltip.candle.timestamp))} x2={x(new Date(tooltip.candle.timestamp))} y1={margin.top} y2={margin.top + plotHeight} stroke="#7a83b8" strokeOpacity=".72" strokeWidth="1"/><circle cx={x(new Date(tooltip.candle.timestamp))} cy={y(tooltip.candle.close)} r="3.3" fill="#5d77ff" stroke="#050506" strokeWidth="1.25"/></g>}
      </g>
      {zoneLabels.map((level) => <text key={`label-${level.name}`} x={margin.left + plotWidth - 4} y={y(level.strike) + 3} textAnchor="end" className="zone-label" fill={hue[level.tone]}>${priceLabel(level.strike)}</text>)}
      <AxisBottom top={margin.top + plotHeight} left={margin.left} scale={x} numTicks={5} stroke="#292a30" tickStroke="#292a30" tickLength={4} tickLabelProps={() => ({ fill: '#85878e', fontSize: 8, textAnchor: 'middle', dy: 11 })} tickFormat={(value) => formatChartMonth(value as Date)} />
      <AxisRight left={margin.left + plotWidth} scale={y} numTicks={6} stroke="transparent" tickStroke="transparent" tickLabelProps={() => ({ fill: '#a3a5ac', fontSize: 8, textAnchor: 'start', dx: 8, dy: 3 })} tickFormat={(value) => `$${priceLabel(Number(value))}`} />
      {tagMarkers.map((level) => { const center = y(level.strike); const tagWidth = level.name === 'Abs Gamma' ? 76 : 56; const label = level.name === 'Abs Gamma' ? `ABS $${priceLabel(level.strike)}` : `$${priceLabel(level.strike)}`; return <g key={`tag-${level.name}`} className="heat-axis-level-tag"><rect x={margin.left + plotWidth + 6} y={center - 7} width={tagWidth} height={14} rx="2" fill={hue[level.tone]}/><text x={margin.left + plotWidth + 6 + tagWidth / 2} y={center + 3} textAnchor="middle" className="heat-value-tag">{label}</text></g> })}
      {spotMarker && (() => { const center = y(spotMarker.strike); const tagWidth = priceTagWidth(spotMarker.strike); return <g className="current-price-axis-tag"><rect x={margin.left + plotWidth + 3} y={center - 8} width={tagWidth} height={16} rx="2"/><text x={margin.left + plotWidth + 3 + tagWidth / 2} y={center + 3} textAnchor="middle">${priceLabel(spotMarker.strike)}</text></g> })()}
      <rect className="gex-y-axis-scale-handle" x={margin.left + plotWidth - 5} y={margin.top} width={margin.right + 5} height={plotHeight} tabIndex={0} role="button" aria-label="Price axis scale: drag, use Arrow Up or Down, or Home, Enter or Space to reset" {...axisScaleBind}/>
      <rect className="gex-x-axis-scale-handle" x={margin.left} y={margin.top + plotHeight} width={plotWidth} height={margin.bottom} tabIndex={0} role="button" aria-label="Time axis scale: drag, use Arrow Left or Right, or Home, Enter or Space to reset" {...xAxisScaleBind}/>
    </svg>
    {controlsHost && createPortal(<button type="button" className="gex-reset-zoom" onClick={isZoomed ? resetZoom : showFullHistory}><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4 1H1v3M8 1h3v3M1 8v3h3M11 8v3H8"/></svg>{isZoomed ? 'Reset zoom' : 'Full history'}</button>, controlsHost)}
    {tooltip && <div className="chart-tooltip" style={{ left: tooltip.x / width * 100 + '%', top: tooltip.y / height * 100 + '%' }}><b>{symbol}</b><span>{tooltip.candle.timestamp.slice(0, 10)}</span><strong>Close: ${priceLabel(tooltip.candle.close)}</strong></div>}
  </div>
}

function ExposureBars({ rows, metric, spot, flip }: { rows: Bucket[]; metric: Greek; spot: number; flip?: number }) {
  const [frame, size] = useSize<HTMLDivElement>()
  const [tooltip, setTooltip] = useState<{ x: number; y: number; align: 'after' | 'before'; row: Bucket; aggregate: number } | null>(null)
  const [showPutWall, setShowPutWall] = useUiState('showPutWall', true)
  const [showCallWall, setShowCallWall] = useUiState('showCallWall', true)
  const width = Math.max(size.width, 390); const height = Math.max(size.height, 248)
  const margin = { top: 34, right: 70, bottom: 54, left: 62 }; const innerWidth = width - margin.left - margin.right; const innerHeight = height - margin.top - margin.bottom
  const max = Math.max(1, ...rows.map((row) => Math.abs(row.net)))
  const exposureAutoDomain: Domain = [-max * 1.12, max * 1.12]
  let aggregate = 0
  const aggregateRows = rows.map((row) => ({ ...row, aggregate: aggregate += row.net }))
  const aggregateMin = Math.min(0, ...aggregateRows.map((row) => row.aggregate)); const aggregateMax = Math.max(0, ...aggregateRows.map((row) => row.aggregate)); const aggregateSpan = Math.max(1, aggregateMax - aggregateMin)
  const aggregateAutoDomain: Domain = [aggregateMin - aggregateSpan * .08, aggregateMax + aggregateSpan * .08]
  if (!rows.length) return <div className="chart-empty">No usable {metricCopy[metric].toLowerCase()} exposure is available for this selection.</div>
  const firstStrike = rows[0].strike; const lastStrike = rows.at(-1)?.strike ?? firstStrike; const strikePadding = Math.max((lastStrike - firstStrike) * .025, 150)
  const x = scaleLinear({ domain: [firstStrike - strikePadding, lastStrike + strikePadding], range: [margin.left, margin.left + innerWidth] })
  const y = scaleLinear({ domain: exposureAutoDomain, range: [margin.top + innerHeight, margin.top] }).nice()
  const closestSpot = rows.reduce((best, row) => Math.abs(row.strike - spot) < Math.abs(best.strike - spot) ? row : best, rows[0])
  const putWall = rows.filter((row) => row.put != null).reduce<Bucket | null>((best, row) => !best || Math.abs(row.put ?? 0) > Math.abs(best.put ?? 0) ? row : best, null)
  const callWall = rows.filter((row) => row.call != null).reduce<Bucket | null>((best, row) => !best || Math.abs(row.call ?? 0) > Math.abs(best.call ?? 0) ? row : best, null)
  const gaps = rows.slice(1).map((row, index) => Math.abs(x(row.strike) - x(rows[index].strike))).filter((gap) => gap > 0)
  const barWidth = Math.max(4.5, Math.min(8.5, Math.min(...gaps, 20) * .34)); const zeroY = y(0)
  const showGammaFlip = metric === 'gamma' && Number.isFinite(flip); const resolvedFlip = showGammaFlip ? Number(flip) : null
  const spotX = clamp(x(spot), margin.left, margin.left + innerWidth); const flipX = resolvedFlip == null ? null : clamp(x(resolvedFlip), margin.left, margin.left + innerWidth)
  const flipBeforeSpot = flipX != null && flipX <= spotX
  const neutralStart = flipX == null ? 0 : Math.min(flipX, spotX); const neutralWidth = flipX == null ? 0 : Math.abs(spotX - flipX)
  const negativeZone = flipX == null ? null : flipBeforeSpot
    ? { x: margin.left, width: Math.max(0, flipX - margin.left), gradient: `url(#${metric}-negative-zone-forward)` }
    : { x: flipX, width: Math.max(0, margin.left + innerWidth - flipX), gradient: `url(#${metric}-negative-zone-reverse)` }
  const positiveZone = flipX == null ? null : flipBeforeSpot
    ? { x: spotX, width: Math.max(0, margin.left + innerWidth - spotX), gradient: `url(#${metric}-positive-zone-forward)` }
    : { x: margin.left, width: Math.max(0, spotX - margin.left), gradient: `url(#${metric}-positive-zone-reverse)` }
  const aggregateY = scaleLinear({ domain: aggregateAutoDomain, range: [margin.top + innerHeight, margin.top] }).nice()
  const handlePointerMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = pointerInSvg(event, width, height)
    if (!point || point.x < margin.left || point.x > margin.left + innerWidth || point.y < margin.top || point.y > margin.top + innerHeight) { setTooltip(null); return }
    const row = rows.reduce((best, candidate) => Math.abs(candidate.strike - x.invert(point.x)) < Math.abs(best.strike - x.invert(point.x)) ? candidate : best, rows[0])
    const align = x(row.strike) < margin.left + innerWidth * .7 ? 'after' : 'before'; const tooltipWidth = 156; const tooltipHalfHeight = 34
    const xPosition = align === 'after'
      ? clamp(x(row.strike) + barWidth / 2 + 10, margin.left + 8, margin.left + innerWidth - tooltipWidth - 8)
      : clamp(x(row.strike) - barWidth / 2 - 10, margin.left + tooltipWidth + 8, margin.left + innerWidth - 8)
    const aggregateValue = aggregateRows.find((item) => item.strike === row.strike)?.aggregate ?? 0
    setTooltip({ x: xPosition, y: clamp(y(row.net), margin.top + tooltipHalfHeight + 6, margin.top + innerHeight - tooltipHalfHeight - 6), align, row, aggregate: aggregateValue })
  }
  return <div ref={frame} className="visx-profile-frame"><svg className="visx-chart chart-hover-frame" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="group" aria-label={`${metricCopy[metric]} exposure by strike`} onPointerMove={handlePointerMove} onPointerLeave={() => setTooltip(null)}>
    <defs>
      <clipPath id={`${metric}-bars-clip`}><rect x={margin.left} y={margin.top} width={innerWidth} height={innerHeight}/></clipPath>
      <linearGradient id={`${metric}-negative-zone-forward`} x1="0" x2="1"><stop offset="0" stopColor={barchartExposure.negative} stopOpacity=".018"/><stop offset="1" stopColor={barchartExposure.negative} stopOpacity=".072"/></linearGradient>
      <linearGradient id={`${metric}-negative-zone-reverse`} x1="0" x2="1"><stop offset="0" stopColor={barchartExposure.negative} stopOpacity=".072"/><stop offset="1" stopColor={barchartExposure.negative} stopOpacity=".018"/></linearGradient>
      <linearGradient id={`${metric}-positive-zone-forward`} x1="0" x2="1"><stop offset="0" stopColor={barchartExposure.positive} stopOpacity=".072"/><stop offset="1" stopColor={barchartExposure.positive} stopOpacity=".018"/></linearGradient>
      <linearGradient id={`${metric}-positive-zone-reverse`} x1="0" x2="1"><stop offset="0" stopColor={barchartExposure.positive} stopOpacity=".018"/><stop offset="1" stopColor={barchartExposure.positive} stopOpacity=".072"/></linearGradient>
      <linearGradient id={`${metric}-aggregate-flux`} x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#8b74ff"/><stop offset=".5" stopColor="#607fff"/><stop offset="1" stopColor="#2f9dfb"/></linearGradient>
    </defs>
    {showGammaFlip && negativeZone && positiveZone && <><rect x={negativeZone.x} y={margin.top} width={negativeZone.width} height={innerHeight} fill={negativeZone.gradient}/><rect x={positiveZone.x} y={margin.top} width={positiveZone.width} height={innerHeight} fill={positiveZone.gradient}/><rect x={neutralStart} y={margin.top} width={neutralWidth} height={innerHeight} fill="#000"/></>}
    <image {...optionMeshSvgWatermark(margin.left, margin.top, innerWidth, innerHeight)} />
    {y.ticks(5).map((tick) => <line key={`grid-${tick}`} x1={margin.left} x2={margin.left + innerWidth} y1={y(tick)} y2={y(tick)} stroke="#25262c" strokeWidth="1" opacity={tick === 0 ? .9 : .65}/>)}
    <line x1={margin.left} x2={margin.left + innerWidth} y1={zeroY} y2={zeroY} stroke="#494a50" strokeWidth="1"/>
    {showPutWall && putWall && <g className="gex-wall-reference is-put"><line x1={x(putWall.strike)} x2={x(putWall.strike)} y1={margin.top} y2={margin.top + innerHeight}/><text x={clamp(x(putWall.strike) - 6, margin.left + 5 + `Put Wall · ${money(putWall.strike)}`.length * 7, margin.left + innerWidth - 5)} y={margin.top + innerHeight - 8} textAnchor="end">Put Wall · {money(putWall.strike)}</text></g>}
    {showCallWall && callWall && <g className="gex-wall-reference is-call"><line x1={x(callWall.strike)} x2={x(callWall.strike)} y1={margin.top} y2={margin.top + innerHeight}/><text x={clamp(x(callWall.strike) + 6, margin.left + 5, margin.left + innerWidth - 5 - `Call Wall · ${money(callWall.strike)}`.length * 7)} y={margin.top + innerHeight - 8} textAnchor="start">Call Wall · {money(callWall.strike)}</text></g>}
    {showGammaFlip && flipX != null && <line x1={flipX} x2={flipX} y1={margin.top} y2={margin.top + innerHeight} stroke={barchartExposure.flip} strokeWidth="1.25" opacity=".76"/>}
    <line x1={spotX} x2={spotX} y1={margin.top} y2={margin.top + innerHeight} stroke={barchartExposure.lastPrice} strokeWidth="1.25" strokeDasharray="4 4" opacity=".86"/>
    <g clipPath={`url(#${metric}-bars-clip)`}>
    {rows.map((row) => { const valueY = y(row.net); const highlighted = row.strike === closestSpot.strike; return <rect key={row.strike} x={x(row.strike) - barWidth / 2} y={Math.min(zeroY, valueY)} width={barWidth} height={row.net === 0 ? 0 : Math.max(2.5, Math.abs(valueY - zeroY))} fill={row.net >= 0 ? barchartExposure.positive : barchartExposure.negative} opacity={highlighted ? 1 : .96}/> })}
    <LinePath data={aggregateRows} curve={curveMonotoneX} x={(row) => x(row.strike) ?? 0} y={(row) => aggregateY(row.aggregate) ?? 0} stroke={`url(#${metric}-aggregate-flux)`} strokeWidth={2.25} fill="none"/>
    {tooltip && <g className="heat-hover-guide"><line x1={x(tooltip.row.strike)} x2={x(tooltip.row.strike)} y1={margin.top} y2={margin.top + innerHeight} stroke="#7a83b8" strokeOpacity=".72"/><circle cx={x(tooltip.row.strike)} cy={y(tooltip.row.net)} r="3" fill={tooltip.row.net >= 0 ? barchartExposure.positive : barchartExposure.negative} stroke="#050506" strokeWidth="1.1"/></g>}
    </g>
    {showGammaFlip && flipX != null && resolvedFlip != null && <text x={clamp(flipX - 7, margin.left + 5 + `Gamma Flip: ${money(resolvedFlip)}`.length * 7, margin.left + innerWidth - 5)} y={margin.top + 12} textAnchor="end" className="gex-flip-reference-label">Gamma Flip: {money(resolvedFlip)}</text>}
    <text x={clamp(spotX + 7, margin.left + 5, margin.left + innerWidth - 5 - `Last Price: ${money(spot)}`.length * 7)} y={margin.top + 12} textAnchor="start" className="gex-last-price-reference-label">Last Price: {money(spot)}</text>
    <g className="exposure-chart-key" transform={`translate(${margin.left + innerWidth / 2 - 260} ${margin.top - 18})`}>
      <circle cx="4" cy="0" r="4" fill={barchartExposure.positive}/><text x="14" y="3">{metricCopy[metric]} Exposure by Strike</text>
      <line x1="154" x2="174" y1="0" y2="0" stroke={barchartExposure.aggregate} strokeWidth="2.2"/><text x="182" y="3">Aggregate {metricCopy[metric]} Exposure</text>
      <g role="button" tabIndex={0} aria-pressed={showPutWall} aria-label={`${showPutWall ? 'Hide' : 'Show'} Put Wall`} className={`wall-key is-put${showPutWall ? ' is-active' : ' is-disabled'}`} onClick={() => setShowPutWall((visible) => !visible)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setShowPutWall((visible) => !visible) } }}><line x1="347" x2="365" y1="0" y2="0"/><text x="372" y="3">Put Wall</text></g>
      <g role="button" tabIndex={0} aria-pressed={showCallWall} aria-label={`${showCallWall ? 'Hide' : 'Show'} Call Wall`} className={`wall-key is-call${showCallWall ? ' is-active' : ' is-disabled'}`} onClick={() => setShowCallWall((visible) => !visible)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setShowCallWall((visible) => !visible) } }}><line x1="430" x2="448" y1="0" y2="0"/><text x="455" y="3">Call Wall</text></g>
    </g>
    <AxisLeft left={margin.left} scale={y} numTicks={5} stroke="#33343a" tickStroke="#33343a" tickLength={4} tickLabelProps={() => ({ fill: '#989aa2', fontSize: 8, textAnchor: 'end', dx: -7, dy: 3 })} tickFormat={(value) => compact(Number(value))}/>
    <AxisRight left={margin.left + innerWidth} scale={aggregateY} numTicks={5} stroke="#33343a" tickStroke="#33343a" tickLength={4} tickLabelProps={() => ({ fill: '#a5a8b0', fontSize: 8, textAnchor: 'start', dx: 7, dy: 3 })} tickFormat={(value) => compact(Number(value))}/>
    <AxisBottom top={margin.top + innerHeight} scale={x} numTicks={8} stroke="#3a3b42" tickStroke="#3a3b42" tickLength={5} tickLabelProps={() => ({ fill: '#b7b9c1', fontSize: 9, textAnchor: 'middle', dy: 12 })} tickFormat={(value) => money(Number(value))}/>
    <text x={margin.left + innerWidth / 2} y={height - 9} textAnchor="middle" className="exposure-axis-title">STRIKE PRICE</text>
  </svg>{tooltip && <div className="chart-tooltip exposure-bars-tooltip" style={{ left: `${tooltip.x / width * 100}%`, top: `${tooltip.y / height * 100}%`, transform: tooltip.align === 'after' ? 'translateY(-50%)' : 'translate(-100%, -50%)' }}><b>Strike · ${money(tooltip.row.strike)}</b><span>Call {compact(tooltip.row.call)} · Put {compact(tooltip.row.put)}</span><strong>Net {metricCopy[metric]}: {compact(tooltip.row.net)}</strong><span>{bucketEvidence(tooltip.row)}</span></div>}</div>
}

function ExposureCurve({ rows, metric, spot, split }: { rows: Bucket[]; metric: Greek; spot: number; split: boolean }) {
  const [frame, size] = useSize<HTMLDivElement>()
  const [tooltip, setTooltip] = useState<{ x: number; y: number; row: Bucket } | null>(null)
  const width = Math.max(size.width, 390); const height = Math.max(size.height, 248)
  const margin = { top: 24, right: 54, bottom: 49, left: 60 }; const innerWidth = width - margin.left - margin.right; const innerHeight = height - margin.top - margin.bottom
  const callRows = rows.filter((row) => row.call != null)
  const putRows = rows.filter((row) => row.put != null)
  const yMax = Math.max(1, ...rows.flatMap((row) => split ? [row.call, row.put].filter((value): value is number => value != null).map(Math.abs) : [Math.abs(row.net)]))
  const x = scaleLinear({ domain: [rows[0]?.strike ?? 0, rows.at(-1)?.strike ?? 1], range: [margin.left, margin.left + innerWidth] }); const y = scaleLinear({ domain: [-yMax * 1.12, yMax * 1.12], range: [margin.top + innerHeight, margin.top] })
  if (!rows.length) return <div className="chart-empty">No curve can be calculated for this expiration filter.</div>
  const handlePointerMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = pointerInSvg(event, width, height)
    if (!point || point.x < margin.left || point.x > margin.left + innerWidth || point.y < margin.top || point.y > margin.top + innerHeight) { setTooltip(null); return }
    const row = rows.reduce((best, candidate) => Math.abs(candidate.strike - x.invert(point.x)) < Math.abs(best.strike - x.invert(point.x)) ? candidate : best, rows[0])
    const pointY = y(split ? Math.max(row.call ?? Number.NEGATIVE_INFINITY, row.put ?? Number.NEGATIVE_INFINITY) : row.net); setTooltip({ x: clamp(x(row.strike) + 12, margin.left + 4, margin.left + innerWidth - 150), y: clamp(pointY + 14, margin.top + 5, margin.top + innerHeight - 68), row })
  }
  return <div ref={frame} className="visx-profile-frame"><svg className="visx-chart chart-hover-frame" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="group" aria-label={`${metricCopy[metric]} curve by strike`} onPointerMove={handlePointerMove} onPointerLeave={() => setTooltip(null)}>
    <defs><clipPath id={`${metric}-curve-clip`}><rect x={margin.left} y={margin.top} width={innerWidth} height={innerHeight}/></clipPath></defs>
    <g clipPath={`url(#${metric}-curve-clip)`}>
    <image {...optionMeshSvgWatermark(margin.left, margin.top, innerWidth, innerHeight)} />
    <line x1={margin.left} x2={margin.left + innerWidth} y1={y(0)} y2={y(0)} stroke="#3a3b42"/><line x1={x(spot)} x2={x(spot)} y1={margin.top} y2={margin.top + innerHeight} stroke="#235fc2" strokeWidth="1" strokeDasharray="4 4" opacity=".95"/>
    {split ? <><LinePath data={callRows} x={(row) => x(row.strike) ?? 0} y={(row) => y(row.call ?? 0) ?? 0} stroke={signal.positive} strokeWidth={1.8} /><LinePath data={putRows} x={(row) => x(row.strike) ?? 0} y={(row) => y(row.put ?? 0) ?? 0} stroke={signal.negative} strokeWidth={1.8} /></> : <LinePath data={rows} x={(row) => x(row.strike) ?? 0} y={(row) => y(row.net) ?? 0} stroke="#6d67f0" strokeWidth={1.9} />}
    {tooltip && <g className="heat-hover-guide"><line x1={x(tooltip.row.strike)} x2={x(tooltip.row.strike)} y1={margin.top} y2={margin.top + innerHeight} stroke="#7a83b8" strokeOpacity=".72"/>{split ? <>{tooltip.row.call != null && <circle cx={x(tooltip.row.strike)} cy={y(tooltip.row.call)} r="3" fill={signal.positive} stroke="#050506" strokeWidth="1.1"/>}{tooltip.row.put != null && <circle cx={x(tooltip.row.strike)} cy={y(tooltip.row.put)} r="3" fill={signal.negative} stroke="#050506" strokeWidth="1.1"/>}</> : <circle cx={x(tooltip.row.strike)} cy={y(tooltip.row.net)} r="3.2" fill="#9d7aff" stroke="#050506" strokeWidth="1.1"/>}</g>}
    </g>
    <text x={clamp(x(spot) + 5, margin.left + 5, margin.left + innerWidth - 5 - `SPOT · $${money(spot)}`.length * 7)} y={margin.top + 10} className="spot-reference-label">SPOT · ${money(spot)}</text>
    <AxisBottom top={margin.top + innerHeight} scale={x} numTicks={5} stroke="#3a3b42" tickStroke="#3a3b42" tickLength={5} tickLabelProps={() => ({ fill: '#b7b9c1', fontSize: 9, textAnchor: 'middle', dy: 12 })} tickFormat={(value) => `$${money(Number(value))}`} />
    <AxisRight left={margin.left + innerWidth} scale={y} numTicks={5} stroke="#33343a" tickStroke="#33343a" tickLength={4} tickLabelProps={() => ({ fill: '#989aa2', fontSize: 8, textAnchor: 'start', dx: 7, dy: 3 })} tickFormat={(value) => compact(Number(value))}/>
    <text x={margin.left} y={height - 9} className="exposure-axis-title">STRIKE (USD)</text>
  </svg>{tooltip && <div className="chart-tooltip" style={{ left: `${tooltip.x / width * 100}%`, top: `${tooltip.y / height * 100}%` }}><b>Strike · ${money(tooltip.row.strike)}</b>{split ? <span>Call {compact(tooltip.row.call)} · Put {compact(tooltip.row.put)}</span> : <span>Net estimated exposure</span>}<strong>{split ? `Net: ${compact(tooltip.row.net)}` : `${metricCopy[metric]}: ${compact(tooltip.row.net)}`}</strong></div>}</div>
}

function SpotChart({ candles, symbol }: { candles: Candle[]; symbol: string }) {
  const [frame, size] = useSize<HTMLDivElement>()
  const [tooltip, setTooltip] = useState<{ x: number; y: number; candle: Candle } | null>(null)
  const width = Math.max(size.width, 640); const height = Math.max(size.height, 370); const margin = { top: 16, right: 68, bottom: 37, left: 24 }; const innerWidth = width - margin.left - margin.right; const innerHeight = height - margin.top - margin.bottom
  const rows = candles.filter((candle) => Number.isFinite(Date.parse(candle.timestamp))).slice(-100)
  const values = rows.flatMap((row) => [row.low, row.high]); const min = rows.length ? Math.min(...values) : 0; const max = rows.length ? Math.max(...values) : 1; const span = Math.max(max - min, Math.max(Math.abs(max) * .002, 1)); const yScale = useYAxisDragScale([min - span * .04, max + span * .04])
  if (!rows.length) return <div className="chart-empty">No public spot history is currently available.</div>
  const currentPrice = rows.at(-1)?.close ?? max; const x = scaleTime({ domain: [new Date(rows[0]?.timestamp ?? Date.now() - 86_400_000), new Date(rows.at(-1)?.timestamp ?? Date.now())], range: [margin.left, margin.left + innerWidth] }); const y = scaleLinear({ domain: yScale.activeDomain, range: [margin.top + innerHeight, margin.top] }); const currentY = y(currentPrice); const tagWidth = priceTagWidth(currentPrice)
  const candleWidth = Math.max(2, Math.min(8, innerWidth / rows.length * .58))
  const handlePointerMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = pointerInSvg(event, width, height)
    if (!point || point.x < margin.left || point.x > margin.left + innerWidth || point.y < margin.top || point.y > margin.top + innerHeight) { setTooltip(null); return }
    const candle = rows.reduce((best, row) => Math.abs(Date.parse(row.timestamp) - x.invert(point.x).getTime()) < Math.abs(Date.parse(best.timestamp) - x.invert(point.x).getTime()) ? row : best, rows[0])
    const xPoint = x(new Date(candle.timestamp)) ?? point.x; const yPoint = y(candle.close) ?? point.y
    setTooltip({ x: clamp(xPoint + 12, margin.left + 4, margin.left + innerWidth - 150), y: clamp(yPoint + 14, margin.top + 5, margin.top + innerHeight - 78), candle })
  }
  return <div ref={frame} className="visx-heat-frame spot-frame"><svg className="visx-chart chart-hover-frame" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="group" aria-label={`${symbol} observed spot candles`} onWheel={yScale.onWheel} onPointerMove={handlePointerMove} onPointerLeave={() => setTooltip(null)}>
    <image {...optionMeshSvgWatermark(margin.left, margin.top, innerWidth, innerHeight)} />
    <line x1={margin.left} x2={margin.left + innerWidth} y1={currentY} y2={currentY} stroke="#235fc2" strokeWidth=".85" strokeDasharray="3 4" opacity=".85"/>
    <LinePath data={rows} x={(row) => x(new Date(row.timestamp)) ?? 0} y={(row) => y(row.close) ?? 0} stroke="#235fc2" strokeWidth=".85" fill="none" opacity=".72" />
    {rows.map((row) => { const cx = x(new Date(row.timestamp)) ?? 0; const up = row.close >= row.open; const top = y(Math.max(row.open, row.close)); const bottom = y(Math.min(row.open, row.close)); return <g key={row.timestamp}><line x1={cx} x2={cx} y1={y(row.high)} y2={y(row.low)} stroke={up ? signal.positive : signal.negative} strokeWidth="1"/><rect x={cx - candleWidth / 2} y={top} width={candleWidth} height={Math.max(1, bottom - top)} fill={up ? signal.positive : signal.negative} /></g> })}
    {tooltip && <g className="heat-hover-guide"><line x1={x(new Date(tooltip.candle.timestamp))} x2={x(new Date(tooltip.candle.timestamp))} y1={margin.top} y2={margin.top + innerHeight} stroke="#7a83b8" strokeOpacity=".72"/><circle cx={x(new Date(tooltip.candle.timestamp))} cy={y(tooltip.candle.close)} r="3.3" fill="#5d77ff" stroke="#050506" strokeWidth="1.25"/></g>}
    <AxisBottom top={margin.top + innerHeight} scale={x} numTicks={6} stroke="#24252a" tickStroke="#24252a" tickLabelProps={() => ({ fill: '#75777e', fontSize: 9, textAnchor: 'middle', dy: 10 })} tickFormat={(value) => formatDate(value as Date)} />
    <AxisRight left={margin.left + innerWidth} scale={y} numTicks={6} stroke="transparent" tickStroke="transparent" tickLabelProps={() => ({ fill: '#97999f', fontSize: 9, textAnchor: 'start', dx: 8, dy: 3 })} tickFormat={(value) => `$${money(Number(value))}`} />
    <g className="current-price-axis-tag"><rect x={margin.left + innerWidth + 3} y={currentY - 8} width={tagWidth} height={16} rx="2"/><text x={margin.left + innerWidth + 3 + tagWidth / 2} y={currentY + 3} textAnchor="middle">${priceLabel(currentPrice)}</text></g>
    <rect className={`gex-y-axis-scale-handle${yScale.dragging ? ' is-dragging' : ''}`} x={margin.left + innerWidth - 4} y={margin.top} width={margin.right + 4} height={innerHeight} aria-label="Drag to scale the price axis; double-click to reset" {...yScale.bind}/>
  </svg>{tooltip && <div className="chart-tooltip" style={{ left: `${tooltip.x / width * 100}%`, top: `${tooltip.y / height * 100}%` }}><b>{symbol} · {tooltip.candle.timestamp.slice(0, 10)}</b><span>O ${money(tooltip.candle.open)} · H ${money(tooltip.candle.high)} · L ${money(tooltip.candle.low)}</span><strong>Close: ${money(tooltip.candle.close)}</strong></div>}</div>
}

function LiveGammaExposure({ candles, symbol }: { candles: Candle[]; symbol: string }) {
  const [frame, size] = useSize<HTMLDivElement>()
  const [tooltip, setTooltip] = useState<{ x: number; y: number; cursorX: number; cursorY: number; candle: Candle } | null>(null)
  const rows = candles.filter((candle) => Number.isFinite(Date.parse(candle.timestamp)) && Number.isFinite(candle.close) && Number.isFinite(candle.volume)).slice(-110)
  const values = rows.flatMap((row) => [row.low, row.high]); const minimum = rows.length ? Math.min(...values) : 0; const maximum = rows.length ? Math.max(...values) : 1; const padding = Math.max((maximum - minimum) * .045, 40); const closeScale = useYAxisDragScale([minimum - padding, maximum + padding])
  if (!rows.length) return <div className="chart-empty">Waiting for observed public close and volume candles.</div>
  const width = Math.max(size.width, 620); const height = Math.max(size.height, 330)
  const margin = { top: 24, right: 68, bottom: 38, left: 26 }; const innerWidth = width - margin.left - margin.right; const innerHeight = height - margin.top - margin.bottom
  const closeHeight = innerHeight * .65; const volumeTop = margin.top + closeHeight + 22; const volumeHeight = Math.max(28, margin.top + innerHeight - volumeTop)
  const x = scaleTime({ domain: [new Date(rows[0].timestamp), new Date(rows.at(-1)?.timestamp ?? rows[0].timestamp)], range: [margin.left, margin.left + innerWidth] })
  const closeY = scaleLinear({ domain: closeScale.activeDomain, range: [margin.top + closeHeight, margin.top] })
  const volumeY = scaleLinear({ domain: [0, Math.max(1, ...rows.map((row) => row.volume))], range: [volumeTop + volumeHeight, volumeTop] })
  const barWidth = Math.max(1, Math.min(9, innerWidth / rows.length * .62))
  const handlePointerMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = pointerInSvg(event, width, height)
    if (!point || point.x < margin.left || point.x > margin.left + innerWidth || point.y < margin.top || point.y > volumeTop + volumeHeight) { setTooltip(null); return }
    const candle = rows.reduce((best, row) => Math.abs(Date.parse(row.timestamp) - x.invert(point.x).getTime()) < Math.abs(Date.parse(best.timestamp) - x.invert(point.x).getTime()) ? row : best, rows[0])
    const xPoint = x(new Date(candle.timestamp)) ?? point.x; const yPoint = closeY(candle.close) ?? point.y
    setTooltip({ x: clamp(xPoint + 12, margin.left + 4, margin.left + innerWidth - 144), y: clamp(yPoint + 14, margin.top + 5, volumeTop + volumeHeight - 62), cursorX: xPoint, cursorY: clamp(point.y, margin.top, volumeTop + volumeHeight), candle })
  }
  return <div ref={frame} className="live-gamma-frame"><svg className="visx-chart chart-hover-frame" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="group" aria-label={`${symbol} observed close and public volume`} onWheel={closeScale.onWheel} onPointerMove={handlePointerMove} onPointerLeave={() => setTooltip(null)}>
    <defs><linearGradient id={`liveGammaFlux-${symbol}`} gradientUnits="userSpaceOnUse" x1={margin.left} x2={margin.left + innerWidth} y1="0" y2="0"><stop offset="0%" stopColor="#c7ceff"/><stop offset="48%" stopColor="#8fa2ff"/><stop offset="100%" stopColor="#5275ff"/></linearGradient></defs>
    <image {...optionMeshSvgWatermark(margin.left, margin.top, innerWidth, volumeTop + volumeHeight - margin.top)} />
    <text x={margin.left} y={margin.top - 8} className="live-gamma-label">CLOSE</text><text x={margin.left} y={volumeTop - 7} className="live-gamma-label">VOLUME</text>
    <line x1={margin.left} x2={margin.left + innerWidth} y1={volumeTop - 11} y2={volumeTop - 11} stroke="#292a30"/>
    <LinePath className="live-gamma-price-line" data={rows} x={(row) => x(new Date(row.timestamp)) ?? 0} y={(row) => closeY(row.close) ?? 0} stroke={`url(#liveGammaFlux-${symbol})`} strokeWidth={1.9} fill="none"/>
    {rows.map((row) => { const xPoint = x(new Date(row.timestamp)) ?? 0; const rising = row.close >= row.open; return <rect key={row.timestamp} x={xPoint - barWidth / 2} y={volumeY(row.volume)} width={barWidth} height={Math.max(1, volumeTop + volumeHeight - volumeY(row.volume))} fill={rising ? signal.positive : signal.negative} opacity=".9"/> })}
    {tooltip && <g className="live-gamma-crosshair"><line className="live-gamma-crosshair-vertical" x1={tooltip.cursorX} x2={tooltip.cursorX} y1={margin.top} y2={volumeTop + volumeHeight}/><line className="live-gamma-crosshair-horizontal" x1={margin.left} x2={margin.left + innerWidth} y1={tooltip.cursorY} y2={tooltip.cursorY}/><circle cx={tooltip.cursorX} cy={closeY(tooltip.candle.close)} r="3.1"/></g>}
    <AxisRight left={margin.left + innerWidth} scale={closeY} numTicks={5} stroke="transparent" tickStroke="transparent" tickLabelProps={() => ({ fill: '#a6a8af', fontSize: 9, textAnchor: 'start', dx: 8, dy: 3 })} tickFormat={(value) => `$${money(Number(value))}`}/>
    <AxisBottom top={volumeTop + volumeHeight} left={margin.left} scale={x} numTicks={6} stroke="#303137" tickStroke="#303137" tickLength={4} tickLabelProps={() => ({ fill: '#8d9097', fontSize: 9, textAnchor: 'middle', dy: 11 })} tickFormat={(value) => formatChartMonth(value as Date)}/>
    <rect className={`gex-y-axis-scale-handle${closeScale.dragging ? ' is-dragging' : ''}`} x={margin.left + innerWidth - 4} y={margin.top} width={margin.right + 4} height={closeHeight} aria-label="Drag to scale the close-price axis; double-click to reset" {...closeScale.bind}/>
  </svg>{tooltip && <div className="chart-tooltip" style={{ left: `${tooltip.x / width * 100}%`, top: `${tooltip.y / height * 100}%` }}><b>{symbol} · {tooltip.candle.timestamp.slice(0, 10)}</b><span>Public volume: {compact(tooltip.candle.volume)}</span><strong>Close: ${money(tooltip.candle.close)}</strong></div>}</div>
}

function ExposureTable({ rows, metric }: { rows: Bucket[]; metric: Greek }) {
  const method = metricMethod(metric)
  return <div className="gex-table-scroll"><table><thead><tr><th>STRIKE</th><th title={method}>CALL + · {metricCopy[metric].toUpperCase()}</th><th title={method}>PUT − · {metricCopy[metric].toUpperCase()}</th><th title={method}>NET · {metricUnit[metric]}</th><th>OI NOTIONAL</th></tr></thead><tbody>{rows.map((row) => <tr key={row.strike} title={bucketEvidence(row)}><td>${money(row.strike)}</td><td className="positive" title={row.call == null ? 'No call-side exposure is available for this strike.' : method}>{compact(row.call)}</td><td className="negative" title={row.put == null ? 'No put-side exposure is available for this strike.' : method}>{compact(row.put)}</td><td className={row.net >= 0 ? 'positive' : 'negative'} title={bucketEvidence(row)}>{compact(row.net)}</td><td title={row.oiNotionalPartial ? 'OI notional is unavailable because at least one source does not provide it.' : undefined}>{compact(row.oiNotional)}</td></tr>)}</tbody></table></div>
}

function GexSelect<T extends string | number>({ label, value, options, open, onOpenChange, onChange }: { label: string; value: T; options: Array<{ value: T; label: string }>; open: boolean; onOpenChange: (open: boolean) => void; onChange: (value: T) => void }) {
  const current = options.find((option) => option.value === value) ?? options[0]
  return <div className={`gex-analysis-control ${open ? 'is-open' : ''}`}><span>{label}</span><button type="button" className="gex-analysis-trigger" aria-haspopup="listbox" aria-expanded={open} onClick={() => onOpenChange(!open)}>{current.label}<svg aria-hidden="true" viewBox="0 0 12 12"><path d="m3 4.5 3 3 3-3" /></svg></button>{open && <div className="gex-analysis-menu" role="listbox" aria-label={label}>{options.map((option) => <button type="button" role="option" aria-selected={option.value === value} className={option.value === value ? 'is-selected' : ''} key={String(option.value)} onClick={() => { onChange(option.value); onOpenChange(false) }}>{option.label}</button>)}</div>}</div>
}

function GexAnalysisControls({ expiry, expiries, strikeCount, columns, density, open, onOpenChange, onExpiryChange, onStrikeChange, onColumnsChange, onDensityChange }: { expiry: string; expiries: string[]; strikeCount: number; columns: GexColumns; density: GexDensity; open: GexControl | null; onOpenChange: (next: GexControl | null) => void; onExpiryChange: (next: string) => void; onStrikeChange: (next: number) => void; onColumnsChange: (next: GexColumns) => void; onDensityChange: (next: GexDensity) => void }) {
  return <section className="gex-analysis-controls" aria-label="Greek analysis controls"><GexSelect label="EXPIRY" value={expiry} options={[{ value: 'ALL', label: 'All listed expiries' }, ...expiries.map((item) => ({ value: item, label: item }))]} open={open === 'expiry'} onOpenChange={(isOpen) => onOpenChange(isOpen ? 'expiry' : null)} onChange={onExpiryChange} /><GexSelect label="STRIKE PROXIMITY" value={strikeCount} options={[15, 25, 35, 45, 55, 75].map((item) => ({ value: item, label: `${item} nearest` }))} open={open === 'strikes'} onOpenChange={(isOpen) => onOpenChange(isOpen ? 'strikes' : null)} onChange={onStrikeChange} /><GexSelect label="COLUMNS" value={columns} options={[{ value: 'FULL', label: 'Full detail' }, { value: 'CORE', label: 'Core market' }]} open={open === 'columns'} onOpenChange={(isOpen) => onOpenChange(isOpen ? 'columns' : null)} onChange={onColumnsChange} /><GexSelect label="DENSITY" value={density} options={[{ value: 'COMFORTABLE', label: 'Comfortable' }, { value: 'COMPACT', label: 'Compact' }]} open={open === 'density'} onOpenChange={(isOpen) => onOpenChange(isOpen ? 'density' : null)} onChange={onDensityChange} /></section>
}

export function GexModule({ sessionId, mode, seed, rawVenues, availableVenues, onRawVenuesChange, initialTicker, onTickerChange }: { sessionId: string; mode: DataMode; seed: GexWarmup; rawVenues: string[]; availableVenues: string[]; onRawVenuesChange: (venues: string[]) => void; initialTicker?: string; onTickerChange?: (ticker: string) => void }) {
  const [tab, setTab] = useUiState<Tab>('tab', 'summary')
  const [ticker, setTicker] = useState(() => normalizeGexTicker(initialTicker ?? '') || 'BTC')
  const appliedInitialTicker = useRef<string | null>(normalizeGexTicker(initialTicker ?? '') || null)
  const [tickerQuery, setTickerQuery] = useState('')
  const [tickerMenuOpen, setTickerMenuOpen] = useState(false)
  const [tickerCatalog, setTickerCatalog] = useState<string[]>(gexTickerPriority)
  const tickerPicker = useRef<HTMLDivElement>(null)
  const [heatControlsHost, setHeatControlsHost] = useState<HTMLSpanElement | null>(null)
  const [expiry, setExpiry] = useUiState('expiry', 'ALL')
  const [strikeCount, setStrikeCount] = useUiState('strikeCount', 45)
  const [columns, setColumns] = useUiState<GexColumns>('columns', 'FULL')
  const [density, setDensity] = useUiState<GexDensity>('density', 'COMFORTABLE')
  const [openControl, setOpenControl] = useState<GexControl | null>(null)
  const [retainedSnapshot, setRetainedSnapshot] = useState<{ key: string; value: ChainSnapshot } | null>(null)
  const chainDescriptor = useMemo(() => volatilityChainResource(mode, sessionId, rawVenues, ticker), [mode, rawVenues, sessionId, ticker])
  const catalogDescriptor = useMemo(() => catalogResource(sessionId), [sessionId])
  const candleDescriptor = useMemo(() => candlesResource(ticker, '1d', 365), [ticker])
  const chainResource = useTerminalResource(chainDescriptor)
  const catalogResourceState = useTerminalResource(catalogDescriptor)
  const candleResource = useTerminalResource(candleDescriptor)
  const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues
  const fullRawScope = !rawVenues.length || rawVenues.length === availableVenues.length && availableVenues.every((venue) => rawVenues.includes(venue))
  const seedSnapshot = useMemo(() => {
    const candidate = mode === 'AGGREGATED' ? seed.aggregate : fullRawScope ? seed.raw : null
    return candidate && normalizeGexTicker(candidate.symbol) === ticker ? candidate : null
  }, [fullRawScope, mode, seed.aggregate, seed.raw, ticker])
  const resourceSnapshot = chainResource.value && normalizeGexTicker(chainResource.value.symbol) === ticker ? chainResource.value : null
  const snapshotKey = `${mode}:${[...rawVenues].sort().join(',')}:${ticker}`
  const candidateSnapshot = resourceSnapshot ?? seedSnapshot
  const previousSnapshot = retainedSnapshot?.key === snapshotKey ? retainedSnapshot.value : null
  const snapshot = gexPreferredSnapshot(candidateSnapshot, previousSnapshot)
  const seedCandles = seed.candles && normalizeGexTicker(seed.candles.symbol) === ticker ? seed.candles : null
  const resourceCandles = candleResource.value && normalizeGexTicker(candleResource.value.symbol) === ticker ? candleResource.value : null
  const retainedCandles = resourceCandles ?? seedCandles ?? emptyCandles(ticker)
  const liveCandles = useRealtimeCandles({ symbol: ticker, interval: retainedCandles.interval ?? '1d', limit: Math.max(365, retainedCandles.records.length), sessionId, initialData: retainedCandles.records.length ? retainedCandles : null })
  const [statusNow, setStatusNow] = useState(Date.now())
  const chainStateLabel = gexVisibleDataState(candidateSnapshot, snapshot, chainResource.loading, chainResource.refreshing, chainResource.error, statusNow)
  const priceStateLabel = gexPriceState(liveCandles.streamState, liveCandles.lastTickAt, statusNow)
  const refreshGex = useCallback(() => {
    void chainResource.refresh().catch(() => undefined)
    void candleResource.refresh().catch(() => undefined)
  }, [candleResource.refresh, chainResource.refresh])
  const refreshAllGex = useCallback(() => {
    refreshGex()
    void catalogResourceState.refresh().catch(() => undefined)
  }, [catalogResourceState.refresh, refreshGex])

  useMarketUpdateRefresh(refreshGex, 5_000, undefined, 15_000, viewPublications)

  useEffect(() => {
    const timer = window.setInterval(() => setStatusNow(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    const next = nextInitialTicker(initialTicker, appliedInitialTicker.current, normalizeGexTicker)
    if (!next) return
    appliedInitialTicker.current = next
    setTicker(next)
    setExpiry('ALL')
  }, [initialTicker])

  useEffect(() => setTickerCatalog(gexTickerCatalog(catalogResourceState.value)), [catalogResourceState.value])

  useEffect(() => {
    if (!candidateSnapshot || gexPreferredSnapshot(candidateSnapshot, previousSnapshot) !== candidateSnapshot) return
    setRetainedSnapshot((current) => current?.key === snapshotKey && current.value === candidateSnapshot ? current : { key: snapshotKey, value: candidateSnapshot })
  }, [candidateSnapshot, previousSnapshot, snapshotKey])

  useEffect(() => {
    const close = (event: PointerEvent) => {
      if (event.target instanceof Node && !tickerPicker.current?.contains(event.target)) setTickerMenuOpen(false)
    }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setTickerMenuOpen(false) }
    window.addEventListener('pointerdown', close)
    window.addEventListener('keydown', escape)
    return () => { window.removeEventListener('pointerdown', close); window.removeEventListener('keydown', escape) }
  }, [])

  const currentRecords = snapshot?.records ?? []
  const rows = useMemo(() => exposureRows(currentRecords), [currentRecords])
  const chainSpot = useMemo(() => median(currentRecords.map((record) => gexFinite(record.underlying_price)).filter((value): value is number => value != null && value > 0)), [currentRecords])
  const liveCandlesMatchTicker = normalizeGexTicker(liveCandles.data?.symbol ?? '') === ticker
  const liveSpot = finite(liveCandlesMatchTicker ? liveCandles.data?.records.at(-1)?.close : undefined)
  const spot = liveSpot > 0 ? liveSpot : chainSpot
  const activeRows = useMemo(() => expiry === 'ALL' ? rows : rows.filter((row) => row.expiry === expiry), [expiry, rows])
  const allGamma = useMemo(() => bucketsFor(rows, 'gamma'), [rows])
  const metric = tab === 'summary' || tab === 'spot' ? 'gamma' : tab
  const metricBuckets = useMemo(() => nearest(bucketsFor(activeRows, metric), spot, strikeCount), [activeRows, metric, spot, strikeCount])
  const gammaFlip = gexFinite(snapshot?.analytics?.gamma_flip_spot)
  const levels = useMemo(() => strongestLevels(nearest(allGamma, spot, strikeCount), spot, gammaFlip), [allGamma, gammaFlip, spot, strikeCount])
  const heatZones = useMemo(() => heatZoneLevels(allGamma, spot, gammaFlip), [allGamma, gammaFlip, spot])
  const expiries = useMemo(() => [...new Set(rows.map((row) => row.expiry).filter(Boolean))].sort((left, right) => (rows.find((row) => row.expiry === left)?.dte ?? Number.POSITIVE_INFINITY) - (rows.find((row) => row.expiry === right)?.dte ?? Number.POSITIVE_INFINITY)), [rows])
  useEffect(() => { if (expiries.length) { const next = validUiExpiry(expiry, expiries, 'ALL'); if (next !== expiry) setExpiry(next) } }, [expiry, expiries])
  const observedCandles = liveCandlesMatchTicker && liveCandles.data
    ? liveCandles.data
    : retainedCandles
  const heatCandles = observedCandles.records
  const netGamma = allGamma.reduce((sum, row) => sum + row.net, 0)
  const grossGamma = allGamma.reduce((sum, row) => sum + Math.abs(row.net), 0)
  const regime = grossGamma ? Math.max(-1, Math.min(1, netGamma / grossGamma)) : null
  const greekBalance = (key: keyof Pick<Exposure, 'gex' | 'vex' | 'cex'>) => {
    const measured = rows.map((row) => row[key]).filter(Number.isFinite)
    const net = measured.reduce((sum, value) => sum + value, 0)
    const gross = measured.reduce((sum, value) => sum + Math.abs(value), 0)
    return gross ? Math.max(-1, Math.min(1, net / gross)) : null
  }
  const regimeGreeks = [{ symbol: 'Γ', value: regime }, { symbol: 'V', value: greekBalance('vex') }, { symbol: 'C', value: greekBalance('cex') }]
  const absoluteGamma = [...allGamma].sort((left, right) => Math.abs(right.net) - Math.abs(left.net))[0]
  const absoluteLevel: Level | null = absoluteGamma ? { name: 'Abs Gamma', strike: absoluteGamma.strike, value: absoluteGamma.net, tone: 'absolute', intensity: 1 } : null
  const closestLevels = [...levels.filter((level) => level.tone !== 'spot'), ...(absoluteLevel ? [absoluteLevel] : [])]
  const zeroDteRows = rows.filter((row) => row.dte >= 0 && row.dte < 1 && Number.isFinite(row.gex))
  const zeroDteGex = zeroDteRows.reduce((sum, row) => sum + row.gex, 0)
  const gammaDecay = useMemo(() => {
    const grouped = new Map<string, { expiry: string; dte: number; gex: number }>()
    rows.forEach((row) => {
      if (!row.expiry || row.dte < 1 || !Number.isFinite(row.gex)) return
      const current = grouped.get(row.expiry) ?? { expiry: row.expiry, dte: row.dte, gex: 0 }
      current.gex += row.gex
      grouped.set(row.expiry, current)
    })
    return [...grouped.values()].sort((left, right) => left.dte - right.dte).slice(0, 7)
  }, [rows])
  const gammaDecayMax = Math.max(1, ...gammaDecay.map((item) => Math.abs(item.gex)))
  const exposureCoverage = gexExposureCoverage(snapshot)
  const toggleVenue = useCallback((venue: string) => onRawVenuesChange(toggleRawVenueSelection(rawVenues, availableVenues, venue)), [availableVenues, onRawVenuesChange, rawVenues])
  const tabs: Tab[] = ['summary', 'spot', 'gamma', 'delta', 'vanna', 'charm']
  const visibleTickers = tickerCatalog.filter((item) => !tickerQuery.trim() || item.includes(normalizeGexTicker(tickerQuery)))
  const selectTicker = (next: string) => { setTicker(next); onTickerChange?.(next); setExpiry('ALL'); setTickerQuery(''); setTickerMenuOpen(false) }

  return <main className={`gex-workbench ${density === 'COMPACT' ? 'is-compact' : ''}`} data-columns={columns}>
    <div className="gex-breadcrumb"><b>{ticker}</b><i>/</i><strong>GEX / DEX / VANNA / CHARM</strong><em>{snapshot?.scope ?? (mode === 'RAW' ? 'RAW' : 'AGGREGATED')}</em></div>
    <section className="gex-source-bar"><div ref={tickerPicker} className={`gex-ticker-picker ${tickerMenuOpen ? 'is-open' : ''}`}><small>TICKER</small><button type="button" className="gex-ticker-trigger" aria-haspopup="listbox" aria-expanded={tickerMenuOpen} onClick={() => { setTickerMenuOpen((value) => !value); setTickerQuery('') }}><TickerLogo symbol={ticker} size={17} /><strong>{ticker}</strong><svg aria-hidden="true" viewBox="0 0 12 12"><path d="m3 4.5 3 3 3-3" /></svg></button>{tickerMenuOpen && <div className="gex-ticker-menu"><label><span>SEARCH</span><input autoFocus value={tickerQuery} onChange={(event) => setTickerQuery(event.target.value.toUpperCase())} onKeyDown={(event) => { if (event.key === 'Enter' && visibleTickers[0]) selectTicker(visibleTickers[0]) }} placeholder="Ticker" /></label><div role="listbox" aria-label="Available GEX underlyings">{visibleTickers.map((item) => <button type="button" role="option" aria-selected={ticker === item} className={ticker === item ? 'is-selected' : ''} key={item} onClick={() => selectTicker(item)}><TickerLogo symbol={item} size={17} /><span>{item}</span><em>{ticker === item ? 'ACTIVE' : 'OPEN'}</em></button>)}{!visibleTickers.length && <p>No matching underlying in the active source catalogue.</p>}</div><footer>{tickerCatalog.length} UNDERLYINGS · SOURCE CATALOGUE</footer></div>}</div>{mode === 'RAW' ? <><span className="source-label">RAW SOURCES</span><div className="gex-venue-pills">{availableVenues.map((venue) => <button type="button" key={venue} className={selectedRawVenues.includes(venue) ? 'selected' : ''} aria-pressed={selectedRawVenues.includes(venue)} onClick={() => toggleVenue(venue)}>{venueLabel(venue)}</button>)}</div></> : <p><b>AGGREGATED</b> Equivalent contracts are consolidated by underlying, expiry, strike and type. Native OI/volume are descriptive; comparable underlying and USD notionals are summed.</p>}<details className="gex-exposure-coverage"><summary>EXPOSURE SOURCES</summary><p><b>Included in estimates:</b> {exposureCoverage.contributors.length ? exposureCoverage.contributors.map(venueLabel).join(', ') : 'not reported'}</p><p><b>Sources currently connected:</b> {exposureCoverage.connected.length ? exposureCoverage.connected.map(venueLabel).join(', ') : 'not reported'}</p></details><span className={`gex-sync ${gexStateClass(chainStateLabel)}`}>{chainStateLabel}</span><button type="button" className="gex-refresh" onClick={refreshAllGex} disabled={chainResource.loading || candleResource.loading} aria-label={`Refresh ${ticker} GEX resources`}>REFRESH</button><span className={`gex-live-sync ${priceStateLabel.includes('LIVE') ? 'is-live' : priceStateLabel.includes('RECONNECTING') ? 'is-reconnecting' : priceStateLabel.includes('DELAYED') ? 'is-delayed' : 'is-connecting'}`}>{priceStateLabel}</span></section>
    <nav className="gex-tabs" aria-label="Greek analysis">{tabs.map((item) => <button type="button" key={item} className={tab === item ? 'selected' : ''} onClick={() => setTab(item)}>{item === 'summary' ? 'Summary' : item === 'spot' ? 'Spot' : metricCopy[item]}</button>)}</nav>
    {chainResource.error && <div className="gex-error">{snapshot ? `Showing the latest available ${ticker} data. Update failed.` : 'Market data is temporarily unavailable.'}</div>}
    {candidateSnapshot && snapshot && candidateSnapshot !== snapshot ? <div className="gex-error is-muted">Market data update is incomplete. Showing the last complete snapshot.</div> : null}
    {(['gamma', 'delta', 'vanna', 'charm'] as Greek[]).includes(tab as Greek) && <GexAnalysisControls expiry={expiry} expiries={expiries} strikeCount={strikeCount} columns={columns} density={density} open={openControl} onOpenChange={setOpenControl} onExpiryChange={setExpiry} onStrikeChange={setStrikeCount} onColumnsChange={setColumns} onDensityChange={setDensity} />}
    {tab !== 'spot' && !rows.length ? <div className="gex-empty">No contracts with usable exposure data are available for this selection.</div> : <>
      {tab === 'summary' && <section className="gex-summary-layout"><article className="gex-surface gex-heat-surface"><header><div><h1>Price with {ticker} Gamma Heat Zones</h1></div><div className="gex-heat-actions"><span ref={setHeatControlsHost} className="gex-heat-control-host" /><small>LAST OI UPDATE: {formatOiUpdate(snapshot?.updated_at)}</small></div></header><GammaHeatMap symbol={ticker} candles={heatCandles} levels={heatZones} controlsHost={heatControlsHost} /><footer className="gex-legend">{[levels.find((level) => level.name === 'Put Wall'), levels.find((level) => level.name === 'Call Wall'), levels.find((level) => level.name === 'Accel'), levels.find((level) => level.name === 'Spot'), levels.find((level) => level.name === 'Gamma Flip'), heatZones.find((level) => level.name === 'Abs Gamma')].filter((level): level is Level => level != null).map((level) => <span key={level.name}><i style={{ background: hue[level.tone] }} />{level.name}{level.name === 'Spot' ? ` · $${priceLabel(level.strike)}` : level.name === 'Abs Gamma' ? ` $${priceLabel(level.strike)}` : ''}</span>)}</footer></article>
        <aside className="gex-regime"><section className="gex-regime-summary"><small>VOLATILITY REGIME · PUBLIC OPEN INTEREST MODEL</small><h2 className={regime == null ? '' : regime >= 0 ? 'positive' : 'negative'}>{regime == null ? 'Unavailable' : regime >= 0 ? 'Dampening' : 'Amplifying'}</h2><p>{regime == null ? 'Gamma exposure is not available for this selection yet.' : regime >= 0 ? 'The public open-interest estimate is consistent with hedging that suppresses moves and favors range-bound action.' : 'The public open-interest estimate is consistent with hedging that can amplify moves.'}</p><div className="gex-regime-meter">{regime != null && <i style={{ left: `${50 + regime * 50}%` }} />}</div><div className="gex-regime-scale"><span>Amplifying</span><span>Dampening</span></div><div className="gex-greek-signals">{regimeGreeks.map((greek) => <div className="gex-greek-signal" key={greek.symbol}><span>{greek.symbol}</span><div className="gex-greek-track">{greek.value != null ? greek.value >= 0 ? <i className="positive" style={{ left: '50%', width: `${greek.value * 50}%` }} /> : <i className="negative" style={{ right: '50%', width: `${Math.abs(greek.value) * 50}%` }} /> : null}</div><b className={greek.value == null ? '' : greek.value >= 0 ? 'positive' : 'negative'}>{greek.value == null ? '—' : `${greek.value >= 0 ? '+' : ''}${greek.value.toFixed(2)}`}</b></div>)}</div></section><section className="gex-regime-levels"><header><small>CLOSEST LEVELS</small><em>by proximity</em></header>{closestLevels.map((level) => <div className={`gex-level ${level.tone}`} key={level.name}><b><span className="gex-level-direction" aria-hidden="true"><svg viewBox="0 0 12 12"><path d={level.strike >= spot ? 'M6 10V2m0 0L2.6 5.4M6 2l3.4 3.4' : 'M6 2v8m0 0L2.6 6.6M6 10l3.4-3.4'} /></svg></span>{level.name} {level.name === 'Gamma Flip' ? `@ $${priceLabel(level.strike)}` : level.name === 'Abs Gamma' ? `@ $${priceLabel(level.strike)}` : `@ $${money(level.strike)}`}<em>{level.name === 'Put Wall' ? 'SUPPORT' : level.name === 'Call Wall' ? 'RESISTANCE' : level.name === 'Accel' ? 'CLOSEST' : level.name === 'Gamma Flip' ? 'FLIP' : 'ABS'}</em></b><span>{level.name === 'Gamma Flip' ? `${Math.abs((level.strike / spot - 1) * 100).toFixed(1)}% from spot · zero-crossing proxy` : level.name === 'Abs Gamma' ? `$${compact(Math.abs(level.value))} dominant absolute exposure` : `${Math.abs((level.strike / spot - 1) * 100).toFixed(1)}% ${level.strike > spot ? 'above' : 'below'} spot · $${compact(Math.abs(level.value))} gamma`}</span></div>)}</section><section className="gex-0dte"><header><small>0DTE GEX</small><em>expires within 24h</em></header>{zeroDteRows.length ? <><b className={zeroDteGex >= 0 ? 'positive' : 'negative'}>${compact(zeroDteGex)}</b><span>{zeroDteRows.length} observed sub-24h contracts</span></> : <><b>—</b><span>No sub-24h expiry exposure available</span></>}</section><section className="gex-gamma-decay"><header><small>GAMMA DECAY OVER TIME</small><em>Public expiries</em></header>{gammaDecay.length ? gammaDecay.map((item) => <div className="gex-decay-row" key={item.expiry}><b>{Math.ceil(item.dte)}d</b><span>{item.expiry.slice(0, 10)}</span><i><u className={item.gex >= 0 ? 'positive' : 'negative'} style={{ width: `${Math.max(2, Math.abs(item.gex) / gammaDecayMax * 100)}%` }} /></i><strong className={item.gex >= 0 ? 'positive' : 'negative'}>${compact(item.gex)}</strong></div>) : <p>No public expiry gamma is available.</p>}</section><p className="gex-model-note">Modeled Black-Scholes exposures from public OI/IV; calls +, puts − proxy. Not disclosed dealer positioning.</p></aside>
        <article className="gex-surface gex-live-levels"><header><div><h1>Observed Spot &amp; Public Volume · {ticker}</h1><p>Observed {ticker} close and public trade volume</p></div><small>{heatCandles.length} PUBLIC CANDLES</small></header><LiveGammaExposure symbol={ticker} candles={heatCandles} /></article>
      </section>}
      {tab === 'spot' && <section className="gex-single-layout"><article className="gex-surface gex-spot-surface"><header><div><h1>{ticker} observed price</h1><p>{observedCandles.source} · public candles · current price from live candles feed</p></div></header><SpotChart symbol={ticker} candles={heatCandles} /></article><aside className="gex-side-facts"><small>MARKET CONTEXT</small><dl><div><dt>Spot</dt><dd>{spot > 0 ? `$${money(spot)}` : '—'}</dd></div><div><dt>Source</dt><dd>{observedCandles.source}</dd></div><div><dt>Closing samples</dt><dd>{heatCandles.length}</dd></div><div><dt>Live feed</dt><dd>{liveCandles.streamProvider ? `${liveCandles.streamProvider}` : liveCandles.streamState}</dd></div><div><dt>Last tick</dt><dd>{liveCandles.lastTickAt ? terminalTime(new Date(liveCandles.lastTickAt).toISOString()) : '—'}</dd></div><div><dt>Chain scope</dt><dd>{snapshot?.scope ?? '—'}</dd></div></dl></aside></section>}
      {(['gamma', 'delta'] as Greek[]).includes(tab as Greek) && <section className="gex-analysis-layout"><div className="gex-control-row"><label>EXPIRY<select value={expiry} onChange={(event) => setExpiry(event.target.value)}><option value="ALL">All listed expiries</option>{expiries.map((item) => <option key={item} value={item}>{item}</option>)}</select></label><label>STRIKES<select value={strikeCount} onChange={(event) => setStrikeCount(Number(event.target.value))}>{[15, 25, 35, 45, 55, 75].map((item) => <option key={item} value={item}>{item} nearest</option>)}</select></label></div><article className="gex-surface gex-profile-surface"><header className="gex-barchart-head"><div><h1 title={metricMethod(metric)}>${ticker} · {metricCopy[metric]} exposure by strike · {metricUnit[metric]}</h1></div></header><ExposureBars rows={metricBuckets} metric={metric} spot={spot} flip={metric === 'gamma' ? gammaFlip ?? undefined : undefined} /></article><article className="gex-surface gex-table-surface"><header><div><h1>{metricCopy[metric]} exposure evidence</h1><p title={snapshotEvidence(snapshot)}>{metricMethod(metric)} {snapshotEvidence(snapshot)}</p></div></header><ExposureTable rows={metricBuckets} metric={metric} /></article></section>}
      {(['vanna', 'charm'] as Greek[]).includes(tab as Greek) && <section className="gex-analysis-layout"><div className="gex-control-row"><label>EXPIRY<select value={expiry} onChange={(event) => setExpiry(event.target.value)}><option value="ALL">All listed expiries</option>{expiries.map((item) => <option key={item} value={item}>{item}</option>)}</select></label><label>STRIKES<select value={strikeCount} onChange={(event) => setStrikeCount(Number(event.target.value))}>{[15, 25, 35, 45, 55, 75].map((item) => <option key={item} value={item}>{item} nearest</option>)}</select></label></div><article className="gex-surface gex-curve-surface"><header><div><h1 title={metricMethod(metric)}>Net {metricCopy[metric]} exposure · {metricUnit[metric]}</h1><p>{metricMethod(metric)}</p></div></header><ExposureCurve rows={metricBuckets} metric={metric} spot={spot} split={false} /></article><article className="gex-surface gex-curve-surface"><header><div><h1 title={metricMethod(metric)}>Call + / Put − {metricCopy[metric]} · {metricUnit[metric]}</h1><p>{snapshotEvidence(snapshot)}</p></div><div className="curve-key"><i className="call" />CALL +<i className="put" />PUT −</div></header><ExposureCurve rows={metricBuckets} metric={metric} spot={spot} split /></article></section>}
    </>}
  </main>
}
