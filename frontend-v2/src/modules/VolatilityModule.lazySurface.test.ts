import { describe, expect, it } from 'vitest'
import volatilityModuleSource from './VolatilityModule.tsx?raw'
import surfaceSource from './VolatilitySurface3D.tsx?raw'

describe('VolatilityModule lazy surface loading', () => {
  it('keeps the Three.js volatility surface off the static module graph', () => {
    expect(volatilityModuleSource).not.toContain("import { VolatilitySurface3D } from './VolatilitySurface3D'")
    expect(volatilityModuleSource).toContain("lazy(() => import('./VolatilitySurface3D')")
    expect(volatilityModuleSource).toContain('LazyVolatilitySurface3D')
  })

  it('gates the dynamic surface import behind the near-viewport observer', () => {
    expect(volatilityModuleSource).toContain("useNearViewport<HTMLDivElement>('900px')")
    expect(volatilityModuleSource).toContain('visibility.near ?')
    expect(volatilityModuleSource).toContain('<Suspense fallback={<VolatilitySurfacePlaceholder')
    expect(volatilityModuleSource).toContain('Volatility surface will load when it approaches the viewport.')
  })

  it('reuses the OptionMesh tooltip frame and rows on the surface', () => {
    expect(surfaceSource).toContain('vol-surface-3d__tooltip om-chart-tooltip')
    expect(surfaceSource).toContain('om-chart-tooltip__row')
  })
})
