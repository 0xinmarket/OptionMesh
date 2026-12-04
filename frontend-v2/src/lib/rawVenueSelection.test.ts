import { describe, expect, it } from 'vitest'
import gexSource from '../modules/GexModule.tsx?raw'
import { toggleRawVenueSelection } from './rawVenueSelection'

describe('RAW all-source selection', () => {
  it('removes and restores sources without converting all into one', () => {
    const venues = ['deribit', 'okx', 'bullish']
    const subset = toggleRawVenueSelection([], venues, 'okx')
    expect(subset).toEqual(['deribit', 'bullish'])
    const all = toggleRawVenueSelection(subset, venues, 'okx')
    expect(all).toEqual([])
    expect(toggleRawVenueSelection(all, venues, 'deribit')).toEqual(['okx', 'bullish'])
    expect(toggleRawVenueSelection(['bullish'], venues, 'bullish')).toEqual(['bullish'])
  })

  it('uses the same policy for GEX controls and full-scope seed data', () => {
    const source = gexSource
    expect(source).toContain('toggleRawVenueSelection(rawVenues, availableVenues, venue)')
    expect(source).toContain('aria-pressed={selectedRawVenues.includes(venue)}')
    expect(source).toContain('const fullRawScope = !rawVenues.length ||')
  })
})
