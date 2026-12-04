export type ModuleStateSnapshot = {
  meta?: { data_state?: string | null; missing_reasons?: unknown[] | null; [key: string]: unknown } | null
  sync_state?: string | null
  state?: string | null
  quality?: { state?: string | null; warnings?: string[] | null } | null
  consolidated?: { state?: string | null; reason?: string | null; venues?: string[] | null } | null
  missing_reasons?: string[] | null
  updated_at?: string | null
  timestamp?: string | null
  history?: unknown[] | null
  by_venue?: Array<{ reason?: string | null; state?: string | null; venue?: string | null }> | null
  warmup?: { error?: string | null; buckets?: number | null; required_buckets?: number | null; source?: string | null; evidence_state?: string | null } | null
  calibration?: { error?: string | null; integrity?: string | null; evidence_state?: string | null } | null
  validation?: { state?: string | null; calibration_error?: string | null; evidence_state?: string | null } | null
  provenance?: { evidence_state?: string | null; [key: string]: unknown } | null
  notice?: string | null
}

export type ModuleRecoveryCopy = { heading: string; body: string; action: string }

function text(value: unknown): string {
  return String(value ?? '').trim()
}

export function customerStateLabel(state: unknown): string {
  switch (text(state).toUpperCase()) {
    case 'READY': case 'LIVE': case 'COMPLETE': return 'LIVE'
    case 'SYNCHRONIZING': case 'CONNECTING': case 'COLLECTING': case 'WARMUP': return 'UPDATING'
    case 'PARTIAL': case 'PARTIAL_DATA': case 'PARTIAL_HISTORY': return 'LIMITED DATA'
    case 'LIMITED_COVERAGE': return 'LIMITED COVERAGE'
    case 'DELAYED': return 'DELAYED'
    case 'STALE': case 'LAST_AVAILABLE': return 'LAST AVAILABLE DATA'
    case 'NOT_SUPPORTED': return 'NOT AVAILABLE'
    case 'ERROR': case 'FAILED': case 'FAILURE': return 'TEMPORARILY UNAVAILABLE'
    case 'NO_DATA': case 'UNAVAILABLE': return 'NO DATA'
    default: return 'UPDATING'
  }
}

export function customerReason(reason: unknown): string {
  const value = text(reason)
  if (!value) return 'Some market data is not available yet.'
  const normalized = value.toLowerCase()
  if (normalized.includes('complete_flow_snapshot_pending')) return 'Full history is still loading.'
  if (normalized.includes('insufficient_otm_strip') || normalized.includes('insufficient otm strip')) return 'Insufficient OTM strip after filtering.'
  if (normalized.includes('target_not_bracketed')) return 'No two eligible expiries currently bracket the selected horizon.'
  const venue = value.match(/^([a-z0-9.]+)[_\s-]/i)?.[1]?.replace(/\b\w/g, (letter) => letter.toUpperCase())
  if (/backoff|timeout|temporar(?:y|ily)[_\s-]*unavailable|host[_\s-]*unavailable|connection|dns/.test(normalized)) {
    return `${venue || 'A market data source'} is temporarily unavailable.`
  }
  if (/^missing[_\s-]/.test(normalized)) {
    const field = value.replace(/^missing[_\s-]+/i, '').replaceAll('_', ' ').trim()
    return `${field ? field[0].toUpperCase() + field.slice(1) : 'This value'} is not supplied by the source.`
  }
  if (/^[a-z0-9]+(?:_[a-z0-9]+)+$/i.test(value)) return 'Some market data is not available yet.'
  return 'Some market data is temporarily unavailable.'
}

export function moduleDataState(snapshot: ModuleStateSnapshot | null | undefined, loading = false): string {
  const raw = text(snapshot?.meta?.data_state ?? snapshot?.sync_state ?? snapshot?.quality?.state ?? snapshot?.state ?? snapshot?.consolidated?.state ?? (loading ? 'SYNCHRONIZING' : 'NO_DATA')).toUpperCase()
  if (raw === 'LIVE' || raw === 'COMPLETE') return 'READY'
  if (raw === 'PARTIAL_HISTORY' || raw === 'PARTIAL_DATA' || raw === 'LIMITED_COVERAGE') return 'PARTIAL'
  if (raw === 'FAILED' || raw === 'FAILURE') return 'ERROR'
  if (raw === 'UNAVAILABLE') return 'NO_DATA'
  if (raw === 'INSUFFICIENT_HISTORY') return 'PARTIAL'
  if (raw === 'CONNECTING' || raw === 'COLLECTING' || raw === 'WARMUP') return 'SYNCHRONIZING'
  return raw || (loading ? 'SYNCHRONIZING' : 'NO_DATA')
}

export function moduleMissingReasons(snapshot: ModuleStateSnapshot | null | undefined): string[] {
  const reasons: string[] = []
  const add = (reason: unknown) => {
    const value = text(reason)
    if (value && !reasons.includes(value)) reasons.push(value)
  }
  ;(snapshot?.missing_reasons ?? snapshot?.meta?.missing_reasons ?? []).forEach(add)
  ;(snapshot?.quality?.warnings ?? []).forEach(add)
  add(snapshot?.consolidated?.reason)
  snapshot?.by_venue?.forEach((row) => add(row.reason))
  add(snapshot?.warmup?.error)
  add(snapshot?.calibration?.error)
  add(snapshot?.validation?.calibration_error)
  return reasons
}

export function moduleCoverageLine(snapshot: ModuleStateSnapshot | null | undefined, fallback = 'snapshot unavailable'): string {
  if (!snapshot) return `UPDATING · ${fallback.replace('snapshot', 'data')}`
  const state = moduleDataState(snapshot)
  const reasons = moduleMissingReasons(snapshot)
  const historyCount = snapshot.history?.length ?? null
  const venueCount = snapshot.consolidated?.venues?.length ?? snapshot.by_venue?.length ?? null
  const evidence = text(snapshot.provenance?.evidence_state ?? snapshot.validation?.evidence_state ?? snapshot.calibration?.evidence_state ?? snapshot.warmup?.evidence_state)
  const parts = [customerStateLabel(state)]
  if (venueCount != null) parts.push(`${venueCount} source${venueCount === 1 ? '' : 's'}`)
  if (historyCount != null) parts.push(`${historyCount} historical point${historyCount === 1 ? '' : 's'}`)
  if (evidence) parts.push(`quality ${customerStateLabel(evidence)}`)
  if (reasons.length) parts.push(customerReason(reasons[0]))
  return parts.join(' · ')
}

export function moduleMissingExplanation(snapshot: ModuleStateSnapshot | null | undefined, label: string): string {
  if (!snapshot) return `${label} is not available yet.`
  const reasons = moduleMissingReasons(snapshot)
  return `${label} is unavailable. ${customerReason(reasons[0])} · ${customerStateLabel(moduleDataState(snapshot))}`
}

export function moduleStateRecovery(snapshot: ModuleStateSnapshot | null | undefined, loading: boolean, subject: string, error?: string | null): ModuleRecoveryCopy {
  const state = moduleDataState(snapshot, loading)
  if (error) return { heading: `${subject} is temporarily unavailable`, body: customerReason(error), action: 'Try again' }
  if (loading || state === 'SYNCHRONIZING') return { heading: `Updating ${subject}`, body: 'The latest available data remains visible while new market data loads.', action: 'Try again' }
  if (state === 'PARTIAL') return { heading: `${subject}: limited data`, body: moduleCoverageLine(snapshot), action: 'Refresh' }
  if (state === 'STALE') return { heading: `${subject}: last available data`, body: moduleCoverageLine(snapshot), action: 'Refresh' }
  if (state === 'ERROR') return { heading: `${subject} is temporarily unavailable`, body: moduleCoverageLine(snapshot), action: 'Try again' }
  if (state === 'NOT_SUPPORTED') return { heading: `${subject} is not available for this selection`, body: moduleCoverageLine(snapshot), action: 'Change selection' }
  if (state === 'NO_DATA') return { heading: `No ${subject} data available`, body: moduleCoverageLine(snapshot), action: 'Refresh' }
  return { heading: `${subject} is live`, body: moduleCoverageLine(snapshot), action: 'Refresh' }
}
