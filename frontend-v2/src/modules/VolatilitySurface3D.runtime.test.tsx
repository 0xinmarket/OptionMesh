// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'

const renderers = vi.hoisted(() => [] as Array<{ dispose: ReturnType<typeof vi.fn>; forceContextLoss: ReturnType<typeof vi.fn> }>)
vi.mock('three', async (original) => {
  const actual = await original<typeof import('three')>()
  return { ...actual, WebGLRenderer: class {
    dispose = vi.fn()
    forceContextLoss = vi.fn()
    constructor() { renderers.push(this) }
    setPixelRatio() {} setClearColor() {} setSize() {} render() {}
  } }
})
import { VolatilitySurface3D } from './VolatilitySurface3D'

afterEach(() => { renderers.length = 0; vi.restoreAllMocks(); vi.unstubAllGlobals() })
test('IV/delta transitions keep the renderer and release it only on unmount', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation((kind) => kind === 'webgl2' ? {
    isContextLost: () => false, getShaderPrecisionFormat: () => ({ precision: 23 }),
  } as unknown as WebGL2RenderingContext : null)
  const observations: Array<[number, number, number]> = [7, 30, 60].flatMap(dte => [90, 100, 110].map(strike => [strike, dte, 40] as [number, number, number]))
  const previous = observations.map(([strike, dte, iv]) => [strike, dte, iv - 1] as [number, number, number])
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    for (let cycle = 0; cycle < 11; cycle++) {
      await act(() => root.render(<VolatilitySurface3D observations={observations} previous={previous} deltaMode={cycle % 2 === 1} />))
      expect(host.querySelector('.vol-surface-3d')?.getAttribute('data-mode')).toBe(cycle % 2 === 1 ? 'delta' : 'iv')
      expect(renderers).toHaveLength(1)
      expect(renderers[0].forceContextLoss).not.toHaveBeenCalled()
    }
  } finally { await act(() => root.unmount()); host.remove() }
  expect(renderers[0].dispose).toHaveBeenCalledTimes(1)
  expect(renderers[0].forceContextLoss).toHaveBeenCalledTimes(1)
})
