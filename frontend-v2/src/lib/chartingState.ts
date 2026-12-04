export type ChartInterval = '1m' | '5m' | '15m' | '1h' | '4h' | '1d'
export type ChartStyle = 'candles' | 'heikin' | 'line'
export const rangeLabels = ['1D', '5D', '1M', '3M', '6M', 'YTD', '1Y', '5Y', 'All'] as const
export type ChartRange = typeof rangeLabels[number]
const intervalMinutes: Record<ChartInterval, number> = { '1m': 1, '5m': 5, '15m': 15, '1h': 60, '4h': 240, '1d': 1440 }

export function candleRangeLimit(range: ChartRange, interval: ChartInterval, now = new Date()) {
  if (range === 'All') return 20_000
  const days: Record<Exclude<ChartRange, 'All'>, number> = { '1D': 1, '5D': 5, '1M': 30, '3M': 90, '6M': 180, YTD: Math.max(1, Math.ceil((now.getTime() - Date.UTC(now.getUTCFullYear(), 0, 1)) / 86_400_000)), '1Y': 365, '5Y': 365 * 5 }
  return Math.min(20_000, Math.max(50, Math.ceil(days[range] * 1440 / intervalMinutes[interval])))
}

export function readChartUrlState(search = window.location.search) {
  const params = new URLSearchParams(search)
  const interval = params.get('chartInterval') as ChartInterval | null
  const style = params.get('chartStyle') as ChartStyle | null
  const range = params.get('chartRange') as ChartRange | null
  return {
    interval: interval != null && Object.hasOwn(intervalMinutes, interval) ? interval : '5m' as ChartInterval,
    style: (['candles', 'heikin', 'line'] as ChartStyle[]).includes(style as ChartStyle) ? style! : 'candles' as ChartStyle,
    range: rangeLabels.includes(range as ChartRange) ? range! : '5D' as ChartRange,
  }
}
