type CandleLike = {
  timestamp?: string | number | null
  close?: number | null
}

const finite = (value: unknown) => Number.isFinite(Number(value)) ? Number(value) : Number.NaN

export function latestCandleClose(candles: CandleLike[]): number | null {
  const rows = candles
    .map((candle) => ({ time: Date.parse(String(candle.timestamp ?? '')), close: finite(candle.close) }))
    .filter((row) => Number.isFinite(row.close) && row.close > 0)
    .sort((left, right) => {
      const leftTime = Number.isFinite(left.time) ? left.time : 0
      const rightTime = Number.isFinite(right.time) ? right.time : 0
      return leftTime - rightTime
    })
  return rows.length ? rows[rows.length - 1].close : null
}

export function candlePayloadMatchesReference(candles: CandleLike[], referencePrice: number | null | undefined, maxRatio = 4): boolean {
  const reference = finite(referencePrice)
  if (!Number.isFinite(reference) || reference <= 0) return true
  const close = latestCandleClose(candles)
  if (close == null) return true
  return Math.max(close, reference) / Math.max(Math.min(close, reference), 1e-12) <= maxRatio
}
