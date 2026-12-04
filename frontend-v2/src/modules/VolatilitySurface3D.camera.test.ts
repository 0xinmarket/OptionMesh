import { describe, expect, it } from 'vitest'
import { Vector3 } from 'three'
import { createCamera, resizeCamera } from './VolatilitySurface3D'

describe('volatility surface initial framing', () => {
  it.each([[1200, 430], [1000, 430], [640, 430], [1400, 640]])('contains axes at %s × %s', (width, height) => {
    const camera = createCamera(width, height)
    camera.lookAt(0, 4.1, 0)
    camera.updateMatrixWorld()
    resizeCamera(camera, width, height)
    const axes = [
      ...[-5.9, 5.9].flatMap(x => [0, 8.2].flatMap(y => [-4.4, 4.4].map(z => [x, y, z]))),
      [6.52, -.3, 4.4], [0, -.9, 4.98], [7.02, -.78, 0], [6.35, 8.68, -4.4],
    ]
    for (const point of axes) {
      const projected = new Vector3(...point).project(camera)
      expect(Math.abs(projected.x), `x ${point}`).toBeLessThan(1 - 16 / width)
      expect(Math.abs(projected.y), `y ${point}`).toBeLessThan(1 - 16 / height)
    }
  })
})
