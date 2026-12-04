import { describe, expect, it } from 'vitest'
import type { ChainRecord } from '../lib/api'
import oiSource from './OIExplorerModule.tsx?raw'
import { oiRowsFromRecords, oiShouldShowStateNote, optionType, sortTickerRows, tickerRowsFromSummaries, toggleRawVenueSelection } from './OIExplorerModule'

function oiRecord(underlying: string, option_type: unknown = 'C', overrides: Partial<ChainRecord> = {}): ChainRecord {
  return {
    underlying,
    option_type,
    strike: 100,
    open_interest: 10,
    expiry: '2027-03-31',
    exchange: 'deribit',
    instrument: `${underlying}-31MAR27-100-C`,
    ...overrides,
  } as ChainRecord
}

describe('OIExplorerModule resource and data-state contracts', () => {
  it('uses complete ticker summaries before rebuilding the contract cohort', () => {
    expect(oiSource).toContain("view === 'CONTRACT' || !useCompleteSummaries ? oiRowsFromRecords(records) : []")
    expect(oiSource.indexOf('if (useCompleteSummaries) return sortTickerRows')).toBeLessThan(oiSource.indexOf('const groups = new Map<string, OiRow[]>()'))
  })
  it('does not reactivate Aevo through an old aggregate encart', () => {
    expect(oiSource).not.toContain('AEVO OPEN INTEREST')
    expect(oiSource).not.toContain('oi-aevo-aggregate')
  })

  it('uses the retained terminal resource for the OI market-chain view instead of a direct API request', () => {
    expect(oiSource).toContain("marketChainResource(mode, sessionId, rawVenues, 'OI', view === 'TICKER')")
    expect(oiSource).toContain('useTerminalResource(descriptor, { enabled: Boolean(sessionId) })')
    expect(oiSource).toContain('await resource.refresh().catch(() => undefined)')
    expect(oiSource).toContain('useMarketUpdateRefresh(refresh, 5_000, undefined, 15_000, viewPublications)')
    expect(oiSource).not.toContain('api.marketChain(')
    expect(oiSource).not.toContain('useState<ChainSnapshot>(seed)')
  })

  it('does not display the mono-ticker chain seed as the multi-ticker OI snapshot', () => {
    expect(oiSource).toContain('snapshot: _seed')
    expect(oiSource).toContain('const snapshot = resource.value')
    expect(oiSource).toContain('const records = snapshot?.records ?? []')
    expect(oiSource).not.toContain("snapshot.symbol || 'BTC'")
    expect(oiSource).not.toContain("|| 'BTC'; const type")
  })

  it('keeps all factual underlyings and uses BTC/ETH/SOL only as sort priority', () => {
    expect(oiSource).toContain("const primaryTickerOrder = new Map([['BTC', 0], ['ETH', 1], ['SOL', 2]])")
    expect(oiSource).toContain('groups.set(key, [row])')
    expect(oiSource).toContain('visibleTickerRows = tickerRows.slice(0, limit)')
    expect(oiSource).not.toContain('slice(0, 3)')

    const rows = oiRowsFromRecords([
      oiRecord('BTC'),
      oiRecord('ETH', 'P'),
      oiRecord('SOL'),
      oiRecord('XRP', 'P'),
      oiRecord('MNT'),
    ])
    expect(rows.map((row) => row.ticker)).toEqual(['BTC', 'ETH', 'SOL', 'XRP', 'MNT'])
  })

  it('classifies only explicit call and put option types', () => {
    expect(optionType('C')).toBe('CALL')
    expect(optionType('CALL')).toBe('CALL')
    expect(optionType('P')).toBe('PUT')
    expect(optionType('PUT')).toBe('PUT')
    expect(optionType('')).toBeNull()
    expect(optionType('FUTURE')).toBeNull()
    expect(optionType(undefined)).toBeNull()
  })

  it('excludes unsupported option types with a visible diagnostic instead of treating them as puts', () => {
    expect(oiSource).toContain('if (!ticker || type == null) return []')
    expect(oiSource).toContain('records excluded because option_type is missing or unsupported')
    expect(oiSource).not.toContain("startsWith('C') ? 'CALL' : 'PUT'")

    const rows = oiRowsFromRecords([
      oiRecord('BTC', 'C'),
      oiRecord('ETH', 'FUTURE'),
      oiRecord('SOL', 'C', { option_type: undefined }),
      oiRecord('XRP', 'P'),
    ])
    expect(rows.map((row) => `${row.ticker}:${row.type}`)).toEqual(['BTC:CALL', 'XRP:PUT'])
  })

  it('keeps retained OI data visible during refresh or error and explains unavailable cells', () => {
    expect(oiSource).toContain('const refreshing = resource.refreshing && snapshot != null')
    expect(oiSource).toContain('dataStateRecovery(snapshot, loading, error)')
    expect(oiSource).toContain('oiShouldShowStateNote({ loading, error, state, displayedResultCount })')
    expect(oiSource).toContain('aria-label={reason}')
    expect(oiSource).toContain("missingCellExplanation(snapshot, 'volume')")
    expect(oiSource).toContain("missingCellExplanation(snapshot, 'oi_notional')")
  })

  it('does not show the recovery panel for a simple READY refresh with retained rows', () => {
    expect(oiShouldShowStateNote({ loading: false, error: null, state: 'READY', displayedResultCount: 5 })).toBe(false)
    expect(oiShouldShowStateNote({ loading: true, error: null, state: 'READY', displayedResultCount: 5 })).toBe(true)
    expect(oiShouldShowStateNote({ loading: false, error: 'failed', state: 'READY', displayedResultCount: 5 })).toBe(true)
    expect(oiShouldShowStateNote({ loading: false, error: null, state: 'PARTIAL', displayedResultCount: 5 })).toBe(false)
    expect(oiShouldShowStateNote({ loading: false, error: null, state: 'READY', displayedResultCount: 0 })).toBe(true)
  })

  it('labels the previous-snapshot comparison without implying a 24-hour average', () => {
    const row = oiRowsFromRecords([oiRecord('BTC', 'C', {
      average_volume_ticker: 80,
      average_volume_samples: 3,
      average_volume_state: 'WARMING',
    })])[0]
    expect(row.averageVolumeSamples).toBe(3)
    expect(row.averageVolumeState).toBe('WARMING')
    expect(oiSource).not.toContain('>NEXT UPDATE<')
    expect(oiSource).not.toContain('>AWAITING UPDATE<')
    expect(oiSource).toContain('Waiting for a prior factual volume snapshot')
    expect(oiSource).toContain('Δ VS PREV')
    expect(oiSource).toContain('<b>{signedAmount(value)}</b>')
  })

  it('uses full-chain ticker totals even when the contract table is bounded', () => {
    const rows = tickerRowsFromSummaries([{
      underlying: 'BTC', timestamp: '2026-08-26T08:00:00Z', volume_as_of: '2026-08-26T08:01:00Z',
      average_volume_ticker: 4, call_average_volume_ticker: 4, put_average_volume_ticker: null,
      reference_volume_ticker: 4, call_reference_volume_ticker: 4, put_reference_volume_ticker: null,
      reference_current_volume_ticker: 3, call_reference_current_volume_ticker: 3, put_reference_current_volume_ticker: null,
      reference_state: 'READY', reference_as_of: '2026-08-26T07:45:00Z', reference_venues: 'deribit',
      comparison_volume_ticker: 3, call_comparison_volume_ticker: 3, comparison_venues: 'deribit',
      average_volume_samples: 4, average_volume_state: 'READY',
      all: { oi: 20, previous_oi: 15, listed_change: 5, volume: 5, previous_volume: 4, bid_volume: 2, ask_volume: 3 },
      calls: { oi: 20, previous_oi: 15, listed_change: 5, volume: 5, previous_volume: 4, bid_volume: 2, ask_volume: 3 },
      puts: { oi: null, previous_oi: null, listed_change: null, volume: null, previous_volume: null, bid_volume: null, ask_volume: null },
    }])
    expect(rows[0].oi).toBe(20)
    expect(rows[0].volume).toBe(5)
    expect(rows[0].averageVolumeDelta).toBe(-1)
    expect(rows[0].referenceAsOf).toBe('2026-08-26T07:45:00Z')
    expect(rows[0].volumeTimestamp).toBe('2026-08-26T08:01:00Z')
    expect(rows[0].calls.volumeSides).toEqual({ bid: 2, ask: 3 })
    expect(oiSource).toContain('snapshot?.oi_source_coverage')
    expect(oiSource).toContain('On the full RAW chain')
    expect(oiSource).toContain('Displayed volume is a measured subtotal')
    expect(oiSource).toContain('VOL Δ VS PREV')
    expect(oiSource).toContain('reason={row.referenceReason}')
    expect(oiSource).toContain('source.every((row) => row.previousOi != null)')
    expect(oiSource).toContain('source.every((row) => row.change != null)')
    expect(oiSource).toContain('CONTRACTS WITH FRESH OI <b>{freshOiContracts')
    expect(oiSource).toContain('OLDER OI RECORDS <b>{retainedOiContracts}</b>')
    expect(oiSource).not.toContain('source.oi_fresh_underlying')
    expect(oiSource).not.toContain('TOTAL OBSERVED OI')
  })

  it('shows one RAW ticker row per venue while keeping AGGREGATED as one ticker', () => {
    const section = (oi: number, volume: number) => ({
      oi, previous_oi: null, listed_change: null, volume, previous_volume: null,
      bid_volume: null, ask_volume: null,
    })
    const rows = tickerRowsFromSummaries(['deribit', 'okx'].map((venue, index) => ({
      underlying: 'BTC', venue, timestamp: '2026-08-26T08:00:00Z',
      average_volume_ticker: null, call_average_volume_ticker: null, put_average_volume_ticker: null,
      average_volume_samples: 0, average_volume_state: 'WARMING' as const,
      all: section(10 * (index + 1), index + 2),
      calls: section(10 * (index + 1), index + 2),
      puts: section(0, 0),
    })))
    expect(rows.map((row) => [row.ticker, row.venue, row.oi])).toEqual([
      ['BTC', 'deribit', 10], ['BTC', 'okx', 20],
    ])
    expect(oiSource).toContain("mode === 'RAW' && <th>VENUE</th>")
    expect(oiSource).toContain('className="oi-venue"')
    expect(oiSource).toContain("mode === 'RAW' ? `${row.ticker}:${row.venue}` : row.ticker")
  })

  it('keeps every RAW venue of a ticker together, including after column sorting', () => {
    const section = (oi: number) => ({ oi, previous_oi: null, listed_change: null, volume: oi, previous_volume: null, bid_volume: null, ask_volume: null })
    const rows = tickerRowsFromSummaries([
      ['DOGE', 'bybit', 90], ['BTC', 'okx', 5], ['ETH', 'deribit', 30],
      ['BTC', 'deribit', 20], ['XRP', 'okx', 500], ['DOGE', 'gate', 1],
      ['SOL', 'bybit', 10], ['ETH', 'okx', 2],
    ].map(([underlying, venue, oi]) => ({
      underlying: String(underlying), venue: String(venue), timestamp: '2026-09-20T04:00:00Z',
      average_volume_ticker: null, call_average_volume_ticker: null, put_average_volume_ticker: null,
      average_volume_samples: 0, average_volume_state: 'WARMING' as const,
      all: section(Number(oi)), calls: section(Number(oi)), puts: section(0),
    })))
    const sorted = sortTickerRows(rows, 'RAW', 'CALL_OI', 'DESC')
    expect(sorted.map((row) => `${row.ticker}:${row.venue}`)).toEqual([
      'BTC:deribit', 'BTC:okx', 'ETH:deribit', 'ETH:okx', 'SOL:bybit',
      'DOGE:bybit', 'DOGE:gate', 'XRP:okx',
    ])
    expect(sortTickerRows(rows, 'RAW', 'OI', 'ASC').map((row) => row.ticker)).toEqual(sorted.map((row) => row.ticker))
    expect(sortTickerRows(rows, 'AGGREGATED', 'CALL_OI', 'DESC').slice(5).map((row) => row.ticker)).toEqual(['XRP', 'DOGE', 'DOGE'])
    expect(oiSource).toContain("mode === 'RAW' && left.ticker !== right.ticker")
  })

  it('treats the initial all-sources scope as selected and toggles actual RAW request venues', () => {
    const available = ['deribit', 'okx', 'bybit']
    const withoutOkx = toggleRawVenueSelection([], available, 'okx')
    expect(withoutOkx).toEqual(['deribit', 'bybit'])
    expect(toggleRawVenueSelection(withoutOkx, available, 'deribit')).toEqual(['bybit'])
    expect(toggleRawVenueSelection(['bybit'], available, 'bybit')).toEqual(['bybit'])
    expect(toggleRawVenueSelection(withoutOkx, available, 'okx')).toEqual([])
    expect(oiSource).toContain('const selectedRawVenues = rawVenues.length ? rawVenues : availableVenues')
    expect(oiSource).toContain('aria-pressed={selectedRawVenues.includes(venue)}')
  })
})
