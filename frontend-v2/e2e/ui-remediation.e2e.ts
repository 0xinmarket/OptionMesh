import { expect, test } from '@playwright/test'
import { installTerminalNetwork, waitForTerminalReady, expectCleanHarness } from './support/network'
import { observeNavigation } from './support/ui-checks.mjs'

for (const [module, table] of [['contract-lookup', '.contract-history-table'], ['volatility-index', '.vi-table-wrap']] as const) {
  test(`${module} keeps every historical or diagnostic column readable without inner scrolling`, async ({ page }, info) => {
    const harness = await installTerminalNetwork(page)
    await page.goto(`/?page=${module}&mode=RAW&ticker=BTC`)
    await waitForTerminalReady(page)
    await expect(page.locator(`${table} tbody tr`).first()).toBeVisible()
    const count = await page.locator(`${table} th`).count()
    for (const scale of [1, 1.25, 1.5]) {
      await page.evaluate(scale => { document.documentElement.style.zoom = String(scale) }, scale)
      const layout = await page.locator(table).evaluate(element => ({
        width: element.scrollWidth - element.clientWidth,
        page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        clipped: [...element.querySelectorAll('th,td')].filter(e => e.scrollWidth > e.clientWidth + 2 || !e.getClientRects().length).map(e => e.textContent),
      }))
      expect(layout.width).toBeLessThanOrEqual(2)
      expect(layout.page).toBeLessThanOrEqual(2)
      expect(layout.clipped).toEqual([])
      expect(await page.locator(`${table} th`).count()).toBe(count)
      await page.locator(table).scrollIntoViewIfNeeded()
      await page.screenshot({ path: info.outputPath(`${module}-${scale}.png`) })
    }
    expectCleanHarness(harness)
  })
}

for (const [module, label, selector] of [
  ['live-flow', 'Live Options Flow', '.flow-tape-table tbody tr'],
  ['interval-flow', 'Interval Flow', '.interval-table tbody tr'],
] as const) {
  test(`${module} paints cached rows on five returns while the refresh is pending`, async ({ page }, info) => {
    test.setTimeout(90_000)
    const harness = await installTerminalNetwork(page)
    let release: () => void = () => undefined
    const pending = new Promise<void>(resolve => { release = resolve })
    let requests = 0
    await page.route(`**/api/v1/${module}*`, async route => {
      if (++requests > 1) await pending
      await route.fallback()
    })
    const samples: number[] = []
    try {
      await page.goto(`/?page=${module}&mode=RAW&ticker=BTC`)
      await waitForTerminalReady(page)
      await expect(page.locator(selector).first()).toBeVisible()
      const refresh = page.getByRole('button', { name: /^refresh$/i }).first()
      if (requests < 2 && await refresh.isEnabled()) await refresh.click()
      await expect.poll(() => requests).toBeGreaterThan(1)
      for (let index = 0; index < 5; index++) {
        await page.getByRole('navigation', { name: 'Terminal navigation' }).getByRole('button', { name: 'Overview', exact: true }).click()
        await expect(page.locator('.overview-page')).toBeVisible()
        await observeNavigation(page, { id: module, root: 'body', data: selector })
        await page.getByRole('navigation', { name: 'Terminal navigation' }).getByRole('button', { name: label, exact: true }).click()
        await expect.poll(() => page.evaluate(() => Number.isFinite((window as unknown as { __optionmeshQaFeedback: { dataMs: number | null } }).__optionmeshQaFeedback.dataMs))).toBe(true)
        const ms = await page.evaluate(() => (window as unknown as { __optionmeshQaFeedback: { dataMs: number } }).__optionmeshQaFeedback.dataMs)
        samples.push(ms)
        expect(ms).toBeLessThanOrEqual(2000)
      }
      expectCleanHarness(harness)
    } finally {
      release()
      await info.attach('click-to-visible-row-ms', { body: JSON.stringify({ module, samples, clock: 'renderer performance.now from actual click, next visible frame' }), contentType: 'application/json' })
    }
  })
}
