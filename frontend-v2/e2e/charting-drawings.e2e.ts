import { expect, test, type Page } from '@playwright/test'
import { candlesFixture } from './fixtures/market-fixtures'
import { expectCleanHarness, installTerminalNetwork, waitForTerminalReady } from './support/network'

import legacyLayout from './fixtures/charting-layout-v1.json' with { type: 'json' }

const layoutKey = 'optionmesh.charting.lightweight-layout.v1'

function savedBitcoinDrawings(page: Page) {
  return page.evaluate(key => JSON.parse(localStorage.getItem(key) ?? '{}').BTC ?? [], layoutKey)
}

test('Charting Tool restores its five saved drawing tools, including all anchors', async ({ page }, testInfo) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=charting&ticker=BTC')
  await waitForTerminalReady(page)
  const chart = page.getByLabel('Interactive BTC chart', { exact: true })
  await expect(chart).toHaveAttribute('data-loaded-bars', /^[1-9]\d*$/)

  const tools = [['t', 'trend'], ['f', 'fibonacci'], ['r', 'rectangle'], ['m', 'measure'], ['b', 'brush']]
  for (const [index, [key, name]] of tools.entries()) {
    await page.keyboard.press(key)
    const drawingLayer = page.getByRole('application', { name: `${name} drawing canvas. Press Enter to place a drawing from the latest bar.`, exact: true })
    await drawingLayer.press('Enter')
    await expect(drawingLayer).toBeHidden()
    await expect.poll(() => savedBitcoinDrawings(page)).toHaveLength(index + 1)
  }

  const saved = await savedBitcoinDrawings(page)
  await testInfo.attach('charting-layout-v1.json', {
    body: JSON.stringify({ BTC: saved }, null, 2),
    contentType: 'application/json',
  })

  await page.reload()
  await waitForTerminalReady(page)
  await expect(chart).toHaveAttribute('data-loaded-bars', /^[1-9]\d*$/)
  await page.getByRole('button', { name: 'Remove drawings', exact: true }).click()
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual([])
  await page.getByRole('button', { name: 'Undo drawing', exact: true }).click()
  // Undo re-exports the drawings imported into the chart on reload, so this
  // compares actual restored objects and not merely an untouched saved value.
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual(saved)
  expectCleanHarness(harness)
})

test('loads drawings saved by 0.1.1 and can restore the same layout after clearing', async ({ page }, testInfo) => {
  const harness = await installTerminalNetwork(page)
  const candles = candlesFixture('BTC', '5m')
  const previous = candles.records.at(-2)
  if (!previous) throw new Error('Expected two chart candles')
  // The live fixture replaces the last bar. Keep the saved Fibonacci levels in
  // the viewport by widening the preceding closed bar's known price range.
  previous.high = Math.max(...legacyLayout.BTC.flatMap(drawing => drawing.anchors.map(anchor => anchor.price))) + 50
  let served = false
  await page.route(url => url.pathname === '/api/v1/candles' && url.searchParams.get('symbol') === 'BTC', route => {
    served = true
    return route.fulfill({ json: candles })
  })
  await page.addInitScript(({ key, layout }) => {
    localStorage.setItem(key, JSON.stringify(layout))
  }, { key: layoutKey, layout: legacyLayout })
  await page.goto('/?page=charting&ticker=BTC')
  await waitForTerminalReady(page)
  const chart = page.getByLabel('Interactive BTC chart', { exact: true })
  await expect(chart).toHaveAttribute('data-loaded-bars', /^[1-9]\d*$/)
  expect(served).toBe(true)
  // The orange Fibonacci level identifies an actual restored drawing on canvas.
  await expect.poll(() => chart.locator('canvas').evaluateAll(canvases => canvases.some(canvas => {
    if (!(canvas instanceof HTMLCanvasElement) || !canvas.width || !canvas.height) return false
    const pixels = canvas.getContext('2d')?.getImageData(0, 0, canvas.width, canvas.height).data
    if (!pixels) return false
    // The historical drawings overlap. Their translucent fills tint the
    // orange stroke, so detect a continuous orange segment after compositing.
    for (let y = 0; y < canvas.height; y++) {
      let segment = 0
      for (let x = 0; x < canvas.width; x++) {
        const i = (y * canvas.width + x) * 4
        const orange = pixels[i] >= 175 && pixels[i + 1] >= 100 && pixels[i + 1] <= 160
          && pixels[i + 2] <= 65 && pixels[i] - pixels[i + 1] > 40 && pixels[i + 3] > 64
        segment = orange ? segment + 1 : 0
        if (segment >= 16) return true
      }
    }
    return false
  }))).toBe(true)
  await testInfo.attach('legacy-drawings-rendered.png', {
    body: await chart.screenshot(),
    contentType: 'image/png',
  })
  await page.getByRole('button', { name: 'Remove drawings', exact: true }).click()
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual([])
  await page.getByRole('button', { name: 'Undo drawing', exact: true }).click()
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual(legacyLayout.BTC)
  expectCleanHarness(harness)
})

test('places a trend by pointer, drags it, and can undo the drag and deletion', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=charting&ticker=BTC')
  await waitForTerminalReady(page)
  const chart = page.getByLabel('Interactive BTC chart', { exact: true })
  await expect(chart).toHaveAttribute('data-loaded-bars', /^[1-9]\d*$/)
  const bounds = await chart.boundingBox()
  if (!bounds) throw new Error('Chart is offscreen')
  const start = { x: bounds.x + bounds.width * .32, y: bounds.y + bounds.height * .32 }
  const end = { x: bounds.x + bounds.width * .56, y: bounds.y + bounds.height * .46 }
  const center = { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 }

  await page.keyboard.press('t')
  await page.mouse.click(start.x, start.y)
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual([])
  await page.mouse.move(end.x, end.y, { steps: 4 })
  await page.mouse.click(end.x, end.y)
  await expect.poll(() => savedBitcoinDrawings(page)).toHaveLength(1)
  const original = await savedBitcoinDrawings(page)
  await page.mouse.move(center.x, center.y)
  await page.mouse.down()
  await page.mouse.move(center.x + 45, center.y + 35, { steps: 6 })
  await page.mouse.up()
  await expect.poll(() => savedBitcoinDrawings(page)).not.toEqual(original)
  await page.getByRole('button', { name: 'Undo drawing', exact: true }).click()
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual(original)

  await page.mouse.click(center.x, center.y)
  await page.keyboard.press('Delete')
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual([])
  await page.getByRole('button', { name: 'Undo drawing', exact: true }).click()
  await expect.poll(() => savedBitcoinDrawings(page)).toEqual(original)
  expectCleanHarness(harness)
})
