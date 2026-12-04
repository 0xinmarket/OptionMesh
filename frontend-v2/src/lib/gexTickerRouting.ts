export function nextInitialTicker(currentInitial: string | undefined, lastAppliedInitial: string | null, normalize: (value: string) => string) {
  const normalized = normalize(currentInitial || '')
  if (!normalized || normalized === lastAppliedInitial) return null
  return normalized
}
