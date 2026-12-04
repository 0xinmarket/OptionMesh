import { describe, expect, test } from 'vitest'
import { finiteNumber } from './numeric'

describe('finiteNumber', () => {
  test.each([null, undefined, '', '   ', Number.NaN, Number.POSITIVE_INFINITY])('keeps unavailable values unavailable: %p', (value) => {
    expect(finiteNumber(value)).toBeNull()
  })

  test.each([[0, 0], ['0', 0], ['12.5', 12.5], [-3, -3]])('preserves factual numeric values: %p', (value, expected) => {
    expect(finiteNumber(value)).toBe(expected)
  })
})
