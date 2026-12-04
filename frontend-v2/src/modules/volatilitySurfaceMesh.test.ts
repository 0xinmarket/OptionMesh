import { describe, expect, it } from 'vitest'
import { buildVolatilitySurfaceMesh } from './volatilitySurfaceMesh'

describe('volatility surface mesh', () => {
  const observations: Array<[number, number, number]> = [
    [90, 7, 52], [100, 7, 48], [110, 7, 51],
    [90, 30, 57], [100, 30, 53], [110, 30, 56],
  ]

  it('builds a regular, finite height field for Three.js', () => {
    const mesh = buildVolatilitySurfaceMesh(observations, [], false)
    expect(mesh.canRender3D).toBe(true)
    expect(mesh.rows).toBeGreaterThanOrEqual(24)
    expect(mesh.columns).toBeGreaterThanOrEqual(44)
    expect(mesh.points).toHaveLength(mesh.rows * mesh.columns)
    expect(mesh.points.every((point) => point.every(Number.isFinite))).toBe(true)
    expect(mesh.min).toBeGreaterThanOrEqual(48)
    expect(mesh.max).toBeLessThanOrEqual(57)
  })

  it('uses the median when a strike and maturity have duplicate venue observations', () => {
    const mesh = buildVolatilitySurfaceMesh([...observations, [90, 7, 30], [90, 7, 36]], [], false)
    const exact = mesh.points.find(([dte, strike]) => dte === 7 && strike === 90)
    expect(exact?.[2]).toBe(36)
  })

  it('computes percentage-point changes against the previous snapshot', () => {
    const previous = observations.map(([strike, dte, value]): [number, number, number] => [strike, dte, value - 2])
    const mesh = buildVolatilitySurfaceMesh(observations, previous, true)
    expect(mesh.canRender3D).toBe(true)
    expect(mesh.points.every(([, , value]) => Math.abs(value - 2) < 1e-8)).toBe(true)
  })

  it('marks sparse observations as a non-3D fallback instead of making invalid triangles', () => {
    const mesh = buildVolatilitySurfaceMesh([[100, 7, 50], [110, 7, 52]], [], false)
    expect(mesh.canRender3D).toBe(false)
    expect(mesh.points).toHaveLength(2)
  })
  it('leaves unsupported corners empty and retains observed points separately', () => {
    const mesh = buildVolatilitySurfaceMesh([[90, 7, 50], [100, 7, 51], [110, 30, 52], [100, 30, 53]], [], false)
    expect(mesh.supported.some((value) => !value)).toBe(true)
    expect(mesh.points.filter((_, i) => !mesh.supported[i]).every((point) => Number.isNaN(point[2]))).toBe(true)
    expect(mesh.observedPoints).toHaveLength(4)
  })
  it('does not use a nearby strike or DTE to invent a delta match', () => {
    expect(buildVolatilitySurfaceMesh([[100, 30, 50]], [[101, 29, 40]], true).points).toEqual([])
  })
  it('includes observed extrema in the axis even when smoothing misses a peak', () => {
    const mesh = buildVolatilitySurfaceMesh([...observations, [99, 15, 240]], [], false)
    expect(mesh.max).toBe(240)
    expect(mesh.observedPoints.some((point) => point[2] === 240)).toBe(true)
  })
  it('keeps collinear observations in the safe view without invalid geometry', () => {
    expect(buildVolatilitySurfaceMesh([[90, 7, 40], [100, 17, 41], [110, 27, 42], [120, 37, 43]], [], false).canRender3D).toBe(false)
  })
})
