import { describe, expect, it } from 'vitest'
import type { ChainRecord, ChainSnapshot } from '../lib/api'
import screenerSource from './OptionsScreenerModule.tsx?raw'
import { screenerOptionType, screenerRecovery, screenerRowsFromRecords, screenerShouldShowStateNote } from './OptionsScreenerModule'

function record(underlying: string, option_type: unknown = 'C', overrides: Partial<ChainRecord> = {}): ChainRecord {
  return {
    underlying,
    option_type,
    strike: 100,
    expiry: '2027-03-31',
    instrument: `${underlying}-31MAR27-100-${option_type}`,
    exchange: 'deribit',
    volume_24h: 10,
    open_interest: 20,
    ...overrides,
  } as ChainRecord
}

function snapshot(sync_state: ChainSnapshot['sync_state']): ChainSnapshot {
  return {
    symbol: 'ALL',
    scope: 'SCREENER',
    venues: ['deribit'],
    sync_state,
    state: sync_state,
    updated_at: '2026-09-11T08:00:00Z',
    records: [],
  } as ChainSnapshot
}

describe('OptionsScreenerModule factual-state contracts', () => {
  it('keeps the SCREENER market-chain resource and retained refresh path', () => {
    expect(screenerSource).toContain('screenerPageResource(mode, sessionId, rawVenues, { page: requestedPage, search')
    expect(screenerSource).toContain('useDebouncedSearch(query)')
    expect(screenerSource).toContain('useTerminalResource(descriptor)')
    expect(screenerSource).toContain('resource.refresh().catch(() => undefined)')
    expect(screenerSource).toContain('const refreshing = resource.refreshing && snapshot != null')
    expect(screenerSource).not.toContain('api.marketChain(')
  })

  it('parses only explicit call and put option types', () => {
    expect(screenerOptionType('C')).toBe('CALL')
    expect(screenerOptionType('CALL')).toBe('CALL')
    expect(screenerOptionType('P')).toBe('PUT')
    expect(screenerOptionType('PUT')).toBe('PUT')
    expect(screenerOptionType('')).toBeNull()
    expect(screenerOptionType('future')).toBeNull()
    expect(screenerOptionType(undefined)).toBeNull()
  })

  it('preserves every factual underlying while excluding missing or unsupported option types', () => {
    const rows = screenerRowsFromRecords([
      record('BTC', 'C'),
      record('ETH', 'P'),
      record('SOL', 'CALL'),
      record('XRP', 'PUT'),
      record('MNT', 'C'),
      record('DOGE', 'FUTURE'),
      record('ADA', 'C', { option_type: undefined }),
    ])

    expect(rows.map((row) => row.underlying)).toEqual(['BTC', 'ETH', 'SOL', 'XRP', 'MNT'])
  })

  it('paginates the complete sorted result instead of permanently truncating it', () => {
    expect(screenerSource).toContain('const visibleRows = rows')
    expect(screenerSource).toContain('visibleRows.map((row) =>')
    expect(screenerSource).toContain('resultCount.toLocaleString')
    expect(screenerSource).not.toContain('.slice(0, 500)')
  })

  it('uses only normalized underlying quantities for volume and OI', async () => {
    const { volumeOf, oiOf } = await import('./OptionsScreenerModule')
    expect(volumeOf(record('BTC', 'C', { volume_24h: 1000, volume_underlying: 10 }))).toBe(10)
    expect(oiOf(record('BTC', 'C', { open_interest: 1000, open_interest_underlying: 20 }))).toBe(20)
    expect(volumeOf(record('BTC', 'C', { volume_underlying: 0 }))).toBe(0)
    expect(oiOf(record('BTC', 'C', { open_interest_underlying: 0 }))).toBe(0)
    for (const invalid of [undefined, null, -1, NaN, Infinity]) {
      expect(volumeOf(record('BTC', 'C', { volume_underlying: invalid }))).toBeNull()
      expect(oiOf(record('BTC', 'C', { open_interest_underlying: invalid }))).toBeNull()
    }
    expect(screenerSource).toContain('minimumVolume, sortBy: sortKey, direction')
    expect(screenerSource).toContain('const volume = volumeOf(row)')
  })

  it('identifies underlying-equivalent units in both the filter and table', () => {
    expect(screenerSource).toContain('MIN VOLUME · BASE')
    expect(screenerSource).toContain("`${label} · BASE`")
    expect(screenerSource).toContain('Quantity in units of the contract underlying')
  })

  it('does not show an absence banner for READY rows retained during a refresh', () => {
    expect(screenerShouldShowStateNote({ loading: false, error: null, state: 'READY', factualRecordCount: 5 })).toBe(false)
    expect(screenerShouldShowStateNote({ loading: true, error: null, state: 'READY', factualRecordCount: 5 })).toBe(true)
    expect(screenerShouldShowStateNote({ loading: false, error: 'failed', state: 'READY', factualRecordCount: 5 })).toBe(true)
    expect(screenerShouldShowStateNote({ loading: false, error: null, state: 'PARTIAL', factualRecordCount: 5 })).toBe(false)
    expect(screenerShouldShowStateNote({ loading: false, error: null, state: 'READY', factualRecordCount: 0 })).toBe(true)
  })

  it('uses screener-specific recovery copy for every non-ready state', () => {
    expect(screenerRecovery(null, true).heading).toBe('Updating Options Screener')
    expect(screenerRecovery(snapshot('NOT_SUPPORTED'), false).heading).toBe('Options Screener not supported for this scope')
    expect(screenerRecovery(snapshot('PARTIAL'), false).heading).toBe('Options Screener: limited data')
    expect(screenerRecovery(snapshot('STALE'), false).heading).toBe('Showing last available Options Screener data')
    expect(screenerRecovery(snapshot('ERROR'), false).heading).toBe('Options Screener is temporarily unavailable')
    expect(screenerRecovery(snapshot('NO_DATA'), false).heading).toBe('No option contracts available for this selection')
    expect(screenerRecovery(snapshot('READY'), false, 'timeout')).toMatchObject({
      heading: 'Options Screener is temporarily unavailable',
      body: 'A market data source is temporarily unavailable.',
      action: 'Try again',
    })
    expect(screenerRecovery(snapshot('NOT_SUPPORTED'), false).heading).not.toContain('Open interest')
  })

  it('keeps diagnostics out of the customer view and unavailable cells accessible', () => {
    expect(screenerSource).not.toContain('records excluded because option_type is missing or unsupported')
    expect(screenerSource).not.toContain('PUBLIC OPTIONS SNAPSHOT')
    expect(screenerSource).not.toContain('DELTA COVERAGE')
    expect(screenerSource).not.toContain("type.startsWith('C') ? 'CALL' : 'PUT'")
    expect(screenerSource).toContain("unavailable('Strike unavailable in the retained screener record')")
    expect(screenerSource).toContain("unavailable('DTE unavailable in the retained screener record')")
    expect(screenerSource).toContain("unavailable('Venue unavailable in the retained screener record')")
    expect(screenerSource).toContain('aria-label={reason}')
  })
})
