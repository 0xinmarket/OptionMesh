import { expect, test } from '@playwright/test'
import { installTerminalNetwork, waitForTerminalReady, expectCleanHarness } from './support/network'
import { fixtureUpdatedAt, volatilityIndexFixture } from './fixtures/market-fixtures'

test('VI branded menus and physical hover reach each sparsely timestamped series', async ({ page }, info) => {
  const harness = await installTerminalNetwork(page)
  const end = Date.parse(fixtureUpdatedAt)
  await page.clock.install({ time: new Date(end) })
  await page.route('**/api/v1/volatility-index?**', async route => {
    const data = volatilityIndexFixture('BTC', 'RAW')
    data.index_name = 'VIB30'
    const point = (timestamp: number, value: number) => ({ timestamp: new Date(timestamp).toISOString(), value, resolution_seconds: 300, source: 'RECORDED', sampling: '5m' })
    const vi = [4, 3, 2].map((hour, index) => point(end - hour * 3600000 + 7000, 60 + index))
    const rv = Array.from({ length: 73 }, (_, index) => point(end - 6 * 3600000 + index * 300000, 35 + index / 100))
    const drift = vi.map(row => ({ ...row, value: row.value - 35 }))
    await route.fulfill({ json: { ...data, timestamp: fixtureUpdatedAt, historical: { series: { vi, rv, drift, rv_daily: [], drift_daily: [] }, coverage: {}, replay_state: 'SCANNED', price_rows: 34561, price_rows_required: 34561 } } })
  })
  await page.goto('/?page=volatility-index&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await expect(page.locator('.vi-controls select')).toHaveCount(0)
  await expect(page.locator('.vi-history-chart .highcharts-container')).toBeVisible()
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate(value => { document.documentElement.style.zoom = String(value) }, scale)
    for (const label of ['TARGET HORIZON', 'HISTORY', 'RV SAMPLING']) {
      const button = page.getByRole('button', { name: label, exact: true })
      await button.click()
      const menu = page.getByRole('listbox', { name: `${label} options` })
      await expect(menu).toBeVisible()
      expect(await menu.evaluate(element => getComputedStyle(element).backgroundColor)).toBe('rgb(9, 9, 12)')
      await page.keyboard.press('Escape')
      await expect(button).toBeFocused()
    }
    await page.locator('.vi-history-chart').scrollIntoViewIfNeeded()
    await expect.poll(() => page.locator('.vi-history-chart').evaluate(async host => {
      const { default: H } = await import('/src/lib/highcharts.ts')
      const chart = H.charts.find(chart => chart?.renderTo === host)!
      return Math.abs(chart.chartWidth - host.clientWidth)
    })).toBeLessThanOrEqual(2)
    for (const name of ['VIB30', 'RV30', 'Drift']) {
      const target = await page.locator('.vi-history-chart').evaluate(async (host, name) => {
        const { default: H } = await import('/src/lib/highcharts.ts')
        const chart = H.charts.find(chart => chart?.renderTo === host)!
        const series = chart.series.find(series => series.name === name)!
        const points = series.points.filter(point => !point.isNull && point.isInside)
        const point = points[Math.floor(points.length / 2)]
        const rect = chart.container.getBoundingClientRect()
        return { x: rect.left + series.xAxis.toPixels(point.x) * rect.width / chart.chartWidth, y: rect.top + series.yAxis.toPixels(point.y!) * rect.height / chart.chartHeight, timestamp: point.x, value: point.y }
      }, name)
      expect(target.x).toBeLessThan(page.viewportSize()!.width)
      expect(target.y).toBeLessThan(page.viewportSize()!.height)
      await page.mouse.move(target.x - 10, target.y - 10)
      await page.mouse.move(target.x, target.y)
      const tooltip = page.locator('.vi-history-chart .om-chart-tooltip')
      await expect(tooltip).toBeVisible()
      const row = tooltip.locator('.om-chart-tooltip__row').filter({ has: page.locator('span', { hasText: new RegExp(`^${name}$`) }) })
      await expect(row.locator('b')).toContainText(target.value!.toFixed(2))
      const observed = await page.locator('.vi-history-chart').evaluate(async host => {
        const { default: H } = await import('/src/lib/highcharts.ts')
        const chart = H.charts.find(chart => chart?.renderTo === host)!
        return { x: chart.hoverPoint?.x, name: chart.hoverPoint?.series.name, horizontal: Boolean(chart.hoverPoint?.series.yAxis.cross?.element.getBoundingClientRect().width), opacity: chart.series.filter(series => !series.options.isInternal).map(series => getComputedStyle(series.group!.element).opacity) }
      })
      expect(observed.x).toBe(target.timestamp)
      expect(observed.name).toBe(name)
      expect(observed.horizontal).toBe(true)
      expect(observed.opacity).toEqual(['1', '1', '1'])
      if (name !== 'RV30') await expect(tooltip.locator('.om-chart-tooltip__row').filter({ hasText: 'RV30' }).locator('b')).toHaveText('—')
      await info.attach(`${name}-${scale}`, { body: JSON.stringify({ target, observed }), contentType: 'application/json' })
    }
  }
  expectCleanHarness(harness)
})
