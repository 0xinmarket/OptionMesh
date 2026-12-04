/** Display names only: persisted venue keys and source selection stay unchanged. */
export function venueLabel(venue: string): string {
  const key = venue.toLowerCase()
  return key === 'delta' ? 'DELTA INDIA' : key === 'delta_global' ? 'DELTA GLOBAL' : venue.toUpperCase()
}

/** Display a native contributor list without changing its stored identities. */
export function venueLabels(venues: string): string {
  return venues.split(/[,|:+]/).map((venue) => venue.trim()).filter(Boolean).map(venueLabel).join(' · ')
}
