import { describe, expect, test } from 'vitest'
import volatilityIndexSource from './VolatilityIndexModule.tsx?raw'

describe('Volatility Index state contracts', () => {
  test('volatility index uses canonical state recovery without a false unavailable sync state', () => {
    expect(volatilityIndexSource).toContain('moduleDataState(data, loading)')
    expect(volatilityIndexSource).toContain('moduleStateRecovery(data, loading')
    expect(volatilityIndexSource).toContain('LOADING VOLATILITY DATA')
    expect(volatilityIndexSource).toContain("moduleMissingExplanation(data, 'Volatility index')")
    expect(volatilityIndexSource).not.toContain('VOLATILITY INDEX IS UNAVAILABLE')
  })
})
