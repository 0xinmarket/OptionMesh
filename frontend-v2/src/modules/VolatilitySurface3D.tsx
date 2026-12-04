import { useUiState } from '../lib/uiSession'
import * as echarts from '../lib/echarts'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { useEffect, useMemo, useRef, useState } from 'react'
import { optionMeshEchartsWatermark, optionMeshWordmarkUrl } from '../lib/chartWatermark'
import { buildVolatilitySurfaceMesh, type VolatilitySurfaceMesh } from './volatilitySurfaceMesh'

type Props = {
  observations: Array<[number, number, number]>
  previous: Array<[number, number, number]>
  deltaMode: boolean
}

type HoverPoint = {
  observed: boolean
  dte: number
  strike: number
  value: number
  x: number
  y: number
}

const number = (value: number, digits = 1) => new Intl.NumberFormat('en-US', {
  minimumFractionDigits: digits,
  maximumFractionDigits: digits,
}).format(value)

const palette = {
  iv: ['#440154', '#482878', '#3e4989', '#31688e', '#26828e', '#1f9e89', '#6cce5a', '#b6de2b', '#fde725'],
  delta: ['#ff5574', '#6d3849', '#d9e0e9', '#237967', '#35dca4'],
}

const BOX = { width: 11.8, depth: 8.8, height: 8.2 }
const GRID_MARGINS = { left: 62, right: 72, top: 22, bottom: 2 }

type NiceScale = { min: number; max: number; ticks: number[] }

function niceScale(minimum: number, maximum: number, splitNumber = 5): NiceScale {
  let min = minimum
  let max = maximum
  if (min === max) {
    const padding = Math.abs(min) > 0 ? Math.abs(min) / 2 : 1
    min -= padding
    max += padding
  }
  const rawInterval = Math.abs(max - min) / Math.max(1, splitNumber)
  const exponent = Math.floor(Math.log10(Math.max(rawInterval, Number.EPSILON)))
  const magnitude = 10 ** exponent
  const fraction = rawInterval / magnitude
  const niceFraction = fraction < 1.5 ? 1 : fraction < 2.5 ? 2 : fraction < 4 ? 3 : fraction < 7 ? 5 : 10
  const interval = niceFraction * magnitude
  const niceMin = Math.floor(min / interval) * interval
  const niceMax = Math.ceil(max / interval) * interval
  const precision = Math.max(0, -Math.floor(Math.log10(interval))) + 2
  const count = Math.max(1, Math.round((niceMax - niceMin) / interval))
  const ticks = Array.from({ length: count + 1 }, (_, index) => Number((niceMin + interval * index).toFixed(precision)))
  return { min: niceMin, max: niceMax, ticks }
}

function colorAt(value: number, min: number, max: number, colors: string[]) {
  const ratio = max === min ? .5 : THREE.MathUtils.clamp((value - min) / (max - min), 0, 1)
  const scaled = ratio * (colors.length - 1)
  const index = Math.min(colors.length - 2, Math.floor(scaled))
  return new THREE.Color(colors[index]).lerp(new THREE.Color(colors[index + 1]), scaled - index)
}

function SurfaceHeatmapFallback({ mesh, deltaMode, reason, onRetry }: {
  mesh: VolatilitySurfaceMesh
  deltaMode: boolean
  reason: string
  onRetry: () => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const instance = useRef<ReturnType<typeof echarts.init> | null>(null)
  useEffect(() => {
    if (!host.current || !mesh.points.length) return
    const element = host.current
    const chart = instance.current ?? echarts.init(element, undefined, { renderer: 'canvas', devicePixelRatio: Math.min(window.devicePixelRatio, 2) })
    instance.current = chart
    const dteIndex = new Map(mesh.dtes.map((value, index) => [value, index]))
    const strikeIndex = new Map(mesh.strikes.map((value, index) => [value, index]))
    const heatmapData = mesh.points.filter(([, , value]) => Number.isFinite(value)).map(([dte, strike, value]) => [dteIndex.get(dte) ?? 0, strikeIndex.get(strike) ?? 0, value])
    const absolute = Math.max(Math.abs(mesh.min), Math.abs(mesh.max), .01)
    const previous = (chart.getOption() ?? {}) as { dataZoom?: Array<{ start?: number; end?: number }> }
    chart.setOption({
      backgroundColor: 'transparent',
      animation: false,
      dataZoom: [{ type: 'inside', xAxisIndex: 0, start: previous.dataZoom?.[0]?.start ?? 0, end: previous.dataZoom?.[0]?.end ?? 100, zoomOnMouseWheel: true, moveOnMouseMove: true }],
      graphic: [optionMeshEchartsWatermark(236)],
      textStyle: { fontFamily: 'Futura, Futura PT, sans-serif', color: '#c8cad2' },
      tooltip: {
        trigger: 'item',
        confine: true,
        backgroundColor: 'transparent',
        borderWidth: 0,
        padding: 0,
        textStyle: { color: '#f5f5f0', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 10 },
        formatter: (params: { value?: number[] }) => {
          const [dtePosition = 0, strikePosition = 0, value = 0] = params.value ?? []
          return `<div class="om-chart-tooltip"><span class="om-chart-tooltip__time">${number(mesh.dtes[dtePosition] ?? 0, 0)} days · ${mesh.canRender3D ? 'INTERPOLATED' : 'OBSERVED'}</span><span class="om-chart-tooltip__row"><i style="background:#5864ff"></i><span>Strike</span><b>$${number(mesh.strikes[strikePosition] ?? 0, 0)}</b></span><span class="om-chart-tooltip__row"><i style="background:#8a78ff"></i><span>${deltaMode ? 'IV change' : 'mark IV'}</span><b>${number(value, 2)}${deltaMode ? ' pp' : '%'}</b></span></div>`
        },
      },
      visualMap: {
        show: true,
        dimension: 2,
        min: deltaMode ? -absolute : mesh.min,
        max: deltaMode ? absolute : mesh.max,
        orient: 'vertical',
        right: 10,
        top: 46,
        itemHeight: 260,
        itemWidth: 18,
        text: deltaMode ? ['+Δ IV', '−Δ IV'] : ['HIGH IV', 'LOW IV'],
        textStyle: { color: '#9699a4', fontFamily: 'Futura, Futura PT, sans-serif', fontSize: 9 },
        inRange: { color: deltaMode ? palette.delta : palette.iv },
      },
      grid: { left: 68, right: 88, top: 24, bottom: 56 },
      xAxis: { type: 'category', data: mesh.dtes, name: 'DAYS TO EXPIRY', nameLocation: 'middle', nameGap: 32, nameTextStyle: { color: '#858995', fontSize: 9 }, axisLabel: { color: '#aeb1bc', fontSize: 9, hideOverlap: true, formatter: (value: string) => number(Number(value), 0) }, axisLine: { lineStyle: { color: '#3b3e48' } } },
      yAxis: { type: 'category', data: mesh.strikes, name: 'STRIKE', nameLocation: 'middle', nameGap: 50, nameTextStyle: { color: '#858995', fontSize: 9 }, axisLabel: { color: '#aeb1bc', fontSize: 9, hideOverlap: true, formatter: (value: string) => `$${number(Number(value), 0)}` }, axisLine: { lineStyle: { color: '#3b3e48' } } },
      series: [{ name: deltaMode ? 'IV change' : 'Interpolated IV', type: 'heatmap', data: heatmapData, progressive: 2_000 }],
    } as echarts.EChartsOption)
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(element)
    return () => { resize.disconnect() }
  }, [deltaMode, mesh])
  useEffect(() => () => { instance.current?.dispose(); instance.current = null }, [])

  return <div className="vol-surface-fallback">
    <div className="vol-surface-fallback__notice" role="status"><span>2D SAFETY VIEW</span><b>{reason}</b><button type="button" onClick={() => instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })}>RESET ZOOM</button><button type="button" onClick={onRetry}>RETRY 3D</button></div>
    {mesh.points.length ? <div ref={host} onDoubleClick={() => instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })} className="vol-surface-fallback__chart" aria-label="Fallback implied volatility heatmap" /> : <div className="vol-surface-empty">No valid strike, maturity and IV observations are available.</div>}
  </div>
}

function createSurfaceGeometry(mesh: VolatilitySurfaceMesh, deltaMode: boolean) {
  const positions: number[] = []
  const colors: number[] = []
  const indices: number[] = []
  const absolute = Math.max(Math.abs(mesh.min), Math.abs(mesh.max), .01)
  const colorMin = deltaMode ? -absolute : mesh.min
  const colorMax = deltaMode ? absolute : mesh.max
  const dteAxis = niceScale(mesh.dtes[0], mesh.dtes.at(-1) ?? mesh.dtes[0])
  const strikeAxis = niceScale(mesh.strikes[0], mesh.strikes.at(-1) ?? mesh.strikes[0])
  const valueAxis = niceScale(colorMin, colorMax)
  const dteSpan = Math.max(dteAxis.max - dteAxis.min, 1)
  const strikeSpan = Math.max(strikeAxis.max - strikeAxis.min, 1)
  const heightSpan = Math.max(valueAxis.max - valueAxis.min, .01)
  const pointWorldPositions: THREE.Vector3[] = []

  for (const [dte, strike, value] of mesh.points) {
    const x = -BOX.width / 2 + (dte - dteAxis.min) / dteSpan * BOX.width
    const z = BOX.depth / 2 - (strike - strikeAxis.min) / strikeSpan * BOX.depth
    const y = Number.isFinite(value) ? (value - valueAxis.min) / heightSpan * BOX.height : 0
    positions.push(x, y, z)
    pointWorldPositions.push(new THREE.Vector3(x, y, z))
    const color = colorAt(Number.isFinite(value) ? value : colorMin, colorMin, colorMax, deltaMode ? palette.delta : palette.iv)
    colors.push(color.r, color.g, color.b)
  }
  for (let row = 0; row < mesh.rows - 1; row += 1) {
    for (let column = 0; column < mesh.columns - 1; column += 1) {
      const a = row * mesh.columns + column
      const b = a + 1
      const c = (row + 1) * mesh.columns + column
      const d = c + 1
      if (mesh.supported[a] && mesh.supported[b] && mesh.supported[c]) indices.push(a, c, b)
      if (mesh.supported[b] && mesh.supported[c] && mesh.supported[d]) indices.push(b, c, d)
    }
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setIndex(indices)
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
  geometry.computeVertexNormals()
  const zeroY = (0 - valueAxis.min) / heightSpan * BOX.height
  return { geometry, pointWorldPositions, zeroY, colorMin, colorMax, dteAxis, strikeAxis, valueAxis }
}

function observedGeometry(mesh: VolatilitySurfaceMesh, axes: ReturnType<typeof createSurfaceGeometry>) {
  const positions = mesh.observedPoints.map(([dte, strike, value]) => new THREE.Vector3(
    -BOX.width / 2 + (dte - axes.dteAxis.min) / Math.max(axes.dteAxis.max - axes.dteAxis.min, 1) * BOX.width,
    (value - axes.valueAxis.min) / Math.max(axes.valueAxis.max - axes.valueAxis.min, .01) * BOX.height,
    BOX.depth / 2 - (strike - axes.strikeAxis.min) / Math.max(axes.strikeAxis.max - axes.strikeAxis.min, 1) * BOX.depth,
  ))
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions.flatMap((position) => position.toArray()), 3))
  return { geometry, positions }
}

export function createCamera(width: number, height: number) {
  const aspect = Math.max(width / Math.max(height, 1), .1)
  const camera = new THREE.PerspectiveCamera(42, aspect, .1, 120)
  // ECharts-GL reference viewControl: alpha 22, beta 42, distance 172.
  camera.position.set(14.34, 12.74, 15.87)
  return camera
}

export function resizeCamera(camera: THREE.PerspectiveCamera, width: number, height: number) {
  camera.aspect = Math.max(width / Math.max(height, 1), .1)
  const availableWidth = Math.max(1, width - GRID_MARGINS.left - GRID_MARGINS.right)
  const availableHeight = Math.max(1, height - GRID_MARGINS.top - GRID_MARGINS.bottom)
  camera.zoom = Math.min(availableWidth / width, availableHeight / height)
  camera.updateProjectionMatrix()
}

type Disposable = { dispose: () => void }

function textSprite(text: string, position: THREE.Vector3, resources: Disposable[], tone = '#aeb1bc', name = false) {
  const labelCanvas = document.createElement('canvas')
  labelCanvas.width = 512
  labelCanvas.height = 96
  const context = labelCanvas.getContext('2d')
  if (!context) return null
  context.clearRect(0, 0, labelCanvas.width, labelCanvas.height)
  context.fillStyle = tone
  context.font = `${name ? 700 : 500} ${name ? 25 : 29}px Futura, "Futura PT", Arial, sans-serif`
  context.textAlign = 'center'
  context.textBaseline = 'middle'
  context.fillText(text, labelCanvas.width / 2, labelCanvas.height / 2)
  const texture = new THREE.CanvasTexture(labelCanvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.minFilter = THREE.LinearFilter
  texture.generateMipmaps = false
  const material = new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false, depthWrite: false })
  const sprite = new THREE.Sprite(material)
  sprite.position.copy(position)
  sprite.scale.set(name ? 4.5 : 3.8, name ? 1 : .9, 1)
  sprite.renderOrder = 20
  resources.push(texture, material)
  return sprite
}

function createChartScaffolding(dteAxis: NiceScale, strikeAxis: NiceScale, valueAxis: NiceScale, deltaMode: boolean) {
  const resources: Disposable[] = []
  const group = new THREE.Group()
  const halfWidth = BOX.width / 2
  const halfDepth = BOX.depth / 2
  const gridVertices: number[] = []
  const axisVertices: number[] = []
  const pushLine = (target: number[], from: [number, number, number], to: [number, number, number]) => target.push(...from, ...to)

  dteAxis.ticks.forEach((dte) => {
    const ratio = (dte - dteAxis.min) / Math.max(dteAxis.max - dteAxis.min, 1)
    const x = -halfWidth + BOX.width * ratio
    pushLine(gridVertices, [x, 0, -halfDepth], [x, 0, halfDepth])
    pushLine(gridVertices, [x, 0, -halfDepth], [x, BOX.height, -halfDepth])
    const label = textSprite(number(dte, 0), new THREE.Vector3(x, -.32, halfDepth + .42), resources)
    if (label) group.add(label)
  })
  strikeAxis.ticks.forEach((strike) => {
    const ratio = (strike - strikeAxis.min) / Math.max(strikeAxis.max - strikeAxis.min, 1)
    const z = halfDepth - BOX.depth * ratio
    pushLine(gridVertices, [-halfWidth, 0, z], [halfWidth, 0, z])
    pushLine(gridVertices, [halfWidth, 0, z], [halfWidth, BOX.height, z])
    const label = textSprite(`$${number(strike, 0)}`, new THREE.Vector3(halfWidth + .62, -.3, z), resources)
    if (label) group.add(label)
  })
  valueAxis.ticks.forEach((value) => {
    const ratio = (value - valueAxis.min) / Math.max(valueAxis.max - valueAxis.min, .01)
    const y = BOX.height * ratio
    pushLine(gridVertices, [-halfWidth, y, -halfDepth], [halfWidth, y, -halfDepth])
    pushLine(gridVertices, [halfWidth, y, -halfDepth], [halfWidth, y, halfDepth])
    const label = textSprite(number(value, 1), new THREE.Vector3(halfWidth + .25, y, -halfDepth - .08), resources)
    if (label) group.add(label)
  })
  pushLine(axisVertices, [-halfWidth, 0, halfDepth], [halfWidth, 0, halfDepth])
  pushLine(axisVertices, [halfWidth, 0, halfDepth], [halfWidth, 0, -halfDepth])
  pushLine(axisVertices, [halfWidth, 0, -halfDepth], [halfWidth, BOX.height, -halfDepth])

  const gridGeometry = new THREE.BufferGeometry()
  gridGeometry.setAttribute('position', new THREE.Float32BufferAttribute(gridVertices, 3))
  const gridMaterial = new THREE.LineBasicMaterial({ color: 0x22242b, transparent: true, opacity: .92 })
  const grid = new THREE.LineSegments(gridGeometry, gridMaterial)
  resources.push(gridGeometry, gridMaterial)
  group.add(grid)

  const axisGeometry = new THREE.BufferGeometry()
  axisGeometry.setAttribute('position', new THREE.Float32BufferAttribute(axisVertices, 3))
  const axisMaterial = new THREE.LineBasicMaterial({ color: 0x3b3e48 })
  resources.push(axisGeometry, axisMaterial)
  group.add(new THREE.LineSegments(axisGeometry, axisMaterial))

  const dteName = textSprite('DAYS TO EXPIRY', new THREE.Vector3(0, -.9, halfDepth + .58), resources, '#858995', true)
  const strikeName = textSprite('STRIKE', new THREE.Vector3(halfWidth + 1.12, -.78, 0), resources, '#858995', true)
  const valueName = textSprite(deltaMode ? 'IV Δ PP' : 'MARK IV %', new THREE.Vector3(halfWidth + .45, BOX.height + .48, -halfDepth), resources, '#858995', true)
  if (dteName) group.add(dteName)
  if (strikeName) group.add(strikeName)
  if (valueName) group.add(valueName)
  return { group, resources }
}

export function VolatilitySurface3D({ observations, previous, deltaMode }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [hover, setHover] = useState<HoverPoint | null>(null)
  const [showObserved, setShowObserved] = useUiState('showObserved', false)
  const observedVisibility = useRef(false)
  const toggleObserved = useRef<((visible: boolean) => void) | null>(null)
  const [fallbackReason, setFallbackReason] = useState<string | null>(null)
  const mesh = useMemo(() => buildVolatilitySurfaceMesh(observations, previous, deltaMode), [deltaMode, observations, previous])
  const updateSurface = useRef<((value: VolatilitySurfaceMesh, delta: boolean) => void) | null>(null)
  const resetCamera = useRef<(() => void) | null>(null)
  const cameraState = useRef<{ position: number[]; target: number[] } | null>(null)

  useEffect(() => setFallbackReason(null), [mesh])
  useEffect(() => {
    const element = host.current
    const canvasElement = canvas.current
    if (!element || !canvasElement || fallbackReason || !mesh.canRender3D) return
    let renderer: THREE.WebGLRenderer
    try {
      const context = canvasElement.getContext('webgl2', { antialias: true, alpha: true, powerPreference: 'high-performance' })
      if (!context || context.isContextLost() || !context.getShaderPrecisionFormat(context.VERTEX_SHADER, context.HIGH_FLOAT) || !context.getShaderPrecisionFormat(context.FRAGMENT_SHADER, context.HIGH_FLOAT)) {
        context?.getExtension('WEBGL_lose_context')?.loseContext()
        setFallbackReason('WebGL is unavailable or incomplete; observed data remains available in the safe 2D view.')
        return
      }
      renderer = new THREE.WebGLRenderer({ canvas: canvasElement, context, antialias: true, alpha: true, powerPreference: 'high-performance' })
    } catch {
      setFallbackReason('WebGL could not be initialized on this Windows session.')
      return
    }

    const scene = new THREE.Scene()
    scene.background = new THREE.Color('#000000')
    const camera = createCamera(element.clientWidth, element.clientHeight)
    const controls = new OrbitControls(camera, canvasElement)
    controls.target.set(0, BOX.height / 2, 0)
    controls.saveState()
    if (cameraState.current) { camera.position.fromArray(cameraState.current.position); controls.target.fromArray(cameraState.current.target) }
    controls.enableDamping = true
    controls.dampingFactor = .14
    controls.enablePan = true
    controls.screenSpacePanning = true
    controls.rotateSpeed = 1.15
    controls.zoomSpeed = 1.1
    controls.panSpeed = .8
    controls.minDistance = 12.3
    controls.maxDistance = 45.5
    controls.listenToKeyEvents(canvasElement)
    resetCamera.current = () => { controls.reset(); setHover(null) }
    controls.update()

    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.setClearColor(0x000000, 1)

    let activeMesh = mesh
    let activeDeltaMode = deltaMode
    let axes = createSurfaceGeometry(mesh, deltaMode)
    let { geometry, pointWorldPositions, zeroY, dteAxis, strikeAxis, valueAxis } = axes
    const material = new THREE.MeshLambertMaterial({
      vertexColors: true,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: .99,
    })
    const surface = new THREE.Mesh(geometry, material)
    scene.add(surface)
    let observed = observedGeometry(mesh, axes)
    const observedMaterial = new THREE.PointsMaterial({ color: 0xf5f5f0, size: .08, depthTest: true, depthWrite: false })
    const observedCloud = new THREE.Points(observed.geometry, observedMaterial)
    observedCloud.visible = observedVisibility.current
    observedCloud.renderOrder = 25
    scene.add(observedCloud)

    let scaffolding = createChartScaffolding(dteAxis, strikeAxis, valueAxis, deltaMode)
    scene.add(scaffolding.group)
    const ambient = new THREE.AmbientLight(0xffffff, .56)
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.25)
    keyLight.position.set(8, 12, 10)
    scene.add(ambient, keyLight)

    const zeroGeometry = new THREE.PlaneGeometry(BOX.width, BOX.depth)
    const zeroMaterial = new THREE.MeshBasicMaterial({ color: 0xd9e0e9, transparent: true, opacity: .08, side: THREE.DoubleSide, depthWrite: false })
    const zeroPlane = new THREE.Mesh(zeroGeometry, zeroMaterial)
    zeroPlane.rotation.x = -Math.PI / 2
    zeroPlane.position.y = zeroY
    zeroPlane.visible = deltaMode && zeroY >= 0 && zeroY <= BOX.height
    scene.add(zeroPlane)

    const pointerGeometry = new THREE.BufferGeometry()
    pointerGeometry.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(18), 3))
    const pointerMaterial = new THREE.LineBasicMaterial({ color: 0xdce5ef, transparent: true, opacity: .82, depthTest: false })
    const axisPointer = new THREE.LineSegments(pointerGeometry, pointerMaterial)
    axisPointer.visible = false
    axisPointer.renderOrder = 30
    scene.add(axisPointer)
    const markerGeometry = new THREE.SphereGeometry(.09, 14, 10)
    const markerMaterial = new THREE.MeshBasicMaterial({ color: 0xf4f6ff, depthTest: false })
    const marker = new THREE.Mesh(markerGeometry, markerMaterial)
    marker.visible = false
    marker.renderOrder = 31
    scene.add(marker)

    const raycaster = new THREE.Raycaster()
    raycaster.params.Points.threshold = .15
    const pointer = new THREE.Vector2()
    let frame = 0
    let settleFrames = 0
    const render = () => {
      frame = 0
      const changed = controls.update()
      element.dataset.cameraDistance = camera.position.distanceTo(controls.target).toFixed(4)
      element.dataset.cameraPosition = camera.position.toArray().map((value) => value.toFixed(3)).join(',')
      renderer.render(scene, camera)
      if (changed || settleFrames > 0) {
        settleFrames = Math.max(0, settleFrames - 1)
        frame = window.requestAnimationFrame(render)
      }
    }
    const requestRender = () => {
      settleFrames = 18
      if (!frame) frame = window.requestAnimationFrame(render)
    }
    toggleObserved.current = (visible) => {
      observedCloud.visible = visible
      marker.visible = false
      axisPointer.visible = false
      setHover(null)
      requestRender()
    }
    updateSurface.current = (next, nextDeltaMode) => {
      if (next === activeMesh && nextDeltaMode === activeDeltaMode) return
      activeMesh = next
      activeDeltaMode = nextDeltaMode
      geometry.dispose()
      observed.geometry.dispose()
      scene.remove(scaffolding.group)
      scaffolding.resources.forEach((resource) => resource.dispose())
      axes = createSurfaceGeometry(next, nextDeltaMode)
      ;({ geometry, pointWorldPositions, zeroY, dteAxis, strikeAxis, valueAxis } = axes)
      surface.geometry = geometry
      observed = observedGeometry(next, axes)
      observedCloud.geometry = observed.geometry
      scaffolding = createChartScaffolding(dteAxis, strikeAxis, valueAxis, nextDeltaMode)
      scene.add(scaffolding.group)
      zeroPlane.position.y = zeroY
      zeroPlane.visible = nextDeltaMode && zeroY >= 0 && zeroY <= BOX.height
      marker.visible = false
      axisPointer.visible = false
      setHover(null)
      requestRender()
    }
    const resize = new ResizeObserver(([entry]) => {
      const width = Math.max(1, Math.floor(entry.contentRect.width))
      const height = Math.max(1, Math.floor(entry.contentRect.height))
      renderer.setSize(width, height, false)
      resizeCamera(camera, width, height)
      requestRender()
    })
    resize.observe(element)
    controls.addEventListener('change', requestRender)

    const pointerMove = (event: PointerEvent) => {
      const rect = canvasElement.getBoundingClientRect()
      pointer.x = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * 2 - 1
      pointer.y = -((event.clientY - rect.top) / Math.max(rect.height, 1)) * 2 + 1
      raycaster.setFromCamera(pointer, camera)
      const hit = raycaster.intersectObject(surface, false)[0]
      const candidateObserved = observedCloud.visible ? raycaster.intersectObject(observedCloud, false)[0] : undefined
      // A hidden/occluded quote must not steal the surface tooltip.
      const observedHit = candidateObserved && (!hit || candidateObserved.distance <= hit.distance + .001) ? candidateObserved : undefined
      if (observedHit?.index == null && !hit?.face) {
        axisPointer.visible = false
        marker.visible = false
        setHover(null)
        requestRender()
        return
      }
      const candidates = hit?.face ? [hit.face.a, hit.face.b, hit.face.c] : []
      const vertex = observedHit?.index ?? candidates.reduce((best, candidate) => pointWorldPositions[candidate].distanceTo(hit!.point) < pointWorldPositions[best].distanceTo(hit!.point) ? candidate : best, candidates[0])
      const [dte, strike, value] = observedHit?.index != null ? activeMesh.observedPoints[vertex] : activeMesh.points[vertex]
      const world = observedHit?.index != null ? observed.positions[vertex] : pointWorldPositions[vertex]
      const positions = pointerGeometry.getAttribute('position') as THREE.BufferAttribute
      positions.setXYZ(0, world.x, world.y, world.z)
      positions.setXYZ(1, world.x, 0, world.z)
      positions.setXYZ(2, world.x, 0, world.z)
      positions.setXYZ(3, world.x, 0, BOX.depth / 2)
      positions.setXYZ(4, world.x, 0, world.z)
      positions.setXYZ(5, BOX.width / 2, 0, world.z)
      positions.needsUpdate = true
      axisPointer.visible = true
      marker.position.copy(world)
      marker.visible = true
      const localX = event.clientX - rect.left
      const localY = event.clientY - rect.top
      setHover({
        observed: observedHit?.index != null,
        dte,
        strike,
        value,
        x: THREE.MathUtils.clamp(localX, 0, Math.max(0, rect.width - 192)),
        y: THREE.MathUtils.clamp(localY, 8, Math.max(8, rect.height - 124)),
      })
      requestRender()
    }
    const pointerLeave = () => {
      axisPointer.visible = false
      marker.visible = false
      setHover(null)
      requestRender()
    }
    const contextLost = (event: Event) => {
      event.preventDefault()
      setFallbackReason('The WebGL context was lost; the safe 2D view is active.')
    }
    canvasElement.addEventListener('pointermove', pointerMove)
    canvasElement.addEventListener('pointerleave', pointerLeave)
    canvasElement.addEventListener('webglcontextlost', contextLost)
    render()

    return () => {
      cameraState.current = { position: camera.position.toArray(), target: controls.target.toArray() }
      updateSurface.current = null
      toggleObserved.current = null
      resetCamera.current = null
      if (frame) window.cancelAnimationFrame(frame)
      canvasElement.removeEventListener('pointermove', pointerMove)
      canvasElement.removeEventListener('pointerleave', pointerLeave)
      canvasElement.removeEventListener('webglcontextlost', contextLost)
      controls.removeEventListener('change', requestRender)
      controls.dispose()
      resize.disconnect()
      geometry.dispose()
      observed.geometry.dispose()
      observedMaterial.dispose()
      material.dispose()
      scaffolding.resources.forEach((resource) => resource.dispose())
      zeroPlane.geometry.dispose()
      zeroPlane.material.dispose()
      pointerGeometry.dispose()
      pointerMaterial.dispose()
      markerGeometry.dispose()
      markerMaterial.dispose()
      renderer.dispose()
      renderer.forceContextLoss()
    }
    // The renderer and controls survive data publications; geometry is replaced below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fallbackReason, mesh.canRender3D])
  useEffect(() => { updateSurface.current?.(mesh, deltaMode) }, [mesh, deltaMode])
  useEffect(() => { observedVisibility.current = showObserved; toggleObserved.current?.(showObserved) }, [showObserved])

  if (!mesh.points.length) return <div className="vol-surface-empty">{deltaMode ? 'No previous observations match the exact expiry and strike in this range. Select SHOW IV to return to the current surface.' : 'No valid strike, maturity and IV observations are available.'}</div>
  if (fallbackReason || !mesh.canRender3D) return <SurfaceHeatmapFallback mesh={mesh} deltaMode={deltaMode} reason={fallbackReason ?? 'More strike and expiry observations are required for a stable 3D mesh.'} onRetry={() => setFallbackReason(null)} />

  return <div ref={host} className="vol-surface-3d" data-renderer="three-webgl" data-projection="perspective" data-shading="lambert" data-observed-visible={showObserved} data-observed-count={mesh.observedPoints.length} data-mode={deltaMode ? "delta" : "iv"}>
    <canvas ref={canvas} aria-label="Interpolated volatility surface; observed points optional. Drag to rotate, wheel to zoom, arrow keys to pan." tabIndex={0} />
    <button type="button" className="vol-chart-reset vol-surface-3d__reset" onClick={() => resetCamera.current?.()}>RESET CAMERA</button>
    <button type="button" className="vol-chart-reset" style={{ left: 12, right: 'auto', bottom: 10 }} aria-pressed={showObserved} onClick={() => setShowObserved((value) => !value)}>SHOW OBSERVED POINTS</button>
    <div className="vol-surface-3d__legend" aria-hidden="true"><b>{deltaMode ? '+Δ IV' : 'HIGH IV'}</b><i style={{ background: `linear-gradient(to bottom, ${(deltaMode ? palette.delta : palette.iv).slice().reverse().join(',')})` }} /><b>{deltaMode ? '−Δ IV' : 'LOW IV'}</b></div>
    <img className="vol-surface-3d__watermark" src={optionMeshWordmarkUrl} alt="" aria-hidden="true" />
    {hover && <div className="vol-surface-3d__tooltip om-chart-tooltip" style={{ left: hover.x, top: hover.y }} role="status">
      <span className="om-chart-tooltip__time">{number(hover.dte, 0)} days · {hover.observed ? 'OBSERVED' : 'INTERPOLATED'}</span>
      <span className="om-chart-tooltip__row"><i style={{ background: '#5864ff' }} /><span>Strike</span><b>${number(hover.strike, 0)}</b></span>
      <span className="om-chart-tooltip__row"><i style={{ background: '#8a78ff' }} /><span>{deltaMode ? 'IV change' : 'mark IV'}</span><b>{number(hover.value, 2)}{deltaMode ? ' pp' : '%'}</b></span>
    </div>}
  </div>
}
