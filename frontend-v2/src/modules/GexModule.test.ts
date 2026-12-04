import { describe, expect, it } from 'vitest'
import type { ChainRecord, ChainSnapshot, InstrumentCatalog } from '../lib/api'
import { terminalTime } from '../lib/format'
import appSource from '../App.tsx?raw'
import gexSource from './GexModule.tsx?raw'
import { bucketsFor, exposureRows, gexAge, gexDataState, gexExposureCoverage, gexFinite, gexOptionSide, gexPreferredSnapshot, gexPriceState, gexSnapshotTime, gexTickerCatalog, gexVisibleDataState } from './GexModule'

describe('GexModule factual contracts', () => {
  it('keeps Greek profiles auto-framed without zoom and shows both walls by default', () => {
    const profiles = gexSource.slice(gexSource.indexOf('function ExposureBars('), gexSource.indexOf('function SpotChart('))
    expect(profiles).not.toContain('onWheel=')
    expect(profiles).not.toContain('useYAxisDragScale')
    expect(profiles).not.toContain('gex-y-axis-scale-handle')
    expect(profiles).toContain("const [showPutWall, setShowPutWall] = useUiState('showPutWall', true)")
    expect(profiles).toContain("const [showCallWall, setShowCallWall] = useUiState('showCallWall', true)")
    expect(profiles).toContain('<clipPath')
    expect(profiles).toContain('onPointerMove={handlePointerMove}')
    expect(profiles).toContain('className="chart-tooltip exposure-bars-tooltip"')
  })
  it('uses terminal resources instead of direct catalog/chain requests or warmup gating', () => {
    expect(gexSource).toContain("useState(() => normalizeGexTicker(initialTicker ?? '') || 'BTC')")
    expect(gexSource).toContain("useRef<string | null>(normalizeGexTicker(initialTicker ?? '') || null)")
    expect(gexSource).toContain('catalogResource(sessionId)')
    expect(gexSource).toContain('volatilityChainResource(mode, sessionId, rawVenues, ticker)')
    expect(gexSource).toContain("candlesResource(ticker, '1d', 365)")
    expect(gexSource).toContain('useTerminalResource(chainDescriptor)')
    expect(gexSource).toContain('useTerminalResource(catalogDescriptor)')
    expect(gexSource).toContain('useTerminalResource(candleDescriptor)')
    expect(gexSource).toContain('useMarketUpdateRefresh(refreshGex, 5_000, undefined, 15_000, viewPublications)')
    expect(gexSource).not.toContain('api.catalog(')
    expect(gexSource).not.toContain('api.chain(')
    expect(appSource).not.toContain('completeWarmup(warmup)')
    expect(appSource).toContain("'training', 'gex'")
  })

  it('parses only explicit option sides and strict finite numbers', () => {
    expect(gexOptionSide({ option_type: 'C' })).toBe('call')
    expect(gexOptionSide({ option_type: 'CALL' })).toBe('call')
    expect(gexOptionSide({ option_type: 'P' })).toBe('put')
    expect(gexOptionSide({ option_type: 'PUT' })).toBe('put')
    expect(gexOptionSide({ option_type: 'CALL_SPREAD' })).toBeNull()
    expect(gexOptionSide({ option_type: '' })).toBeNull()
    expect(gexOptionSide({})).toBeNull()
    expect(gexFinite(null)).toBeNull()
    expect(gexFinite(undefined)).toBeNull()
    expect(gexFinite('')).toBeNull()
    expect(gexFinite('0')).toBe(0)
  })

  it('does not classify unknown option types as PUT or synthesize zero DTE', () => {
    const rows = exposureRows([
      { option_type: 'C', strike: 100, underlying_price: 100, oi_notional_usd: 10_000, gamma: 0.02, gex: 123, dte: null },
      { option_type: 'weird', strike: 100, underlying_price: 100, oi_notional_usd: 10_000, gex: -999 },
      { option_type: 'P', strike: 90, underlying_price: 100, oi_notional_usd: 5_000, gamma: 0.01, gex: -45, dte: 7 },
    ] as ChainRecord[])

    expect(rows).toHaveLength(2)
    expect(rows[0]).toMatchObject({ strike: 100, isCall: true, gex: 123 })
    expect(Number.isNaN(rows[0].dte)).toBe(true)
    expect(rows[1]).toMatchObject({ strike: 90, isCall: false, gex: -45, dte: 7 })
    expect(gexSource).toContain('row.dte >= 0 && row.dte < 1 && Number.isFinite(row.gex)')
    expect(gexSource).toContain('if (!row.expiry || row.dte < 1 || !Number.isFinite(row.gex)) return')
    expect(gexSource).toContain('expires within 24h')
  })

  it('requires backend canonical exposure fields instead of deriving greeks locally', () => {
    expect(exposureRows([{ option_type: 'C', strike: 100, underlying_price: 100, oi_notional_usd: 10_000, gamma: 0.02, delta: 0.5, vanna: 0.1, charm: 0.01 }] as ChainRecord[])).toEqual([])
    expect(exposureRows([{ option_type: 'P', strike: 100, gex: 0, oi_notional_usd: null, open_interest: 99, contract_multiplier: 100 }] as ChainRecord[])[0]).toMatchObject({ gex: 0, oiNotional: null })
  })

  it('keeps one-sided buckets nullable instead of displaying fabricated zero sides', () => {
    const rows = exposureRows([
      { option_type: 'C', strike: 100, gex: 12, oi_notional_usd: 1000 },
      { option_type: 'P', strike: 110, gex: -5, oi_notional_usd: null },
      { option_type: 'C', strike: 110, gex: 7, oi_notional_usd: 700 },
      { option_type: 'P', strike: 120, dex: -3, oi_notional_usd: 300 },
    ] as ChainRecord[])

    const gammaBuckets = bucketsFor(rows, 'gamma')
    expect(gammaBuckets.find((bucket) => bucket.strike === 100)).toMatchObject({ call: 12, put: null, net: 12, oiNotional: 1000, oiNotionalPartial: false })
    expect(gammaBuckets.find((bucket) => bucket.strike === 110)).toMatchObject({ call: 7, put: -5, net: 2, oiNotional: null, oiNotionalPartial: true })
    expect(gammaBuckets.some((bucket) => bucket.strike === 120)).toBe(false)
  })

  it('retains contributor freshness evidence in exposure buckets', () => {
    const rows = exposureRows([
      { option_type: 'C', strike: 100, gex: 12, exchange: 'deribit', observed_at: '2026-09-25T10:00:00Z', row_freshness: 'FRESH' },
      { option_type: 'P', strike: 100, gex: -5, venues: 'okx, bybit', observed_at: '2026-09-25T09:00:00Z', row_freshness: 'STALE' },
    ] as ChainRecord[])
    expect(bucketsFor(rows, 'gamma')[0]).toMatchObject({ venues: ['DERIBIT', 'OKX', 'BYBIT'], staleVenues: ['OKX', 'BYBIT'], freshestAt: '2026-09-25T10:00:00Z' })
    const aggregated = exposureRows([{
      option_type: 'C', strike: 110, gex: 8, exchange: 'aggregated', all_venues: 'deribit, okx',
      stale_venues: 'okx', aggregate_is_stale: false, freshest_timestamp: '2026-09-25T11:00:00Z',
    }] as ChainRecord[])
    expect(bucketsFor(aggregated, 'gamma')[0]).toMatchObject({ venues: ['DERIBIT', 'OKX'], staleVenues: ['OKX'], freshestAt: '2026-09-25T11:00:00Z' })
  })

  it('allows the spot tab to render from retained candles when exposure rows are empty', () => {
    expect(gexSource).toContain("tab !== 'spot' && !rows.length")
    expect(gexSource).toContain('SpotChart symbol={ticker} candles={heatCandles}')
  })

  it('never fabricates a gamma flip from the smallest net exposure strike', () => {
    expect(gexSource).toContain("const showGammaFlip = metric === 'gamma' && Number.isFinite(flip)")
    expect(gexSource).not.toContain("rows.reduce((best, row) => Math.abs(row.net) < Math.abs(best.net) ? row : best, rows[0]).strike")
    expect(gexSource).toContain('showGammaFlip && flipX != null && resolvedFlip != null')
    expect(gexSource).toMatch(/x=\{clamp\(flipX - 7, [^\n]+textAnchor="end" className="gex-flip-reference-label"/)
    expect(gexSource).toMatch(/x=\{clamp\(spotX \+ 7, [^\n]+textAnchor="start" className="gex-last-price-reference-label"/)
  })

  it('keeps source catalog ordering deterministic without limiting to BTC/ETH/SOL', () => {
    const catalog = {
      coverage: { SOL: ['deribit'], ADA: ['bybit'], ETH: ['deribit'], BTC: ['deribit'], USDC: ['spot'], XAUT: ['bybit'] },
    } as unknown as InstrumentCatalog

    expect(gexTickerCatalog(catalog)).toEqual(['BTC', 'ETH', 'SOL', 'ADA', 'XAUT'])
  })

  it('labels backend freshness and retained update failures truthfully', () => {
    const retained = { symbol: 'BTC', state: 'LIVE', scope: 'RAW', venues: [], updated_at: '2026-09-11T00:00:00Z', records: [] } as ChainSnapshot
    const published = Date.parse('2026-09-11T00:00:00Z')
    expect(gexDataState(retained, false, false, 'timeout')).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2} · UPDATE FAILED$/)
    expect(gexDataState(undefined, true, false, null)).toBe('UPDATING')
    expect(gexDataState(undefined, false, false, 'timeout')).toBe('ERROR')
    expect(gexDataState({ ...retained, freshness: 'LIVE', data_age_seconds: 240, fresh_venues: ['deribit'], retained_venues: [], failed_venues: [], published_at: '2026-09-11T00:00:00Z' }, false, false, null, published)).toBe('LIVE · 1 EXPOSURE SOURCES')
    expect(gexDataState({ ...retained, freshness: 'LIVE', data_age_seconds: 240, fresh_venues: ['deribit'], retained_venues: [], failed_venues: [], published_at: '2026-09-11T00:00:00Z' }, false, true, null, published)).toBe('UPDATING')
    expect(gexDataState({ ...retained, freshness: 'LIVE', data_age_seconds: 240, fresh_venues: ['deribit'], retained_venues: [], failed_venues: [], published_at: '2026-09-11T00:00:00Z' }, false, false, null, published + 121_000)).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2}$/)
    expect(gexDataState({ ...retained, freshness: 'LIVE', data_age_seconds: 240, fresh_venues: ['deribit'], retained_venues: [], failed_venues: [], published_at: '2026-09-11T00:00:00Z' }, false, false, null, published + 601_000)).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2}$/)
    const delayed = { ...retained, freshness: 'DELAYED', data_age_seconds: 91, published_at: '2026-09-11T00:00:00Z', updated_at: '2026-09-11T01:00:00Z' } as ChainSnapshot
    expect(gexDataState(delayed, false, false, null, published)).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2}$/)
    expect(gexSnapshotTime(delayed)).toBe(terminalTime(delayed.updated_at))
    expect(gexDataState({ ...retained, freshness: 'PARTIAL', fresh_venues: ['deribit'], retained_venues: ['okx'], published_at: '2026-09-11T00:00:00Z', meta: { ...retained.meta!, data_state: 'PARTIAL' } }, false, false, null, published)).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2}$/)
    expect(gexDataState({ ...retained, freshness: 'CACHE_FALLBACK', retained_venues: ['okx'], published_at: '2026-09-11T00:00:00Z' }, false, false, null)).toMatch(/^LAST AVAILABLE · \d{2}:\d{2}:\d{2}$/)
    expect(gexDataState({ ...retained, freshness: 'PARTIAL', fresh_venues: ['deribit'], meta: { schema_version: 2, data_state: 'PARTIAL', observed_at: null, generated_at: '2026-09-11T00:00:00Z', freshness_ms: null, generation: null, scope: 'RAW', completeness: { complete: false, received: null, expected: null, ratio: null, scope: null }, sources: { requested: null, succeeded: [], failed: [] }, missing_reasons: ['okx_timeout'] } }, false, false, null, published + 600_000)).toMatch(/^LAST AVAILABLE ·/)
  })

  it('uses the exact coverage metadata and only retains a live complete snapshot for degraded data', () => {
    const full = { symbol: 'BTC', state: 'LIVE', freshness: 'LIVE', scope: 'RAW', venues: ['deribit'], updated_at: null, records: [{ strike: 100 }] } as unknown as ChainSnapshot
    const weak = { ...full, records: [] } as ChainSnapshot
    const partial = { ...full, meta: { data_state: 'PARTIAL' } } as unknown as ChainSnapshot
    const completeSmaller = { ...full, records: [{ strike: 100 }] } as ChainSnapshot
    const coverage = { ...full, meta: { exposure_coverage: { connected_venues: ['deribit', 'okx'], contributor_venues: ['deribit'], total_rows: 8, eligible_rows: 6 } } } as unknown as ChainSnapshot

    expect(gexExposureCoverage(coverage)).toEqual({ connected: ['DERIBIT', 'OKX'], contributors: ['DERIBIT'], count: 1, totalRows: 8, eligibleRows: 6 })
    expect(gexExposureCoverage(full)).toEqual({ connected: ['DERIBIT'], contributors: ['DERIBIT'], count: 1, totalRows: null, eligibleRows: null })
    expect(gexPreferredSnapshot(weak, full)).toBe(full)
    expect(gexPreferredSnapshot(partial, full)).toBe(full)
    const newerPartial = { ...partial, updated_at: '2026-09-27T01:01:00Z' }
    expect(gexPreferredSnapshot(newerPartial, { ...full, updated_at: '2026-09-27T01:00:00Z' })).toBe(newerPartial)
    expect(gexVisibleDataState(partial, full, false, false, null)).toMatch(/^LAST AVAILABLE ·/)
    expect(gexPreferredSnapshot(completeSmaller, { ...full, records: [{ strike: 100 }, { strike: 110 }, { strike: 120 }] } as ChainSnapshot)).toBe(completeSmaller)
    expect(gexExposureCoverage({ ...full, venues: ['aevo'], meta: { exposure_coverage: { connected_venues: ['aevo'], contributor_venues: [], total_rows: 1, eligible_rows: 0 } } } as unknown as ChainSnapshot).contributors).toEqual([])
  })

  it('only calls a price live when a current tick is available', () => {
    const now = Date.parse('2026-09-25T12:00:00Z')
    expect(gexPriceState('CONNECTED', now - 90_000, now)).toBe('PRICE LIVE')
    expect(gexPriceState('LIVE', now - 1_000, now)).toBe('PRICE LIVE')
    expect(gexPriceState('WAITING', now - 1_000, now)).toBe('PRICE LIVE')
    expect(gexPriceState('CONNECTED', null, now)).toBe('PRICE CONNECTING')
    expect(gexPriceState('CONNECTED', now - 91_000, now)).toContain('PRICE DELAYED · LAST TICK')
    expect(gexPriceState('RECONNECTING', now - 1_000, now)).toBe('PRICE RECONNECTING')
    expect(gexAge(null)).toBe('age unknown')
  })

  it('declares the modeled units, proxy convention, and keyboard/raw control semantics', () => {
    expect(gexSource).toContain('Modeled Black-Scholes')
    expect(gexSource).toContain('USD Δ / 1% spot')
    expect(gexSource).toContain('calls + / puts − proxy')
    expect(gexSource).toContain('aria-pressed={selectedRawVenues.includes(venue)}')
    expect(gexSource).toContain('tabIndex={0}')
    expect(gexSource).not.toContain('role="slider"')
    expect(gexSource).toContain("event.key === 'ArrowUp'")
    expect(gexSource).toContain("event.key === 'ArrowRight'")
    expect(gexSource).toContain("event.key === 'Home'")
    expect(gexSource).not.toContain("chainStateLabel === 'READY'")
    expect(gexSource).toContain("['summary', 'spot', 'gamma', 'delta', 'vanna', 'charm']")
    expect(gexSource).toContain('gex-exposure-coverage')
  })
})
