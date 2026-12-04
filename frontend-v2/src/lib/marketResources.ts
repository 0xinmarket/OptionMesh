import { api, type ChainSnapshot, type DataMode, type ExposureGreek, type VolatilityHistorySource } from './api'
import { getResourceSnapshot, preloadResource, resourceKey, type ResourceDescriptor, type ResourcePriority } from './terminalStore'
import { candleRangeLimit, readChartUrlState } from './chartingState'

export type ContractPrintIdentity = {
  symbol: string
  expiry: string
  strike: number
  optionType: string
}

type Page =
  | 'gex'
  | 'options-chain'
  | 'overview'
  | 'options-screener'
  | 'live-flow'
  | 'flow-alerts'
  | 'interval-flow'
  | 'odte-flow'
  | 'oi-explorer'
  | 'contract-lookup'
  | 'market-tide'
  | 'periscope'
  | 'exposures'
  | 'delta-flow'
  | 'charting'
  | 'volatility-index'
  | 'volatility'
  | 'training'

// Session identifiers authorize transport only; they are not part of public
// market-data identity. Keeping them in keys discarded every persisted cache
// entry whenever the backend issued a new session.
const RESOURCE_KEY_SCHEMA = 'market-v2'

function retainCompleteWindow<T extends { window?: { complete?: boolean; completeness_scope?: string } }>(key: string, next: T) {
  const current = getResourceSnapshot<T>(key).value
  // The retained journal plus hot tape includes the old window and new prints.
  // Its refresh flag must not freeze the chart at the previous observation.
  if (next.window?.completeness_scope === 'stale_retained_event_journal_plus_hot_tape') return next
  return next.window?.complete === false && current?.window?.complete === true ? current : next
}

function venuesPart(venues?: string[]) {
  return venues?.length ? [...venues].sort().join('|') : 'all'
}

function rawVenueScope(mode: DataMode, rawVenues: string[]) {
  return mode === 'RAW' ? rawVenues : undefined
}

export function catalogResource(sessionId: string) {
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'catalog']),
    ttlMs: 120_000,
    staleMs: 10 * 60_000,
    persist: true,
    fetch: (signal) => api.catalog(sessionId, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.catalog>>>
}

export function marketChainResource(mode: DataMode, sessionId: string, rawVenues: string[], view: 'SCREENER' | 'OI' = 'OI', oiTickersOnly = false) {
  const venues = rawVenueScope(mode, rawVenues)
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'market-chain', mode, view, view === 'OI' ? `oi-history-v15-side-totals${oiTickersOnly ? '-tickers' : ''}` : 'screener-source-v3', venuesPart(venues)])
  return {
    key,
    ttlMs: 6_000,
    staleMs: view === 'SCREENER' ? 30 * 60_000 : 2 * 60_000,
    persist: true,
    fetch: async (signal) => {
      const next = await api.marketChain(mode, sessionId, venues, view, signal, oiTickersOnly)
      const previous = getResourceSnapshot<ChainSnapshot>(key).value
      if ((previous?.records.length || previous?.ticker_summaries?.length) && !next.records.length && !next.ticker_summaries?.length && String(next.meta?.data_state ?? next.state).toUpperCase() === 'SYNCHRONIZING') return { ...previous, updating: true }
      return next
    },
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.marketChain>>>
}

export function screenerPageResource(mode: DataMode, sessionId: string, rawVenues: string[], options: Parameters<typeof api.screenerPage>[3]) {
  const venues = rawVenueScope(mode, rawVenues)
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'screener-page-v1', mode, venuesPart(venues), options.page, options.search,
    options.optionType, options.minimumVolume, options.sortBy, options.direction])
  return {
    key, ttlMs: 6_000, staleMs: 30 * 60_000, persist: true,
    fetch: async (signal) => {
      const next = await api.screenerPage(mode, sessionId, venues, options, signal)
      const previous = getResourceSnapshot<ChainSnapshot>(key).value
      if (previous?.records.length && !next.records.length && (next.updating || next.meta?.data_state === 'SYNCHRONIZING')) return { ...previous, updating: true }
      return next
    },
  } satisfies ResourceDescriptor<ChainSnapshot>
}

export function optionChainQuotesResource(mode: DataMode, sessionId: string, rawVenues: string[], symbol: string) {
  const venues = rawVenueScope(mode, rawVenues)
  const underlying = symbol.trim().toUpperCase() || 'BTC'
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'chain-quotes-v1', mode, venuesPart(venues), underlying])
  return {
    key, ttlMs: 6_000, staleMs: 2 * 60_000, persist: true,
    fetch: async (signal) => {
      const next = await api.chainQuotes(underlying, mode, sessionId, venues, signal)
      const previous = getResourceSnapshot<ChainSnapshot>(key).value
      if (previous?.records.length && !next.records.length && (next.updating || next.meta?.data_state === 'SYNCHRONIZING')) return { ...previous, updating: true }
      return next
    },
  } satisfies ResourceDescriptor<ChainSnapshot>
}

export function volatilityChainResource(mode: DataMode, sessionId: string, rawVenues: string[], symbol: string) {
  const venues = rawVenueScope(mode, rawVenues)
  const underlying = symbol.trim().toUpperCase() || 'BTC'
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'volatility-chain', mode, venuesPart(venues), underlying]),
    ttlMs: 8_000,
    staleMs: 2 * 60_000,
    persist: true,
    fetch: (signal) => api.chain(underlying, mode, sessionId, venues, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.chain>>>
}

export function volatilityDisplayResource(mode: DataMode, sessionId: string, rawVenues: string[], symbol: string, includeSurfaceHistory = false, historyDays = 30, historySource: VolatilityHistorySource = 'recorded') {
  const venues = rawVenueScope(mode, rawVenues)
  const underlying = symbol.trim().toUpperCase() || 'BTC'
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'volatility-chain-v4', mode, venuesPart(venues), underlying, includeSurfaceHistory ? 'surfaces' : 'display', historyDays, historySource])
  return {
    key,
    ttlMs: 8_000,
    staleMs: 2 * 60_000,
    persist: !includeSurfaceHistory && historySource === 'recorded',
    fetch: async (signal) => {
      const next = await api.volatilityChain(underlying, mode, sessionId, venues, signal, includeSurfaceHistory, historyDays, historySource)
      if ((next.volatility_history_source ?? 'recorded') !== historySource) throw new Error('Volatility response has a different history source')
      const previous = getResourceSnapshot<ChainSnapshot>(key).value
      const latestHistory = previous?.volatility_history?.published_at && next.volatility_history?.published_at && Date.parse(previous.volatility_history.published_at) > Date.parse(next.volatility_history.published_at) ? previous.volatility_history : next.volatility_history
      const transient = next.updating || String(next.meta?.data_state ?? next.state).toUpperCase() === 'SYNCHRONIZING'
      if (previous?.records.length && !next.records.length && transient) return { ...previous, volatility_history: latestHistory ?? previous.volatility_history, updating: true }
      if (previous?.updated_at && next.updated_at && Date.parse(next.updated_at) < Date.parse(previous.updated_at)) return { ...previous, volatility_history: latestHistory ?? previous.volatility_history }
      return { ...next, volatility_history: latestHistory }
    },
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.chain>>>
}

export function candlesResource(symbol: string, interval: string, limit: number) {
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'candles', symbol, interval, limit]),
    ttlMs: 45_000,
    staleMs: 5 * 60_000,
    persist: true,
    fetch: (signal) => api.candles(symbol, interval, limit, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.candles>>>
}

export function liveFlowResource(sessionId: string, symbol: string, days: number, limit: number, rawVenues: string[]) {
  const underlying = symbol.trim().toUpperCase() || 'ALL'
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'live-flow', underlying, days, limit, venuesPart(rawVenues)])
  return {
    key,
    ttlMs: 2_000,
    staleMs: 60_000,
    persist: true,
    fetch: async (signal) => {
      const next = await api.liveFlow(sessionId, underlying, days, limit, rawVenues, signal)
      const previous = getResourceSnapshot<typeof next>(key).value
      if (previous?.trades.length && !next.trades.length && (next.meta?.data_state === 'SYNCHRONIZING' || next.window?.complete === false)) return { ...next, trades: previous.trades, updated_at: previous.updated_at }
      return next
    },
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.liveFlow>>>
}

export function optionVolumeHistoryResource(sessionId: string, symbol: string, days: number, intervalMinutes: number, rawVenues: string[]) {
  const underlying = symbol.trim().toUpperCase() || 'BTC'
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'option-volume-history-v3', underlying, days, intervalMinutes, venuesPart(rawVenues)])
  return {
    key,
    ttlMs: 30_000,
    staleMs: 24 * 60 * 60_000,
    persist: true,
    fetch: async (signal) => retainCompleteWindow(key, await api.optionVolumeHistory(sessionId, underlying, days, intervalMinutes, rawVenues, signal)),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.optionVolumeHistory>>>
}

export function intervalFlowResource(mode: DataMode, sessionId: string, symbol: string, hours: number, limit: number, rawVenues: string[], date?: string | null) {
  const underlying = symbol.trim().toUpperCase() || 'ALL'
  const venues = rawVenueScope(mode, rawVenues)
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'interval-flow', mode, underlying, hours, limit, date ?? '-', venuesPart(venues)]),
    ttlMs: 4_000,
    staleMs: 90_000,
    persist: true,
    fetch: (signal) => api.intervalFlow(sessionId, underlying, hours, limit, mode, date, venues, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.intervalFlow>>>
}

export function flowAlertsResource(sessionId: string, symbol: string, limit: number, rawVenues: string[]) {
  const underlying = symbol.trim().toUpperCase() || 'ALL'
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'flow-alerts', underlying, limit, venuesPart(rawVenues)]),
    ttlMs: 4_000,
    staleMs: 90_000,
    persist: true,
    fetch: (signal) => api.flowAlerts(sessionId, underlying, limit, rawVenues, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.flowAlerts>>>
}

export function odteFlowResource(sessionId: string, symbol: string, rawVenues: string[]) {
  const underlying = symbol.trim().toUpperCase() || 'BTC'
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'odte-flow', underlying, venuesPart(rawVenues)]),
    ttlMs: 4_000,
    staleMs: 24 * 60 * 60_000,
    persist: true,
    fetch: (signal) => api.odteFlow(sessionId, underlying, rawVenues, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.odteFlow>>>
}

export function contractLookupContextResource(sessionId: string, symbol: string, rawVenues: string[]) {
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'workspace', 'contract-lookup', symbol, venuesPart(rawVenues)]),
    ttlMs: 30_000,
    staleMs: 5 * 60_000,
    persist: true,
    fetch: async (signal) => {
      const [candles, prints] = await Promise.allSettled([
        api.candles(symbol, '1h', 720, signal),
        api.liveFlow(sessionId, symbol, 7, 1_000, rawVenues, signal),
      ])
      return {
        candles: candles.status === 'fulfilled' ? candles.value : null,
        prints: prints.status === 'fulfilled' ? prints.value : null,
        errors: [
          ...(candles.status === 'rejected' ? ['candles'] : []),
          ...(prints.status === 'rejected' ? ['prints'] : []),
        ],
      }
    },
  } satisfies ResourceDescriptor<{
    candles: Awaited<ReturnType<typeof api.candles>> | null
    prints: Awaited<ReturnType<typeof api.liveFlow>> | null
    errors: string[]
  }>
}

export function contractLookupContractPrintsResource(sessionId: string, identity: ContractPrintIdentity | null, rawVenues: string[], days = 30) {
  if (!identity) {
    const empty: Awaited<ReturnType<typeof api.contractPrintHistory>> = {
      symbol: '',
      scope: 'NO CONTRACT SELECTED',
      venues: [],
      updated_at: null,
      trades: [],
    }
    return {
      key: resourceKey([RESOURCE_KEY_SCHEMA, 'contract-print-history', 'missing']),
      ttlMs: 0,
      staleMs: 0,
      persist: false,
      fetch: async () => empty,
    } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.contractPrintHistory>>>
  }
  const key = resourceKey([RESOURCE_KEY_SCHEMA, 'contract-print-history-v2', identity.symbol, identity.expiry, identity.strike, identity.optionType, days, venuesPart(rawVenues)])
  return {
    key,
    ttlMs: 30_000,
    staleMs: 24 * 60 * 60_000,
    persist: true,
    fetch: async (signal) => retainCompleteWindow(key, await api.contractPrintHistory(sessionId, identity.symbol, identity.expiry, identity.strike, identity.optionType, days, rawVenues, signal)),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.contractPrintHistory>>>
}

export function venueExposureProfileResource(
  mode: DataMode,
  sessionId: string,
  rawVenues: string[],
  symbol: string,
  filters: { greek: ExposureGreek; expiry?: string; dteMax: number; display: 'absolute' | 'change'; lookback: 0 | 10 | 20 | 30 },
) {
  const venues = rawVenueScope(mode, rawVenues)
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'venue-exposure-profile', mode, symbol, venuesPart(venues), filters.greek, filters.expiry ?? '-', filters.dteMax, filters.display, filters.lookback]),
    ttlMs: 30_000,
    staleMs: 5 * 60_000,
    persist: true,
    fetch: (signal) => api.venueExposureProfile(symbol, mode, sessionId, venues, filters, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.venueExposureProfile>>>
}

export function venueExposureSummaryResource(mode: DataMode, sessionId: string, rawVenues: string[], symbol: string) {
  const venues = rawVenueScope(mode, rawVenues)
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'venue-exposure-summary', mode, symbol, venuesPart(venues)]),
    ttlMs: 30_000,
    staleMs: 5 * 60_000,
    persist: true,
    fetch: (signal) => api.venueExposure(symbol, mode, sessionId, venues, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.venueExposure>>>
}

export function exposureTableResource(
  mode: DataMode,
  sessionId: string,
  rawVenues: string[],
  symbol: string,
  filters: { greek: ExposureGreek; expiry?: string; dteMin: number; dteMax: number },
) {
  const venues = rawVenueScope(mode, rawVenues)
  const underlying = symbol.trim().toUpperCase() || 'BTC'
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'exposure-table-v3', mode, venuesPart(venues), underlying, filters.greek, filters.expiry ?? '-', filters.dteMin, filters.dteMax]),
    ttlMs: 45_000,
    staleMs: 5 * 60_000,
    persist: true,
    fetch: (signal) => api.exposureTable(underlying, mode, sessionId, venues, filters, signal),
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.exposureTable>>>
}

export function volatilityIndexResource(mode: DataMode, sessionId: string, rawVenues: string[], symbol: string, targetDays: number, historyScope: 'recorded' | 'okx_reconstructed' = 'recorded', historyDays?: number) {
  const venues = rawVenueScope(mode, rawVenues)
  return {
    key: resourceKey([RESOURCE_KEY_SCHEMA, 'volatility-index-current-closed-rv-v1', mode, venuesPart(venues), symbol, targetDays, historyScope, historyDays ?? 'full']),
    ttlMs: 30_000,
    staleMs: 2 * 60_000,
    persist: historyScope === 'recorded',
    fetch: async (signal) => {
      const data = await api.volatilityIndex(symbol, targetDays, mode, sessionId, venues, signal, historyScope, historyDays)
      if ((data.history_scope ?? 'recorded') !== historyScope || data.historical && (data.historical.scope ?? 'recorded') !== historyScope) {
        throw new Error('The backend returned a different history scope. Restart with matching application updates.')
      }
      return data
    },
  } satisfies ResourceDescriptor<Awaited<ReturnType<typeof api.volatilityIndex>>>
}

export function preloadPageData(
  page: Page,
  context: { mode: DataMode; sessionId: string; rawVenues: string[]; symbol?: string },
  priority: ResourcePriority,
) {
  const { mode, sessionId, rawVenues } = context
  const descriptors: ResourceDescriptor<unknown>[] = []
  switch (page) {
    case 'charting': {
      const state = readChartUrlState()
      descriptors.push(candlesResource(context.symbol?.trim().toUpperCase() || 'BTC', state.interval, candleRangeLimit(state.range, state.interval)))
      break
    }
    case 'live-flow':
      descriptors.push(liveFlowResource(sessionId, 'ALL', 1, 300, rawVenues))
      break
    case 'options-screener':
      descriptors.push(screenerPageResource(mode, sessionId, rawVenues, { page: 0, search: '', optionType: 'ALL', minimumVolume: 0, sortBy: 'volume', direction: 'desc' }))
      break
    case 'interval-flow':
      descriptors.push(intervalFlowResource(mode, sessionId, 'ALL', 24, 1_000, rawVenues))
      break
    case 'flow-alerts':
      descriptors.push(flowAlertsResource(sessionId, 'ALL', 500, rawVenues))
      break
    case 'odte-flow':
      descriptors.push(catalogResource(sessionId), odteFlowResource(sessionId, 'BTC', rawVenues), candlesResource('BTC', '5m', 2_500))
      break
    case 'contract-lookup':
      descriptors.push(catalogResource(sessionId), contractLookupContextResource(sessionId, 'BTC', rawVenues))
      break
    case 'market-tide':
      descriptors.push(catalogResource(sessionId), volatilityChainResource(mode, sessionId, rawVenues, 'BTC'), optionVolumeHistoryResource(sessionId, 'BTC', 7, 5, rawVenueScope(mode, rawVenues) ?? []), candlesResource('BTC', '5m', 2_500))
      break
    case 'gex':
      descriptors.push(catalogResource(sessionId), volatilityChainResource(mode, sessionId, rawVenues, 'BTC'), candlesResource('BTC', '1d', 365))
      break
    case 'periscope':
      descriptors.push(
        catalogResource(sessionId),
        venueExposureProfileResource(mode, sessionId, rawVenues, 'BTC', { greek: 'gamma', dteMax: 3650, display: 'absolute', lookback: 0 }),
        candlesResource('BTC', '5m', 720),
      )
      break
    case 'exposures':
      descriptors.push(catalogResource(sessionId), exposureTableResource(mode, sessionId, rawVenues, 'BTC', { greek: 'gamma', dteMin: 0, dteMax: 3650 }))
      break
    case 'volatility-index':
      descriptors.push(catalogResource(sessionId), volatilityIndexResource(mode, sessionId, rawVenues, 'BTC', 30, 'recorded', 1))
      break
    case 'volatility':
      descriptors.push(catalogResource(sessionId), volatilityDisplayResource(mode, sessionId, rawVenues, 'BTC'))
      break
    case 'overview':
      descriptors.push(catalogResource(sessionId))
      break
    default:
      break
  }
  return descriptors.map((descriptor) => preloadResource(descriptor, { priority }))
}
