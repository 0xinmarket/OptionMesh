import { finiteNumber } from './numeric'
import type { VolatilityIndexResponse } from './api'

export type VolatilityPoint = {
  vi?: unknown
  vi30?: unknown
  rv?: unknown
  rv30?: unknown
}
export function indexValue(point: VolatilityPoint | null | undefined): number | null {
  return finiteNumber(point?.vi ?? point?.vi30)
}

export function realizedValue(point: VolatilityPoint | null | undefined): number | null {
  return finiteNumber(point?.rv ?? point?.rv30)
}

export function volatilityIndexState(data: VolatilityIndexResponse | null | undefined, refreshing = false, error: unknown = null, now = Date.now()) {
  if (!data) return refreshing ? 'UPDATING' : 'NO DATA'
  if (indexValue(data.current) == null) return refreshing || data.updating ? 'UPDATING' : 'NO DATA'
  const observed = Date.parse(data.timestamp)
  const seconds = Number.isFinite(observed) ? Math.max(0, (now - observed) / 1000) : Infinity
  if (error || data.current_error || seconds > 600) return 'LAST AVAILABLE'
  if (refreshing || data.updating) return 'UPDATING'
  return seconds > 120 ? 'DELAYED' : 'LIVE'
}

export function volatilityHistory(data: VolatilityIndexResponse, days = 0, end?: number) {
  const byTime = new Map(data.history.map((row) => [Date.parse(row.timestamp ?? ''), row]))
  const rows = [...byTime].filter(([time]) => Number.isFinite(time)).map(([time, row]) => ({ ...row, time })).sort((a, b) => a.time - b.time)
  const cutoff = days && rows.length ? (end ?? rows[rows.length - 1].time) - days * 86_400_000 : -Infinity
  return rows.filter((row) => row.time >= cutoff)
}

export function volatilitySeries(points: ReturnType<typeof volatilityHistory>, value: (point: ReturnType<typeof volatilityHistory>[number]) => number | null) {
  const result: Array<[number, number | null]> = []
  points.forEach((point, index) => {
    if (index && point.time - points[index - 1].time > 30 * 60_000) result.push([points[index - 1].time + 1, null])
    result.push([point.time, value(point)])
  })
  return result
}

export function independentVolatilitySeries(data: VolatilityIndexResponse, days: number, end: number, sampling: '5m' | 'daily' = '5m') {
  if (!data.historical) return null
  const series = data.historical.series
  const cutoff = end - (days || 365) * 86_400_000
  // A whole visible curve uses one sampling, never an invisible method splice.
  const daily = sampling === 'daily'
  const convert = (rows: typeof series.vi) => {
    const visible = [...new Map(rows.map((row) => [Date.parse(row.timestamp), row])).entries()]
      .filter(([time, row]) => Number.isFinite(time) && time >= cutoff && time <= end && finiteNumber(row.value) != null)
      .sort(([a], [b]) => a - b)
    const result: Array<[number, number | null]> = []
    visible.forEach(([time, row], index) => {
      const previous = visible[index - 1]
      if (previous && (row.sampling !== previous[1].sampling || row.method !== previous[1].method || row.source !== previous[1].source || time - previous[0] > Math.max(row.resolution_seconds, previous[1].resolution_seconds) * 2000)) result.push([previous[0] + 1, null])
      result.push([time, row.value])
    })
    return result
  }
  return { vi: convert(series.vi), rv: convert(daily ? series.rv_daily : series.rv), drift: convert(daily ? series.drift_daily : series.drift), sampling: daily ? 'daily' : '5m' }
}

/** Card values must describe the displayed scope, never the live multi-venue
 * response while the user is looking at an older reconstructed OKX point. */
export function volatilityHistoryDisplay(data: VolatilityIndexResponse, sampling: '5m' | 'daily' = '5m'): VolatilityIndexResponse {
  const reconstructed = data.history_scope === 'okx_reconstructed'
  if (!reconstructed && sampling === '5m') {
    if (data.methodology?.rv_sampling?.startsWith('1d')) return { ...data, current: { ...data.current, rv: null, rv30: null, drift_vol_points: null, variance_risk_premium: null } }
    return data
  }
  const series = data.historical?.series
  const vi = series?.vi.at(-1)
  const stamp = vi?.timestamp
  const value = vi?.value ?? null
  const drift = (sampling === 'daily' ? series?.drift_daily : series?.drift)?.find((point) => point.timestamp === stamp)?.value ?? null
  const rv = sampling === 'daily' ? value != null && drift != null ? value - drift : null : series?.rv.find((point) => point.timestamp === stamp)?.value ?? null
  return { ...data, index_name: reconstructed ? 'VIB30 · OKX' : data.index_name, display_name: reconstructed ? 'BTC 30D · reconstructed OKX bid/ask' : data.display_name,
    timestamp: stamp ?? '',
    current: { vi: value, vi30: value, rv, rv30: rv, drift_vol_points: drift, variance_risk_premium: value != null && rv != null ? (value * value - rv * rv) / 10000 : null },
    history: reconstructed ? (series?.vi ?? []).map((point) => ({ timestamp: point.timestamp, vi: point.value, vi30: point.value, rv: null, rv30: null, drift_vol_points: null, variance_risk_premium: null, state: 'RECONSTRUCTED' })) : data.history,
  }
}

export function volatilityHourlyCoverage(data: VolatilityIndexResponse, days: number, now: number, sampling: '5m' | 'daily' = '5m') {
  return (['vi', 'rv', 'drift'] as const).map((key) => {
    const daily = sampling === 'daily' && key !== 'vi'
    const interval = daily ? 86400000 : 3600000
    const end = Math.floor(now / interval) * interval
    const start = end - (days || 365) * 86400000
    const seriesKey = daily ? key === 'rv' ? 'rv_daily' : 'drift_daily' : key
    const hours = new Set((data.historical?.series[seriesKey] ?? []).map((p) => [Date.parse(p.timestamp), finiteNumber(p.value)] as const)
      .filter(([time, value]) => value != null && time > start && time <= end)
      .map(([time]) => Math.ceil(time / interval)))
    return { key, available: hours.size, expected: (days || 365) * (daily ? 1 : 24), unit: daily ? 'days' : 'hours' }
  })
}
