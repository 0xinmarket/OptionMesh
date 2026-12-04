import { expect, test, type Locator, type Page as PlaywrightPage } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { modules, createModuleReport, hoverCheck } from './support/ui-checks.mjs'
import { chainFixture, e2eSessionId, volatilityIndexFixture } from './fixtures/market-fixtures'
import { expectCleanHarness, installTerminalNetwork, type TerminalHarness, waitForTerminalReady } from './support/network'

function sawApiCall(harness: TerminalHarness, path: string, expected: Record<string, string>) {
  return harness.apiCalls.some((call) => {
    if (call.path !== path) return false
    const params = new URLSearchParams(call.search)
    return Object.entries(expected).every(([key, value]) => params.get(key) === value)
  })
}

async function expectNoDocumentHorizontalOverflow(page: PlaywrightPage) {
  const widths = await page.evaluate(() => ({
    clientWidth: document.documentElement.clientWidth,
    scrollWidth: document.documentElement.scrollWidth,
  }))
  expect(widths.scrollWidth, `document width ${widths.scrollWidth} should fit viewport ${widths.clientWidth}`).toBeLessThanOrEqual(widths.clientWidth + 1)
}

async function expectWithinViewport(locator: Locator) {
  const box = await locator.boundingBox()
  expect(box, 'target should have a visible bounding box').not.toBeNull()
  const viewport = locator.page().viewportSize()
  expect(viewport, 'test page should have an explicit viewport').not.toBeNull()
  expect(box!.x, 'left edge should stay inside the viewport').toBeGreaterThanOrEqual(-1)
  expect(box!.y, 'top edge should stay inside the viewport').toBeGreaterThanOrEqual(-1)
  expect(box!.x + box!.width, 'right edge should stay inside the viewport').toBeLessThanOrEqual(viewport!.width + 1)
  expect(box!.y + box!.height, 'bottom edge should stay inside the viewport').toBeLessThanOrEqual(viewport!.height + 1)
}

async function expectNeutralFlowButton(button: Locator) {
  await expect(button).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
  await expect(button).toHaveCSS('background-image', 'none')
  await expect(button).toHaveCSS('box-shadow', 'none')
}

const modalFocusableSelector = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

async function focusVisibleDialogEndpoint(dialog: Locator, endpoint: 'first' | 'last') {
  await dialog.evaluate((root, { selector, endpoint }) => {
    const focusable = Array.from(root.querySelectorAll<HTMLElement>(selector))
      .filter((element) => !element.hasAttribute('disabled') && element.getAttribute('aria-hidden') !== 'true' && element.getClientRects().length > 0)
    const target = endpoint === 'first' ? focusable[0] : focusable[focusable.length - 1]
    if (!target) throw new Error(`No ${endpoint} visible focusable dialog control found`)
    target.focus()
  }, { selector: modalFocusableSelector, endpoint })
}

async function expectVisibleDialogEndpointFocused(dialog: Locator, endpoint: 'first' | 'last') {
  await expect.poll(() => dialog.evaluate((root, { selector, endpoint }) => {
    const focusable = Array.from(root.querySelectorAll<HTMLElement>(selector))
      .filter((element) => !element.hasAttribute('disabled') && element.getAttribute('aria-hidden') !== 'true' && element.getClientRects().length > 0)
    const target = endpoint === 'first' ? focusable[0] : focusable[focusable.length - 1]
    return Boolean(target && document.activeElement === target)
  }, { selector: modalFocusableSelector, endpoint })).toBe(true)
}

async function focusWithKeyboard(page: PlaywrightPage, target: Locator) {
  await page.evaluate(() => {
    const active = document.activeElement
    if (active instanceof HTMLElement) active.blur()
  })
  for (let index = 0; index < 80; index += 1) {
    await page.keyboard.press('Tab')
    if (await target.evaluate((element) => document.activeElement === element)) return
  }
  await expect(target).toBeFocused()
}

async function expectFluxGradientRules(page: PlaywrightPage) {
  const backgrounds = await page.evaluate(() => {
    const rules = Array.from(document.styleSheets).flatMap((sheet) => {
      try {
        return Array.from(sheet.cssRules)
      } catch {
        return []
      }
    })
    const styleFor = (selector: string) => {
      const rule = rules.find((item): item is CSSStyleRule => item instanceof CSSStyleRule && item.selectorText === selector)
      return rule?.style.background || rule?.style.backgroundImage || ''
    }
    return {
      trace: styleFor('.launch-trace i'),
      progress: styleFor('.launch-progress-track i'),
    }
  })
  for (const value of Object.values(backgrounds)) {
    expect(value).toContain('rgb(58, 37, 117)')
    expect(value).toContain('rgb(17, 17, 132)')
    expect(value).toContain('rgb(10, 46, 134)')
  }
}

async function activeDescendantText(page: PlaywrightPage, selector: string) {
  return page.locator(selector).evaluate((element) => {
    const activeId = element.getAttribute('aria-activedescendant')
    return activeId ? document.getElementById(activeId)?.textContent ?? '' : ''
  })
}

async function expectGexWorkbenchFactState(page: PlaywrightPage) {
  await expect(page.locator('.gex-workbench')).toBeVisible()
  await expect(page.locator('.gex-empty')).toHaveText('No contracts with usable exposure data are available for this selection.')
}

test('boots the terminal shell and authenticates local WebSockets without leaking the session in URLs', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/')
  await waitForTerminalReady(page)

  await expectGexWorkbenchFactState(page)
  await expect(page.getByText('DATA FEED')).toBeVisible()
  await expect(page.locator('.feed-state')).toHaveText('LIVE')
  await expect(page.locator('.market-ticker-btc b')).toHaveText(/^\$\d{1,3}(?:,\d{3})*(?:\.\d+)?$/)

  await expect.poll(() => harness.marketSockets.length, { message: 'market-updates WebSocket connected' }).toBeGreaterThanOrEqual(1)
  await expect.poll(() => harness.candleSockets.length, { message: 'candles WebSocket connected' }).toBeGreaterThanOrEqual(1)

  for (const socket of [...harness.marketSockets, ...harness.candleSockets]) {
    expect(socket.url).not.toContain(e2eSessionId)
    expect(socket.url).not.toContain('session')
    expect(socket.protocols).toEqual(['optionmesh.v1', `optionmesh.session.${e2eSessionId}`])
  }

  const firstMarketSocket = harness.marketSockets[0]
  await firstMarketSocket.route.close({ code: 1000, reason: 'E2E reconnect probe' })
  await expect.poll(() => harness.marketSockets.length, { message: 'market-updates WebSocket reconnected after close' }).toBeGreaterThanOrEqual(2)
  await expect(page.locator('.feed-state')).toHaveText('LIVE')

  expectCleanHarness(harness)
})

test('keeps Academy out of background preloads until the user shows intent', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const academyRequests: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('TrainingModule')) academyRequests.push(request.url())
  })

  await page.goto('/?page=gex&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await page.waitForTimeout(6_500)
  expect(academyRequests).toHaveLength(0)

  await page.getByRole('navigation', { name: 'Terminal navigation' }).getByRole('button', { name: 'Academy' }).focus()
  await expect.poll(() => academyRequests.length, { message: 'Academy preload after keyboard intent' }).toBeGreaterThanOrEqual(1)

  expectCleanHarness(harness)
})

test('navigates representative modules with deterministic local API fixtures', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/')
  await waitForTerminalReady(page)

  const workspace = page.getByRole('navigation', { name: 'Workspace' })

  await workspace.getByRole('button', { name: 'OVERVIEW' }).click()
  await expect(page.getByRole('heading', { name: 'BTC Market Overview' })).toBeVisible()
  await expect(page.getByLabel('BTC market snapshot')).toContainText('ATM IV')

  await workspace.getByRole('button', { name: 'OPTION CHAIN' }).click()
  await expect(page.getByRole('heading', { name: /BTC.*Options Chain/ })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Options chain underlying' })).toContainText('RAW · LIVE')

  await workspace.getByRole('button', { name: 'FLOW' }).click()
  await expect(page.locator('.flow-mode-row nav').getByRole('button', { name: 'LIVE FLOW', exact: true })).toBeVisible()
  await expect(page.getByText('OBSERVED PRINTS')).toBeVisible()
  await expect(page.getByRole('button', { name: /BTC/ }).first()).toBeVisible()

  expect(harness.apiCalls.map((call) => call.path)).toEqual(expect.arrayContaining([
    '/api/v1/bootstrap',
    '/api/v1/chain',
    '/api/v1/candles',
    '/api/v1/live-flow',
  ]))
  expectCleanHarness(harness)
})

test('opens the independent screener while shared chain warmup is still pending', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  let releaseWarmup = () => {}
  const warmup = new Promise<void>((resolve) => { releaseWarmup = resolve })
  await page.route('**/api/v1/chain?**', async (route) => {
    await warmup
    const params = new URL(route.request().url()).searchParams
    await route.fulfill({ json: chainFixture(params.get('symbol') ?? 'BTC', params.get('mode') === 'AGGREGATED' ? 'AGGREGATED' : 'RAW') })
  })
  try {
    await page.goto('/?page=options-screener&ticker=BTC&mode=RAW')
    await expect(page.getByLabel('OptionMesh startup')).toBeHidden({ timeout: 4_000 })
    await expect(page.getByRole('heading', { name: 'Options Screener', exact: true })).toBeVisible()
    expectCleanHarness(harness)
  } finally {
    releaseWarmup()
  }
})

test('keeps navigation and independent OI usable when startup chain warmup stalls', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  let releaseWarmup = () => {}
  const warmup = new Promise<void>((resolve) => { releaseWarmup = resolve })
  await page.route('**/api/v1/chain?**', async (route) => {
    await warmup
    const params = new URL(route.request().url()).searchParams
    await route.fulfill({ json: chainFixture(params.get('symbol') ?? 'BTC', params.get('mode') === 'AGGREGATED' ? 'AGGREGATED' : 'RAW') })
  })
  try {
    await page.goto('/?page=options-chain&ticker=SOL&mode=RAW')
    await expect(page.getByLabel('OptionMesh startup')).toBeHidden({ timeout: 4_000 })
    await page.getByRole('button', { name: 'OI Explorer', exact: true }).click()
    await expect(page.locator('main.oi-workbench')).toBeVisible({ timeout: 4_000 })
    await expect(page.locator('main.oi-workbench tbody tr')).not.toHaveCount(0)
    expectCleanHarness(harness)
  } finally {
    releaseWarmup()
  }
})

test('updates chain values and the shared timestamp together after publication in both modes', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  let revision = 0
  await page.route('**/api/v1/chain?**', async (route) => {
    const params = new URL(route.request().url()).searchParams
    const data = chainFixture(params.get('symbol') ?? 'BTC', params.get('mode') === 'AGGREGATED' ? 'AGGREGATED' : 'RAW')
    await route.fulfill({ json: {
      ...data,
      generation_id: `refresh-${revision}`,
      updated_at: `2026-09-27T01:00:${revision === 0 ? '00' : '30'}Z`,
      records: data.records.map((row) => ({ ...row, underlying_price: revision === 0 ? 85000 : 85123 })),
    } })
  })
  await page.goto('/?page=options-chain&ticker=BTC&mode=RAW')
  await waitForTerminalReady(page)
  const heading = page.locator('.chain-heading-tools')
  await expect(heading).toContainText('$85,000')
  const previous = await page.locator('.context-row').textContent()
  revision = 1
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('optionmesh:market-update', { detail: { type: 'market_snapshot', source: 'read_model', view: 'chain' } })))
  await expect(heading).toContainText('$85,123')
  await expect(page.locator('.context-row')).not.toHaveText(previous ?? '')
  await expect(page.locator('.context-row')).toContainText(':00:30')
  await page.getByRole('button', { name: 'AGG', exact: true }).click()
  await expect(heading).toContainText('$85,123')
  await expect(page.locator('.context-row')).toContainText('AGGREGATED')
  await expect(page.locator('.context-row')).toContainText(':00:30')
  expectCleanHarness(harness)
})

test('volatility index retains its chart during refresh and shows sparse observations in both modes', async ({ page }, testInfo) => {
  test.setTimeout(120_000)
  const harness = await installTerminalNetwork(page)
  let revision = 0
  await page.route('**/api/v1/volatility-index?**', async (route) => {
    const params = new URL(route.request().url()).searchParams
    const data = volatilityIndexFixture('BTC', params.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED')
    data.timestamp = new Date().toISOString()
    data.quality.state = 'LIMITED_COVERAGE'
    data.selected_venues = ['deribit', 'aevo']
    data.current.vi = 61 + revision
    const point = data.history[0]
    data.history = [90, 85, 5, 0].map((minutes, index) => ({ ...point, timestamp: new Date(Date.now() - minutes * 60_000).toISOString(), vi: 60 + index + revision }))
    const vi = data.history.map((row) => ({ timestamp: row.timestamp!, value: row.vi!, resolution_seconds: 300, source: 'RECORDED INDEX', sampling: 'observed' }))
    const rv = Array.from({ length: 288 }, (_, index) => ({ timestamp: new Date(Date.now() - (287 - index) * 300_000).toISOString(), value: 35 + Math.sin(index / 20), resolution_seconds: 300, source: 'BYBIT', sampling: '5m' }))
    const rvDaily = Array.from({ length: 90 }, (_, index) => ({ timestamp: new Date(Date.now() - (89 - index) * 86_400_000).toISOString(), value: 36 + Math.sin(index / 10), resolution_seconds: 86400, source: 'BYBIT', sampling: '1d' }))
    const series = { vi, rv, rv_daily: rvDaily, drift: vi.map((row) => ({ ...row, value: row.value - 35, sampling: '5m' })), drift_daily: vi.map((row) => ({ ...row, value: row.value - 36, sampling: '1d' })) }
    data.historical = { series, coverage: Object.fromEntries(Object.entries(series).map(([key, rows]) => [key, { rows: rows.length, from: rows[0].timestamp, to: rows.at(-1)!.timestamp }])), replay_state: 'SCANNED', price_rows: 34561, price_rows_required: 34561 }
    await route.fulfill({ json: data })
  })
  await page.goto('/?page=volatility-index&ticker=BTC&mode=RAW')
  await waitForTerminalReady(page)
  await expect(page.locator('.vi-value-row strong')).toHaveText('61.00')
  await expect(page.locator('.vi-state')).toHaveText('LIVE')
  await expect(page.locator('.vi-coverage header')).toContainText('LIMITED COVERAGE')
  await expect(page.locator('.vi-reference')).toHaveCount(0)
  await expect(page.locator('.vi-history-chart .highcharts-legend')).not.toContainText('DVOL')
  await expect(page.getByRole('button', { name: '1D', exact: true })).toHaveClass('is-active')
  const chart = await page.locator('.vi-history-chart .highcharts-container').elementHandle()
  await expect(page.locator('.vi-history-chart .highcharts-markers .highcharts-point').first()).toBeVisible()
  const axisLabels = page.locator('.vi-history-chart .highcharts-yaxis-labels').first()
  const beforeScroll = await axisLabels.textContent()
  await page.locator('.vi-history-chart .highcharts-plot-background').dispatchEvent('wheel', { deltaY: 240, clientX: 500, clientY: 500 })
  await expect(axisLabels).toHaveText(beforeScroll ?? '')
  revision = 1
  await page.locator('.vi-market-ribbon').getByRole('button', { name: 'REFRESH', exact: true }).click()
  await expect(page.locator('.vi-value-row strong')).toHaveText('62.00')
  expect(await chart!.evaluate((element) => element.isConnected)).toBe(true)
  for (let cycle = 0; cycle < 10; cycle++) {
    revision += 1
    const published = Date.now()
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('optionmesh:market-update', { detail: { type: 'market_snapshot', source: 'read_model', view: 'volatility-index', symbol: 'BTC', state: 'LIVE', published_at: new Date().toISOString() } })))
    await expect(page.locator('.vi-value-row strong')).toHaveText(`${61 + revision}.00`, { timeout: 15_000 })
    expect(Date.now() - published).toBeLessThan(15_000)
    expect(await chart!.evaluate((element) => element.isConnected)).toBe(true)
  }
  for (const range of ['7D', '30D', '90D', 'ALL', '1D']) {
    await page.getByRole('button', { name: range, exact: true }).click()
    await expect(page.locator('.vi-history-resolution').first()).toContainText('five-minute')
  }
  await page.getByRole('button', { name: 'RV SAMPLING', exact: true }).click()
  await page.getByRole('option', { name: 'Daily closes · explicit fallback', exact: true }).click()
  await expect(page.locator('.vi-history-resolution').first()).toContainText('daily closing')
  await page.getByRole('button', { name: 'RV SAMPLING', exact: true }).click()
  await page.getByRole('option', { name: 'Five-minute closes', exact: true }).click()
  for (const zoom of [1, 1.25, 1.5]) {
    await page.evaluate((value) => { document.body.style.zoom = String(value) }, zoom)
    await expectNoDocumentHorizontalOverflow(page)
    await expect.poll(async () => {
      const panel = await page.locator('.vi-history-panel').boundingBox()
      const svg = await page.locator('.vi-history-chart .highcharts-root').boundingBox()
      return Boolean(panel && svg && svg.x + svg.width <= panel.x + panel.width + 2)
    }).toBe(true)
    await page.screenshot({ path: testInfo.outputPath(`volatility-index-${zoom}.png`), fullPage: true })
  }
  await page.evaluate(() => { document.body.style.zoom = '1' })
  await page.getByRole('button', { name: 'AGG', exact: true }).click()
  await expect(page.locator('.vi-value-row strong')).toHaveText(`${61 + revision}.00`)
  await expect(page.locator('.vi-state')).toHaveText('LIVE')
  await expect(page.locator('.vi-reference')).toHaveCount(0)
  expectCleanHarness(harness)
})

test('volatility first marker hover works with no realized-volatility observations', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const end = Math.floor(Date.now() / 300000) * 300000
  await page.route('**/api/v1/volatility-index?**', async (route) => {
    const data = volatilityIndexFixture('BTC', 'RAW')
    data.index_name = 'VIB30'
    data.historical = { series: { vi: [{ timestamp: new Date(end - 3600000).toISOString(), value: 41, resolution_seconds: 300, source: 'RECORDED', sampling: '5m' }], rv: [], drift: [], rv_daily: [], drift_daily: [] }, coverage: {}, replay_state: 'READY', price_rows: 0, price_rows_required: 34561 }
    await route.fulfill({ json: data })
  })
  for (const zoom of [1, 1.25, 1.5]) {
    await page.goto('/?page=volatility-index&ticker=BTC&mode=RAW')
    await waitForTerminalReady(page)
    await page.evaluate((value) => { document.body.style.zoom = String(value) }, zoom)
    const chart = page.locator('.vi-history-chart')
    await chart.scrollIntoViewIfNeeded()
    await chart.locator('.highcharts-markers.highcharts-series-0 .highcharts-point').hover()
    const tooltip = chart.locator('.om-chart-tooltip')
    await expect(tooltip).toBeVisible()
    const values = tooltip.locator('.om-chart-tooltip__row b')
    await expect(values).toHaveText(['41.00', '—', '—'])
    await page.getByRole('button', { name: '7D', exact: true }).hover()
    await expect(tooltip).toBeHidden()
  }
  expectCleanHarness(harness)
})

test('volatility shared hover points to all co-timestamped curves from anywhere in either pane', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const end = Math.floor(Date.now() / 300000) * 300000
  const point = (time: number, value: number) => ({ timestamp: new Date(time).toISOString(), value, resolution_seconds: 300, source: 'RECORDED', sampling: '5m' })
  await page.route('**/api/v1/volatility-index?**', async (route) => {
    const data = volatilityIndexFixture('BTC', 'RAW')
    data.index_name = 'VIB30'
    data.timestamp = new Date(end).toISOString()
    const vi = [point(end - 12 * 3600000, 45), point(end - 6 * 3600000, 31)]
    data.historical = { series: { vi, rv: Array.from({ length: 288 }, (_, i) => point(end - (287 - i) * 300000, 35)), drift: vi.map((p, i) => ({ ...p, value: i ? -4 : 10 })), rv_daily: [], drift_daily: [] }, coverage: {}, replay_state: 'READY', price_rows: 34561, price_rows_required: 34561 }
    await route.fulfill({ json: data })
  })
  await page.goto('/?page=volatility-index&ticker=BTC&mode=RAW')
  await waitForTerminalReady(page)
  const chart = page.locator('.vi-history-chart')
  await chart.scrollIntoViewIfNeeded()
  const value = (name: string) => chart.locator('.om-chart-tooltip__row').filter({ has: page.locator('span', { hasText: new RegExp(`^${name}$`) }) }).locator('b')
  const plot = await chart.boundingBox()
  if (!plot) throw new Error('Missing history chart')
  for (const index of [0, 1]) {
    const marker = await chart.locator('.highcharts-markers.highcharts-series-0 .highcharts-point').nth(index).boundingBox()
    if (!marker) throw new Error('Missing VIB marker')
    // Do not hit any curve: the time column must work in both panes.
    for (const height of [.1, .6, .87]) {
      await page.mouse.move(marker.x + marker.width / 2 + 1, plot.y + plot.height * height)
      await page.mouse.move(marker.x + marker.width / 2, plot.y + plot.height * height)
      await expect(value('VIB30')).toHaveText(index ? '31.00' : '45.00')
      await expect(value('RV30')).toHaveText('35.00')
      await expect(value('Drift')).toHaveText(index ? '-4.00 pts' : '+10.00 pts')
      await expect(chart.locator('.highcharts-point-hover')).toHaveCount(2)
      // RV uses a shared hover graphic, not permanent markers.
      await expect(chart.locator('.highcharts-markers.highcharts-series-1 .highcharts-point')).toBeVisible()
    }
  }
  const rvTrack = await chart.locator('.highcharts-series-1 .highcharts-tracker-line').boundingBox()
  if (!rvTrack) throw new Error('Missing RV tracker')
  await page.mouse.move(rvTrack.x + rvTrack.width / 4, rvTrack.y + rvTrack.height / 2)
  await expect(value('RV30')).toHaveText('35.00')
  await expect(value('VIB30')).toHaveText('—')
  await expect(value('Drift')).toHaveText('—') // No value borrowed from another instant.
  await expect(chart.locator('.highcharts-point-hover')).toHaveCount(0)
  await expect(chart.locator('.highcharts-markers.highcharts-series-1 .highcharts-point')).toBeVisible()
  await page.getByRole('button', { name: '7D', exact: true }).hover()
  await expect(chart.locator('.highcharts-point-hover')).toHaveCount(0)
  await expect(chart.locator('.highcharts-markers.highcharts-series-1 .highcharts-point')).toBeHidden()
  expectCleanHarness(harness)
})

test('volatility archive scope stays separate, respects RAW OKX and is accessible at display scales', async ({ page }, testInfo) => {
  test.setTimeout(90_000)
  const harness = await installTerminalNetwork(page)
  const calls: URLSearchParams[] = []
  await page.route('**/api/v1/volatility-index?**', async (route) => {
    const params = new URL(route.request().url()).searchParams
    calls.push(params)
    const data = volatilityIndexFixture('BTC', params.get('mode') === 'RAW' ? 'RAW' : 'AGGREGATED')
    data.timestamp = new Date().toISOString()
    data.current.vi = 61
    const scope = params.get('history_scope') === 'okx_reconstructed' ? 'okx_reconstructed' : 'recorded'
    const excluded = params.get('mode') === 'RAW' && !params.getAll('venues').includes('okx')
    const stamp = (hours: number) => new Date(Date.now() - hours * 3600000).toISOString()
    const vi = excluded ? [] : [96, 95, 94, 90, 89, 88, 72].map((hours) => ({ timestamp: stamp(hours), value: 40, resolution_seconds: 3600, source: 'OKX RECONSTRUCTED', sampling: 'hourly' }))
    const series = { vi, rv: vi.map((p) => ({ ...p, value: 35, sampling: '5m' })), drift: vi.map((p) => ({ ...p, value: 5 })), rv_daily: [], drift_daily: [] }
    await route.fulfill({ json: { ...data, history_scope: scope, historical: scope === 'recorded' ? undefined : { scope, series, coverage: {}, replay_state: 'COMPLETE', price_rows: 20000, price_rows_required: 34561, limitation: excluded ? 'Select OKX among the RAW sources to view its reconstructed history.' : 'Archives normally arrive three days later.', progress: { processed_days: 1, requested_days: 30, bytes_transferred: 400000000, vi_points: 24, drift_points: 24 } } } })
  })
  await page.goto('/?page=volatility-index&ticker=BTC&mode=RAW')
  await waitForTerminalReady(page)
  const history = page.getByLabel('HISTORY', { exact: true })
  await history.focus()
  await history.press('End')
  await page.getByRole('option', { name: 'Reconstructed OKX history', exact: true }).press('Enter')
  await expect(history).toHaveText('Reconstructed OKX history')
  await expect(page.getByRole('button', { name: 'RV SAMPLING', exact: true })).toBeDisabled()
  await expect(page.locator('.vi-value-row strong')).toHaveText('40.00')
  await expect(page.locator('.vi-state')).toHaveText('CURRENT MARKET · LIVE')
  await expect(page.locator('.vi-history-empty')).toBeVisible() // 1D cannot hide the J+3 gap
  await page.getByRole('button', { name: '7D', exact: true }).click()
  await expect(page.locator('.vi-history-chart')).toBeVisible()
  await expect(page.locator('.vi-metrics')).toContainText('+5.00 PTS')
  for (const zoom of [1, 1.25, 1.5]) {
    await page.evaluate((value) => { document.body.style.zoom = String(value) }, zoom)
    await expectNoDocumentHorizontalOverflow(page)
    await expect.poll(async () => {
      const panel = await page.locator('.vi-history-panel').boundingBox()
      const svg = await page.locator('.vi-history-chart .highcharts-root').boundingBox()
      return Boolean(panel && svg && svg.x + svg.width <= panel.x + panel.width + 2)
    }).toBe(true)
    await page.screenshot({ path: testInfo.outputPath(`vi-archive-${zoom}.png`), fullPage: true })
  }
  await page.evaluate(() => { document.body.style.zoom = '1' })
  await page.getByRole('group', { name: 'RAW sources', exact: true }).getByRole('button', { name: 'OKX', exact: true }).click()
  await expect(page.locator('.vi-value-row strong')).toHaveText('—')
  await expect(page.getByText('Select OKX among the RAW sources to view its reconstructed history.')).toBeVisible()
  await page.getByRole('button', { name: 'AGG', exact: true }).click()
  await expect(page.locator('.vi-value-row strong')).toHaveText('40.00')
  expect(calls.at(-1)!.getAll('venues')).toEqual([])
  await history.click()
  await page.getByRole('option', { name: 'Multivenue observations', exact: true }).click()
  await expect(page.getByRole('button', { name: 'RV SAMPLING', exact: true })).toBeEnabled()
  await expect(page.locator('.vi-value-row strong')).toHaveText('61.00')
  expectCleanHarness(harness)
})

test('volatility archive imported observations render at display scales', async ({ page }, testInfo) => {
  test.skip(!process.env.OPTIONMESH_VI_HISTORY_FIXTURE, 'Explicit local imported-data validation only')
  const imported = JSON.parse(readFileSync(process.env.OPTIONMESH_VI_HISTORY_FIXTURE!, 'utf8'))
  const harness = await installTerminalNetwork(page)
  await page.route('**/api/v1/volatility-index?**', (route) =>
    new URL(route.request().url()).searchParams.get('history_scope') === 'okx_reconstructed'
      ? route.fulfill({ json: imported }) : route.fallback())
  await page.goto('/?page=volatility-index&ticker=BTC&mode=RAW')
  await waitForTerminalReady(page)
  await page.getByRole('button', { name: 'HISTORY', exact: true }).click()
  await page.getByRole('option', { name: 'Reconstructed OKX history', exact: true }).click()
  await page.getByRole('button', { name: '30D', exact: true }).click()
  await expect(page.locator('.vi-value-row strong')).not.toHaveText('—')
  await expect(page.locator('.vi-history-chart')).toBeVisible()
  for (const zoom of [1, 1.25, 1.5]) {
    await page.evaluate((value) => { document.body.style.zoom = String(value) }, zoom)
    await expectNoDocumentHorizontalOverflow(page)
    await expect.poll(async () => {
      const panel = await page.locator('.vi-history-panel').boundingBox()
      const svg = await page.locator('.vi-history-chart .highcharts-root').boundingBox()
      return Boolean(panel && svg && svg.x + svg.width <= panel.x + panel.width + 2)
    }).toBe(true)
    await page.screenshot({ path: testInfo.outputPath(`vi-imported-${zoom}.png`), fullPage: true })
  }
  expectCleanHarness(harness)
})

test('renders every terminal module without regression, document overflow, or sidebar x-scroll', async ({ page }) => {
  test.setTimeout(120_000)
  const harness = await installTerminalNetwork(page)
  const modules = [
    ['live-flow', '.flow-tape'],
    ['options-screener', '.screener-page'],
    ['oi-explorer', '.oi-workbench'],
    ['flow-alerts', '.flow-alerts-page'],
    ['interval-flow', '.interval-flow-page'],
    ['odte-flow', '.zero-dte-page'],
    ['contract-lookup', '.contract-lookup-page'],
    ['market-tide', '.market-tide-page'],
    ['overview', '.overview-page'],
    ['options-chain', '.chain-workbench'],
    ['gex', '.gex-workbench'],
    ['periscope', '.periscope-page'],
    ['exposures', '.exposure-table-page'],
    ['delta-flow', '.delta-flow-page'],
    ['charting', '.charting-tool-page'],
    ['volatility-index', '.vi-page'],
    ['volatility', '.vol-page'],
    ['training', '.training-page'],
  ] as const

  for (const [route, selector] of modules) {
    await page.goto('/?page=' + route + '&mode=RAW&ticker=BTC')
    await waitForTerminalReady(page)
    await expect(page.locator(selector).first(), route + ' root').toBeVisible({ timeout: 15_000 })
    await expect(page.locator('.module-failure'), route + ' error boundary').toHaveCount(0)
    if (route === 'oi-explorer') {
      await expect(page.locator('.oi-foot')).toContainText('CONTRACTS WITH FRESH OI')
      await expect(page.locator('.oi-foot')).not.toContainText('TOTAL OBSERVED OI')
    }
    if (route === 'flow-alerts') {
      await expect(page.getByRole('columnheader', { name: 'SIGNAL', exact: true })).toHaveCount(0)
      await expect(page.locator('.alerts-table thead th')).toHaveCount(21)
    }
    await expectNoDocumentHorizontalOverflow(page)
    const navOverflow = await page.locator('.primary-nav').evaluate((element) => element.scrollWidth - element.clientWidth)
    expect(navOverflow, route + ' sidebar horizontal overflow').toBeLessThanOrEqual(1)
  }

  expectCleanHarness(harness)
})

test('OI RAW source pills toggle the requested market-data scope', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=oi-explorer&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const deribit = page.locator('.oi-toolbar .gex-venue-pills button').filter({ hasText: 'DERIBIT' })
  const okx = page.locator('.oi-toolbar .gex-venue-pills button').filter({ hasText: 'OKX' })
  await expect(deribit).toHaveAttribute('aria-pressed', 'true')
  await expect(okx).toHaveAttribute('aria-pressed', 'true')

  await okx.click()
  await expect(okx).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => harness.apiCalls.some((call) => call.path === '/api/v1/market-chain' && new URLSearchParams(call.search).getAll('venues').join() === 'deribit' && new URLSearchParams(call.search).get('view') === 'OI')).toBe(true)
  await deribit.click()
  await expect(deribit).toHaveAttribute('aria-pressed', 'true')

  const beforeRestore = harness.apiCalls.length
  await okx.click()
  await expect(okx).toHaveAttribute('aria-pressed', 'true')
  await expect.poll(() => harness.apiCalls.slice(beforeRestore).some((call) => call.path === '/api/v1/market-chain' && !new URLSearchParams(call.search).has('venues') && new URLSearchParams(call.search).get('view') === 'OI')).toBe(true)
  expectCleanHarness(harness)
})

for (const visitMarketTide of [false, true]) {
test(`Delta Flow loads branded tooltip styles ${visitMarketTide ? 'after Market Tide' : 'on a direct cold navigation'}`, async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=delta-flow&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  if (visitMarketTide) {
    await page.locator('.primary-nav').getByRole('button', { name: 'Market Tide', exact: true }).click()
    await page.locator('.market-tide-page').waitFor()
    await page.locator('.market-tide-page').evaluate((owner) => {
      const probe = document.createElement('div')
      probe.className = 'om-chart-tooltip'
      owner.append(probe)
    })
    await expect(page.locator('.market-tide-page .om-chart-tooltip').last()).toHaveCSS('background-color', 'rgba(4, 5, 10, 0.96)')
    await page.locator('.market-tide-page .om-chart-tooltip').last().evaluate((element) => element.remove())
    await page.locator('.primary-nav').getByRole('button', { name: 'Delta Flow', exact: true }).click()
  }
  // CSS availability is independent of point geometry and market coverage.
  // The actual Electron hover is checked separately on native observations.
  await page.locator('.delta-flow-chart').evaluate((chart) => {
    const probe = document.createElement('div')
    probe.className = 'om-chart-tooltip'
    probe.innerHTML = '<span class="om-chart-tooltip__row"><i class="call"></i><span>Style probe</span><b>—</b></span><span class="om-chart-tooltip__row"><span>Sources</span><b>BINANCE · BYBIT · DELTA</b></span>'
    chart.prepend(probe)
  })
  const tooltip = page.locator('.om-chart-tooltip').first()
  await expect(tooltip).toBeVisible()
  await expect(tooltip).toHaveCSS('background-color', 'rgb(7, 8, 13)')
  await expect(tooltip.locator('.om-chart-tooltip__row').first()).toHaveCSS('display', 'grid')
  const metadata = await tooltip.locator('.om-chart-tooltip__row').last().evaluate((row) => {
    const label = document.createRange()
    label.selectNodeContents(row.querySelector('span')!)
    return { labelRight: label.getBoundingClientRect().right, valueLeft: row.querySelector('b')!.getBoundingClientRect().left }
  })
  expect(metadata.labelRight).toBeLessThanOrEqual(metadata.valueLeft)
  await tooltip.evaluate((element) => element.remove())
  expectCleanHarness(harness)
})
}

test('Delta Flow keeps venue filters in RAW and removes them in AGGREGATED', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=delta-flow&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const sourceBar = page.locator('.delta-flow-source-bar')
  const okx = sourceBar.getByRole('button', { name: 'OKX', exact: true })
  await expect(okx).toHaveAttribute('aria-pressed', 'true')

  await okx.click()
  await expect(okx).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => harness.apiCalls.some((call) => call.path === '/api/v1/delta-flow' && new URLSearchParams(call.search).get('mode') === 'RAW' && new URLSearchParams(call.search).getAll('venues').join() === 'deribit')).toBe(true)

  await page.getByRole('button', { name: 'AGG', exact: true }).click()
  await expect(sourceBar).toHaveCount(0)
  await expect.poll(() => harness.apiCalls.some((call) => call.path === '/api/v1/delta-flow' && new URLSearchParams(call.search).get('mode') === 'AGGREGATED' && !new URLSearchParams(call.search).has('venues'))).toBe(true)
  expectCleanHarness(harness)
})

test('loads the Three.js volatility surface only when the user approaches it', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const surfaceRequests: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('VolatilitySurface3D')) surfaceRequests.push(request.url())
  })

  await page.goto('/?page=volatility&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await expect(page.getByText('Volatility surface will load when it approaches the viewport.')).toBeVisible()
  expect(surfaceRequests).toHaveLength(0)

  await page.getByRole('button', { name: 'SURFACE', exact: true }).click()
  await expect(page.locator('#vol-surface .vol-surface-3d, #vol-surface .vol-surface-fallback').first()).toBeVisible({ timeout: 15_000 })
  expect(surfaceRequests.length).toBeGreaterThanOrEqual(1)
  await expect(page.locator('#vol-surface canvas').first()).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Module unavailable', exact: true })).toHaveCount(0)

  expectCleanHarness(harness)
})

test('restores collapsed-sidebar and 0DTE hover tooltips without horizontal scroll', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=odte-flow&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)

  await page.locator('.sidebar-toggle').click()
  await expect(page.locator('.sidebar')).toHaveClass(/is-collapsed/)
  const navOverflow = await page.locator('.primary-nav').evaluate((element) => element.scrollWidth - element.clientWidth)
  expect(navOverflow).toBeLessThanOrEqual(1)
  await page.getByRole('navigation', { name: 'Terminal navigation' }).getByRole('button', { name: 'Flow Alerts' }).hover()
  await expect(page.locator('.sidebar-floating-tooltip')).toHaveText('Flow Alerts')

  const chart = page.locator('.zero-highchart').first()
  await expect(chart).toBeVisible()
  await chart.scrollIntoViewIfNeeded()
  const module = modules.find(module => module.id === 'odte-flow')!
  const report = createModuleReport(module, 'firefox')
  const hover = await hoverCheck(page, module, report, expect)
  expect(hover.status, hover.error).toBe('PASS')

  await page.goto('/?page=flow-alerts&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const neutralLabel = page.locator('.alerts-balance.is-neutral em').first()
  if (await neutralLabel.count()) await expect(neutralLabel).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')

  expectCleanHarness(harness)
})

test('hydrates page mode and ticker from the URL, propagates them to API calls, then preserves history navigation', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=volatility-index&mode=AGGREGATED&ticker=ETH')
  await waitForTerminalReady(page)

  await expect(page.getByRole('heading', { name: 'Volatility Index' })).toBeVisible()
  await expect(page.getByText('ETH OPTIONS')).toBeVisible()
  await expect(page.locator('.context-row')).toContainText('ETH')
  await expect(page.locator('.context-row')).toContainText('AGGREGATED')
  expect(new URL(page.url()).searchParams.get('page')).toBe('volatility-index')
  expect(new URL(page.url()).searchParams.get('mode')).toBe('AGGREGATED')
  expect(new URL(page.url()).searchParams.get('ticker')).toBe('ETH')
  await expect.poll(() => sawApiCall(harness, '/api/v1/volatility-index', { symbol: 'ETH', mode: 'AGGREGATED' })).toBe(true)

  await page.getByRole('button', { name: 'RAW' }).click()
  await expect(page.locator('.context-row')).toContainText('RAW')
  expect(new URL(page.url()).searchParams.get('mode')).toBe('RAW')
  await expect.poll(() => sawApiCall(harness, '/api/v1/volatility-index', { symbol: 'ETH', mode: 'RAW' })).toBe(true)

  await page.locator('.vi-controls').getByRole('button', { name: 'ETH' }).click()
  await page.getByRole('option', { name: /SOL/ }).click()
  await expect(page.getByText('SOL OPTIONS')).toBeVisible()
  expect(new URL(page.url()).searchParams.get('ticker')).toBe('SOL')
  await expect.poll(() => sawApiCall(harness, '/api/v1/volatility-index', { symbol: 'SOL', mode: 'RAW' })).toBe(true)

  await page.goBack()
  await expect(page.getByText('ETH OPTIONS')).toBeVisible()
  expect(new URL(page.url()).searchParams.get('ticker')).toBe('ETH')
  expect(new URL(page.url()).searchParams.get('mode')).toBe('RAW')

  await page.goBack()
  await expect(page.locator('.context-row')).toContainText('AGGREGATED')
  expect(new URL(page.url()).searchParams.get('mode')).toBe('AGGREGATED')

  await page.goForward()
  await expect(page.locator('.context-row')).toContainText('RAW')
  expect(new URL(page.url()).searchParams.get('mode')).toBe('RAW')

  await page.getByRole('button', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'ETH Market Overview', exact: true })).toBeVisible()
  await expect(page.locator('.context-row')).toContainText('ETH MARKET OVERVIEW')

  expectCleanHarness(harness)
})

test('opens both optional formations and keeps progress and notes locally', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=training&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)

  await expect(page.getByRole('heading', { name: 'Academy' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Understand OptionMesh' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Understand Options' })).toBeVisible()
  await expect(page.locator('.training-total-progress b')).toHaveText('0 / 122 LESSONS')
  await expect(page.getByText('without trading strategies')).toBeVisible()
  expect(new URL(page.url()).searchParams.get('page')).toBe('training')

  await page.getByRole('button', { name: 'Foundations' }).click()
  await expect(page.getByRole('heading', { name: 'What exactly is an option?' })).toBeVisible()
  const lessonMetadata = page.locator('.training-lesson-header dl > div').nth(1)
  await expect(lessonMetadata.locator('dt')).toHaveText('LESSON')
  await expect(lessonMetadata.locator('dd')).toHaveText('1.1')
  await page.locator('.training-syllabus').getByRole('button', { name: '1.2 12m', exact: true }).click()
  await expect(lessonMetadata.locator('dd')).toHaveText('1.2')
  await page.locator('.training-syllabus').getByRole('button', { name: '1.3 11m', exact: true }).click()
  await expect(lessonMetadata.locator('dd')).toHaveText('1.3')
  await page.getByRole('main').getByRole('button', { name: 'Academy', exact: true }).click()

  await page.getByRole('button', { name: 'Quick start' }).click()
  await expect(page.getByRole('heading', { name: 'What is OptionMesh for?' })).toBeVisible()

  await page.getByRole('button', { name: 'My notes' }).click()
  const notes = page.getByRole('textbox', { name: /Notes for Lesson 1\.1/ })
  await notes.fill('Review the difference between observed data and interpretation.')
  await expect(page.locator('.training-note-state')).toHaveText('SAVED ON THIS DEVICE')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: 'My notes' })).toBeFocused()
  await page.getByRole('button', { name: 'Mark as completed' }).click()
  await expect(page.getByRole('button', { name: 'Lesson completed' })).toBeVisible()

  await page.reload()
  await waitForTerminalReady(page)
  await expect(page.getByRole('heading', { name: 'Academy' })).toBeVisible()
  await page.locator('.training-resume-line').click()
  await expect(page.getByRole('button', { name: 'Lesson completed' })).toBeVisible()
  await page.getByRole('button', { name: 'My notes' }).click()
  await expect(page.getByRole('textbox', { name: /Notes for Lesson 1\.1/ })).toHaveValue('Review the difference between observed data and interpretation.')

  expectCleanHarness(harness)
})

test('keeps both formations usable when the local market-data API is unavailable', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    await route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Intentional E2E market-data outage' }),
    })
  })

  await page.goto('/?page=training&mode=AGGREGATED&ticker=BTC')

  await expect(page.getByRole('heading', { name: 'Academy' })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('heading', { name: 'Understand OptionMesh' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Understand Options' })).toBeVisible()
  await expect(page.locator('.context-row')).toContainText('LOCAL STATIC CONTENT')
  await expect(page.locator('.context-row')).toContainText('CONTENT V1.0')
  await expect(page.getByLabel('Market data mode')).toHaveCount(0)

  await page.getByRole('button', { name: 'Foundations' }).click()
  await expect(page.getByRole('heading', { name: 'What exactly is an option?' })).toBeVisible()
  await expect(page.locator('.katex-error')).toHaveCount(0)
})

test('serves printable training revision sheets from the syllabus and end-of-chapter reader', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=training&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)

  await page.locator('.training-course-optionmesh').getByRole('button', { name: 'View syllabus' }).click()
  const programPdf = page.getByLabel('Download Chapter 1 revision sheet as PDF').first()
  const programMarkdown = page.getByLabel('Download Chapter 1 revision sheet as Markdown').first()
  await expect(programPdf).toHaveAttribute('href', '/training/revision-sheets/optionmesh-revision-optionmesh-chapter-01.pdf')
  await expect(programPdf).toHaveAttribute('download', 'optionmesh-revision-optionmesh-chapter-01.pdf')
  await expect(programMarkdown).toHaveAttribute('href', '/training/revision-sheets/optionmesh-revision-optionmesh-chapter-01.md')
  await expect(programMarkdown).toHaveAttribute('download', 'optionmesh-revision-optionmesh-chapter-01.md')

  const pdfResponse = await page.request.get('/training/revision-sheets/optionmesh-revision-optionmesh-chapter-01.pdf')
  expect(pdfResponse.ok()).toBe(true)
  expect((await pdfResponse.body()).subarray(0, 5).toString('utf8')).toBe('%PDF-')
  const markdownResponse = await page.request.get('/training/revision-sheets/optionmesh-revision-optionmesh-chapter-01.md')
  expect(markdownResponse.ok()).toBe(true)
  expect(await markdownResponse.text()).toContain('# Understand OptionMesh - Chapter 1:')

  await page.getByRole('button', { name: /^1\.3\b/ }).click()
  await expect(page.getByRole('heading', { name: 'Chapter revision sheet' })).toBeVisible()
  await expect(page.locator('.training-revision-panel').getByLabel('Download Chapter 1 revision sheet as PDF')).toHaveAttribute('download', 'optionmesh-revision-optionmesh-chapter-01.pdf')

  expectCleanHarness(harness)
})

test('renders deterministic course figures and semantically complete mathematics', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=training&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await page.getByRole('button', { name: 'Foundations' }).click()

  await expect(page.getByText('Right, not obligation', { exact: true })).toBeVisible()
  await expect(page.getByText('Corresponding obligation', { exact: true })).toBeVisible()
  await expect(page.locator('.training-concept-canvas img')).toHaveCount(0)
  await expect(page.locator('.training-concept-canvas svg text')).toHaveCount(0)

  await page.getByText('Black–Scholes–Merton and implied volatility', { exact: true }).click()
  await page.getByText('7.2', { exact: true }).click()
  const equation = page.locator('.katex-display').first()
  await equation.scrollIntoViewIfNeeded()
  await expect(equation.locator('.katex-mathml')).toBeAttached()
  expect(await equation.locator('.msupsub').count()).toBeGreaterThan(0)
  await expect(page.locator('.katex-error')).toHaveCount(0)

  expectCleanHarness(harness)
})

test('offers printable PDF and editable Markdown revision sheets for every training chapter', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=training&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await page.locator('.training-course-options').getByRole('button', { name: 'View syllabus' }).click()

  const firstPart = page.locator('.training-program-register > section').first()
  const pdfLink = firstPart.getByRole('link', { name: 'Download Chapter 1 revision sheet as PDF' })
  const markdownLink = firstPart.getByRole('link', { name: 'Download Chapter 1 revision sheet as Markdown' })
  await expect(pdfLink).toHaveAttribute('download', 'optionmesh-revision-options-chapter-01.pdf')
  await expect(markdownLink).toHaveAttribute('download', 'optionmesh-revision-options-chapter-01.md')

  const pdfResponse = await page.request.get(await pdfLink.getAttribute('href') ?? '')
  expect(pdfResponse.ok()).toBe(true)
  expect((await pdfResponse.body()).subarray(0, 5).toString()).toBe('%PDF-')
  const markdownResponse = await page.request.get(await markdownLink.getAttribute('href') ?? '')
  expect(markdownResponse.ok()).toBe(true)
  expect(await markdownResponse.text()).toContain('# Understand Options - Chapter 1:')

  await firstPart.locator(':scope > div > button').last().click()
  await expect(page.getByRole('heading', { name: 'Chapter revision sheet' })).toBeVisible()
  await expect(page.locator('.training-revision-panel').getByRole('link', { name: /Download Chapter 1 revision sheet as PDF/ })).toBeVisible()

  expectCleanHarness(harness)
})

test('opens contextual OptionMesh help and returns to the originating terminal module', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=overview&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await expect(page.getByRole('heading', { name: 'BTC Market Overview' })).toBeVisible()

  await page.getByRole('button', { name: 'Understand this screen' }).click()
  await expect(page.getByRole('heading', { name: 'How do I read Market Overview?' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Back to BTC Market Overview' })).toBeVisible()
  expect(new URL(page.url()).searchParams.get('page')).toBe('training')

  await page.getByRole('button', { name: 'Back to BTC Market Overview' }).click()
  await expect(page.getByRole('heading', { name: 'BTC Market Overview' })).toBeVisible()
  expect(new URL(page.url()).searchParams.get('page')).toBe('overview')

  expectCleanHarness(harness)
})

test('keeps partial volatility data visibly unavailable instead of fabricating zeros', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=volatility-index&mode=AGGREGATED&ticker=ETH')
  await waitForTerminalReady(page)

  await expect(page.getByRole('heading', { name: 'Volatility Index' })).toBeVisible()
  await expect(page.getByText('ETH OPTIONS')).toBeVisible()
  await expect(page.locator('.vi-market-ribbon .vi-state')).toHaveText('NO DATA')
  await expect(page.locator('.vi-value-row strong')).toHaveText('—')
  await expect(page.locator('.vi-metrics')).toContainText('OBSERVATION AGE')
  await expect(page.getByRole('cell', { name: 'Some market data is temporarily unavailable.', exact: true })).toBeVisible()
  await expect(page.locator('.vi-state-panel')).toContainText('Insufficient OTM strip after filtering.')

  expectCleanHarness(harness)
})

test('keeps Volatility Index contained at Windows display scales', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1536, height: 864 }, { width: 1280, height: 720 }]) {
    await page.setViewportSize(viewport)
    await page.goto('/?page=volatility-index&mode=RAW&ticker=BTC')
    await waitForTerminalReady(page)
    await expect(page.locator('.vi-history-panel')).toBeVisible()
    await expectNoDocumentHorizontalOverflow(page)
  }
  expectCleanHarness(harness)
})

test('defaults a removed module URL without requesting a removed endpoint', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=vpin-radar&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await expect(page).toHaveURL(/page=gex/)
  await expect(page.getByRole('button', { name: 'GEX / DEX / Vanna / Charm', exact: true })).toHaveAttribute('aria-current', 'page')
  expect(sawApiCall(harness, '/api/v1/vpin-radar')).toBe(false)
  expectCleanHarness(harness)
})

for (const viewport of [
  { name: 'desktop', width: 1280, height: 800 },
  { name: 'desktop-min', width: 1024, height: 768 },
]) {
  test(`keeps the desktop terminal usable without document overflow on ${viewport.name}`, async ({ page }) => {
    const harness = await installTerminalNetwork(page)
    await page.setViewportSize({ width: viewport.width, height: viewport.height })

    await page.goto('/')
    await waitForTerminalReady(page)

    await expect(page.locator('.terminal-shell')).toBeVisible()
    await expectGexWorkbenchFactState(page)
    await expectNoDocumentHorizontalOverflow(page)

    await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: 'FLOW' }).click()
    await expect(page.getByText('OBSERVED PRINTS')).toBeVisible()
    await expect.poll(() => page.locator('.flow-tape-table').evaluate((element) => element.scrollWidth <= element.clientWidth + 2)).toBe(true)
    await expect(page.locator('.flow-tape-table th').last()).toContainText('SOURCE')
    await expectNoDocumentHorizontalOverflow(page)

    expectCleanHarness(harness)
  })
}

test('shows the compatibility notice below the supported desktop width', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.setViewportSize({ width: 900, height: 760 })

  await page.goto('/')
  await waitForTerminalReady(page)

  await expect(page.getByRole('status').filter({ hasText: 'DESKTOP VIEW RECOMMENDED' })).toBeVisible()
  expectCleanHarness(harness)
})

test('keeps Live Flow links neutral and reuses the market-strip ticker treatment', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/')
  await waitForTerminalReady(page)
  await expectFluxGradientRules(page)
  await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: 'FLOW' }).click()
  await expect(page.getByText('OBSERVED PRINTS')).toBeVisible()

  const neutralBalance = page.locator('.flow-balance.is-neutral').first()
  await expect(neutralBalance).toBeVisible()
  await expect(neutralBalance.locator('em')).toHaveCount(0)
  await expect(neutralBalance.locator('b')).toHaveAttribute('style', /width:\s*50%/)
  await expect(neutralBalance.locator('i')).toHaveAttribute('style', /width:\s*50%/)
  await expect(neutralBalance.getByText('50%', { exact: true })).toHaveCount(0)

  const contract = page.locator('.flow-contract').first()
  const stock = page.locator('.flow-stock').first()
  await expectNeutralFlowButton(contract)
  await expectNeutralFlowButton(stock)

  await contract.hover()
  await expectNeutralFlowButton(contract)
  await stock.hover()
  await expectNeutralFlowButton(stock)

  await focusWithKeyboard(page, contract)
  await expectNeutralFlowButton(contract)
  await expect(contract).toHaveCSS('outline-style', 'solid')

  await focusWithKeyboard(page, stock)
  await expectNeutralFlowButton(stock)
  await expect(stock).toHaveCSS('outline-style', 'solid')

  for (const symbol of ['BTC', 'ETH', 'SOL']) {
    const topSource = await page.locator(`.market-ticker-${symbol.toLowerCase()} .asset-logo img`).getAttribute('src')
    const rowSource = await page.locator(`.flow-ticker .asset-logo[data-symbol="${symbol}"] img`).first().getAttribute('src')
    expect(rowSource).toBe(topSource)
    await expect(page.locator(`.flow-ticker .asset-logo[data-symbol="${symbol}"]`).first()).toHaveClass(/asset-logo-market/)
  }

  await contract.click()
  await expect(page.getByRole('dialog', { name: /BTC-26SEP26-85000-C/ })).toBeVisible()
  await expectNeutralFlowButton(contract)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: /BTC-26SEP26-85000-C/ })).toBeHidden()

  await stock.click()
  await expect(page.getByRole('dialog', { name: /BTC option-flow context/ })).toBeVisible()
  await expectNeutralFlowButton(stock)
  await page.keyboard.press('Escape')

  expectCleanHarness(harness)
})

test('keeps portaled detail dialogs contained at the supported 1024px minimum', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.setViewportSize({ width: 1024, height: 768 })

  await page.goto('/')
  await waitForTerminalReady(page)

  await page.getByRole('navigation', { name: 'Terminal navigation' }).getByRole('button', { name: 'Options Screener' }).click()
  await expect(page.getByRole('heading', { name: 'Options Screener' })).toBeVisible()
  const contractOpener = page.getByRole('button', { name: /Open contract detail for BTC-26SEP26-85200-C/ })
  await contractOpener.click()
  const contractDialog = page.getByRole('dialog', { name: /BTC-26SEP26-85200-C/ })
  await expect(contractDialog).toBeVisible()
  await expectWithinViewport(page.locator('.contract-detail'))
  await expectNoDocumentHorizontalOverflow(page)
  await page.keyboard.press('Escape')
  await expect(contractDialog).toBeHidden()

  await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: 'FLOW' }).click()
  await expect(page.getByText('OBSERVED PRINTS')).toBeVisible()
  await page.locator('.flow-tape-table tbody tr').filter({ has: page.getByRole('button', { name: 'BTC', exact: true }) }).first().locator('.flow-stock').click()
  const stockDialog = page.getByRole('dialog', { name: /BTC option-flow context/ })
  await expect(stockDialog).toBeVisible()
  await expectWithinViewport(page.locator('.stock-detail'))
  await expectNoDocumentHorizontalOverflow(page)

  expectCleanHarness(harness)
})

test('supports full keyboard navigation in global search combobox', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/')
  await waitForTerminalReady(page)

  const search = page.getByRole('combobox', { name: 'Search underlying, contract or module' })
  await search.fill('volatility')
  await expect(page.getByRole('listbox', { name: 'Search results' })).toBeVisible()

  await search.press('ArrowDown')
  await expect.poll(() => activeDescendantText(page, 'input[aria-label="Search underlying, contract or module"]')).toContain('Volatility')
  await search.press('ArrowUp')
  await search.press('Home')
  await expect.poll(() => activeDescendantText(page, 'input[aria-label="Search underlying, contract or module"]')).toContain('Volatility Index')
  await search.press('End')
  await expect.poll(() => activeDescendantText(page, 'input[aria-label="Search underlying, contract or module"]')).toContain('Volatility')
  await search.press('Escape')
  await expect(page.getByRole('listbox', { name: 'Search results' })).toBeHidden()

  await search.fill('volatility')
  await search.press('End')
  const chosen = await activeDescendantText(page, 'input[aria-label="Search underlying, contract or module"]')
  await search.press('Enter')
  await expect(page.getByRole('heading', { name: 'Volatility', exact: true })).toBeVisible()
  expect(chosen).toContain('Volatility')
  expect(new URL(page.url()).searchParams.get('page')).toBe('volatility')

  expectCleanHarness(harness)
})

test('updates the route ticker through the underlying selector keyboard path', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/?page=volatility-index&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  await expect(page.getByRole('heading', { name: 'Volatility Index' })).toBeVisible()

  const trigger = page.locator('.vi-controls .underlying-select-trigger')
  await trigger.focus()
  await trigger.press('Enter')
  const selectorSearch = page.getByRole('combobox', { name: 'SEARCH', exact: true })
  await expect(selectorSearch).toBeFocused()
  await selectorSearch.press('End')
  await expect.poll(() => activeDescendantText(page, '.underlying-select-menu input')).toContain('SOL')
  await selectorSearch.press('Enter')
  await expect(page.getByText('SOL OPTIONS')).toBeVisible()
  expect(new URL(page.url()).searchParams.get('ticker')).toBe('SOL')

  await trigger.focus()
  await trigger.press('Enter')
  await selectorSearch.press('Escape')
  await expect(page.getByRole('listbox', { name: 'Available underlyings' })).toBeHidden()
  await expect(trigger).toBeFocused()

  expectCleanHarness(harness)
})

test('traps focus inside contract detail and restores it on close', async ({ page }) => {
  const harness = await installTerminalNetwork(page)

  await page.goto('/')
  await waitForTerminalReady(page)
  await page.getByRole('navigation', { name: 'Terminal navigation' }).getByRole('button', { name: 'Options Screener' }).click()
  await expect(page.getByRole('heading', { name: 'Options Screener' })).toBeVisible()

  const opener = page.getByRole('button', { name: /Open contract detail for BTC-26SEP26-85200-C/ })
  await opener.click()
  const dialog = page.getByRole('dialog', { name: /BTC-26SEP26-85200-C/ })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Close contract detail' })).toBeFocused()

  await focusVisibleDialogEndpoint(dialog, 'last')
  await page.keyboard.press('Tab')
  await expectVisibleDialogEndpointFocused(dialog, 'first')

  await focusVisibleDialogEndpoint(dialog, 'first')
  await page.keyboard.press('Shift+Tab')
  await expectVisibleDialogEndpointFocused(dialog, 'last')

  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(opener).toBeFocused()

  expectCleanHarness(harness)
})
