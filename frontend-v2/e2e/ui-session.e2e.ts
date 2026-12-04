import { expect, test } from '@playwright/test'
import { chainFixture } from './fixtures/market-fixtures'
import { expectCleanHarness, installTerminalNetwork, waitForTerminalReady } from './support/network'

for (const trigger of ['Enter', 'navigation'] as const) {
  test(`Screener commits the final search on ${trigger} and reuses its pending result on return`, async ({ page }) => {
    const harness = await installTerminalNetwork(page)
    const searches: string[] = []
    let finish: () => void = () => undefined
    const pending = new Promise<void>((resolve) => { finish = resolve })
    await page.route('**/api/v1/market-chain*', async (route) => {
      const search = new URL(route.request().url()).searchParams.get('search') ?? ''
      searches.push(search)
      if (search === 'BTC-final') await pending
      const fixture = chainFixture('RAW', 'BTC')
      await route.fulfill({ json: { ...fixture, symbol: 'ALL', records: [{ ...fixture.records[0], instrument: search || 'PREVIOUS' }],
        pagination: { page: 0, page_size: 100, total: 1, catalog_count: 1 } } })
    })
    await page.goto('/?page=options-screener&mode=RAW&ticker=BTC'); await waitForTerminalReady(page)
    await expect(page.locator('.screener-table-edge')).toHaveAttribute('data-ui-ready', 'true')
    await page.locator('.screener-search input').fill('BTC-final')
    if (trigger === 'Enter') await page.locator('.screener-search input').press('Enter')
    await page.getByRole('button', { name: 'OI Explorer', exact: true }).click()
    await expect.poll(() => searches.filter((search) => search === 'BTC-final').length).toBe(1)
    await page.getByRole('button', { name: 'Options Screener', exact: true }).click()
    await expect(page.locator('.screener-search input')).toHaveValue('BTC-final')
    await expect(page.locator('.screener-table-edge')).toHaveAttribute('data-ui-ready', 'false')
    finish()
    await expect(page.locator('.screener-table-edge')).toHaveAttribute('data-ui-ready', 'true')
    await expect(page.locator('.screener-table-edge tbody')).toContainText('BTC-final')
    expect(searches.filter((search) => search === 'BTC-final')).toHaveLength(1)
    expectCleanHarness(harness)
  })
}

test('returns to the saved Screener search, sort, page and scroll without requesting default filters', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const requests: string[] = []
  await page.route('**/api/v1/market-chain*', async (route) => {
    const url = new URL(route.request().url()), fixture = chainFixture('RAW', 'BTC')
    if (url.searchParams.get('view') === 'SCREENER') requests.push(url.search)
    const index = Number(url.searchParams.get('page') ?? 0)
    const records = Array.from({ length: 100 }, (_, offset) => ({ ...fixture.records[0], instrument: `BTC-${index * 100 + offset}-C`, strike: 80_000 + index * 100 + offset }))
    await route.fulfill({ json: { ...fixture, symbol: 'ALL', records, pagination: { page: index, page_size: 100, total: 300, catalog_count: 300 } } })
  })
  await page.goto('/?page=options-screener&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await page.locator('.screener-search input').fill('BTC')
  await expect.poll(() => requests.some((search) => new URLSearchParams(search).get('search') === 'BTC')).toBe(true)
  await page.locator('.screener-pagination').getByRole('button', { name: 'NEXT', exact: true }).click()
  await expect(page.locator('.screener-pagination')).toContainText('PAGE 2 / 3')
  await page.evaluate(() => window.scrollTo(0, 250))
  await page.getByRole('button', { name: 'OI Explorer', exact: true }).click()
  await expect(page.locator('.oi-workbench')).toBeVisible()
  const before = requests.length
  await page.getByRole('button', { name: 'Options Screener', exact: true }).click()
  await expect(page.locator('.screener-search input')).toHaveValue('BTC')
  await expect(page.locator('.screener-pagination')).toContainText('PAGE 2 / 3')
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeCloseTo(250, 0)
  expect(requests.slice(before).every((search) => new URLSearchParams(search).get('search') === 'BTC' && new URLSearchParams(search).get('page') === '1')).toBe(true)
  await page.reload(); await waitForTerminalReady(page)
  await expect(page.locator('.screener-search input')).toHaveValue('')
  await expect(page.locator('.screener-pagination')).toContainText('PAGE 1 / 3')
  expectCleanHarness(harness)
})

test('Flow pause is keyboard accessible, retains exact displayed data over ten live deltas and resumes current data', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=live-flow&mode=RAW&ticker=BTC'); await waitForTerminalReady(page)
  await expect(page.locator('.flow-tape-table tbody tr').first()).toBeVisible()
  const pause = page.getByRole('button', { name: 'Pause display', exact: true })
  await pause.focus(); await pause.press('Space')
  await expect(page.getByRole('button', { name: 'Resume live', exact: true })).toHaveAttribute('aria-pressed', 'true')
  const before = await page.locator('.flow-tape-table tbody').innerText()
  const totals = await page.locator('.flow-tape-status').innerText()
  await expect.poll(() => harness.marketSockets.length).toBeGreaterThan(0)
  for (let index = 0; index < 10; index++) {
    harness.marketSockets.at(-1)!.route.send(JSON.stringify({ type: 'market_delta', delta: [{ event_id: `pause-${index}`, exchange: 'deribit', instrument: `PAUSE-TEST-${index}`, underlying: 'BTC', option_type: 'C', timestamp: new Date(Date.now() + index).toISOString(), size: 1, price_usd: 10, strike: 80_000 }] }))
  }
  await expect.poll(() => page.locator('.flow-tape-table tbody').innerText()).toBe(before)
  await expect(page.locator('.flow-tape-status')).toHaveText(totals, { useInnerText: true })
  await page.getByRole('button', { name: 'Resume live', exact: true }).press('Enter')
  await expect(page.locator('.flow-tape-table tbody')).toContainText('PAUSE-TEST-9')
  await expect(page.getByRole('button', { name: 'Pause display', exact: true })).toHaveAttribute('aria-pressed', 'false')
  expectCleanHarness(harness)
})

for (const [route, table] of [['live-flow', '.flow-tape-table'], ['options-screener', '.screener-table-edge'], ['oi-explorer', '.oi-table-shell'], ['options-chain', '.chain-table-scroll']] as const) {
  test(`${route} keeps its table within the viewport at 100/125/150 percent`, async ({ page }) => {
    const harness = await installTerminalNetwork(page)
    await page.goto(`/?page=${route}&mode=RAW&ticker=BTC`); await waitForTerminalReady(page)
    await expect(page.locator(`${table} tbody tr`).first()).toBeVisible()
    for (const scale of [1, 1.25, 1.5]) {
      await page.evaluate((scale) => { document.documentElement.style.zoom = String(scale) }, scale)
      const state = await page.locator(table).evaluate((element) => ({ overflow: getComputedStyle(element).overflowY, width: element.scrollWidth - element.clientWidth, pageWidth: document.documentElement.scrollWidth - document.documentElement.clientWidth }))
      expect(state.overflow).toBe('visible'); expect(state.width).toBeLessThanOrEqual(1); expect(state.pageWidth).toBeLessThanOrEqual(1)
    }
    expectCleanHarness(harness)
  })
}

test('Exposure matrix pages through every expiry without an internal horizontal scrollbar', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const expiries = Array.from({ length: 24 }, (_, day) => `2026-11-${String(day + 1).padStart(2, '0')}`)
  await page.route('**/api/v1/exposure-table*', route => route.fulfill({ json: {
    symbol: 'BTC', scope: 'RAW', venues: ['deribit'], state: 'LIVE', spot: 80_000,
    cells: expiries.map((expiry, index) => ({ expiry, strike: 80_000, dte: index + 1, value: index + 1, call: index + 1, put: 0, contracts: 1, venues: 'deribit' })),
  } }))
  await page.goto('/?page=exposures&mode=RAW&ticker=BTC'); await waitForTerminalReady(page)
  await expect(page.locator('.exposure-matrix-table tbody tr')).toHaveCount(1)
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate(scale => { document.documentElement.style.zoom = String(scale) }, scale)
    await expect.poll(() => page.locator('.exposure-matrix-viewport').evaluate(e => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1)
  }
  const seen = new Set<string>()
  const later = page.getByRole('button', { name: 'Later expiries', exact: true })
  for (let count = 0; count < 24; count++) {
    for (const label of await page.locator('.exposure-matrix-table thead th:not(:first-child)').allTextContents()) seen.add(label)
    if (await later.isDisabled()) break
    await later.click()
  }
  expect(seen.size).toBe(24)
  await expect(page.locator('.exposure-scroll-footer')).toContainText('/ 24')
  expectCleanHarness(harness)
})
