export function compact(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—'
  const absolute = Math.abs(value)
  if (absolute > 0 && absolute < 0.005) return `${value < 0 ? '−' : '+'}${absolute < 0.000001 ? absolute.toExponential(2) : absolute.toFixed(6).replace(/0+$/, '')}`
  const unit = absolute >= 1_000_000_000 ? 'B' : absolute >= 1_000_000 ? 'M' : absolute >= 1_000 ? 'K' : ''
  const scale = unit === 'B' ? 1_000_000_000 : unit === 'M' ? 1_000_000 : unit === 'K' ? 1_000 : 1
  return `${value < 0 ? '−' : value > 0 ? '+' : ''}${(absolute / scale).toFixed(absolute / scale >= 100 ? 0 : 2)}${unit}`
}

export function money(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—'
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: value >= 1_000 ? 0 : 2 }).format(value)
}

export function clientTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
}

export function terminalTime(value: string | number | Date | null | undefined): string {
  if (!value) return 'WAITING FOR SNAPSHOT'
  return new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(value))
}
