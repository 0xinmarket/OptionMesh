import { describe, expect, it } from 'vitest'
import { compact } from './format'

describe('compact factual quantities', () => {
  it('never labels a positive tiny quantity as zero', () => {
    expect(compact(0.0015)).toBe('+0.0015')
    expect(compact(-0.0015)).toBe('−0.0015')
    expect(compact(1e-8)).toBe('+1.00e-8')
    expect(compact(0)).toBe('0.00')
    expect(compact(null)).toBe('—')
    expect(compact(Number.NaN)).toBe('—')
    expect(compact(1234)).toBe('+1.23K')
  })
})
