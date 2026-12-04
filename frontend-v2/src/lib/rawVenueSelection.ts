/** An empty selection means all available sources, never an empty portfolio. */
export function toggleRawVenueSelection(rawVenues: string[], availableVenues: string[], venue: string): string[] {
  const selected = rawVenues.length ? rawVenues : availableVenues
  const next = selected.includes(venue) ? selected.filter((item) => item !== venue) : [...selected, venue]
  if (!next.length) return rawVenues
  return next.length === availableVenues.length ? [] : next
}
