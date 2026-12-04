import { expect, test } from '@playwright/test'
import { installTerminalNetwork, waitForTerminalReady, expectCleanHarness } from './support/network'
import { fixtureUpdatedAt } from './fixtures/market-fixtures'

test('four 0DTE panels keep exact-time hover values at 100/125/150 percent', async ({ page }) => {
  test.setTimeout(60_000)
  const harness = await installTerminalNetwork(page)
  await page.clock.install({ time: new Date(fixtureUpdatedAt) })
  await page.goto('/?page=odte-flow&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await expect(page.locator('.zero-chart-stage')).toHaveCount(4)
  let refreshedWhileHovered = false
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate(value => { document.documentElement.style.zoom = String(value) }, scale)
    for (const panel of await page.locator('.zero-chart-stage').all()) {
      await page.mouse.move(10, 200)
      await page.mouse.wheel(0, 1)
      await panel.scrollIntoViewIfNeeded()
      await expect(panel.locator('.highcharts-container')).toBeVisible()
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      const point = await panel.evaluate(async host => {
        const { default: H } = await import('/src/lib/highcharts.ts')
        const chart = H.charts.find(chart => chart && host.contains(chart.renderTo))!
        const box = chart.container.getBoundingClientRect()
        for (const series of chart.series.filter(series => series.visible && series.options.enableMouseTracking !== false && !series.options.isInternal)) {
          const points = [...series.points.slice(Math.floor(series.points.length / 2)), ...series.points.slice(0, Math.floor(series.points.length / 2))]
          for (const point of points) {
            if (point.y == null || point.isNull || point.isInside === false) continue
            const x = box.left + series.xAxis.toPixels(point.x) * box.width / chart.chartWidth
            const y = box.top + series.yAxis.toPixels(point.y) * box.height / chart.chartHeight
            const hit = document.elementFromPoint(x, y)
            if (x <= box.left + (chart.plotLeft + 2) * box.width / chart.chartWidth || x >= box.left + (chart.plotLeft + chart.plotWidth - 2) * box.width / chart.chartWidth) continue
            if (x > 0 && y > 0 && x < innerWidth && y < innerHeight && hit && chart.container.contains(hit)) return { x, y, time: point.x }
          }
        }
        return null
      })
      expect(point).not.toBeNull()
      const beforeHover = await panel.locator('.highcharts-container').boundingBox()
      await page.mouse.move(point!.x - 8, point!.y - 8)
      await page.mouse.move(point!.x, point!.y)
      const tooltip = panel.getByRole('tooltip')
      await expect(tooltip).toBeVisible()
      const afterHover = await panel.locator('.highcharts-container').boundingBox()
      expect(Math.abs(afterHover!.x - beforeHover!.x)).toBeLessThanOrEqual(1)
      expect(Math.abs(afterHover!.y - beforeHover!.y)).toBeLessThanOrEqual(1)
      expect(Math.abs(afterHover!.width - beforeHover!.width)).toBeLessThanOrEqual(1)
      const expected = await panel.evaluate(async (host, time) => {
        const { default: H } = await import('/src/lib/highcharts.ts')
        const chart = H.charts.find(chart => chart && host.contains(chart.renderTo))!
        return ['SPOT', 'PRINT SIZE', 'NPP', 'NCP'].map(name => chart.series.find(s => s.name === name)!.points.find(p => p.x === time && p.y != null)?.y ?? null)
      }, point!.time)
      const values = await tooltip.locator('span > strong').allTextContents()
      const number = (value: number) => Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(Math.abs(value))
      for (let i = 0; i < 4; i++) {
        if (expected[i] == null) expect(values[i]).toBe('—')
        else {
          const value = expected[i]!
          const formatted = i === 0 ? `$${value.toLocaleString('en-US', { maximumFractionDigits: 2 })}` : `${value < 0 ? '−' : value > 0 ? '+' : ''}${i > 1 ? '$' : ''}${number(value)}`
          expect(values[i]).toBe(formatted)
        }
      }
      const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Paris', hour: '2-digit', minute: '2-digit' }).format(new Date(point!.time))
      await expect(tooltip.locator('b').first()).toHaveText(clock)
      if (!refreshedWhileHovered) {
        await panel.evaluate(async (host, removedTime) => {
          const { default: H, refreshHighcharts } = await import('/src/lib/highcharts.ts')
          const chart = H.charts.find(chart => chart && host.contains(chart.renderTo))!
          refreshHighcharts(chart, { series: chart.series.map(series => ({ ...series.userOptions,
            data: series.points.filter(point => point.x !== removedTime).map(point => [point.x, point.y]),
          })) as typeof chart.options.series })
        }, point!.time)
        refreshedWhileHovered = true
      }
      const bounds = await tooltip.boundingBox()
      expect(bounds!.x).toBeGreaterThanOrEqual(0)
      expect(bounds!.y).toBeGreaterThanOrEqual(0)
      expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(page.viewportSize()!.width + 2)
      await panel.locator('.zero-chart-reset').hover()
      await expect(tooltip).toBeHidden()
    }
  }
  expectCleanHarness(harness)
})
