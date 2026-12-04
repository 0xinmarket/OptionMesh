import {
  DrawingManager,
  makeCoords,
  type Coords,
  type Drawing,
  type DrawingManagerOptions,
  type Pt,
  type Scene,
} from 'lightweight-charts-drawing'
import type { IChartApi, ISeriesApi, SeriesType, Time } from 'lightweight-charts'

const fibonacciColors: Record<number, string> = {
  0: '#787b86',
  0.236: '#f7525f',
  0.382: '#ff9800',
  0.5: '#4caf50',
  0.618: '#2196f3',
  0.786: '#9c27b0',
  1: '#787b86',
  1.618: '#00bcd4',
  2.618: '#e91e63',
}

const fontFamily = 'sans-serif'
const daySeconds = 86_400

function utcSeconds(time: Time) {
  if (typeof time === 'number') return time
  const milliseconds = typeof time === 'string' ? Date.parse(time) : Date.UTC(time.year, time.month - 1, time.day)
  return milliseconds / 1000
}

export class OptionMeshDrawingManager extends DrawingManager {
  private readonly layout: Coords
  private readonly textContext = document.createElement('canvas').getContext('2d')

  constructor(chart: IChartApi, series: ISeriesApi<SeriesType>, options: DrawingManagerOptions & { bars: NonNullable<DrawingManagerOptions['bars']> }) {
    super(chart, series, options)
    this.layout = makeCoords(chart, series, options.bars, undefined, options.timeInfo)
  }

  override scenes(width: number, height: number) {
    const scenes = super.scenes(width, height)
    let index = 0

    // Placement belongs to the chart toolbar. The manager supplies the scenes
    // in drawing order, skipping hidden or unprojectable items.
    for (const drawing of this.drawings()) {
      if (drawing.hidden) continue
      const points: Pt[] = []
      for (const anchor of drawing.points) {
        const x = this.layout.timeToX(anchor.time)
        const y = this.layout.priceToY(anchor.price)
        if (x != null && y != null) points.push({ x, y })
      }
      if (points.length !== drawing.points.length) continue

      const entry = scenes[index++]
      if (!entry) break
      if (entry.selected && drawing.locked) index++
      const [a, b] = points
      if (!a || !b) continue

      let appearance: Scene
      if (drawing.kind === 'fib-retracement') appearance = this.fibonacci(drawing, a, b, width, height)
      else if (drawing.kind === 'date-and-price-range') appearance = this.measurement(drawing, a, b)
      else if (drawing.kind === 'brush') appearance = this.brush(drawing, points)
      else continue

      entry.scene = [...appearance, ...entry.scene.filter(item => item.t === 'anchors')]
    }
    return scenes
  }

  private brush(drawing: Drawing, points: Pt[]): Scene {
    const first = points[0]
    const last = points[points.length - 1]
    let path = `M ${first.x} ${first.y}`
    for (let index = 1; index < points.length - 1; index++) {
      const current = points[index]
      const next = points[index + 1]
      path += ` Q ${current.x} ${current.y} ${(current.x + next.x) / 2} ${(current.y + next.y) / 2}`
    }
    path += ` L ${last.x} ${last.y}`
    return [{ t: 'path', d: path, fill: 'none', stroke: drawing.style.color, strokeWidth: drawing.style.width, cap: 'round', join: 'round' }]
  }

  private textWidth(value: string, size: number) {
    if (!this.textContext) return value.length * size * 0.6
    this.textContext.font = `${size}px ${fontFamily}`
    return this.textContext.measureText(value).width
  }

  private fibonacci(drawing: Drawing, a: Pt, b: Pt, width: number, height: number): Scene {
    const style = drawing.style
    const left = style.extendLeft ? 0 : Math.min(a.x, b.x)
    const right = style.extendRight ? width : Math.max(a.x, b.x)
    const [first, second] = drawing.points
    const start = style.reverse ? first.price : second.price
    const span = (style.reverse ? second.price : first.price) - start
    const scene: Scene = []

    for (const level of style.levels ?? []) {
      if (!level.visible) continue
      const price = start + span * level.coeff
      const y = this.layout.priceToY(price)
      if (y == null || y < -12 || y > height + 12) continue
      const color = fibonacciColors[level.coeff] ?? style.color
      scene.push({ t: 'line', a: { x: left, y }, b: { x: right, y }, stroke: color, strokeWidth: style.width })
      const parts: string[] = []
      if (style.showCoeffs) parts.push(`${(level.coeff * 100).toFixed(1)}%`)
      if (style.showPrices) parts.push(price.toFixed(2))
      if (!parts.length) continue
      const text = parts.join(' - ')
      const size = 10
      const box = this.textWidth(text, size) + 6
      const x = Math.max(0, Math.min(right - 5, width - box - 3))
      scene.push({ t: 'rect', x: x - 3, y: y - 7, w: box, h: 14, rx: 2, fill: color, fillOpacity: .8 })
      scene.push({ t: 'text', x, y, text, size, family: fontFamily, fill: '#fff', baseline: 'middle' })
    }
    scene.push({ t: 'line', a, b, stroke: style.color, strokeWidth: style.width, dash: '5 5' })
    return scene
  }

  private measurement(drawing: Drawing, a: Pt, b: Pt): Scene {
    const style = drawing.style
    const [start, end] = drawing.points
    const priceChange = end.price - start.price
    const color = priceChange >= 0 ? '#26a69a' : '#ef5350'
    const center = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
    const corner = { x: b.x, y: a.y }
    const scene: Scene = [
      { t: 'rect', x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y), fill: color, fillOpacity: style.fillBackground ? .125 : 0, stroke: color, strokeWidth: 1 },
      { t: 'line', a, b, stroke: color, strokeWidth: 2 },
      { t: 'line', a, b: corner, stroke: color, strokeWidth: 1, strokeOpacity: .5, dash: '3 3' },
      { t: 'line', a: corner, b, stroke: color, strokeWidth: 1, strokeOpacity: .5, dash: '3 3' },
    ]
    const lines: string[] = []
    const pct = start.price ? priceChange / start.price * 100 : 0
    const startBar = this.layout.timeToBarIndex(start.time)
    const endBar = this.layout.timeToBarIndex(end.time)
    const days = Math.floor(Math.abs(utcSeconds(end.time) - utcSeconds(start.time)) / daySeconds)
    if (style.showPriceRange) lines.push(`${priceChange < 0 ? '-' : '+'}$${Math.abs(priceChange).toFixed(2)}`)
    if (style.showPercentPriceRange) lines.push(`${pct < 0 ? '-' : '+'}${Math.abs(pct).toFixed(2)}%`)
    if (style.showBarsRange && startBar != null && endBar != null) lines.push(`${Math.abs(endBar - startBar)} bars`)
    if (style.showDateTimeRange && Number.isFinite(days)) lines.push(`${days} days`)
    if (lines.length) {
      const fontSize = 11
      const lineHeight = 15
      const boxWidth = Math.max(...lines.map(text => this.textWidth(text, fontSize))) + 16
      const boxHeight = lines.length * lineHeight + 16
      scene.push({ t: 'rect', x: center.x - boxWidth / 2, y: center.y - boxHeight / 2, w: boxWidth, h: boxHeight, fill: '#1e222d', stroke: color, strokeWidth: 1 })
      lines.forEach((text, index) => {
        scene.push({ t: 'text', x: center.x, y: center.y + (index - (lines.length - 1) / 2) * lineHeight, text, size: fontSize, family: fontFamily, fill: color, anchor: 'middle', baseline: 'middle' })
      })
    }
    scene.push({ t: 'circle', cx: a.x, cy: a.y, r: 4, fill: color }, { t: 'circle', cx: b.x, cy: b.y, r: 4, fill: color })
    return scene
  }
}
