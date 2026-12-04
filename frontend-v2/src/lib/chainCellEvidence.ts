import type { ChainSnapshot, ContractMeta } from './api'
import { customerReason, customerStateLabel } from './moduleStateEvidence'

export type ChainEvidenceField = 'delta' | 'iv' | 'volume' | 'open_interest' | 'premium_notional' | 'oi_notional'
export type DeltaEvidence = {
  label: string
  badge: string
  quality: 'observed' | 'modeled' | 'unavailable' | 'unknown'
  title: string
  ariaLabel: string
}
type EvidenceSnapshot = {
  meta?: ContractMeta
  symbol?: string
  rows?: unknown[]
  cells?: unknown[]
  sync_state?: string
  state?: string
  freshness?: string | null
  scope?: string
  venues?: string[]
  updated_at?: string | null
  source_count?: number | null
  expected_source_count?: number | null
  sources_complete?: boolean | null
  completeness?: {
    source_count?: number | null
    expected_source_count?: number | null
    sources_complete?: boolean | null
  }
  missing_reasons?: string[]
  field_quality?: Partial<Record<ChainEvidenceField, { missing_reasons?: Record<string, number> }>>
  coverage?: {
    source_contracts?: number | null
    usable_contracts?: number | null
    discovered_cells?: number | null
    usable_cells?: number | null
    missing_value_cells?: number | null
    expected_cells?: number | null
    observed_cells?: number | null
    missing_cells?: number | null
    coverage_ratio?: number | null
    received_trades?: number | null
    eligible_trades?: number | null
    excluded_trades?: number | null
    missing_reasons?: Record<string, number>
  }
}
export type RecoveryCopy = { heading: string; body: string; action: string }

const fieldLabels: Record<ChainEvidenceField, string> = {
  delta: 'Delta',
  iv: 'IV',
  volume: 'volume',
  open_interest: 'open interest',
  premium_notional: 'premium notional',
  oi_notional: 'OI notional',
}

function text(value: unknown): string {
  return String(value ?? '').trim()
}

function finite(value: unknown): number | null {
  if (value == null || value === '') return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

function stateOf(snapshot: EvidenceSnapshot | null | undefined, loading = false): string {
  return text(snapshot?.sync_state ?? snapshot?.meta?.data_state ?? snapshot?.state ?? (loading ? 'SYNCHRONIZING' : 'NO_DATA')).toUpperCase()
}

export function evidenceState(snapshot: EvidenceSnapshot | null | undefined, loading = false): string {
  return stateOf(snapshot, loading)
}

function missingReasonText(snapshot: EvidenceSnapshot | null | undefined, field: ChainEvidenceField): string {
  const reasons: string[] = []
  const quality = snapshot?.field_quality?.[field]
  Object.entries(quality?.missing_reasons ?? {})
    .filter(([, count]) => Number(count) > 0)
    .forEach(([reason, count]) => reasons.push(`${reason} (${Number(count)})`))
  const responseReasons = snapshot?.missing_reasons ?? snapshot?.meta?.missing_reasons ?? []
  responseReasons.forEach((reason) => { if (!reasons.includes(reason)) reasons.push(reason) })
  return customerReason(reasons[0])
}

function missingReasons(snapshot: EvidenceSnapshot | null | undefined): string[] {
  const reasons: string[] = []
  const add = (reason: string) => {
    const trimmed = text(reason)
    if (trimmed && !reasons.includes(trimmed)) reasons.push(trimmed)
  }
  ;(snapshot?.missing_reasons ?? snapshot?.meta?.missing_reasons ?? []).forEach(add)
  Object.entries(snapshot?.coverage?.missing_reasons ?? {})
    .filter(([, count]) => Number(count) > 0)
    .forEach(([reason, count]) => add(`${reason} (${Number(count)})`))
  return reasons
}

export function responseMissingExplanation(snapshot: EvidenceSnapshot | null | undefined, label: string): string {
  if (!snapshot) return `${label} unavailable: snapshot unavailable`
  const reasons = missingReasons(snapshot)
  return `${label} is unavailable. ${customerReason(reasons[0])} · ${customerStateLabel(stateOf(snapshot))}`
}

export function missingCellExplanation(snapshot: EvidenceSnapshot | null | undefined, field: ChainEvidenceField): string {
  const label = fieldLabels[field]
  if (!snapshot) return `${label} unavailable: snapshot unavailable`
  const state = stateOf(snapshot)
  return `${label} is unavailable. ${missingReasonText(snapshot, field)} · ${customerStateLabel(state)}`
}

export function coverageSentence(snapshot: EvidenceSnapshot | null | undefined, noun = 'sources'): string {
  if (!snapshot) return 'Coverage is updating.'
  const state = stateOf(snapshot)
  const sourceCount = snapshot.source_count ?? snapshot.completeness?.source_count ?? snapshot.meta?.sources?.succeeded?.length ?? snapshot.venues?.length ?? null
  const expected = snapshot.expected_source_count ?? snapshot.completeness?.expected_source_count ?? snapshot.meta?.sources?.requested?.length ?? null
  const sourcesComplete = snapshot.sources_complete ?? snapshot.completeness?.sources_complete ?? snapshot.meta?.completeness?.sources_complete ?? null
  const sourceText = expected != null ? `${sourceCount ?? 0}/${expected} ${noun}` : `${sourceCount ?? 0} ${noun}`
  const completenessText = sourcesComplete === true ? 'all available' : sourcesComplete === false ? 'some unavailable' : 'availability updating'
  const reasons = snapshot.missing_reasons ?? snapshot.meta?.missing_reasons ?? []
  return `${customerStateLabel(state)} · ${sourceText} · ${completenessText}${reasons.length ? ` · ${customerReason(reasons[0])}` : ''}`
}

export function dataStateRecovery(snapshot: ChainSnapshot | null | undefined, loading: boolean, error?: string | null): RecoveryCopy {
  const state = stateOf(snapshot, loading)
  if (error) return { heading: 'Market data is temporarily unavailable', body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: 'Updating option data', body: 'The latest available data remains visible while the update completes.', action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { heading: 'Open interest not supported for this scope', body: coverageSentence(snapshot), action: 'Retry scope' }
  if (state === 'PARTIAL') return { heading: 'Some market data is unavailable', body: coverageSentence(snapshot), action: 'Refresh' }
  if (state === 'STALE') return { heading: 'Showing last available data', body: coverageSentence(snapshot), action: 'Refresh' }
  if (state === 'ERROR') return { heading: 'Market data is temporarily unavailable', body: coverageSentence(snapshot), action: 'Try again' }
  return { heading: 'No public records for this selection', body: coverageSentence(snapshot), action: 'Refresh' }
}

export function optionChainRecovery(snapshot: EvidenceSnapshot | null | undefined, loading: boolean, symbol: string, error?: string | null): RecoveryCopy {
  const state = stateOf(snapshot, loading)
  if (error) return { heading: `${symbol} option chain is temporarily unavailable`, body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: `Updating ${symbol} option chain`, body: 'The latest available quotes remain visible while the update completes.', action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { heading: `${symbol} option chain not supported in this scope`, body: coverageSentence(snapshot, 'venues'), action: 'Retry scope' }
  if (state === 'PARTIAL') return { heading: `${symbol} option chain: limited data`, body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
  if (state === 'STALE') return { heading: `${symbol} option chain: last available data`, body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
  if (state === 'ERROR') return { heading: `${symbol} option chain error`, body: coverageSentence(snapshot, 'venues'), action: 'Retry chain' }
  return { heading: `No ${symbol} option data available`, body: coverageSentence(snapshot, 'venues'), action: 'Refresh' }
}

export function exposureCoverageSentence(snapshot: EvidenceSnapshot | null | undefined): string {
  if (!snapshot) return 'UPDATING · data not available yet'
  const state = stateOf(snapshot)
  const coverage = snapshot.coverage
  const usable = coverage?.usable_cells ?? coverage?.observed_cells ?? snapshot.cells?.length ?? null
  const discovered = coverage?.discovered_cells ?? coverage?.expected_cells ?? null
  const missing = coverage?.missing_value_cells ?? coverage?.missing_cells ?? null
  const ratio = coverage?.coverage_ratio
  const ratioText = ratio == null ? 'availability updating' : `${(ratio * 100).toFixed(1)}% available`
  const cellText = discovered == null ? `${usable ?? 0} values available` : `${usable ?? 0}/${discovered} values available${missing != null ? `; ${missing} unavailable` : ''}`
  const partial = missing != null ? missing > 0 : ratio != null && ratio < 1
  const reasons = missingReasons(snapshot)
  return `${partial && state === 'READY' ? 'LIMITED DATA' : customerStateLabel(state)} · ${cellText} · ${ratioText}${reasons.length ? ` · ${customerReason(reasons[0])}` : ''}`
}

export function exposureRecovery(snapshot: EvidenceSnapshot | null | undefined, loading: boolean, symbol: string, error?: string | null): RecoveryCopy {
  const state = stateOf(snapshot, loading)
  if (error) return { heading: `${symbol} exposure is temporarily unavailable`, body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: `Updating ${symbol} exposure`, body: 'The latest available values remain visible while the update completes.', action: 'Try again' }
  if (state === 'PARTIAL') return { heading: `${symbol} exposure: limited data`, body: exposureCoverageSentence(snapshot), action: 'Refresh' }
  if (state === 'STALE') return { heading: `${symbol} exposure: last available data`, body: exposureCoverageSentence(snapshot), action: 'Refresh' }
  if (state === 'ERROR') return { heading: `${symbol} exposure snapshot error`, body: exposureCoverageSentence(snapshot), action: 'Retry exposure' }
  if (state === 'NOT_SUPPORTED') return { heading: `${symbol} exposure not supported in this scope`, body: exposureCoverageSentence(snapshot), action: 'Retry scope' }
  return { heading: `No ${symbol} exposure data available`, body: exposureCoverageSentence(snapshot), action: 'Refresh' }
}

export function deltaFlowCoverageSentence(snapshot: EvidenceSnapshot | null | undefined): string {
  if (!snapshot) return 'UPDATING · data not available yet'
  const state = deltaFlowState(snapshot)
  const coverage = snapshot.coverage
  const received = coverage?.received_trades ?? null
  const eligible = coverage?.eligible_trades ?? null
  const excluded = coverage?.excluded_trades ?? null
  const ratio = coverage?.coverage_ratio
  const retainedText = received == null && eligible == null ? `${snapshot.rows?.length ?? 0} intervals available` : `${eligible ?? 0}/${received ?? 0} observations usable`
  const ratioText = ratio == null ? 'availability updating' : `${(ratio * 100).toFixed(1)}% available`
  const excludedText = excluded == null ? null : `${excluded} unavailable`
  const reasons = missingReasons(snapshot)
  return `${customerStateLabel(state)} · ${retainedText} · ${ratioText}${excludedText ? ` · ${excludedText}` : ''}${reasons.length ? ` · ${customerReason(reasons[0])}` : ''}`
}

export function deltaFlowState(snapshot: EvidenceSnapshot | null | undefined, loading = false): string {
  const state = stateOf(snapshot, loading)
  if (loading) return state
  const received = finite(snapshot?.coverage?.received_trades)
  const excluded = finite(snapshot?.coverage?.excluded_trades)
  const ratio = finite(snapshot?.coverage?.coverage_ratio)
  if (!snapshot?.rows?.length) return received != null && received > 0 ? 'PARTIAL' : 'NO_DATA'
  if (['ERROR', 'STALE', 'NOT_SUPPORTED'].includes(state)) return state
  if (text(snapshot?.freshness).toUpperCase() === 'LIVE') return 'READY'
  if (state !== 'READY') return state
  if ((excluded != null && excluded > 0) || (ratio != null && ratio < 1) || missingReasons(snapshot).length) return 'PARTIAL'
  return state
}

export function deltaFlowRecovery(snapshot: EvidenceSnapshot | null | undefined, loading: boolean, symbol: string, error?: string | null): RecoveryCopy {
  const state = deltaFlowState(snapshot, loading)
  if (error) return { heading: `${symbol} Delta Flow is temporarily unavailable`, body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: `Updating ${symbol} Delta Flow`, body: 'The latest available intervals remain visible while the update completes.', action: 'Try again' }
  if (state === 'PARTIAL') return { heading: `${symbol} Delta Flow: limited data`, body: deltaFlowCoverageSentence(snapshot), action: 'Refresh' }
  if (state === 'STALE') return { heading: `${symbol} Delta Flow: last available data`, body: deltaFlowCoverageSentence(snapshot), action: 'Refresh' }
  if (state === 'ERROR') return { heading: `${symbol} delta-flow snapshot error`, body: deltaFlowCoverageSentence(snapshot), action: 'Retry delta flow' }
  if (state === 'NOT_SUPPORTED') return { heading: `${symbol} delta flow not supported in this scope`, body: deltaFlowCoverageSentence(snapshot), action: 'Retry scope' }
  return { heading: `No ${symbol} Delta Flow data available`, body: deltaFlowCoverageSentence(snapshot), action: 'Refresh' }
}

export function intervalMissingCellExplanation(snapshot: EvidenceSnapshot | null | undefined, label: string): string {
  if (!snapshot) return `${label} is not available yet.`
  const reasons = snapshot.meta?.missing_reasons ?? []
  return `${label} is unavailable. ${customerReason(reasons[0])} · ${customerStateLabel(stateOf(snapshot))}`
}

export function formatDelta(value: number): string {
  const magnitude = Math.abs(value)
  if (magnitude > 0 && magnitude < 0.00001) return value.toExponential(1)
  if (magnitude > 0 && magnitude < 0.001) return value.toFixed(5)
  return value.toFixed(3)
}

export function deltaEvidence(source: unknown, delta: unknown, snapshot?: ChainSnapshot | null): DeltaEvidence {
  const value = finite(delta)
  const raw = text(source).toUpperCase()
  if (raw === 'VENUE_OBSERVED') {
    const label = 'SRC = delta supplied by the venue'
    return { label, badge: 'SRC', quality: 'observed', title: label, ariaLabel: value == null ? label : `${formatDelta(value)}, ${label}` }
  }
  if (raw === 'AGGREGATED_OBSERVED') {
    const label = 'SRC = delta supplied by contributing venues'
    return { label, badge: 'SRC', quality: 'observed', title: label, ariaLabel: value == null ? label : `${formatDelta(value)}, ${label}` }
  }
  if (raw === 'BLACK_SCHOLES_SPOT') {
    const label = 'EST = Black-Scholes estimate from public spot, strike, expiry and implied volatility'
    return { label, badge: 'EST', quality: 'modeled', title: label, ariaLabel: value == null ? label : `${formatDelta(value)}, ${label}` }
  }
  if (raw === 'UNAVAILABLE' || value == null) {
    const label = missingCellExplanation(snapshot, 'delta')
    return { label, badge: 'N/A', quality: 'unavailable', title: label, ariaLabel: label }
  }
  const label = raw ? `Delta source ${raw}` : 'Delta source unknown'
  return { label, badge: 'SRC?', quality: 'unknown', title: label, ariaLabel: `${formatDelta(value)}, ${label}` }
}
