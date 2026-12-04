import type { Bootstrap } from './api'
import type { MarketUpdateSocketState } from './useMarketUpdates'

export function marketFeedLabel(
  browserOnline: boolean,
  engineAvailable: boolean,
  health: Pick<Bootstrap, 'service_state' | 'transport_state'> | null,
  socketState: MarketUpdateSocketState,
): string {
  if (!browserOnline) return 'LIVE DATA UNAVAILABLE'
  if (!engineAvailable) return 'LOCAL ENGINE UNAVAILABLE'

  const service = health?.service_state.toUpperCase() ?? 'SYNCHRONIZING'
  const transport = health?.transport_state?.toUpperCase()
  // The browser can report an active local connection when no venue can be reached.
  // Wait for the engine's transport report and preserve live data from REST-only venues.
  if (service !== 'LIVE' && (transport === 'RECONNECTING' || transport === 'FAILED')) {
    return 'LIVE DATA UNAVAILABLE'
  }
  if (transport === 'CONNECTED' && socketState === 'OPEN') return 'LIVE'
  if (service === 'LIVE' && socketState !== 'OPEN') return 'RECONNECTING'
  return service
}
