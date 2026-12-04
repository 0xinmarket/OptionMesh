import type { InstrumentCatalog } from './api'

const priority = ['BTC', 'ETH', 'SOL']

export function normalizeUnderlying(value: unknown) {
  return String(value ?? '').toUpperCase().replace(/[^A-Z0-9]/g, '').replace(/(?:USDT|USDC|USD)$/, '')
}

export function sameUnderlying(requested: unknown, observed: unknown) {
  const left = normalizeUnderlying(requested)
  const right = normalizeUnderlying(observed)
  return Boolean(left && right && left === right)
}

export function underlyingsFromCatalog(catalog?: InstrumentCatalog | null, fallback: string[] = []) {
  const symbols = new Set<string>()
  fallback.forEach((value) => {
    const symbol = normalizeUnderlying(value)
    if (symbol) symbols.add(symbol)
  })
  Object.keys(catalog?.coverage ?? {}).forEach((value) => {
    const symbol = normalizeUnderlying(value)
    if (symbol && !['USD', 'USDC', 'USDT'].includes(symbol) && /^[A-Z0-9]{2,12}$/.test(symbol)) symbols.add(symbol)
  })
  catalog?.instruments?.forEach((row) => {
    const symbol = normalizeUnderlying(row.underlying)
    if (symbol && !['USD', 'USDC', 'USDT'].includes(symbol) && /^[A-Z0-9]{2,12}$/.test(symbol)) symbols.add(symbol)
  })
  return [...symbols].sort((left, right) => {
    const leftPriority = priority.indexOf(left)
    const rightPriority = priority.indexOf(right)
    if (leftPriority >= 0 || rightPriority >= 0) return (leftPriority < 0 ? 99 : leftPriority) - (rightPriority < 0 ? 99 : rightPriority)
    return left.localeCompare(right)
  })
}
