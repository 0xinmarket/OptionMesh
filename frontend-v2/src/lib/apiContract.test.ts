import { describe, expect, test } from 'vitest'
import type { ChainSnapshot, ContractMeta, IntervalFlowSnapshot, LiveFlowSnapshot } from './api'
import { decodeChainRecords } from './api'

describe('API data contract metadata', () => {
  test('decodes compact transport without changing zeros nulls identities or metadata', () => {
    const baseline = { symbol: 'BTC', scope: 'RAW', venues: ['thalex'], state: 'LIVE', updated_at: null, records: [] } satisfies ChainSnapshot
    const compact = { ...baseline, generation_id: 'g1', record_columns: ['instrument', 'gamma', 'open_interest', 'native_delta'],
      records: [['BTC-9007199254740993', null, 0, 0.25], ['ETH-é', 1e-12, null, null]] }
    const decoded = decodeChainRecords(compact as unknown as ChainSnapshot & { record_columns: string[] })
    expect(decoded.records).toEqual([{ instrument: 'BTC-9007199254740993', gamma: null, open_interest: 0, native_delta: 0.25 },
      { instrument: 'ETH-é', gamma: 1e-12, open_interest: null, native_delta: null }])
    expect(decoded.generation_id).toBe('g1')
    expect(decoded).not.toHaveProperty('record_columns')
    expect(decodeChainRecords(decoded)).toBe(decoded)
    expect(decodeChainRecords(baseline)).toBe(baseline)
    expect(() => decodeChainRecords({ ...compact, record_columns: ['gamma', 'gamma'] } as unknown as ChainSnapshot & { record_columns: string[] })).toThrow('Invalid chain columns')
    expect(() => decodeChainRecords({ ...baseline, record_columns: ['gamma'], records: [[1, 2]] } as unknown as ChainSnapshot & { record_columns: string[] })).toThrow('Invalid chain row')
  })
  test('keeps the v2 meta shape exact and optional on legacy snapshots', () => {
    const meta = {
      schema_version: 2,
      data_state: 'PARTIAL',
      observed_at: '2026-08-10T12:00:00.000Z',
      generated_at: '2026-08-10T12:00:01.000Z',
      freshness_ms: 1000,
      generation: { kind: 'flow_window' },
      scope: 'RAW',
      completeness: {
        complete: false,
        received: 1,
        expected: null,
        ratio: null,
        scope: 'hot_tape_partial_fallback',
      },
      sources: {
        requested: ['deribit'],
        succeeded: ['deribit'],
        failed: ['complete_flow_snapshot_pending'],
      },
      missing_reasons: ['complete_flow_snapshot_pending'],
    } satisfies ContractMeta

    const chain = { symbol: 'BTC', scope: 'RAW', venues: ['deribit'], state: 'LIVE', updated_at: null, records: [], meta } satisfies ChainSnapshot
    const liveFlow = { symbol: 'BTC', scope: 'RAW', venues: ['deribit'], updated_at: null, trades: [], meta } satisfies LiveFlowSnapshot
    const intervalFlow = { symbol: 'BTC', scope: 'RAW', venues: ['deribit'], updated_at: null, rows: [], meta } satisfies IntervalFlowSnapshot
    const legacyChain: ChainSnapshot = { symbol: 'BTC', scope: 'RAW', venues: [], state: 'LIVE', updated_at: null, records: [] }

    expect(chain.meta?.data_state).toBe('PARTIAL')
    expect(liveFlow.meta?.sources.failed).toEqual(['complete_flow_snapshot_pending'])
    expect(intervalFlow.meta?.completeness.expected).toBeNull()
    expect(legacyChain.meta).toBeUndefined()
  })
})
