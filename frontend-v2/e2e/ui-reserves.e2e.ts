import { expect, test } from '@playwright/test'
import { modules, createModuleReport, hoverCheck } from './support/ui-checks.mjs'
import { installTerminalNetwork, waitForTerminalReady, expectCleanHarness } from './support/network'
import { fixtureUpdatedAt } from './fixtures/market-fixtures'

for (const id of ['live-flow', 'market-tide', 'periscope', 'delta-flow', 'volatility-index', 'volatility']) {
  test(`${id}: physical OptionMesh hover at all scales`, async ({ page }, info) => {
    test.setTimeout(60_000)
    const harness = await installTerminalNetwork(page)
    await page.clock.install({ time: new Date(fixtureUpdatedAt) })
    const module = modules.find(m => m.id === id)!
    await page.goto(`/?page=${id}&mode=RAW&ticker=BTC`)
    await waitForTerminalReady(page)
    await expect(page.locator(module.root)).toBeVisible()
    const reports = []
    for (const scale of [1, 1.25, 1.5]) {
      await page.evaluate(scale => { document.documentElement.style.zoom = String(scale) }, scale)
      const report = createModuleReport(module, 'firefox', scale)
      const result = await hoverCheck(page, module, report, expect)
      reports.push(report)
      await info.attach(`physical-hover-${scale}`, { body: JSON.stringify(report), contentType: 'application/json' })
      expect(result.status, result.error).toBe('PASS')
      if (id !== 'live-flow') expect(result.evidence.point).toMatchObject({ abscissa: expect.any(Number), value: expect.any(Number) })
    }
    await info.attach('physical-hover', { body: JSON.stringify(reports), contentType: 'application/json' })
    expectCleanHarness(harness)
  })
}
