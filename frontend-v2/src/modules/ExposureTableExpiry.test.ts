import { expect, test } from 'vitest'
import { formatExpiry } from './ExposureTableModule'

test('exposure expiry labels accept native UTC settlement timestamps and legacy dates', () => {
  expect(formatExpiry('2026-10-04')).toBe('04 OCT 2026')
  expect(formatExpiry('2026-10-04T08:00:00Z')).toBe('04 OCT 2026')
  expect(formatExpiry('2026-10-04T12:00:00+00:00')).toBe('04 OCT 2026')
  expect(formatExpiry('2026-10-04T00:30:00+02:00')).toBe('03 OCT 2026')
  expect(formatExpiry('invalid')).toBe('—')
})
