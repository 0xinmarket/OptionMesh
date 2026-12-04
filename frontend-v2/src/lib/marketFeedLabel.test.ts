import { describe, expect, it } from 'vitest'
import { marketFeedLabel } from './marketFeedLabel'

describe('marketFeedLabel', () => {
  it('reports an unavailable feed with the browser online and every external socket reconnecting', () => {
    expect(marketFeedLabel(true, true, {
      service_state: 'SYNCHRONIZING', transport_state: 'RECONNECTING',
    }, 'OPEN')).toBe('LIVE DATA UNAVAILABLE')
  })

  it('reports an unavailable feed after the external transports fail, independently of the local socket', () => {
    expect(marketFeedLabel(true, true, {
      service_state: 'FAILED', transport_state: 'FAILED',
    }, 'OPEN')).toBe('LIVE DATA UNAVAILABLE')
  })

  it('keeps initial synchronization until the engine reports its transport state', () => {
    expect(marketFeedLabel(true, true, {
      service_state: 'SYNCHRONIZING', transport_state: 'SYNCHRONIZING',
    }, 'OPEN')).toBe('SYNCHRONIZING')
  })

  it('keeps one live REST venue usable while the market sockets are reconnecting', () => {
    expect(marketFeedLabel(true, true, {
      service_state: 'LIVE', transport_state: 'RECONNECTING',
    }, 'OPEN')).toBe('LIVE')
  })

  it('keeps a stale snapshot explicitly stale with partial transport coverage', () => {
    expect(marketFeedLabel(true, true, {
      service_state: 'STALE', transport_state: 'DEGRADED',
    }, 'OPEN')).toBe('STALE')
  })

  it('returns to live after the transport and the local socket recover', () => {
    const health = { service_state: 'LIVE', transport_state: 'CONNECTED' }
    expect(marketFeedLabel(true, true, health, 'CLOSED')).toBe('RECONNECTING')
    expect(marketFeedLabel(true, true, health, 'OPEN')).toBe('LIVE')
  })

  it('recognizes browser offline and a local engine failure as distinct conditions', () => {
    expect(marketFeedLabel(false, true, null, 'IDLE')).toBe('LIVE DATA UNAVAILABLE')
    expect(marketFeedLabel(true, false, null, 'IDLE')).toBe('LOCAL ENGINE UNAVAILABLE')
  })
})
