export type VolatilityObservation = [strike: number, dte: number, value: number]
export type VolatilitySurfacePoint = [dte: number, strike: number, value: number]

export type VolatilitySurfaceMesh = {
  points: VolatilitySurfacePoint[]
  dtes: number[]
  strikes: number[]
  rows: number
  columns: number
  min: number
  max: number
  canRender3D: boolean
  supported: boolean[]
  observedPoints: VolatilitySurfacePoint[]
}

const median = (values: number[]) => {
  const sorted = values.filter(Number.isFinite).sort((left, right) => left - right)
  if (!sorted.length) return Number.NaN
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2
}

function sparseMesh(source: VolatilityObservation[]): VolatilitySurfaceMesh {
  const points = source.map(([strike, dte, value]): VolatilitySurfacePoint => [dte, strike, value])
  const dtes = [...new Set(points.map(([dte]) => dte))].sort((left, right) => left - right)
  const strikes = [...new Set(points.map(([, strike]) => strike))].sort((left, right) => left - right)
  const values = points.map(([, , value]) => value).filter(Number.isFinite)
  return {
    points,
    dtes,
    strikes,
    rows: dtes.length,
    columns: strikes.length,
    min: values.length ? Math.min(...values) : 0,
    max: values.length ? Math.max(...values) : 1,
    canRender3D: false,
    supported: points.map(() => true),
    observedPoints: points,
  }
}

function nearestSamples(
  source: VolatilityObservation[],
  strike: number,
  dte: number,
  strikeScale: number,
  dteScale: number,
  limit = 16,
) {
  const nearest: Array<{ point: VolatilityObservation; distance: number }> = []
  for (const point of source) {
    const distance = Math.hypot((point[0] - strike) / strikeScale, (point[1] - dte) / dteScale)
    if (nearest.length === limit && distance >= nearest[nearest.length - 1].distance) continue
    let low = 0
    let high = nearest.length
    while (low < high) {
      const middle = (low + high) >>> 1
      if (distance < nearest[middle].distance) high = middle
      else low = middle + 1
    }
    nearest.splice(low, 0, { point, distance })
    if (nearest.length > limit) nearest.pop()
  }
  return nearest
}

export function buildVolatilitySurfaceMesh(
  observations: VolatilityObservation[],
  previous: VolatilityObservation[],
  deltaMode: boolean,
): VolatilitySurfaceMesh {
  // The caller matches expiry/scope identity and aligns prior DTE to the
  // current checkpoint. No nearest-strike or nearest-maturity replacement.
  const prior = new Map(previous.map(([strike, dte, value]) => [`${strike.toFixed(6)}:${dte.toFixed(4)}`, value]))

  const grouped = new Map<string, VolatilityObservation[]>()
  observations.forEach(([strike, dte, value]) => {
    if (![strike, dte, value].every(Number.isFinite)) return
    const key = `${strike.toFixed(6)}:${dte.toFixed(4)}`
    grouped.set(key, [...(grouped.get(key) ?? []), [strike, dte, value]])
  })
  const source = [...grouped.values()].map((points): VolatilityObservation => {
    const strike = points[0][0]
    const dte = points[0][1]
    const value = median(points.map((point) => point[2]))
    const previousValue = prior.get(`${strike.toFixed(6)}:${dte.toFixed(4)}`)
    return [strike, dte, deltaMode ? previousValue == null ? Number.NaN : value - previousValue : value]
  }).filter((point) => Number.isFinite(point[2]))

  const uniqueStrikes = [...new Set(source.map(([strike]) => strike))]
  const uniqueDtes = [...new Set(source.map(([, dte]) => dte))]
  if (source.length < 4 || uniqueStrikes.length < 2 || uniqueDtes.length < 2) return sparseMesh(source)

  const sortedStrikes = source.map(([strike]) => strike).sort((left, right) => left - right)
  const sortedDtes = source.map(([, dte]) => dte).sort((left, right) => left - right)
  const strikeMin = sortedStrikes[0]
  const strikeMax = sortedStrikes.at(-1)!
  const dteMin = sortedDtes[0]
  const dteMax = sortedDtes.at(-1)!
  const strikeSteps = Math.max(44, Math.min(64, Math.round(Math.sqrt(source.length) * 2.1)))
  const dteSteps = Math.max(24, Math.min(36, Math.round(Math.sqrt(source.length) * 1.25)))
  const strikes = Array.from({ length: strikeSteps }, (_, index) => strikeMin + (strikeMax - strikeMin) * index / Math.max(1, strikeSteps - 1))
  const dtes = Array.from({ length: dteSteps }, (_, index) => dteMin + (dteMax - dteMin) * index / Math.max(1, dteSteps - 1))
  const strikeScale = Math.max(strikeMax - strikeMin, 1)
  const dteScale = Math.max(dteMax - dteMin, 1)
  const hull = convexHull(source.map(([strike, dte]) => [strike, dte]))
  if (hull.length < 3) return sparseMesh(source)
  const supported: boolean[] = []
  const points = dtes.flatMap((dte) => strikes.map((strike): VolatilitySurfacePoint => {
    const inside = hull.length >= 3 && hull.every((point, index) => cross(point, hull[(index + 1) % hull.length], [strike, dte]) >= -1e-8)
    supported.push(inside)
    if (!inside) return [dte, strike, Number.NaN]
    const nearest = nearestSamples(source, strike, dte, strikeScale, dteScale)
    const exact = nearest.find((item) => item.distance < 1e-9)
    const numerator = nearest.reduce((sum, item) => sum + item.point[2] / Math.max(item.distance ** 1.45, .0005), 0)
    const denominator = nearest.reduce((sum, item) => sum + 1 / Math.max(item.distance ** 1.45, .0005), 0)
    return [dte, strike, exact ? exact.point[2] : numerator / denominator]
  }))
  const values = [...points.map(([, , value]) => value), ...source.map(([, , value]) => value)].filter(Number.isFinite)
  return {
    points,
    dtes,
    strikes,
    rows: dtes.length,
    columns: strikes.length,
    min: Math.min(...values),
    max: Math.max(...values),
    canRender3D: true,
    supported,
    observedPoints: source.map(([strike, dte, value]) => [dte, strike, value]),
  }
}

const cross = (o: number[], a: number[], b: number[]) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
function convexHull(points: number[][]) {
  const sorted = [...new Map(points.map((point) => [point.join(':'), point])).values()].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  const lower: number[][] = [], upper: number[][] = []
  for (const point of sorted) { while (lower.length >= 2 && cross(lower.at(-2)!, lower.at(-1)!, point) <= 0) lower.pop(); lower.push(point) }
  for (const point of sorted.reverse()) { while (upper.length >= 2 && cross(upper.at(-2)!, upper.at(-1)!, point) <= 0) upper.pop(); upper.push(point) }
  return [...lower.slice(0, -1), ...upper.slice(0, -1)]
}
