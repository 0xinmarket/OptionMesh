import { describe, expect, test } from 'vitest'
import { parseTerminalUrlState, terminalUrlHref, terminalUrlSearch } from './urlState'

describe('terminal URL state', () => {
  test('parses a valid shared module, mode and ticker URL', () => {
    expect(parseTerminalUrlState('http://terminal.local/?page=options-chain&mode=AGGREGATED&ticker=eth')).toEqual({
      page: 'options-chain',
      mode: 'AGGREGATED',
      ticker: 'ETH',
    })
  })

  test('opens the optional training hub from a direct URL', () => {
    expect(parseTerminalUrlState('http://terminal.local/?page=training&mode=RAW&ticker=btc')).toEqual({
      page: 'training',
      mode: 'RAW',
      ticker: 'BTC',
    })
  })

  test('defaults a removed module URL while preserving its valid market context', () => {
    expect(parseTerminalUrlState('http://terminal.local/?page=vpin-radar&mode=AGGREGATED&ticker=ETH')).toEqual({
      page: 'gex',
      mode: 'AGGREGATED',
      ticker: 'ETH',
    })
  })

  test('normalizes invalid URL values to safe defaults', () => {
    expect(parseTerminalUrlState('http://terminal.local/?page=unknown&mode=paper&ticker=BTC<script>')).toEqual({
      page: 'gex',
      mode: 'RAW',
      ticker: 'BTC',
    })
  })

  test('serializes URL state while preserving unrelated query parameters', () => {
    expect(terminalUrlSearch({ page: 'volatility', mode: 'RAW', ticker: 'SOL' }, 'theme=dark&page=gex')).toBe('theme=dark&page=volatility&mode=RAW&ticker=SOL')
    expect(terminalUrlHref({ page: 'live-flow', mode: 'AGGREGATED', ticker: 'BTC' }, 'http://terminal.local/app?x=1#old')).toBe('/app?x=1&page=live-flow&mode=AGGREGATED&ticker=BTC')
  })
})
