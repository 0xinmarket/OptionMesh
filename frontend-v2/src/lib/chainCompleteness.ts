import type { ChainSnapshot } from './api'
import { customerReason, customerStateLabel } from './moduleStateEvidence'

const fieldLabels: Record<string, string> = {
  delta: 'Delta',
  iv: 'IV',
  volume: 'volume',
  open_interest: 'OI',
}

function completenessParts(snapshot: ChainSnapshot | null | undefined) {
  if (!snapshot) {
    return {
      state: 'UPDATING',
      sources: 'sources loading',
      sourceCompleteness: 'availability updating',
      recordCompleteness: 'records loading',
      observed: 'update time pending',
      fieldText: 'field availability updating',
      reasonText: 'data loading',
    }
  }
  const state = String(snapshot?.sync_state ?? snapshot?.meta?.data_state ?? snapshot?.state ?? 'UNKNOWN')
  const sourceCount = snapshot?.source_count ?? snapshot?.meta?.sources?.succeeded?.length ?? snapshot?.venues?.length ?? 0
  const expectedSourceCount = snapshot?.expected_source_count ?? snapshot?.meta?.sources?.requested?.length ?? null
  const allSourcesConnected = expectedSourceCount != null && expectedSourceCount > 0 && sourceCount >= expectedSourceCount
  const updatingSourceCount = snapshot?.retained_venues?.length ?? 0
  const sourcesComplete = snapshot?.sources_complete ?? snapshot?.completeness?.sources_complete ?? snapshot?.meta?.completeness?.sources_complete ?? null
  const sources = expectedSourceCount != null && expectedSourceCount > 0
    ? `sources ${sourceCount}/${expectedSourceCount}`
    : `sources ${sourceCount}`
  const complete = snapshot?.completeness?.complete ?? snapshot?.meta?.completeness?.complete
  const recordCompleteness = complete === true ? 'records available' : complete === false ? 'some records unavailable' : 'current venue listings shown'
  const sourceCompleteness = sourcesComplete === true
    ? 'all sources available'
    : sourcesComplete === false && expectedSourceCount != null && sourceCount >= expectedSourceCount
      ? 'some sources delayed'
      : sourcesComplete === false ? 'some sources unavailable' : 'source availability updating'
  const observedAt = snapshot?.observed_at ?? snapshot?.meta?.observed_at ?? snapshot?.updated_at ?? null
  const observed = observedAt ? `observed ${observedAt}` : 'observation time unavailable'
  const missingFields = Object.entries(snapshot?.field_quality ?? {})
    .filter(([field, quality]) => field in fieldLabels && Number(quality?.missing ?? 0) > 0)
    .map(([field, quality]) => ({ label: fieldLabels[field], missing: Number(quality.missing) }))
  const fieldText = missingFields.length ? `unavailable ${missingFields.map(({ label, missing }) => `${label} ${missing}`).join(', ')}` : 'key fields available'
  const coverageText = missingFields.map(({ label, missing }) => `${missing.toLocaleString('en-US')} ${missing === 1 ? 'contract' : 'contracts'} without ${label}`).join(' · ')
  const scopedCoverage = allSourcesConnected && missingFields.length > 0
  const updateText = updatingSourceCount > 0
    ? `${updatingSourceCount} ${updatingSourceCount === 1 ? 'source' : 'sources'} updating`
    : null
  const reasons = snapshot?.missing_reasons ?? snapshot?.meta?.missing_reasons ?? []
  const reasonText = reasons.length ? customerReason(reasons[0]) : 'no availability issue reported'

  const delta = snapshot?.field_quality?.delta
  const iv = snapshot?.field_quality?.iv
  const analyticsTotal = Math.max(Number(delta?.supported_total ?? delta?.total ?? 0), Number(iv?.supported_total ?? iv?.total ?? 0))
  const analyticsReady = Math.min(Number(delta?.available ?? analyticsTotal), Number(iv?.available ?? analyticsTotal))
  const analyticsText = analyticsTotal > 0 ? `${analyticsReady.toLocaleString('en-US')}/${analyticsTotal.toLocaleString('en-US')} CONTRACTS ANALYTICS READY` : 'ANALYTICS UPDATING'
  const unsupported = Object.entries(snapshot?.field_quality ?? {})
    .filter(([field, quality]) => field in fieldLabels && Number(quality?.unsupported ?? 0) > 0)
    .map(([field, quality]) => `${(quality?.unsupported_sources ?? []).map((source) => source.toUpperCase()).join(', ')} does not publish contract ${fieldLabels[field]}`)
  const supportText = unsupported.length ? unsupported.join(' · ') : null

  return { state, sources, sourceCompleteness, recordCompleteness, observed, fieldText, coverageText, scopedCoverage, updateText, reasonText, analyticsText, supportText }
}

export function chainCompletenessSummary(snapshot: ChainSnapshot | null | undefined): string {
  const { state, sources, sourceCompleteness, recordCompleteness, fieldText, scopedCoverage, updateText, analyticsText } = completenessParts(snapshot)

  if (scopedCoverage) return `CONTRACT COVERAGE · ${sources.replace('sources ', '')} SOURCES CONNECTED${updateText ? ` · ${updateText.toUpperCase()}` : ''} · ${analyticsText}`
  return `${customerStateLabel(state)} · ${sources} · ${sourceCompleteness} · ${recordCompleteness} · ${fieldText}`
}

export function chainCompletenessDetail(snapshot: ChainSnapshot | null | undefined): string {
  const { state, sources, sourceCompleteness, recordCompleteness, observed, fieldText, coverageText, scopedCoverage, updateText, reasonText, analyticsText, supportText } = completenessParts(snapshot)

  if (scopedCoverage) return `Contract coverage · ${sources.replace('sources ', '')} sources connected${updateText ? ` · ${updateText}` : ''} · ${analyticsText.toLowerCase()} · ${coverageText}${supportText ? ` · ${supportText}` : ''} · ${observed} · ${reasonText}`
  return `${customerStateLabel(state)} · ${sources} · ${sourceCompleteness} · ${recordCompleteness} · ${observed} · ${fieldText} · ${reasonText}`
}
