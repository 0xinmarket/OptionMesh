import { describe, expect, it } from 'vitest'
import appSource from '../App.tsx?raw'
import { immediateIdlePreloadNeighbors } from './idleModulePreload'

const order = ['live-flow', 'options-screener', 'oi-explorer', 'flow-alerts', 'training'] as const

describe('idle module preload policy', () => {
  it('returns only the two immediate navigation neighbors for a middle page', () => {
    expect(immediateIdlePreloadNeighbors(order, 'oi-explorer', { excluded: ['training'] })).toEqual(['options-screener', 'flow-alerts'])
  })

  it('returns only one neighbor at navigation edges', () => {
    expect(immediateIdlePreloadNeighbors(order, 'live-flow', { excluded: ['training'] })).toEqual(['options-screener'])
  })

  it('deduplicates repeated neighbors without preloading the current page', () => {
    expect(immediateIdlePreloadNeighbors(['overview', 'gex', 'overview'] as const, 'gex')).toEqual(['overview'])
  })

  it('always excludes Academy from automatic idle preloading', () => {
    expect(immediateIdlePreloadNeighbors(order, 'flow-alerts', { excluded: ['training'] })).toEqual(['oi-explorer'])
  })

  it('keeps App wired to the bounded policy instead of concatenating every remaining module', () => {
    expect(appSource).toContain("immediateIdlePreloadNeighbors(navigationPageOrder, current, { excluded: ['training'] })")
    expect(appSource).not.toContain('const rest = navigationPageOrder.filter')
    expect(appSource).not.toContain('return [...priority, ...rest]')
  })
})
