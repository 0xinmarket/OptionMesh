import { desktopBridge } from './desktopBridge'

export type DataMode = 'RAW' | 'AGGREGATED'
export type ExposureGreek = 'gamma' | 'delta' | 'vanna' | 'charm'
export type ContractDataState = 'READY' | 'SYNCHRONIZING' | 'PARTIAL' | 'STALE' | 'NO_DATA' | 'NOT_SUPPORTED' | 'ERROR'
export type ExposureCoverage = {
  connected_venues: string[]
  contributor_venues: string[]
  total_rows: number
  eligible_rows: number
  excluded_by_venue?: Record<string, number>
  missing_oi?: number
  missing_iv?: number
  missing_spot?: number
  missing_multiplier?: number
}
export type ContractMeta = {
  schema_version: 2
  data_state: ContractDataState
  observed_at: string | null
  generated_at: string
  freshness_ms: number | null
  generation: unknown | null
  scope: string
  record_count?: number
  completeness: {
    complete: boolean | null
    received: number | null
    expected: number | null
    ratio: number | null
    scope: string | null
    sources_complete?: boolean | null
  }
  sources: {
    requested: string[] | null
    succeeded: string[]
    failed: string[]
  }
  exposure_coverage?: ExposureCoverage | null
  missing_reasons: string[]
}

export type ChainCompleteness = {
  complete: boolean | null
  received: number | null
  expected: number | null
  ratio: number | null
  scope: string | null
  source_count?: number
  expected_source_count?: number | null
  sources_complete?: boolean | null
  source_ratio?: number | null
}

export type ChainFieldUnit = {
  unit?: string | null
  basis?: string | null
  [key: string]: unknown
}

export type ChainFieldQuality = {
  available?: number
  missing?: number
  total?: number
  supported_total?: number
  unsupported?: number
  unsupported_sources?: string[]
  ratio?: number | null
  columns?: string[]
  missing_reasons?: Record<string, number>
  [key: string]: unknown
}

export type VolatilityTermPoint = {
  expiry: string
  dte: number
  iv: number
  call_iv?: number | null
  put_iv?: number | null
}

export type VolatilityMomentPoint = {
  expiry: string
  dte: number | null
  observation_count: number
  mean_iv: number
  std_iv: number | null
  skew: number | null
  excess_kurtosis: number | null
}

export type CrashProbabilityMetric = {
  quote_curves?: Array<{ expiry: string; strike: number; bid_usd: number; ask_usd: number }>
  threshold_return: number
  horizon_days: number
  probability: number | null
  measure: 'risk_neutral' | string
  methodology_version: string
  expirations: Array<{ expiry: string; dte: number }>
  venues: string[]
  coverage: Record<string, number> | null
  unavailable_reason: string | null
}

export type VolatilityQuantPayload = {
  schema_version: number
  methodology: Record<string, unknown>
  variance_risk_premium_unit?: 'decimal_variance' | string
  term_structure: VolatilityTermPoint[]
  skew_by_expiry?: Array<{ expiry: string; dte: number; call_iv: number | null; put_iv: number | null; value: number | null; method: string; contributing_pairs: number; selection_details?: Array<{ source: string; call: { method: string; target_abs_delta: number; abs_deltas: number[] }; put: { method: string; target_abs_delta: number; abs_deltas: number[] } }> }>
  iv_distribution_moments: VolatilityMomentPoint[]
  forward_variance?: Array<{ near_expiry?: string; far_expiry?: string; near_dte?: number | null; far_dte?: number | null; dte: number | null; value: number | null; unit?: string; reason?: string | null }>
  forward_variance_unit?: 'decimal_variance_annualized' | string
  crash_probability?: CrashProbabilityMetric
  unavailable_metrics?: Record<string, string>
}

export type ChainRecord = {
  exchange?: string | null
  venues?: string | null
  instrument?: string | null
  contract_id?: string | null
  canonical_instrument_id?: string | null
  expiry?: string | null
  strike?: number | null
  option_type?: string | null
  pricing_basis?: string | null
  aggregation_contract_terms?: string | null
  dte?: number | null
  underlying_price?: number | null
  open_interest?: number | null
  open_interest_underlying?: number | null
  oi_notional_usd?: number | null
  volume_24h?: number | null
  volume_notional_usd?: number | null
  contract_multiplier?: number | null
  delta?: number | null
  delta_source?: 'VENUE_OBSERVED' | 'AGGREGATED_OBSERVED' | 'BLACK_SCHOLES_SPOT' | 'UNAVAILABLE' | string | null
  gamma?: number | null
  theta?: number | null
  vega?: number | null
  vanna?: number | null
  charm?: number | null
  theo?: number | null
  gex?: number | null
  dex?: number | null
  vex?: number | null
  cex?: number | null
  [key: string]: unknown
}

export type Candle = { timestamp: string; open: number; high: number; low: number; close: number; volume: number }
export type CandleMeta = {
  requested_limit?: number
  returned_records?: number
  earliest_observation?: string | null
  latest_observation?: string | null
  expected_buckets?: number
  missing_buckets?: number
  duplicate_buckets?: number
  volume_unit?: string
  attempted_sources?: string[]
  failed_sources?: string[]
}
export type Candles = { symbol: string; interval?: string; source: string; state?: string; updated_at?: string | null; meta?: CandleMeta; records: Candle[] }

const API_URL = import.meta.env.VITE_API_URL ?? ''
const WS_APPLICATION_PROTOCOL = 'optionmesh.v1'
const WS_SESSION_PROTOCOL_PREFIX = 'optionmesh.session.'

function streamBaseUrl(origin = window.location.origin): URL {
  return new URL(API_URL || origin, origin)
}

export function websocketProtocols(sessionId: string): string[] {
  return [WS_APPLICATION_PROTOCOL, `${WS_SESSION_PROTOCOL_PREFIX}${sessionId}`]
}

export function candleStreamUrl(symbol: string, interval: string, origin?: string): string {
  const base = streamBaseUrl(origin)
  base.protocol = base.protocol === 'https:' ? 'wss:' : 'ws:'
  base.pathname = `${base.pathname.replace(/\/$/, '')}/api/v1/ws/candles`
  base.search = new URLSearchParams({ symbol, interval }).toString()
  base.hash = ''
  return base.toString()
}

export function marketUpdateStreamUrl(origin?: string): string {
  const base = streamBaseUrl(origin)
  base.protocol = base.protocol === 'https:' ? 'wss:' : 'ws:'
  base.pathname = `${base.pathname.replace(/\/$/, '')}/api/v1/ws/market-updates`
  base.search = ''
  base.hash = ''
  return base.toString()
}
export type VolatilitySurfaceSnapshot = { timestamp: string; observations: [number, number, number][]; scope_id?: string; spot?: number | null; method?: string; generation_id?: string | null; term_structure?: VolatilityTermPoint[]; term_method?: string; surface_counts?: { admissible_observations: number; total_cells: number; represented_cells: number }; points?: Array<{ strike: number; dte: number; iv: number; expiry: string; contributors?: string }> }
export type ChainSnapshot = {
  pagination?: { page: number; page_size: number; total: number; catalog_count: number; generation_id?: string | null }
  updating?: boolean
  symbol: string
  history_scope_id?: string
  scope: string
  venues: string[]
  state: string
  updated_at: string | null
  freshness?: 'LIVE' | 'DELAYED' | 'CACHE_FALLBACK' | string
  data_age_seconds?: number | null
  requested_venues?: string[]
  fresh_venues?: string[]
  retained_venues?: string[]
  failed_venues?: string[]
  generation_id?: string | null
  published_at?: string | null
  exposure_model?: {
    version?: string
    assumption?: string
    units?: Partial<Record<'gex' | 'dex' | 'vex' | 'cex', string>>
  } | null
  sync_state?: ContractDataState | string
  observed_at?: string | null
  source_count?: number
  expected_source_count?: number | null
  sources_complete?: boolean | null
  missing_reasons?: string[]
  completeness?: ChainCompleteness
  field_units?: Record<string, ChainFieldUnit>
  field_quality?: Record<string, ChainFieldQuality>
  meta?: ContractMeta
  analytics?: {
    iv_atm?: number | null
    iv_rank?: number | null
    skew?: number | null
    vix_style_30d?: number | null
    realized_vol_30d?: number | null
    drift_vol_points?: number | null
    variance_risk_premium?: number | null
    sharpe_annualized?: number | null
    daily_observations?: number | null
    gamma_flip_spot?: number | null
    [key: string]: unknown
  } | null
  volatility_quant?: VolatilityQuantPayload
  delta_coverage?: {
    scope: 'returned_records' | string
    total: number
    observed: number
    modeled: number
    unavailable: number
    ratio: number | null
    missing_reasons: Record<string, number>
  }
  ticker_summaries?: Array<{
    underlying: string
    venue?: string | null
    timestamp: string | null
    volume_as_of?: string | null
    average_volume_ticker: number | null
    call_average_volume_ticker: number | null
    put_average_volume_ticker: number | null
    comparison_volume_ticker?: number | null
    call_comparison_volume_ticker?: number | null
    put_comparison_volume_ticker?: number | null
    comparison_venues?: string
    average_volume_samples: number | null
    average_volume_state: 'READY' | 'WARMING' | 'STALE'
    reference_volume_ticker?: number | null
    call_reference_volume_ticker?: number | null
    put_reference_volume_ticker?: number | null
    reference_current_volume_ticker?: number | null
    call_reference_current_volume_ticker?: number | null
    put_reference_current_volume_ticker?: number | null
    reference_state?: 'READY' | 'WARMING' | 'STALE'
    reference_reason?: string
    reference_as_of?: string | null
    reference_venues?: string
    all: OiTickerSection
    calls: OiTickerSection
    puts: OiTickerSection
  }>
  oi_volume_basis?: 'PARADEX_PUBLIC_EXECUTED_TRADES'
  oi_trade_volume_sources?: string[]
  aevo_oi_aggregates?: Array<{
    venue: 'aevo'
    underlying: string
    call_contracts: number
    put_contracts: number
    total_contracts: number
    daily_volume_contracts?: number | null
    fetched_at: string
  }>
  oi_source_coverage?: Array<{
    venue: string
    oi_supported: boolean | null
    contracts: number
    oi_available: number
    oi_fresh: number
    oi_fresh_underlying: number | null
    oi_retained_underlying: number | null
    volume_available: number
  }> | null
  metric_history?: OptionMetricPoint[]
  volatility_history?: {
    source?: VolatilityHistorySource
    published_at?: string | null
    limitation?: string
    research_only?: boolean
    current_reference?: ChainSnapshot['analytics']
    gap_reasons?: Record<string, number>
    windows?: Record<string, { observations: number; required: number; state: string }>
    identity_counts?: { rows: number; unique_observations: number; covered_slots: number; excluded_rows: number }
    scope_id?: string
    method?: string
    period_from?: string
    period_to?: string
    series: Record<string, Array<{ timestamp: string; value: number | null; scope_id?: string; skew_method?: string | null; realized_vol_method?: string | null; history_method?: string | null; history_source?: string | null; input_fingerprint?: string | null; generation_id?: string | null; iv_method?: string | null; utc_slot?: string; provisional?: boolean }>>
    coverage: Record<string, { scope_id: string; cadence_seconds: number; method: string; from: string | null; to: string | null; rows: number; valid_points: number; expected_points: number; state: string; unique_observations?: number; covered_slots?: number }>
    reconstruction: { state: string; stage?: string; recovered_points?: number; files_processed?: number; unverified_files?: number; last_error?: string | null; requested_days?: number; processed_days?: number; bytes_transferred?: number; checkpoints_calculated?: number }
  }
  volatility_history_source?: VolatilityHistorySource
  surface_history?: VolatilitySurfaceSnapshot[]
  previous_term_snapshot?: VolatilitySurfaceSnapshot
  records: ChainRecord[]
}

export type VolatilityHistorySource = 'recorded' | 'okx_reconstructed' | 'delta_mark'

export type OptionMetricPoint = {
  timestamp: string
  symbol: string
  metric_schema_version?: number
  quantity_state?: 'VERIFIED' | 'UNVERIFIED'
  scope_id?: string
  iv_atm: number | null
  iv_rank: number | null
  vix_style_30d: number | null
  skew: number | null
  realized_vol_30d: number | null
  drift_vol_points?: number | null
  variance_risk_premium?: number | null
  realized_vol_status?: string | null
  realized_vol_method?: string | null
  skew_method?: string | null
  sharpe_annualized: number | null
  call_volume: number | null
  put_volume: number | null
  call_open_interest: number | null
  put_open_interest: number | null
  total_open_interest: number | null
  oi_change_pct: number | null
  historical_oi_change_pct?: number | null
  oi_comparison_state?: 'COMPARABLE' | 'BASELINE' | 'COVERAGE_CHANGED' | 'UNVERIFIED' | null
  contributing_venues?: string | null
  contributing_venue_count?: number | null
  oi_observed_cells?: number | null
  oi_expected_cells?: number | null
  oi_coverage_ratio?: number | null
  volume_observed_cells?: number | null
  volume_expected_cells?: number | null
  volume_coverage_ratio?: number | null
  call_premium_proxy: number | null
  put_premium_proxy: number | null
  net_premium_proxy: number | null
  total_premium_proxy: number | null
}
export type Bootstrap = {
  session_id: string
  market_venues: string[]
  service_state: string
  transport_state?: string
}
export type InstrumentCatalog = {
  instruments: Array<Record<string, unknown>>
  quotes: Record<string, unknown> | unknown[]
  coverage: Record<string, string[]>
  venues: string[]
  failures: string[]
  state: string
  updated_at: string | null
}
export type PublicQuotes = {
  quotes: Record<string, number | null>
  sources: string[]
  failures: string[]
  state: string
  scope: string
  updated_at: string | null
}

export type LiveFlowRecord = Record<string, unknown>
export type TradeSources = {
  requested?: string[]
  publishing?: string[]
  retained?: string[]
  failed?: string[]
}

export type OiTickerSection = {
  oi: number | null
  oi_available_contracts?: number
  oi_contracts?: number
  oi_unit?: 'UNDERLYING'
  previous_oi: number | null
  listed_change: number | null
  volume: number | null
  volume_available_contracts?: number
  volume_contracts?: number
  previous_volume: number | null
  bid_volume: number | null
  ask_volume: number | null
}
export type LiveFlowSummaryState = 'KNOWN_EMPTY' | 'KNOWN' | 'PARTIAL' | 'UNAVAILABLE'
export type LiveFlowSummary = {
  prints?: number
  size?: number | null
  size_measured?: number
  size_missing?: number
  size_total?: number
  size_state?: LiveFlowSummaryState
  premium_usd?: number | null
  premium_usd_measured?: number
  premium_usd_missing?: number
  premium_usd_total?: number
  premium_usd_state?: LiveFlowSummaryState
  delta_pending_consolidation?: boolean
  [key: string]: unknown
}
export type LiveFlowSnapshot = {
  symbol: string
  scope: string
  venues: string[]
  updated_at: string | null
  trade_sources?: TradeSources
  field_coverage?: Record<string, { total: number; missing: number }>
  meta?: ContractMeta
  trades: LiveFlowRecord[]
  available_underlyings?: string[]
  underlying_counts?: Record<string, number>
  next_cursor?: string | null
  has_more?: boolean
  returned_count?: number
  window?: {
    days?: number
    since?: string
    until?: string
    complete?: boolean
    page_complete?: boolean
    completeness_scope?: string
    partitions_read?: number
    read_errors?: string[]
    collection?: {
      state?: 'COMPLETE' | 'INCOMPLETE'
      sequence_incomplete_venues?: string[]
      sequence_gap_count?: Record<string, number>
      sequence_missing_count?: Record<string, number>
      dropped_rows?: number
      backpressure_reconciliation_venues?: string[]
    }
    [key: string]: unknown
  }
  summary?: LiveFlowSummary
}
export type OptionVolumeMetricState = 'KNOWN' | 'PARTIAL' | 'UNAVAILABLE' | 'KNOWN_EMPTY'
export type OptionVolumeBucket = {
  timestamp: string
  underlying_price?: number | null
  call_volume: number | null
  call_volume_state?: OptionVolumeMetricState
  call_volume_measured?: number
  call_volume_missing?: number
  call_volume_total?: number
  call_volume_reason?: string
  put_volume: number | null
  put_volume_state?: OptionVolumeMetricState
  put_volume_measured?: number
  put_volume_missing?: number
  put_volume_total?: number
  put_volume_reason?: string
  net_premium_usd: number | null
  net_premium?: number | null
  net_premium_usd_state?: OptionVolumeMetricState
  net_premium_usd_measured?: number
  net_premium_usd_missing?: number
  net_premium_usd_total?: number
  net_premium_usd_reason?: string
  call_net_premium_usd?: number | null
  call_net_premium_usd_state?: OptionVolumeMetricState
  call_net_premium_usd_measured?: number
  call_net_premium_usd_missing?: number
  call_net_premium_usd_total?: number
  call_net_premium_usd_reason?: string
  put_net_premium_usd?: number | null
  put_net_premium_usd_state?: OptionVolumeMetricState
  put_net_premium_usd_measured?: number
  put_net_premium_usd_missing?: number
  put_net_premium_usd_total?: number
  put_net_premium_usd_reason?: string
  prints: number
}
export type OptionVolumeHistory = {
  symbol: string
  scope: string
  venues: string[]
  updated_at: string | null
  meta?: ContractMeta
  interval_minutes: number
  records: OptionVolumeBucket[]
  window?: {
    days?: number
    since?: string
    until?: string
    complete?: boolean
    completeness_scope?: string
    partitions_read?: number
    read_errors?: string[]
    missing_reasons?: string[]
    print_count?: number
    bucket_count?: number
    collection?: Record<string, unknown>
    [key: string]: unknown
  }
}
export type IntervalFlowRecord = Record<string, unknown>
export type IntervalFlowSnapshot = {
  symbol: string
  scope: string
  venues: string[]
  updated_at: string | null
  state?: string
  mode?: DataMode
  previous_date?: string | null
  next_date?: string | null
  available_date_start?: string | null
  available_date_end?: string | null
  sync_state?: ContractDataState | string
  meta?: ContractMeta
  rows: IntervalFlowRecord[]
}
export type FlowAlertRecord = Record<string, unknown>
export type FlowAlertsSnapshot = {
  symbol: string
  scope: string
  venues: string[]
  updated_at: string | null
  trade_sources?: TradeSources
  state?: string
  sync_state?: ContractDataState | string
  meta?: ContractMeta
  alerts: FlowAlertRecord[]
  diagnostics?: Record<string, unknown>
}

/** Actual print publishers; older payloads only expose factual snapshot venues. */
export function printingVenues(snapshot: { trade_sources?: TradeSources } | null | undefined, rows: Array<Record<string, unknown>>) {
  const venues = snapshot?.trade_sources?.publishing
  const factual = Array.isArray(venues) ? venues : rows.map((row) => typeof row.exchange === 'string' ? row.exchange : '')
  return [...new Set(factual.map((venue) => venue.toUpperCase()).filter(Boolean))]
}
export type VenueExposureRow = {
  exchange: string
  contracts: number
  gex: number | null
  dex: number | null
  vanna: number | null
  charm: number | null
  oi_notional_usd: number | null
  volume_notional_usd: number | null
}
export type VenueExposureSnapshot = {
  symbol: string
  mode?: DataMode
  scope: string
  venues: string[]
  state: string
  updated_at: string | null
  generation_id?: string | null
  published_at?: string | null
  meta?: ContractMeta
  assumption?: string | null
  rows: VenueExposureRow[]
}
export type VenueExposureProfileRow = {
  strike: number
  expiry?: string | null
  value: number | null
  call: number | null
  put: number | null
  previous: number | null
  change: number | null
  contracts: number
  venues: string
}
export type VenueExposureProfile = {
  symbol: string
  mode?: DataMode
  scope: string
  venues: string[]
  state: string
  sync_state?: string | null
  freshness?: string | null
  data_age_seconds?: number | null
  updated_at: string | null
  generation_id?: string | null
  published_at?: string | null
  meta?: ContractMeta
  assumption?: string | null
  greek: ExposureGreek
  display: 'absolute' | 'change'
  lookback_minutes: number
  compared_at: string | null
  expiry: string | null
  available_expiries: string[]
  dte_max: number
  spot: number | null
  gamma_flip: number | null
  gamma_flip_method?: string | null
  gamma_flip_status?: string | null
  history_scope_id?: string | null
  rows: VenueExposureProfileRow[]
  source_rows: VenueExposureRow[]
  history: Array<{ timestamp: string; value: number | null; spot: number | null }>
}
export type ExposureTableCell = {
  strike: number
  expiry: string
  dte: number | null
  value: number | null
  call: number | null
  put: number | null
  contracts: number | null
  venues: string
}
export type ExposureTableSnapshot = {
  symbol: string
  scope: string
  venues: string[]
  state: string
  updated_at: string | null
  published_at?: string | null
  meta?: ContractMeta
  assumption?: string | null
  greek: ExposureGreek
  spot: number | null
  available_expiries: string[]
  dte_min: number
  dte_max: number
  minimum: number | null
  maximum: number | null
  coverage?: {
    source_contracts: number
    usable_contracts: number
    strikes: number
    expiries: number
    discovered_cells?: number
    usable_cells?: number
    missing_value_cells?: number
    // Legacy aliases remain optional while stored snapshots catch up.
    expected_cells?: number
    observed_cells?: number
    missing_cells?: number
    coverage_ratio: number | null
  }
  cells: ExposureTableCell[]
}
export type DeltaFlowRow = {
  bucket: string
  venue?: string
  venues?: string[]
  option_type: string
  signed_delta_usd: number | null
  premium_usd: number | null
  spot_price: number | null
  eligible_prints?: number
}
export type DeltaFlowSnapshot = {
  symbol: string
  scope: string
  venues: string[]
  state: string
  freshness?: string | null
  updated_at: string | null
  generation_id?: string | null
  published_at?: string | null
  meta?: ContractMeta
  interval_minutes: number
  coverage?: {
    method?: string
    received_trades?: number
    eligible_trades?: number
    excluded_trades?: number
    coverage_ratio?: number | null
    missing_reasons?: Record<string, number>
    required_fields?: string[]
    requested_venues?: string[]
    printing_venues?: string[]
    contributor_venues?: string[]
    retained_venues?: string[]
    failed_venues?: string[]
    by_venue?: Record<string, {
      received_trades?: number
      eligible_trades?: number
      excluded_trades?: number
      coverage_ratio?: number | null
      missing_reasons?: Record<string, number>
    }>
  }
  rows: DeltaFlowRow[]
}

export type VolatilityIndexTerm = {
  expiry: string
  dte: number | null
  strike_count: number
  forward: number | null
  k0: number | null
  strike_min: number | null
  strike_max: number | null
  venues: string[]
  reason: string | null
}

export type VolatilityIndexResponse = {
  updating?: boolean
  current_error?: boolean
  history_scope?: 'recorded' | 'okx_reconstructed'
  historical?: {
    scope?: 'recorded' | 'okx_reconstructed'
    method?: string | null
    batch_id?: string | null
    published_at?: string | null
    venues?: string[]
    cadence_seconds?: number | null
    validated_days?: number
    gap_reasons?: Record<string, number>
    progress?: { state?: string; requested_days?: number; processed_days?: number; bytes_transferred?: number; vi_points?: number; drift_points?: number; errors?: Record<string, string>; updated_at?: string }
    series: Record<'vi' | 'rv' | 'rv_daily' | 'drift' | 'drift_daily', Array<{ timestamp: string; value: number; resolution_seconds: number; source: string; sampling: string; method?: string | null }>>
    coverage: Record<string, { rows: number; from: string | null; to: string | null }>
    replay_state: string
    price_rows: number
    price_rows_required: number
    limitation?: string | null
  } | null
  mode: DataMode
  generation_id: string
  published_at: string
  selected_venues: string[]
  meta?: {
    index_coverage: {
      requested_venues: string[]
      candidate_venues: string[]
      contributing_venues: string[]
      unavailable_by_venue: Record<string, string>
      near_term_contributors: string[]
      next_term_contributors: string[]
      eligible_strikes: number
    }
    price_history: {
      sampling: string | null
      rows: number
      coverage_from: string | null
      coverage_to: string | null
      expected_coverage_days: number
      completeness_state: string
      source: string
    }
  }
  missing_reasons?: string[]
  symbol: string
  index_name: string
  display_name: string
  history_scope_id: string
  target_days: number
  timestamp: string
  data_age_seconds: number | null
  current: { vi: number | null; rv: number | null; vi30: number | null; rv30: number | null; drift_vol_points: number | null; variance_risk_premium: number | null }
  consolidated: { value: number | null; state: string; venues: string[]; near_term: VolatilityIndexTerm | null; next_term: VolatilityIndexTerm | null; reason: string | null }
  by_venue: Array<{ venue: string; index_name: string; value: number | null; difference_to_consolidated: number | null; state: string; updated_at: string | null; near_term: VolatilityIndexTerm | null; next_term: VolatilityIndexTerm | null; reason: string | null }>
  history: Array<{ timestamp: string | null; vi: number | null; rv: number | null; vi30: number | null; rv30: number | null; drift_vol_points: number | null; variance_risk_premium: number | null; state: string }>
  methodology: { family: string; version: string; year_days: number; risk_free_rate: number; rv_sampling: string | null; target_days: number }
  quality: { state: string; warnings: string[]; coverage_from: string | null; coverage_to: string | null }
}

type CachedResponse = { value: unknown; expiresAt: number; staleUntil: number }

const responseCache = new Map<string, CachedResponse>()
const inFlightRequests = new Map<string, Promise<unknown>>()
const MAX_CACHED_RESPONSES = 24
const DESKTOP_REQUEST_ID_PREFIX = 'om_'

function responseTtl(path: string) {
  if (path.startsWith('/api/v1/catalog')) return 120_000
  if (path.startsWith('/api/v1/candles')) return 45_000
  if (path.startsWith('/api/v1/venue-exposure/profile')) return 60_000
  if (path.startsWith('/api/v1/venue-summary')) return 30_000
  if (path.startsWith('/api/v1/exposure-table')) return 45_000
  if (path.startsWith('/api/v1/volatility-index')) return 30_000
  if (path.startsWith('/api/v1/market-chain')) return 6_000
  if (path.startsWith('/api/v1/odte-flow')) return 4_000
  if (path.startsWith('/api/v1/live-flow')) return 2_000
  if (path.startsWith('/api/v1/chain')) return 8_000
  return 0
}

function responseStaleWindow(path: string) {
  if (path.startsWith('/api/v1/catalog')) return 10 * 60_000
  if (path.startsWith('/api/v1/candles')) return 5 * 60_000
  if (path.startsWith('/api/v1/venue-exposure/profile')) return 5 * 60_000
  if (path.startsWith('/api/v1/venue-summary')) return 5 * 60_000
  if (path.startsWith('/api/v1/exposure-table')) return 5 * 60_000
  if (path.startsWith('/api/v1/volatility-index')) return 2 * 60_000
  if (path.startsWith('/api/v1/market-chain')) return 2 * 60_000
  if (path.startsWith('/api/v1/odte-flow')) return 2 * 60_000
  if (path.startsWith('/api/v1/live-flow')) return 60_000
  if (path.startsWith('/api/v1/chain')) return 2 * 60_000
  return 0
}

function responseTimeout(path: string) {
  if (path.startsWith('/api/v1/live-flow')) return 120_000
  if (path.startsWith('/api/v1/interval-flow')) return 120_000
  if (path.startsWith('/api/v1/option-volume-history')) return 120_000
  if (path.startsWith('/api/v1/contract-print-history')) return 120_000
  if (path.startsWith('/api/v1/market-chain')) return 120_000
  if (path.startsWith('/api/v1/chain')) return 120_000
  if (path.startsWith('/api/v1/catalog')) return 60_000
  if (path.startsWith('/api/v1/candles')) return 60_000
  return 30_000
}

function trimResponseCache() {
  const now = Date.now()
  for (const [key, entry] of responseCache) {
    if (entry.staleUntil <= now) responseCache.delete(key)
  }
  while (responseCache.size > MAX_CACHED_RESPONSES) {
    const oldest = responseCache.keys().next().value
    if (oldest == null) break
    responseCache.delete(oldest)
  }
}

function desktopRequestId() {
  const random = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`
  return `${DESKTOP_REQUEST_ID_PREFIX}${random.replace(/[^A-Za-z0-9_-]/g, '')}`
}

function abortError() {
  return new DOMException('The request was aborted.', 'AbortError')
}

function headersRecord(headers: Headers): Record<string, string> {
  const record: Record<string, string> = {}
  headers.forEach((value, key) => { record[key] = value })
  return record
}

function queryRecord(searchParams: URLSearchParams): Record<string, string | string[]> {
  const query: Record<string, string | string[]> = {}
  searchParams.forEach((value, key) => {
    const existing = query[key]
    if (Array.isArray(existing)) existing.push(value)
    else if (existing !== undefined) query[key] = [existing, value]
    else query[key] = value
  })
  return query
}

function bridgeBody(body: BodyInit | null | undefined): unknown {
  if (body == null) return undefined
  if (typeof body === 'string') {
    try { return JSON.parse(body) } catch { return body }
  }
  if (body instanceof URLSearchParams) return Object.fromEntries(body.entries())
  throw new Error('Desktop API bridge only accepts string or URLSearchParams request bodies.')
}

async function desktopRequest<T>(path: string, headers: Headers, init?: RequestInit): Promise<T> {
  const bridge = desktopBridge()
  if (!bridge) throw new Error('OptionMesh desktop bridge is unavailable.')
  if (init?.signal?.aborted) throw abortError()
  const url = new URL(path, window.location.origin)
  const signal = init?.signal ?? null
  const requestId = signal ? desktopRequestId() : undefined
  const request = bridge.api.request<T>({
    responseFormat: 'json-text',
    ...(requestId ? { requestId } : {}),
    method: ((init?.method ?? 'GET').toUpperCase() === 'POST' ? 'POST' : 'GET'),
    path: url.pathname,
    query: queryRecord(url.searchParams),
    headers: headersRecord(headers),
    body: bridgeBody(init?.body),
    timeoutMs: responseTimeout(url.pathname),
  })
  let removeAbortListener: (() => void) | undefined
  const abort = requestId && signal
    ? new Promise<never>((_resolve, reject) => {
      const listener = () => {
        void bridge.api.cancel(requestId)
        reject(abortError())
      }
      signal.addEventListener('abort', listener, { once: true })
      removeAbortListener = () => signal.removeEventListener('abort', listener)
    })
    : null
  try {
    const response = await (abort ? Promise.race([request, abort]) : request)
    if (response.jsonBody !== undefined) response.data = JSON.parse(response.jsonBody) as T
    if (!response.ok) {
      const rawDetail = response.data && typeof response.data === 'object' && 'detail' in response.data
        ? (response.data as { detail?: unknown }).detail
        : undefined
      const detail = typeof rawDetail === 'string' && rawDetail ? rawDetail : null
      throw new Error(detail ?? response.error ?? 'The local market-data service is unavailable.')
    }
    return response.data as T
  } finally {
    removeAbortListener?.()
  }
}

async function request<T>(path: string, sessionId?: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (sessionId) headers.set('X-Terminal-Session', sessionId)
  const method = (init?.method ?? 'GET').toUpperCase()
  const cacheable = method === 'GET' && !init?.signal
  const cacheKey = `${sessionId ?? 'public'}:${path}`
  const ttl = cacheable ? responseTtl(path) : 0
  const staleWindow = ttl > 0 ? responseStaleWindow(path) : 0
  const cached = ttl > 0 ? responseCache.get(cacheKey) : undefined
  if (cached && cached.expiresAt > Date.now()) {
    // Refresh insertion order so frequently revisited modules survive the
    // small bounded cache without retaining an unbounded market-data lake.
    responseCache.delete(cacheKey)
    responseCache.set(cacheKey, cached)
    return cached.value as T
  }

  const fetchResponse = async () => {
    if (desktopBridge()) return desktopRequest<T>(path, headers, init)
    const response = await fetch(path, { ...init, headers })
    if (!response.ok) {
      const body = await response.json().catch(() => null) as { detail?: string } | null
      throw new Error(body?.detail ?? 'The local market-data service is unavailable.')
    }
    return response.json() as Promise<T>
  }

  if (cached && cached.staleUntil > Date.now()) {
    // Render retained factual data immediately and reconcile it in the
    // background. This removes navigation stalls without fabricating values.
    if (!inFlightRequests.has(cacheKey)) {
      const refresh = fetchResponse()
      inFlightRequests.set(cacheKey, refresh)
      void refresh.then((value) => {
        const now = Date.now()
        responseCache.set(cacheKey, { value, expiresAt: now + ttl, staleUntil: now + ttl + staleWindow })
        trimResponseCache()
      }).catch(() => undefined).finally(() => {
        if (inFlightRequests.get(cacheKey) === refresh) inFlightRequests.delete(cacheKey)
      })
    }
    responseCache.delete(cacheKey)
    responseCache.set(cacheKey, cached)
    return cached.value as T
  }
  if (cached) responseCache.delete(cacheKey)

  const pending = cacheable ? inFlightRequests.get(cacheKey) : undefined
  if (pending) return pending as Promise<T>

  const operation = fetchResponse()

  if (cacheable) inFlightRequests.set(cacheKey, operation)
  try {
    const value = await operation
    if (ttl > 0) {
      const now = Date.now()
      responseCache.set(cacheKey, { value, expiresAt: now + ttl, staleUntil: now + ttl + staleWindow })
      trimResponseCache()
    }
    return value
  } finally {
    if (cacheable && inFlightRequests.get(cacheKey) === operation) inFlightRequests.delete(cacheKey)
  }
}

function marketPath(endpoint: string, values: Record<string, string>, venues?: string[]) {
  const query = new URLSearchParams(values)
  venues?.forEach((venue) => query.append('venues', venue))
  return `${endpoint}?${query.toString()}`
}

export function decodeChainRecords(payload: ChainSnapshot & { record_columns?: string[] }): ChainSnapshot {
  if (!payload.record_columns) return payload
  const columns = payload.record_columns
  if (new Set(columns).size !== columns.length || columns.some((column) => typeof column !== 'string')) {
    throw new Error('Invalid chain columns')
  }
  const records = payload.records.map((row) => {
    if (!Array.isArray(row) || row.length !== columns.length) throw new Error('Invalid chain row')
    const record = Object.create(null) as ChainRecord
    for (let index = 0; index < columns.length; index++) record[columns[index]] = row[index]
    return record
  })
  // Decode once in the existing response cache; do not keep a second row table.
  payload.records = records
  delete payload.record_columns
  return payload
}

export const api = {
  bootstrap: () => request<Bootstrap>('/api/v1/bootstrap'),
  health: (sessionId: string) => request<Bootstrap>('/api/v1/health', sessionId),
  catalog: (sessionId: string, signal?: AbortSignal) => request<InstrumentCatalog>('/api/v1/catalog', sessionId, { signal }),
  candles: (symbol: string, interval = '1d', limit = 365, signal?: AbortSignal) => request<Candles>(marketPath('/api/v1/candles', { symbol, interval, limit: String(limit) }), undefined, { signal }),
  chain: (symbol: string, mode: DataMode, sessionId: string, venues?: string[], signal?: AbortSignal) => request<ChainSnapshot & { record_columns?: string[] }>(marketPath('/api/v1/chain', { symbol, mode, view: 'compact', include_surface_history: 'false' }, venues), sessionId, { signal }).then(decodeChainRecords),
  chainQuotes: (symbol: string, mode: DataMode, sessionId: string, venues?: string[], signal?: AbortSignal) => request<ChainSnapshot & { record_columns?: string[] }>(marketPath('/api/v1/chain', { symbol, mode, view: 'quotes' }, venues), sessionId, { signal }).then(decodeChainRecords),
  volatilityChain: (symbol: string, mode: DataMode, sessionId: string, venues?: string[], signal?: AbortSignal, includeSurfaceHistory = false, historyDays = 30, historySource: VolatilityHistorySource = 'recorded') => request<ChainSnapshot>(marketPath('/api/v1/chain', { symbol, mode, view: 'volatility', volatility_history_source: historySource, include_surface_history: String(includeSurfaceHistory), history_from: new Date(Date.now() - historyDays * 86_400_000).toISOString() }, venues), sessionId, { signal }),
  quotes: () => request<PublicQuotes>('/api/v1/quotes'),
  marketChain: (mode: DataMode, sessionId: string, venues?: string[], view: 'SCREENER' | 'OI' = 'OI', signal?: AbortSignal, oiTickersOnly = false) => request<ChainSnapshot & { record_columns?: string[] }>(marketPath('/api/v1/market-chain', { mode, view, compact: 'true', ...(oiTickersOnly && view === 'OI' ? { oi_tickers_only: 'true' } : {}) }, venues), sessionId, { signal }).then(decodeChainRecords),
  screenerPage: (mode: DataMode, sessionId: string, venues: string[] | undefined, options: { page: number; search: string; optionType: 'ALL' | 'C' | 'P'; minimumVolume: number; sortBy: string; direction: 'asc' | 'desc' }, signal?: AbortSignal) => request<ChainSnapshot & { record_columns?: string[] }>(marketPath('/api/v1/market-chain', {
    mode, view: 'SCREENER', compact: 'true', page: String(options.page), page_size: '100', search: options.search,
    option_type: options.optionType, minimum_volume: String(options.minimumVolume), sort_by: options.sortBy, direction: options.direction,
  }, venues), sessionId, { signal }).then(decodeChainRecords),
  liveFlow: (sessionId: string, symbol = 'ALL', days = 1, limit = 300, venues?: string[], signal?: AbortSignal, cursor?: string | null) => request<LiveFlowSnapshot>(marketPath('/api/v1/live-flow', { symbol, days: String(days), limit: String(limit), ...(cursor ? { cursor } : {}) }, venues), sessionId, { signal }),
  intervalFlow: (sessionId: string, symbol = 'ALL', hours = 24, limit = 1_000, mode: DataMode = 'RAW', date?: string | null, venues?: string[], signal?: AbortSignal) => request<IntervalFlowSnapshot>(marketPath('/api/v1/interval-flow', { symbol, hours: String(hours), limit: String(limit), mode, ...(date ? { date } : {}) }, venues), sessionId, { signal }),
  optionVolumeHistory: (sessionId: string, symbol = 'BTC', days = 1, intervalMinutes = 5, venues?: string[], signal?: AbortSignal) => request<OptionVolumeHistory>(marketPath('/api/v1/option-volume-history', { symbol, days: String(days), interval_minutes: String(intervalMinutes) }, venues), sessionId, { signal }),
  contractPrintHistory: (sessionId: string, symbol: string, expiry: string, strike: number, optionType: string, days = 30, venues?: string[], signal?: AbortSignal) => request<LiveFlowSnapshot>(marketPath('/api/v1/contract-print-history', {
    symbol,
    expiry,
    strike: String(strike),
    option_type: optionType,
    days: String(days),
  }, venues), sessionId, { signal }),
  odteFlow: (sessionId: string, symbol = 'BTC', venues?: string[], signal?: AbortSignal) => request<LiveFlowSnapshot>(marketPath('/api/v1/odte-flow', { symbol, days: '1', limit: '20000' }, venues), sessionId, { signal }),
  flowAlerts: (sessionId: string, symbol = 'ALL', limit = 500, venues?: string[], signal?: AbortSignal) => request<FlowAlertsSnapshot>(marketPath('/api/v1/flow-alerts', { symbol, limit: String(limit) }, venues), sessionId, { signal }),
  venueExposure: (symbol: string, mode: DataMode, sessionId: string, venues?: string[], signal?: AbortSignal) => request<VenueExposureSnapshot>(marketPath('/api/v1/venue-summary', { symbol, mode }, venues), sessionId, { signal }),
  venueExposureProfile: (symbol: string, mode: DataMode, sessionId: string, venues?: string[], filters?: { greek?: ExposureGreek; expiry?: string; dteMax?: number; display?: 'absolute' | 'change'; lookback?: number }, signal?: AbortSignal) => request<VenueExposureProfile>(marketPath('/api/v1/venue-exposure/profile', {
    symbol,
    mode,
    greek: filters?.greek ?? 'gamma',
    ...(filters?.expiry ? { expiry: filters.expiry } : {}),
    dte_max: String(filters?.dteMax ?? 3650),
    display: filters?.display ?? 'absolute',
    lookback_minutes: String(filters?.lookback ?? 0),
  }, venues), sessionId, { signal }),
  exposureTable: (symbol: string, mode: DataMode, sessionId: string, venues?: string[], filters?: { greek?: ExposureGreek; expiry?: string; dteMin?: number; dteMax?: number }, signal?: AbortSignal) => request<ExposureTableSnapshot>(marketPath('/api/v1/exposure-table', {
    symbol,
    mode,
    greek: filters?.greek ?? 'gamma',
    ...(filters?.expiry ? { expiry: filters.expiry } : {}),
    dte_min: String(filters?.dteMin ?? 0),
    dte_max: String(filters?.dteMax ?? 3650),
  }, venues), sessionId, { signal }),
  deltaFlow: (symbol: string, sessionId: string, days = 7, intervalMinutes = 5, mode: DataMode = 'RAW', venues?: string[], signal?: AbortSignal) => request<DeltaFlowSnapshot>(marketPath('/api/v1/delta-flow', {
    symbol,
    days: String(days),
    interval_minutes: String(intervalMinutes),
    mode,
  }, mode === 'RAW' ? venues : undefined), sessionId, { signal }),
  volatilityIndex: (symbol: string, targetDays: number, mode: DataMode, sessionId: string, venues?: string[], signal?: AbortSignal, historyScope: 'recorded' | 'okx_reconstructed' = 'recorded', historyDays?: number) => request<VolatilityIndexResponse>(marketPath('/api/v1/volatility-index', {
    symbol,
    target_days: String(targetDays),
    history_scope: historyScope,
    ...(historyDays != null ? { history_days: String(historyDays) } : {}),
    mode,
  }, venues), sessionId, { signal }),
}
