export function immediateIdlePreloadNeighbors<Page extends string>(
  navigationOrder: readonly Page[],
  current: Page,
  options: { excluded?: readonly Page[] } = {},
) {
  const currentIndex = navigationOrder.indexOf(current)
  if (currentIndex < 0) return []
  const excluded = new Set(options.excluded ?? [])
  const seen = new Set<Page>([current])
  const candidates = [navigationOrder[currentIndex - 1], navigationOrder[currentIndex + 1]]
  return candidates.filter((target): target is Page => {
    if (!target || excluded.has(target) || seen.has(target)) return false
    seen.add(target)
    return true
  })
}
