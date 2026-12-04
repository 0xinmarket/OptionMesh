import { expect, test, type Page } from '@playwright/test'
import { chainFixture } from './fixtures/market-fixtures'
import { installTerminalNetwork, expectCleanHarness, waitForTerminalReady } from './support/network'
import type { DataMode } from '../src/lib/api'

function fixture(symbol: string, mode: DataMode, revision: number) {
  const data = chainFixture(symbol, mode)
  const time = Date.now()
  data.updated_at = new Date(time).toISOString()
  data.generation_id = `vol-${revision}`
  data.history_scope_id = `${symbol}:${mode}`
  data.analytics = { ...data.analytics, iv_atm: 40 + revision, iv_rank: 30, iv_percentile: 40, variance_risk_premium: .02, skew_method: 'MATCHED_ATM_STRIKE', realized_vol_30d: 35 }
  data.metric_history = data.metric_history!.map((row, index) => ({ ...row, timestamp: new Date(time - (3 - index) * 900_000).toISOString(), iv_rank: 30 + index, iv_atm: 40 + index + revision, realized_vol_30d: index === 1 ? null : 35, variance_risk_premium: .02 + index * .01, skew: 2, scope_id: data.history_scope_id, realized_vol_method: 'CLOSED_UTC_DAILY_RETURNS_365_V1' }))
  data.records = data.records.map((row) => ({ ...row, mark_iv: 40 }))
  data.volatility_quant = { schema_version: 1, methodology: {}, variance_risk_premium_unit: 'decimal_variance', term_structure: [7, 30, 60].map((dte) => ({ dte, expiry: `2026-10-${dte}`, iv: 40, call_iv: 41, put_iv: 43 })), iv_distribution_moments: Array.from({ length: 14 }, (_, i) => ({ expiry: new Date(time + i * 86_400_000).toISOString(), skew: .2, excess_kurtosis: 2 })), forward_variance: [{ dte: 30, value: .025 }], crash_probability: { probability: .04, threshold_return: -.2, horizon_days: 30 } }
  return data
}
async function chartState(page: Page) {
  return page.evaluate(async () => {
    const path = '/src/lib/highcharts.ts'
    const { default: Highcharts } = await import(path)
    const chart = Highcharts.charts.find((chart: { renderTo: Element } | undefined) => chart?.renderTo.closest('.vol-panel')?.querySelector('h2')?.textContent?.startsWith('IV vs RV30'))
    return { id: chart.container.id, min: chart.xAxis[0].userMin, max: chart.xAxis[0].userMax, hidden: !chart.series[0].visible }
  })
}
test('Volatility preserves chart identity, exact hover, zoom and legend through ten publications', async ({ page }) => {
  test.setTimeout(120_000)
  const harness = await installTerminalNetwork(page)
  let revision = 0
  await page.route('**/api/v1/chain?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    return route.fulfill({ json: fixture(params.get('symbol') ?? 'BTC', params.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED', revision) })
  })
  await page.goto('/?page=volatility&ticker=BTC&mode=RAW')
  await waitForTerminalReady(page)
  const panel = page.locator('.vol-panel').filter({ has: page.getByRole('heading', { name: 'IV vs RV30 · BTC', exact: true }) })
  await expect(panel.locator('.highcharts-container')).toHaveCount(0)
  await panel.scrollIntoViewIfNeeded()
  await expect(panel.locator('.highcharts-container')).toHaveCount(1)
  await page.evaluate(async () => {
    const path = '/src/lib/highcharts.ts'
    const { default: Highcharts } = await import(path)
    const chart = Highcharts.charts.find((chart: { renderTo: Element } | undefined) => chart?.renderTo.closest('.vol-panel')?.querySelector('h2')?.textContent?.startsWith('IV vs RV30'))
    chart.tooltip.refresh([chart.series[1].points[1]])
  })
  await expect(panel.locator('.om-chart-tooltip')).toContainText('Implied')
  await expect(panel.locator('.om-chart-tooltip')).not.toContainText('Realized')
  await panel.locator('.highcharts-legend-item').first().click()
  const plot = panel.locator('.highcharts-plot-background'), box = await plot.boundingBox()
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2)
  await page.mouse.wheel(0, -300)
  await expect.poll(async () => (await chartState(page)).min).toBeDefined()
  const before = await chartState(page)
  expect(before.min).toBeDefined()
  expect(before.hidden).toBe(true)
  for (let cycle = 1; cycle <= 10; cycle++) {
    revision = cycle
    const published = Date.now()
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('optionmesh:market-update', { detail: { type: 'market_snapshot', source: 'read_model', view: 'chain' } })))
    await expect(page.locator('.vol-metric').filter({ hasText: 'IMPLIED VOLATILITY' })).toContainText(`${40 + cycle}.00%`, { timeout: 15_000 })
    expect(Date.now() - published).toBeLessThan(15_000)
    expect(await chartState(page)).toEqual(before)
  }
  await panel.getByRole('button', { name: 'RESET ZOOM' }).click()
  expect((await chartState(page)).min).toBeUndefined()
  await panel.getByRole('button', { name: 'ENLARGE' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expectCleanHarness(harness)
})
test('Volatility renders its 18 panels in both scopes at all supported scales on BTC ETH SOL', async ({ page }) => {
  test.setTimeout(120_000)
  const harness = await installTerminalNetwork(page)
  await page.route('**/api/v1/chain?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    return route.fulfill({ json: fixture(params.get('symbol') ?? 'BTC', params.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED', 0) })
  })
  for (const symbol of ['BTC', 'ETH', 'SOL']) for (const mode of ['RAW', 'AGGREGATED']) {
    await page.goto(`/?page=volatility&ticker=${symbol}&mode=${mode}`)
    await waitForTerminalReady(page)
    await expect(page.locator('.vol-panel')).toHaveCount(18)
    for (const scale of [1, 1.25, 1.5]) {
      await page.setViewportSize({ width: Math.round(1920 / scale), height: Math.round(1080 / scale) })
      await expect.poll(() => page.locator('.vol-panel').evaluateAll((panels) => panels.flatMap((panel) => {
        const bounds = panel.getBoundingClientRect()
        return [...panel.querySelectorAll('h2,.highcharts-axis-labels text,.highcharts-legend text')].flatMap((text) => { const b = text.getBoundingClientRect(), style = getComputedStyle(text); return style.visibility !== 'hidden' && style.display !== 'none' && b.width && (b.left < bounds.left - 1 || b.right > bounds.right + 1 || b.bottom > bounds.bottom + 1) ? [text.textContent] : [] })
      }))).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)).toBe(true)
    }
  }
  expectCleanHarness(harness)
})
