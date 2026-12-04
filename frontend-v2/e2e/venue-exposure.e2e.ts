import { expect, test } from '@playwright/test'
import { expectCleanHarness, installTerminalNetwork, waitForTerminalReady } from './support/network'

test('keeps Venue Exposure commercial and contained at Windows display scales', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  // Effective CSS viewports for a 1920px-wide display at 100%, 125% and 150%.
  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1536, height: 864 }, { width: 1280, height: 720 }]) {
    await page.setViewportSize(viewport)
    await page.goto('/?page=periscope&mode=RAW&ticker=BTC')
    await waitForTerminalReady(page)

    const module = page.locator('.periscope-page')
    await expect(module).toBeVisible()
    await expect(module.locator('.periscope-heading > span')).toContainText('LIVE · DATA AS OF')
    await expect(module).toContainText('1/2')
    await expect(module.getByText('Estimated Exposures Extended')).toHaveCount(0)
    await expect(module.getByText('Recorded market observations; gaps indicate unavailable snapshots')).toBeVisible()
    const widths = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }))
    expect(widths.scroll).toBeLessThanOrEqual(widths.client + 1)
    const chart = page.locator('.periscope-price-chart')
    await chart.scrollIntoViewIfNeeded()
    const candles = chart.locator('.highcharts-series-0 .highcharts-point')
    const target = await candles.evaluateAll((elements) => elements.map((element, index) => {
      const box = element.getBoundingClientRect()
      const x = box.x + box.width / 2, y = box.y + box.height / 2
      return { index, visible: box.width > 0 && box.height > 0 && element === document.elementFromPoint(x, y) }
    }).filter((point) => point.visible))
    expect(target.length, 'a candle must be rendered and directly interactive').toBeGreaterThan(0)
    await candles.nth(target[Math.floor(target.length / 2)].index).hover()
    const tooltip = chart.locator('.om-chart-tooltip')
    await expect(tooltip).toBeVisible()
    const bounds = await tooltip.boundingBox()
    const panel = await chart.boundingBox()
    expect(bounds).not.toBeNull()
    expect(panel).not.toBeNull()
    expect(bounds!.x).toBeGreaterThanOrEqual(Math.max(0, panel!.x) - 1)
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(Math.min(viewport.width, panel!.x + panel!.width) + 1)
    expect(bounds!.y).toBeGreaterThanOrEqual(Math.max(0, panel!.y) - 1)
    expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(Math.min(viewport.height, panel!.y + panel!.height) + 1)
  }

  expectCleanHarness(harness)
})
