import { describe, expect, test } from 'vitest'
import { candleStreamUrl, marketUpdateStreamUrl, websocketProtocols } from './api'

describe('local session WebSocket URLs', () => {
  test('keeps bootstrap session id out of candle stream URLs', () => {
    const url = new URL(candleStreamUrl('ETH', '5m', 'http://127.0.0.1:5174'))

    expect(url.protocol).toBe('ws:')
    expect(url.pathname).toBe('/api/v1/ws/candles')
    expect(url.searchParams.get('symbol')).toBe('ETH')
    expect(url.searchParams.get('interval')).toBe('5m')
    expect(url.search).not.toContain('issued-session-123456789012')
    expect(url.searchParams.get('session_id')).toBeNull()
  })

  test('keeps bootstrap session id out of market update URLs', () => {
    const url = new URL(marketUpdateStreamUrl('https://terminal.local'))

    expect(url.protocol).toBe('wss:')
    expect(url.pathname).toBe('/api/v1/ws/market-updates')
    expect(url.search).toBe('')
    expect(url.searchParams.get('session_id')).toBeNull()
  })

  test('places the bootstrap session id only in requested WebSocket protocols', () => {
    expect(websocketProtocols('issued-session-abcdef1234567890')).toEqual([
      'optionmesh.v1',
      'optionmesh.session.issued-session-abcdef1234567890',
    ])
  })
})
