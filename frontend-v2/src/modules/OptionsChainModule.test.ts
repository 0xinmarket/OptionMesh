// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { describe, expect, it, vi } from 'vitest'
import type { ChainRecord, ChainSnapshot } from '../lib/api'
import { api } from '../lib/api'
import { optionChainQuotesResource } from '../lib/marketResources'
import { quotePrices } from '../lib/optionsChainQuote'
import { buildOptionPairs, numeric, optionChainSnapshotMatchesScope, optionFamilyKey, OptionsChainModule, unexpiredOptionChainRecords } from './OptionsChainModule'

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const base = {
  exchange: 'deribit',
  underlying: 'BTC',
  expiry: '2027-03-31',
  strike: 100000,
  quote_currency: 'USD',
  settlement_currency: 'BTC',
  contract_multiplier: 1,
  settlement_type: 'inverse',
  exercise_style: 'european',
} satisfies Partial<ChainRecord>

function record(overrides: Partial<ChainRecord>): ChainRecord {
  return { ...base, ...overrides } as ChainRecord
}

describe('OptionsChainModule data helpers', () => {
  it('pairs aggregate Calls/Puts only within the same economic family, regardless of input order', () => {
    const spotCall = record({ option_type: 'C', instrument: 'spot-C', pricing_basis: 'SPOT_PREMIUM' })
    const spotPut = record({ option_type: 'P', instrument: 'spot-P', pricing_basis: 'SPOT_PREMIUM' })
    const bullishCall = record({ option_type: 'C', instrument: 'bullish-C', pricing_basis: 'FORWARD_PREMIUM', aggregation_contract_terms: 'USDC|USDC|FUTURES_STYLE_MARGINED_OPTION' })
    const thalexPut = record({ option_type: 'P', instrument: 'thalex-P', pricing_basis: 'FORWARD_PREMIUM', aggregation_contract_terms: 'USD|USDT|FUTURES_STYLE_MARGINED_OPTION' })
    const rows = [spotCall, bullishCall, thalexPut, spotPut]
    const pairs = buildOptionPairs(rows, base.expiry, 'AGGREGATED')
    expect(pairs).toHaveLength(3)
    expect(pairs.find(pair => pair.call === spotCall)?.put).toBe(spotPut)
    expect(pairs.find(pair => pair.call === bullishCall)?.put).toBeUndefined()
    expect(pairs.find(pair => pair.put === thalexPut)?.call).toBeUndefined()
    expect(buildOptionPairs(rows.toReversed(), base.expiry, 'AGGREGATED')).toEqual(pairs)
  })

  it('shows one aggregate row per strike and keeps other contract families selectable', async () => {
    const rows = ['C', 'P'].flatMap(option_type => [
      record({ exchange: 'aggregated', option_type, pricing_basis: 'SPOT_PREMIUM', mark_iv: 21 }),
      record({ exchange: 'aggregated', option_type, pricing_basis: 'FORWARD_PREMIUM', aggregation_contract_terms: 'USDC|USDC|FUTURES_STYLE_MARGINED_OPTION', mark_iv: 31 }),
      record({ exchange: 'aggregated', option_type, pricing_basis: 'FORWARD_PREMIUM', aggregation_contract_terms: 'USD|USDT|FUTURES_STYLE_MARGINED_OPTION', mark_iv: 41 }),
    ])
    const snapshot = { symbol: 'BTC', scope: 'AGGREGATED · LIVE', state: 'LIVE', updated_at: '2026-10-20T12:00:00Z', venues: ['deribit', 'bullish', 'thalex'], records: rows } as ChainSnapshot
    const host = document.createElement('div')
    const root = createRoot(host)
    await act(async () => { root.render(createElement(OptionsChainModule, { snapshot, mode: 'AGGREGATED' })) })
    const control = () => [...host.querySelectorAll('.chain-control')].find(el => el.textContent?.startsWith('CONTRACT TYPE'))!
    expect(host.querySelectorAll('tbody tr')).toHaveLength(1)
    expect(control().textContent).toContain('Upfront premium')
    expect(host.querySelector('.chain-call-cell.chain-cell-iv')?.textContent).toBe('21.0%')
    for (const [label, iv] of [['USDC / USDC', '31.0%'], ['USD / USDT', '41.0%']]) {
      await act(async () => { (control().querySelector('.chain-control-trigger') as HTMLButtonElement).click() })
      const option = [...control().querySelectorAll('[role="option"]')].find(el => el.textContent?.includes(label)) as HTMLButtonElement
      await act(async () => { option.click() })
      expect(host.querySelectorAll('tbody tr')).toHaveLength(1)
      expect(host.querySelector('.chain-call-cell.chain-cell-iv')?.textContent).toBe(iv)
      expect(host.querySelector('.chain-put-cell.chain-cell-iv')?.textContent).toBe(iv)
    }
    expect(rows).toHaveLength(6)
    act(() => root.unmount())
  })

  it('never selects an expired cache contract and preserves exact native settlement hours', () => {
    const expired = record({ expiry: '2026-10-05' })
    const numericAlias = record({ expiry: '2026-10-05', source_expiry: '261005' })
    const noon = record({ expiry: '2026-10-05', source_expiry: '2026-10-05T12:00:00Z' })
    const later = record({ expiry: '2026-10-30' })
    const unknown = record({ expiry: '', dte: null })
    const observations = [expired, numericAlias, noon, later, unknown]
    expect(unexpiredOptionChainRecords(observations, Date.parse('2026-10-05T09:00:00Z'))).toEqual([noon, later, unknown])
    expect(observations).toHaveLength(5)
  })
  it('accepts only snapshots matching the requested RAW venue scope', () => {
    const raw = { symbol: 'BTC', scope: 'RAW · LIVE', venues: ['okx', 'deribit'], state: 'LIVE', updated_at: '2026-08-10T12:00:00Z', records: [] } as ChainSnapshot
    const aggregated = { ...raw, scope: 'AGGREGATED · LIVE' }

    expect(optionChainSnapshotMatchesScope(raw, 'BTC', 'RAW', ['deribit', 'okx'])).toBe(true)
    expect(optionChainSnapshotMatchesScope(raw, 'BTC', 'RAW', ['deribit'])).toBe(false)
    expect(optionChainSnapshotMatchesScope(aggregated, 'BTC', 'RAW', ['deribit', 'okx'])).toBe(false)
    expect(optionChainSnapshotMatchesScope(aggregated, 'BTC', 'AGGREGATED', [])).toBe(true)
  })

  it('keeps partial RAW observations for exactly the requested venues', () => {
    const partial = { symbol: 'SOL', scope: 'RAW · DELAYED', venues: ['deribit'], requested_venues: ['deribit', 'okx'], records: [record({ underlying: 'SOL' })] } as ChainSnapshot
    expect(optionChainSnapshotMatchesScope(partial, 'SOL', 'RAW', ['okx', 'deribit'])).toBe(true)
    expect(optionChainSnapshotMatchesScope(partial, 'SOL', 'RAW', ['deribit'])).toBe(false)
    expect(optionChainSnapshotMatchesScope({ ...partial, requested_venues: undefined, meta: { sources: { requested: ['deribit', 'okx'] } } } as ChainSnapshot, 'SOL', 'RAW', ['okx', 'deribit'])).toBe(true)
  })

  it('uses the selected RAW venues in a distinct chain request', async () => {
    const request = vi.spyOn(api, 'chainQuotes').mockResolvedValue({ records: [] } as unknown as ChainSnapshot)
    const selected = optionChainQuotesResource('RAW', 'session', ['okx'], 'BTC')
    const all = optionChainQuotesResource('RAW', 'session', ['okx', 'deribit'], 'BTC')

    await selected.fetch(new AbortController().signal)

    expect(selected.key).not.toBe(all.key)
    expect(request).toHaveBeenCalledWith('BTC', 'RAW', 'session', ['okx'], expect.any(AbortSignal))
  })

  it('treats null, undefined and empty strings as unavailable rather than zero', () => {
    expect(numeric(record({ strike: null }), 'strike')).toBeNaN()
    expect(numeric(record({ strike: undefined }), 'strike')).toBeNaN()
    expect(numeric(record({ strike: '' as unknown as number }), 'strike')).toBeNaN()
    expect(numeric(record({ strike: 0 }), 'strike')).toBe(0)
    expect(quotePrices(record({ bid: null, ask: '' }))).toEqual({ bid: null, ask: null })
  })

  it('renders factual aggregate Greeks, Theo and Charm on both sides', async () => {
    const call = record({ exchange: 'aggregated', option_type: 'C', underlying_price: 100, dte: 30, mark_iv: 50, gamma: 0.0123, theta: -0.4321, vega: 1.2345, vanna: 0.6789, charm: 0.1111, theo: 12.34 })
    const put = record({ exchange: 'aggregated', option_type: 'P', underlying_price: 100, dte: 30, mark_iv: 50, gamma: 0.0234, theta: -0.5432, vega: 2.3456, vanna: 0.7891, charm: 0.2222, theo: 23.45 })
    const snapshot = { symbol: 'BTC', scope: 'AGGREGATED · LIVE', state: 'LIVE', updated_at: '2026-09-27T12:00:00Z', venues: ['deribit'], records: [call, put] } as ChainSnapshot
    const host = document.createElement('div')
    const root = createRoot(host)

    await act(async () => { root.render(createElement(OptionsChainModule, { snapshot, mode: 'AGGREGATED' })) })

    for (const [side, theo, charm, gamma] of [['call', '12.34', '0.1111', '0.0123'], ['put', '23.45', '0.2222', '0.0234']]) {
      expect(host.querySelector(`.chain-${side}-cell.chain-cell-theo`)?.textContent).toBe(theo)
      expect(host.querySelector(`.chain-${side}-cell.chain-cell-charm`)?.textContent).toBe(charm)
      expect(host.querySelector(`.chain-${side}-cell.chain-cell-gamma`)?.textContent).toBe(gamma)
    }
    act(() => root.unmount())
  })

  it('pairs compatible RAW call and put contracts by presentational family, not instrument or side', () => {
    const call = record({ instrument: 'BTC-31MAR27-100000-C', option_type: 'C', delta: 0.51 })
    const put = record({ instrument: 'BTC-31MAR27-100000-P', option_type: 'P', delta: -0.49 })

    const pairs = buildOptionPairs([call, put], '2027-03-31', 'RAW')

    expect(pairs).toHaveLength(1)
    expect(pairs[0].call).toBe(call)
    expect(pairs[0].put).toBe(put)
    expect(optionFamilyKey(call, 'RAW')).toBe(optionFamilyKey(put, 'RAW'))
  })

  it('keeps incompatible RAW families separate when quote, settlement or multiplier differ', () => {
    const usdCall = record({ instrument: 'BTC-31MAR27-100000-C', option_type: 'C', quote_currency: 'USD', settlement_currency: 'BTC', contract_multiplier: 1 })
    const usdcPut = record({ instrument: 'BTC-USDC-31MAR27-100000-P', option_type: 'P', quote_currency: 'USDC', settlement_currency: 'USDC', contract_multiplier: 0.01 })

    const pairs = buildOptionPairs([usdCall, usdcPut], '2027-03-31', 'RAW')

    expect(pairs).toHaveLength(2)
    expect(pairs[0].call).toBe(usdCall)
    expect(pairs[0].put).toBeUndefined()
    expect(pairs[1].call).toBeUndefined()
    expect(pairs[1].put).toBe(usdcPut)
  })

  it('does not overwrite same-side duplicates in the same RAW family', () => {
    const first = record({ instrument: 'BTC-31MAR27-100000-C-A', option_type: 'C', delta: 0.51 })
    const second = record({ instrument: 'BTC-31MAR27-100000-C-B', option_type: 'C', delta: 0.52 })
    const put = record({ instrument: 'BTC-31MAR27-100000-P', option_type: 'P', delta: -0.49 })

    const pairs = buildOptionPairs([first, second, put], '2027-03-31', 'RAW')

    expect(pairs).toHaveLength(2)
    const pairIds = pairs.map((pair) => pair.id)
    expect(pairIds).toEqual(pairIds.toSorted())
    expect(pairs[0].call).toBe(first)
    expect(pairs[0].put).toBe(put)
    expect(pairs[1].call).toBe(second)
    expect(pairs[1].put).toBeUndefined()
  })

  it('keeps RAW pair ids and call-put associations stable when input order changes', () => {
    const callA = record({ instrument: 'BTC-31MAR27-100000-C-A', option_type: 'C', delta: 0.51 })
    const callB = record({ instrument: 'BTC-31MAR27-100000-C-B', option_type: 'C', delta: 0.52 })
    const putA = record({ instrument: 'BTC-31MAR27-100000-P-A', option_type: 'P', delta: -0.49 })
    const putB = record({ instrument: 'BTC-31MAR27-100000-P-B', option_type: 'P', delta: -0.48 })

    const firstOrder = buildOptionPairs([callB, putA, callA, putB], '2027-03-31', 'RAW')
    const reverseOrder = buildOptionPairs([putB, callA, putA, callB], '2027-03-31', 'RAW')
    const signature = (pairs: ReturnType<typeof buildOptionPairs>) => pairs.map((pair) => ({ id: pair.id, call: pair.call?.instrument, put: pair.put?.instrument }))

    expect(signature(firstOrder)).toEqual(signature(reverseOrder))
    expect(signature(firstOrder)).toEqual([
      { id: `${optionFamilyKey(callA, 'RAW')}|1`, call: 'BTC-31MAR27-100000-C-A', put: 'BTC-31MAR27-100000-P-A' },
      { id: `${optionFamilyKey(callA, 'RAW')}|2`, call: 'BTC-31MAR27-100000-C-B', put: 'BTC-31MAR27-100000-P-B' },
    ])
  })
})
