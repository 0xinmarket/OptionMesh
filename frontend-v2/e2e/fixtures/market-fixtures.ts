import type {
  Bootstrap,
  Candles,
  ChainRecord,
  ChainSnapshot,
  DataMode,
  InstrumentCatalog,
  LiveFlowSnapshot,
  PublicQuotes,
  VolatilityIndexResponse,
} from '../../src/lib/api'

export const e2eSessionId = 'e2e-session-abc123'
export const fixtureUpdatedAt = '2026-08-31T12:00:00.000Z'

export const bootstrapFixture: Bootstrap = {
  session_id: e2eSessionId,
  market_venues: ['deribit', 'okx'],
  service_state: 'LIVE',
  transport_state: 'CONNECTED',
}

export const catalogFixture: InstrumentCatalog = {
  instruments: [
    { underlying: 'BTC', exchange: 'deribit', instrument: 'BTC-26SEP26-85000-C', expiry: '2026-09-26' },
    { underlying: 'BTC', exchange: 'okx', instrument: 'BTC-26SEP26-85000-P', expiry: '2026-09-26' },
    { underlying: 'ETH', exchange: 'deribit', instrument: 'ETH-26SEP26-5200-C', expiry: '2026-09-26' },
    { underlying: 'SOL', exchange: 'okx', instrument: 'SOL-26SEP26-220-C', expiry: '2026-09-26' },
  ],
  quotes: { BTC: 85_200, ETH: 5_150, SOL: 220 },
  coverage: {
    BTC: ['deribit', 'okx'],
    ETH: ['deribit'],
    SOL: ['okx'],
  },
  venues: ['deribit', 'okx'],
  failures: [],
  state: 'LIVE',
  updated_at: fixtureUpdatedAt,
}

export const quotesFixture: PublicQuotes = {
  quotes: { BTC: 85_200, ETH: 5_150, SOL: null },
  sources: ['deribit', 'okx'],
  failures: [],
  state: 'PARTIAL',
  scope: 'PUBLIC SPOT',
  updated_at: fixtureUpdatedAt,
}

function optionRecords(symbol: string, spot: number, mode: DataMode): ChainRecord[] {
  const venue = mode === 'RAW' ? 'deribit' : 'aggregated'
  const scopeVenue = mode === 'RAW' ? venue : 'OPTIONMESH'
  return [
    {
      underlying: symbol,
      exchange: venue,
      instrument: `${symbol}-26SEP26-${Math.round(spot * 0.95)}-P`,
      expiry: '2026-09-26',
      strike: Math.round(spot * 0.95),
      option_type: 'P',
      dte: 26,
      underlying_price: spot,
      open_interest: 125,
      open_interest_underlying: 125,
      volume_24h: 12,
      volume_underlying: 12,
      volume_notional_usd: 108_000,
      delta: -0.32,
      gamma: 0.0012,
      vanna: null,
      charm: -0.0008,
      mark_iv: 61.5,
      last_usd: spot * 0.035,
      venues: scopeVenue,
    },
    {
      underlying: symbol,
      exchange: venue,
      instrument: `${symbol}-26SEP26-${Math.round(spot)}-C`,
      expiry: '2026-09-26',
      strike: Math.round(spot),
      option_type: 'C',
      dte: 26,
      underlying_price: spot,
      open_interest: 142,
      open_interest_underlying: 142,
      volume_24h: 18,
      volume_underlying: 18,
      volume_notional_usd: 182_000,
      delta: 0.52,
      gamma: 0.0019,
      vanna: 0.021,
      charm: null,
      mark_iv: symbol === 'ETH' ? null : 58.4,
      last_usd: spot * 0.045,
      venues: scopeVenue,
    },
    {
      underlying: symbol,
      exchange: venue,
      instrument: `${symbol}-31DEC26-${Math.round(spot * 1.1)}-C`,
      expiry: '2026-12-31',
      strike: Math.round(spot * 1.1),
      option_type: 'C',
      dte: 122,
      underlying_price: spot,
      open_interest: 98,
      open_interest_underlying: 98,
      volume_24h: null,
      volume_underlying: null,
      volume_notional_usd: null,
      delta: 0.38,
      gamma: 0.0009,
      vanna: 0.017,
      charm: -0.0004,
      mark_iv: 62.1,
      venues: scopeVenue,
    },
    {
      underlying: symbol,
      exchange: venue,
      instrument: `${symbol}-31DEC26-${Math.round(spot * 0.9)}-P`,
      expiry: '2026-12-31',
      strike: Math.round(spot * 0.9),
      option_type: 'P',
      dte: 122,
      underlying_price: spot,
      open_interest: 76,
      open_interest_underlying: 76,
      volume_24h: 9,
      volume_underlying: 9,
      volume_notional_usd: 74_000,
      delta: -0.26,
      gamma: 0.0007,
      vanna: -0.014,
      charm: -0.0003,
      mark_iv: 64.2,
      venues: scopeVenue,
    },
  ]
}

function symbolSpot(symbol: string) {
  if (symbol === 'ETH') return 5_150
  if (symbol === 'SOL') return 220
  return 85_200
}

export function chainFixture(symbol: string, mode: DataMode): ChainSnapshot {
  const spot = symbolSpot(symbol)
  const records = optionRecords(symbol, spot, mode)
  return {
    symbol,
    scope: mode === 'RAW' ? 'RAW PUBLIC OPTION CHAIN' : 'AGGREGATED PUBLIC OPTION CHAIN',
    venues: mode === 'RAW' ? ['deribit', 'okx'] : ['optionmesh'],
    state: symbol === 'ETH' ? 'PARTIAL' : 'LIVE',
    updated_at: fixtureUpdatedAt,
    analytics: {
      iv_atm: symbol === 'ETH' ? null : 58.4,
      iv_rank: symbol === 'ETH' ? null : 42.7,
      skew: -3.4,
      vix_style_30d: symbol === 'ETH' ? null : 61.2,
      realized_vol_30d: symbol === 'ETH' ? null : 44.8,
      gamma_flip_spot: symbol === 'ETH' ? null : spot * 0.98,
    },
    metric_history: [0, 1, 2, 3].map((index) => ({
      timestamp: new Date(Date.parse(fixtureUpdatedAt) - (3 - index) * 86_400_000).toISOString(),
      symbol,
      iv_atm: symbol === 'ETH' ? null : 54 + index,
      iv_rank: null,
      vix_style_30d: symbol === 'ETH' ? null : 58 + index,
      skew: null,
      realized_vol_30d: null,
      sharpe_annualized: null,
      call_volume: 10 + index,
      put_volume: 8 + index,
      call_open_interest: 100 + index,
      put_open_interest: 80 + index,
      total_open_interest: 180 + index,
      oi_change_pct: null,
      call_premium_proxy: null,
      put_premium_proxy: null,
      net_premium_proxy: null,
      total_premium_proxy: null,
    })),
    records,
  }
}

export function candlesFixture(symbol: string, interval = '1d'): Candles {
  const spot = symbolSpot(symbol)
  return {
    symbol,
    interval,
    source: 'E2E PUBLIC SNAPSHOT',
    records: Array.from({ length: 12 }, (_, index) => {
      const close = spot + (index - 6) * (spot > 1_000 ? 140 : 2)
      return {
        timestamp: new Date(Date.parse(fixtureUpdatedAt) - (11 - index) * 86_400_000).toISOString(),
        open: close - 12,
        high: close + 25,
        low: close - 30,
        close,
        volume: 1_000 + index * 10,
      }
    }),
  }
}

export function liveFlowFixture(): LiveFlowSnapshot {
  return {
    symbol: 'ALL',
    scope: 'RAW PUBLIC OPTION PRINTS',
    venues: ['deribit', 'okx'],
    updated_at: fixtureUpdatedAt,
    trades: [
      {
        timestamp: fixtureUpdatedAt,
        underlying: 'BTC',
        symbol: 'BTC',
        side: 'ASK',
        strike: 85_000,
        option_type: 'C',
        instrument: 'BTC-26SEP26-85000-C',
        expiry: '2026-09-26',
        dte: 26,
        underlying_price: 85_200,
        bid_usd: 3_850,
        ask_usd: 3_920,
        price_usd: 3_910,
        size: 4.5,
        premium_usd: 175_950,
        volume_24h: 18,
        open_interest: 142,
        bid_volume: 50,
        ask_volume: 50,
        exchange: 'deribit',
        leg_count: 1,
      },
      {
        timestamp: fixtureUpdatedAt,
        underlying: 'ETH',
        symbol: 'ETH',
        side: 'BID',
        strike: 5_200,
        option_type: 'P',
        instrument: 'ETH-26SEP26-5200-P',
        expiry: '2026-09-26',
        dte: 26,
        underlying_price: 5_150,
        bid_usd: 210,
        ask_usd: 216,
        price_usd: 211,
        size: 18,
        premium_usd: 37_980,
        volume_24h: 41,
        open_interest: 320,
        exchange: 'deribit',
        leg_count: 1,
      },
      {
        timestamp: fixtureUpdatedAt,
        underlying: 'SOL',
        symbol: 'SOL',
        side: 'ASK',
        strike: 220,
        option_type: 'C',
        instrument: 'SOL-26SEP26-220-C',
        expiry: '2026-09-26',
        dte: 26,
        underlying_price: 220,
        bid_usd: 8.1,
        ask_usd: 8.6,
        price_usd: 8.55,
        size: 125,
        premium_usd: 1_068.75,
        volume_24h: 92,
        open_interest: 880,
        exchange: 'okx',
        leg_count: 1,
      },
    ],
  }
}

export function volatilityIndexFixture(symbol: string, mode: DataMode): VolatilityIndexResponse {
  const partial = symbol === 'ETH'
  const venues = mode === 'RAW' ? ['deribit'] : ['optionmesh']
  return {
    symbol,
    index_name: `${symbol}VI30`,
    display_name: `${symbol} 30D Volatility Index`,
    target_days: 30,
    timestamp: fixtureUpdatedAt,
    data_age_seconds: partial ? null : 12,
    current: {
      vi: partial ? null : 61.24,
      rv: partial ? null : 44.2,
      vi30: partial ? null : 61.24,
      rv30: partial ? null : 44.2,
      drift_vol_points: partial ? null : 1.5,
      variance_risk_premium: partial ? null : 0.28,
    },
    consolidated: {
      value: partial ? null : 61.24,
      state: partial ? 'PARTIAL' : 'LIVE',
      venues: partial ? [] : venues,
      near_term: partial ? null : { expiry: '2026-09-26', dte: 26, strike_count: 18, forward: 85_400, k0: 85_000, strike_min: 70_000, strike_max: 100_000, venues: ['deribit'], reason: null },
      next_term: null,
      reason: partial ? 'Insufficient OTM strip after filtering.' : null,
    },
    by_venue: [
      {
        venue: 'deribit',
        index_name: `${symbol}VI30`,
        value: partial ? null : 61.24,
        difference_to_consolidated: null,
        state: partial ? 'UNAVAILABLE' : 'LIVE',
        updated_at: partial ? null : fixtureUpdatedAt,
        near_term: null,
        next_term: null,
        reason: partial ? 'No usable near/next term pair.' : null,
      },
    ],
    history: [
      { timestamp: fixtureUpdatedAt, vi: partial ? null : 61.24, rv: partial ? null : 44.2, vi30: partial ? null : 61.24, rv30: partial ? null : 44.2, drift_vol_points: partial ? null : 1.5, variance_risk_premium: partial ? null : 0.28, state: partial ? 'PARTIAL' : 'LIVE' },
    ],
    methodology: {
      family: 'MODEL_FREE_VARIANCE',
      version: `e2e-${mode.toLowerCase()}`,
      year_days: 365,
      risk_free_rate: 0,
      rv_sampling: partial ? null : '1d close-to-close',
      target_days: 30,
    },
    quality: {
      state: partial ? 'PARTIAL' : 'LIVE',
      warnings: partial ? ['Insufficient OTM strip after filtering.'] : [],
      coverage_from: null,
      coverage_to: null,
    },
  }
}

export function marketSnapshotFrame(sequence = 1) {
  return {
    type: 'market_snapshot',
    source: 'collector',
    state: 'LIVE',
    observed_at: fixtureUpdatedAt,
    published_at: fixtureUpdatedAt,
    last_cycle_at: `e2e-cycle-${sequence}`,
    sequence,
    quotes: quotesFixture.quotes,
    venues: ['deribit', 'okx'],
  }
}

export function candleFrame(symbol: string, interval: string) {
  const latest = candlesFixture(symbol, interval).records.at(-1)!
  return {
    type: 'candle',
    state: 'LIVE',
    provider: 'E2E PUBLIC WS',
    symbol,
    interval,
    observed_at: fixtureUpdatedAt,
    last_trade_at: fixtureUpdatedAt,
    record: { ...latest, close: latest.close + 5, high: latest.high + 5 },
  }
}
