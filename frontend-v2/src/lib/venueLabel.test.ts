import { expect, test } from 'vitest'
import { venueLabel, venueLabels } from './venueLabel'

test('Delta feeds have distinct English display names without renaming their keys', () => {
  expect(venueLabel('delta')).toBe('DELTA INDIA')
  expect(venueLabel('DELTA_GLOBAL')).toBe('DELTA GLOBAL')
  expect(venueLabel('coincall')).toBe('COINCALL')
  expect(venueLabel('future_venue')).toBe('FUTURE_VENUE')
})

test('Contributor lists distinguish India and Global while preserving every source', () => {
  expect(venueLabels('delta,delta_global,bybit')).toBe('DELTA INDIA · DELTA GLOBAL · BYBIT')
  expect(venueLabels(' DELTA | DELTA_GLOBAL ')).toBe('DELTA INDIA · DELTA GLOBAL')
  expect(venueLabels('')).toBe('')
})
