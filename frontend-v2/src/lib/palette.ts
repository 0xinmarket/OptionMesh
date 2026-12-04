/**
 * Terminal-wide semantic market colors.
 *
 * These values are intentionally shared by every chart and data module: call /
 * positive is always the same vivid green; put / negative is always the same
 * coral-red. Flux remains reserved for focus and current-price references.
 */
export const signalColors = {
  call: '#35e6a3',
  put: '#ff5574',
} as const
