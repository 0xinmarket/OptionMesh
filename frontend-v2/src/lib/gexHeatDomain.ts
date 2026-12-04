import type { Candle } from './api'

export type HeatLevelSignature = { name: string; strike: number; value: number; tone?: string }

export function relativePricePadding(span: number, reference: number, spanRatio: number, referenceRatio: number) {
  return Math.max(Math.max(1, span) * spanRatio, Math.max(1, Math.abs(reference)) * referenceRatio)
}

export function gexHeatPriceDomain(candles: Candle[], levels: HeatLevelSignature[]): [number, number] {
  const prices = [
    ...candles.map((candle) => candle.close),
    ...levels.map((level) => level.strike),
  ].filter(Number.isFinite)
  if (!prices.length) return [0, 1]
  const minimum = Math.min(...prices)
  const maximum = Math.max(...prices)
  const span = Math.max(1, maximum - minimum)
  const reference = candles.findLast((candle) => Number.isFinite(candle.close))?.close ?? maximum
  const padding = relativePricePadding(span, reference, .08, .015)
  return [minimum - padding, maximum + padding]
}

export function gexHeatDatasetKey(symbol: string, candles: Candle[], levels: HeatLevelSignature[]) {
  const exposureSignature = levels
    .filter((level) => level.tone !== 'spot')
    .map((level) => `${level.name}:${level.strike}:${Math.round(level.value)}`)
    .join('|')
  return `${symbol}|${candles.length}|${candles[0]?.timestamp ?? ''}|${candles.at(-1)?.timestamp ?? ''}|${exposureSignature}`
}
