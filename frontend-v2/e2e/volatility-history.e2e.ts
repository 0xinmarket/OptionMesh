import { expect, test, type Locator, type Page } from '@playwright/test'
import { chainFixture } from './fixtures/market-fixtures'
import { installTerminalNetwork, waitForTerminalReady, expectCleanHarness } from './support/network'
import type { ChainSnapshot } from '../src/lib/api'

async function hoverActualPoint(page: Page, container: Locator) {
  const position = await container.evaluate(async (element) => {
    const path = '/src/lib/highcharts.ts'
    const { default: Highcharts } = await import(path)
    const chart = Highcharts.charts.find((candidate: { renderTo: Element } | undefined) => candidate && element.contains(candidate.renderTo))
    const points = chart.series.find((series: { visible: boolean; options: { enableMouseTracking?: boolean }; points: unknown[] }) => series.visible && series.options.enableMouseTracking !== false && series.points.length)?.points.filter((point: { y: number | null; plotX?: number; plotY?: number }) => point.y != null && Number.isFinite(point.plotX) && Number.isFinite(point.plotY))
    if (!points?.length) throw new Error('No real chart point to hover')
    const point = points[Math.floor(points.length / 2)], box = chart.container.getBoundingClientRect()
    return { x: box.left + (chart.plotLeft + point.plotX) * box.width / chart.chartWidth, y: box.top + (chart.plotTop + point.plotY) * box.height / chart.chartHeight }
  })
  await page.mouse.move(position.x - 1, position.y)
  await page.mouse.move(position.x, position.y)
}

test('Expiry skew compares observed pairs and keeps OptionMesh tooltip and 3D at every scale', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.route('**/api/v1/chain?**', async (route) => {
    const query = new URL(route.request().url()).searchParams
    const data = chainFixture('BTC', query.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED')
    data.analytics = { ...data.analytics, skew: 1.35, skew_method: 'MATCHED_25_DELTA' }
    data.records = [
      { expiry: '2026-10-30T08:00:00Z', dte: 29, strike: 100, mark_iv: 40, underlying_price: 100, option_type: 'C' },
      { expiry: '2026-10-30T08:00:00Z', dte: 29, strike: 110, mark_iv: 44, underlying_price: 100, option_type: 'P' },
      { expiry: '2026-11-27T08:00:00Z', dte: 57, strike: 100, mark_iv: 45, underlying_price: 100, option_type: 'C' },
    ]
    data.volatility_quant = { schema_version: 1, methodology: {}, iv_distribution_moments: [],
      term_structure: [{ expiry: '2026-10-30T08:00:00Z', dte: 29, iv: 40, call_iv: 39, put_iv: 41 }],
      skew_by_expiry: [
        { expiry: '2026-10-30T08:00:00Z', dte: 29, call_iv: 40, put_iv: 41.35, value: 1.35, method: 'MATCHED_25_DELTA', contributing_pairs: 1 },
        { expiry: '2026-11-27T08:00:00Z', dte: 57, call_iv: null, put_iv: null, value: null, method: 'UNAVAILABLE', contributing_pairs: 0 },
      ] }
    if (query.get('mode') === 'RAW') data.requested_venues = query.getAll('venues')
    await route.fulfill({ json: data })
  })
  await page.goto('/?page=volatility&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const panel = page.locator('.vol-panel').filter({ has: page.getByRole('heading', { name: '25Δ Put/Call Skew by Expiry · BTC', exact: true }) })
  const chart = panel.locator('.vol-chart')
  await expect(page.locator('.vol-panel')).toHaveCount(18)
  await expect(page.locator('#vol-surface')).toHaveCount(1)
  await expect(page.getByRole('heading', { name: 'Call IV / Put IV · BTC', exact: true })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Term Structure · BTC', exact: true })).toHaveCount(1)
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate((zoom) => { document.body.style.zoom = String(zoom) }, scale)
    await chart.scrollIntoViewIfNeeded()
    const marker = chart.locator('.highcharts-series-1 .highcharts-point').first()
    await expect(async () => {
      const box = await marker.boundingBox()
      expect(box).not.toBeNull()
      await page.mouse.move(box!.x - 10, box!.y + box!.height / 2)
      await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2)
      await expect(chart.locator('.om-chart-tooltip__row')).toHaveCount(3, { timeout: 500 })
    }).toPass({ timeout: 5000 })
    await expect(chart.locator('.om-chart-tooltip')).toContainText('1.35 pp')
    await expect(chart.locator('.om-chart-tooltip')).toContainText('2026-10-30T08:00:00Z')
    await expect(chart.locator('.om-chart-tooltip')).toContainText('40.00%')
    await expect(chart.locator('.om-chart-tooltip')).toContainText('41.35%')
    expect(await chart.locator('.om-chart-tooltip').evaluate((element) => getComputedStyle(element).backgroundColor)).toBe('rgb(7, 8, 13)')
    expect(await chart.locator('.om-chart-tooltip__row').first().evaluate((element) => getComputedStyle(element).display)).toBe('grid')
    await panel.getByRole('button', { name: 'RESET ZOOM' }).click()
    const matrix = page.locator('.vol-panel').filter({ has: page.getByRole('heading', { name: 'IV Matrix · BTC', exact: true }) })
    await expect(matrix.getByRole('img')).toHaveAttribute('aria-label', /2 strikes, 2 expiries, 3 populated cells/)
    const canvas = matrix.locator('canvas').first()
    await canvas.scrollIntoViewIfNeeded()
    await expect(async () => {
      const box = await canvas.boundingBox()
      expect(box).not.toBeNull()
      // Strike index 0 / expiry index 0, a real observed cell (not an empty coordinate).
      await page.mouse.move(box!.x + (88 + (box!.width / scale - 110) * .25) * scale, box!.y + (20 + (box!.height / scale - 116) * .75) * scale)
      await expect(matrix.locator('.om-chart-tooltip')).toContainText('40.00%', { timeout: 500 })
    }).toPass({ timeout: 5000 })
    await expect(matrix.locator('.om-chart-tooltip')).toContainText('OBSERVED')
    expect(await matrix.locator('.om-chart-tooltip').evaluate((element) => getComputedStyle(element).backgroundColor)).toBe('rgb(7, 8, 13)')
    await page.mouse.wheel(0, -120)
    await matrix.getByRole('button', { name: 'RESET ZOOM' }).click()
  }
  await chart.locator('svg').evaluate((svg) => svg.setAttribute('data-refresh-probe', 'same'))
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await expect(chart.locator('svg')).toHaveAttribute('data-refresh-probe', 'same')
  expectCleanHarness(harness)
})

test('Volatility RAW source buttons change the market scope without changing the history source', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const requests: URLSearchParams[] = []
  await page.route('**/api/v1/chain?**', async (route) => {
    const query = new URL(route.request().url()).searchParams
    const data = chainFixture(query.get('symbol') ?? 'BTC', query.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED')
    if (query.get('view') === 'volatility') {
      requests.push(query)
      data.volatility_history_source = (query.get('volatility_history_source') ?? 'recorded') as ChainSnapshot['volatility_history_source']
      if (query.get('mode') === 'RAW') data.requested_venues = query.getAll('venues')
    }
    await route.fulfill({ json: data })
  })
  await page.goto('/?page=volatility&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const sources = page.getByRole('group', { name: 'Volatility raw source selection' })
  const deribit = sources.getByRole('button', { name: 'DERIBIT', exact: true })
  const okx = sources.getByRole('button', { name: 'OKX', exact: true })
  await expect(deribit).toHaveAttribute('aria-pressed', 'true')
  await expect(okx).toHaveAttribute('aria-pressed', 'true')
  await deribit.click()
  await expect(deribit).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => requests.some((query) => query.get('mode') === 'RAW' && query.getAll('venues').join() === 'okx')).toBe(true)
  await okx.focus()
  await page.keyboard.press('Enter')
  await expect(okx).toHaveAttribute('aria-pressed', 'true') // Never turn an empty selection into "all venues".
  const history = page.getByRole('button', { name: 'Volatility history source', exact: true })
  await history.focus()
  await page.keyboard.press('End')
  await expect(page.getByRole('option', { name: 'Delta India mark history · BTC', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(history).toBeFocused()
  await expect(history).toHaveAttribute('aria-expanded', 'false')
  await history.click()
  await page.getByRole('option', { name: 'Delta India mark history · BTC', exact: true }).click()
  await expect.poll(() => requests.some((query) => query.get('volatility_history_source') === 'delta_mark' && query.getAll('venues').join() === 'okx')).toBe(true)
  await page.getByRole('button', { name: 'AGG', exact: true }).click()
  await expect(sources).toHaveCount(0)
  await expect(history).toHaveAttribute('data-history-source', 'delta_mark')
  await history.click()
  await page.getByRole('heading', { name: 'Volatility', exact: true }).click()
  await expect(history).toHaveAttribute('aria-expanded', 'false')
  await expect.poll(() => requests.some((query) => query.get('mode') === 'AGGREGATED' && query.get('volatility_history_source') === 'delta_mark' && query.getAll('venues').length === 0)).toBe(true)
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate((zoom) => { document.body.style.zoom = String(zoom) }, scale)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)).toBe(true)
  }
  expectCleanHarness(harness)
})

for (const historySource of ['okx_reconstructed', 'delta_mark'] as const) {
test(`Volatility ${historySource} stays separate and preserves OptionMesh hover and charts at display scales`, async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  let archiveRequests = 0
  await page.route('**/api/v1/chain?**', async (route) => {
    const query = new URL(route.request().url()).searchParams
    const data = chainFixture(query.get('symbol') ?? 'BTC', query.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED')
    if (query.get('volatility_history_source') !== historySource) return route.fulfill({ json: data })
    archiveRequests++
    data.volatility_history_source = historySource
    const stamps = Array.from({ length: 70 }, (_, i) => new Date(Date.now() - (73 - i) * 900_000).toISOString())
    const series: NonNullable<ChainSnapshot['volatility_history']>['series'] = {}
    const coverage: NonNullable<ChainSnapshot['volatility_history']>['coverage'] = {}
    for (const field of ['iv_atm', 'skew', 'realized_vol_30d', 'variance_risk_premium', 'vol_of_vol', 'regime', 'crash_probability']) {
      series[field] = stamps.map((timestamp, index) => ({ timestamp, value: field === 'iv_atm' ? 40 + index / 100 : field === 'realized_vol_30d' ? 35 : .1 + index / 1000, scope_id: historySource, history_method: historySource === 'delta_mark' ? 'CLOSED_DELTA_MARK_BS_15M' : 'OKX_BID_ASK_MIDPOINT_BS_IV_15M_V1' }))
      coverage[field] = { scope_id: historySource, cadence_seconds: 900, method: historySource, from: stamps[0], to: stamps.at(-1)!, rows: 70, valid_points: 70, expected_points: 2880, state: 'LIMITED' }
    }
    data.volatility_history = { source: historySource, scope_id: historySource, series, coverage, reconstruction: { state: 'COMPLETE', processed_days: 30, requested_days: 30 }, windows: { iv_rank: { observations: 30, required: 252, state: 'BUILDING' }, vol_of_vol: { observations: 20, required: 20, state: 'AVAILABLE' }, regime: { observations: 60, required: 60, state: 'AVAILABLE' } }, current_reference: { iv_rank: null, iv_percentile: null, iv_rank_status: 'WARMING' }, limitation: historySource === 'delta_mark' ? 'Nearest listed term, not constant 30D. Live panels retain their market scope.' : 'OKX archives arrive at J+3; no interpolation.', research_only: false }
    return route.fulfill({ json: data })
  })
  await page.goto('/?page=volatility&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const historyControl = page.getByRole('button', { name: 'Volatility history source', exact: true })
  await historyControl.click()
  const selectedLabel = historySource === 'delta_mark' ? 'Delta India mark history · BTC' : 'OKX reconstructed history'
  await page.getByRole('option', { name: selectedLabel, exact: true }).click()
  const historyStyle = await historyControl.locator('strong').evaluate((element) => ({ font: getComputedStyle(element).fontSize, weight: getComputedStyle(element).fontWeight, family: getComputedStyle(element).fontFamily }))
  // Same computed font as the Options Screener MIN VOLUME reference.
  expect(historyStyle.family).toBe('Futura, "Futura PT", "Trebuchet MS", sans-serif')
  expect(historyStyle.weight).toBe('400')
  expect(historyStyle.font).toBe('10px')
  expect(await historyControl.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe('rgba(0, 0, 0, 0)')
  expect(await historyControl.evaluate((element) => getComputedStyle(element).borderTopWidth)).toBe('0px')
  await historyControl.click()
  const selectedOption = page.getByRole('option', { name: selectedLabel, exact: true })
  await expect(selectedOption).toHaveAttribute('aria-selected', 'true')
  expect(await selectedOption.evaluate((element) => getComputedStyle(element, '::after').content)).toBe('"•"')
  await page.keyboard.press('Escape')
  expect(await page.locator('.vol-history-toolbar').evaluate((element) => element.getBoundingClientRect().height)).toBeLessThanOrEqual(48)
  await expect(page.getByText(historySource === 'delta_mark' ? /DELTA ONLY · CLOSED MODEL MARK/ : /OKX ONLY · BID\/ASK MIDPOINT/)).toBeVisible()
  await expect.poll(() => archiveRequests).toBeGreaterThan(0)
  const panel = page.locator('.vol-panel').filter({ has: page.getByRole('heading', { name: 'IV vs RV30 · BTC', exact: true }) })
  const chart = panel.locator('.vol-chart')
  await chart.scrollIntoViewIfNeeded()
  await expect(chart.locator('svg')).toBeAttached()
  for (const title of ['Historical Risk Reversal Skew', 'Volatility of Volatility', 'Variance Risk Premium', 'Volatility Regime']) {
    const otherChart = page.locator('.vol-panel').filter({ has: page.getByRole('heading', { name: `${title} · BTC`, exact: true }) }).locator('.vol-chart')
    await otherChart.scrollIntoViewIfNeeded()
    await expect(otherChart.locator('svg')).toBeAttached()
    await expect(async () => {
      await hoverActualPoint(page, otherChart)
      await expect(otherChart.locator('.om-chart-tooltip')).toBeVisible({ timeout: 500 })
    }).toPass({ timeout: 5000 })
    expect(await otherChart.locator('.om-chart-tooltip').evaluate((element) => getComputedStyle(element).backgroundColor)).toBe('rgb(7, 8, 13)')
    await expect(otherChart.locator('.om-chart-tooltip__time')).toHaveAttribute('title', /Z UTC$/)
    await expect(otherChart.locator('.om-chart-tooltip__time')).not.toContainText(' · UTC ')
  }
  const distribution = page.locator('#vol-rank')
  await distribution.scrollIntoViewIfNeeded()
  await expect(distribution.getByRole('heading', { level: 2 })).toContainText('Historical IV Distribution')
  await expect(distribution.locator('.highcharts-series .highcharts-point').first()).toBeAttached()
  await expect(distribution.locator('.vol-disclosure')).toContainText('70 valid IV observations')
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate((zoom) => { document.body.style.zoom = String(zoom) }, scale)
    await chart.scrollIntoViewIfNeeded()
    await expect(async () => {
      await hoverActualPoint(page, chart)
      await expect(chart.locator('.om-chart-tooltip')).toBeVisible({ timeout: 500 })
    }).toPass({ timeout: 5000 })
    await expect(chart.locator('.om-chart-tooltip__row')).toHaveCount(2)
    expect(await chart.locator('.om-chart-tooltip').evaluate((element) => getComputedStyle(element).backgroundColor)).toBe('rgb(7, 8, 13)')
    await page.mouse.wheel(0, -200)
    await panel.getByRole('button', { name: 'RESET ZOOM' }).click()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)).toBe(true)
  }
  await chart.locator('svg').evaluate((svg) => { svg.setAttribute('data-refresh-probe', 'same') })
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await expect.poll(() => archiveRequests, { timeout: 15_000 }).toBeGreaterThan(1)
  await expect(chart.locator('svg')).toHaveAttribute('data-refresh-probe', 'same')
  await expect(panel.getByRole('button', { name: 'RESET ZOOM' })).toBeEnabled()
  expectCleanHarness(harness)
})
}

test('Volatility surface fallback uses the original OptionMesh tooltip frame', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.route('**/api/v1/chain?**', async (route) => {
    const query = new URL(route.request().url()).searchParams
    const data = chainFixture('BTC', query.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED')
    data.records = data.records.map((record) => ({ ...record, dte: 26, expiry: '2026-09-26' }))
    if (query.get('mode') === 'RAW') data.requested_venues = query.getAll('venues')
    await route.fulfill({ json: data })
  })
  await page.goto('/?page=volatility&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const surface = page.locator('#vol-surface')
  await surface.scrollIntoViewIfNeeded()
  const fallback = surface.locator('.vol-surface-fallback')
  await expect(fallback).toBeVisible()
  expect(await surface.evaluate((element) => {
    const tooltip = document.createElement('div')
    tooltip.className = 'vol-surface-3d__tooltip om-chart-tooltip'
    element.append(tooltip)
    const position = getComputedStyle(tooltip).position
    tooltip.remove()
    return position
  })).toBe('absolute')
  const canvas = fallback.locator('canvas').first()
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate((zoom) => { document.body.style.zoom = String(zoom) }, scale)
    await canvas.scrollIntoViewIfNeeded()
    await expect(async () => {
      const box = await canvas.boundingBox()
      expect(box).not.toBeNull()
      await page.mouse.move(box!.x + box!.width * .49, box!.y + box!.height * .5)
      await page.mouse.move(box!.x + box!.width * .5, box!.y + box!.height * .5)
      await expect(fallback.locator('.om-chart-tooltip')).toBeVisible({ timeout: 500 })
    }).toPass({ timeout: 5000 })
    await expect(fallback.locator('.om-chart-tooltip__row')).toHaveCount(2)
    await expect(fallback.locator('.om-chart-tooltip__time')).toContainText('OBSERVED')
    expect(await fallback.locator('.om-chart-tooltip').evaluate((element) => getComputedStyle(element).backgroundColor)).toBe('rgb(7, 8, 13)')
  }
  expectCleanHarness(harness)
})
