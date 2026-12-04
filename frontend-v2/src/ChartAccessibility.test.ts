import { describe, expect, it } from 'vitest'
import mainSource from './main.tsx?raw'
import highchartsSource from './lib/highcharts.ts?raw'
import contractLookupSource from './modules/ContractLookupModule.tsx?raw'
import deltaFlowSource from './modules/DeltaFlowModule.tsx?raw'
import marketTideSource from './modules/MarketTideModule.tsx?raw'
import venueExposureSource from './modules/VenueExposureModule.tsx?raw'
import volatilityIndexSource from './modules/VolatilityIndexModule.tsx?raw'
import volatilitySource from './modules/VolatilityModule.tsx?raw'
import zeroDteSource from './modules/ZeroDteFlowModule.tsx?raw'

describe('Highcharts accessibility contract', () => {
  it('keeps Highcharts out of main while the shared loader installs accessibility and watermark', () => {
    expect(mainSource).not.toContain("import './lib/highcharts'")
    expect(mainSource).not.toContain('installOptionMeshHighchartsWatermark')
    expect(mainSource).not.toContain('highcharts/esm')
    expect(highchartsSource).toContain("import Highcharts from 'highcharts/esm/highstock'")
    expect(highchartsSource).toContain("import 'highcharts/esm/modules/accessibility'")
    expect(highchartsSource).toContain("import { installOptionMeshHighchartsWatermark } from './chartWatermark'")
    expect(highchartsSource).toContain('installOptionMeshHighchartsWatermark(Highcharts)')
  })

  it('keeps accessibility enabled in every Highcharts module', () => {
    for (const source of [
      contractLookupSource,
      deltaFlowSource,
      marketTideSource,
      venueExposureSource,
      volatilityIndexSource,
      volatilitySource,
      zeroDteSource,
    ]) {
      expect(source).not.toContain('accessibility: { enabled: false }')
    }
  })
})
