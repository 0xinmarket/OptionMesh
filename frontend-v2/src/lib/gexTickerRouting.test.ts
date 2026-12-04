import { describe, expect, test } from 'vitest'
import { nextInitialTicker } from './gexTickerRouting'

const normalize = (value: string) => value.toUpperCase().replace(/[^A-Z0-9]/g, '')

describe('gex ticker routing', () => {
  test('applies a new initial ticker once', () => {
    expect(nextInitialTicker('ETH', null, normalize)).toBe('ETH')
    expect(nextInitialTicker('ETH', 'ETH', normalize)).toBeNull()
  })

  test('does not reapply stale BTC after a manual ticker selection', () => {
    const lastAppliedInitial = 'BTC'
    expect(nextInitialTicker('BTC', lastAppliedInitial, normalize)).toBeNull()
  })

  test('allows a later routed ticker change from Overview', () => {
    expect(nextInitialTicker('SOL', 'BTC', normalize)).toBe('SOL')
  })
})
