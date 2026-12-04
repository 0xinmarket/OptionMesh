import { expect, test } from '@playwright/test'
import { expectCleanHarness, installTerminalNetwork, waitForTerminalReady } from './support/network'

test('Exposure keeps the exact selected expiry while its matrix request is pending', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  const expiries = ['2026-10-30T08:00:00+00:00', '2026-11-27T08:00:00+00:00']
  const cells = expiries.map(expiry => ({ expiry, strike: 80000, dte: 2, value: 10, call: 20, put: -10, contracts: 1, venues: 'deribit' }))
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  const requested: string[] = []
  await page.route('**/api/v1/exposure-table?**', async route => {
    const expiry = new URL(route.request().url()).searchParams.get('expiry')
    if (expiry) { requested.push(expiry); await pending }
    await route.fulfill({ json: { symbol: 'BTC', scope: 'RAW', venues: ['deribit'], state: 'LIVE',
      updated_at: new Date().toISOString(), greek: 'gamma', spot: 80000, available_expiries: expiries,
      dte_min: 0, dte_max: 3650, minimum: 10, maximum: 10, cells: cells.filter(cell => !expiry || cell.expiry === expiry) } })
  })
  await page.goto('/?page=exposures&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const control = page.locator('.exposure-select').filter({ has: page.locator(':scope > span', { hasText: /^EXPIRY$/ }) })
  await expect(page.locator('.exposure-matrix-table tbody button')).toHaveCount(2)
  try {
    await control.getByRole('button').first().click()
    await page.getByRole('listbox', { name: 'EXPIRY', exact: true }).getByRole('option', { name: '30 OCT 2026', exact: true }).click()
    await expect(control.getByRole('button').first()).toHaveText('30 OCT 2026')
    await expect.poll(() => requested).toContain(expiries[0])
  } finally { release() }
  await expect(page.locator('.exposure-matrix-table thead th')).toHaveCount(2)
  await expect(page.locator('.exposure-matrix-table thead th').nth(1)).toContainText('30 OCT 2026')
  expectCleanHarness(harness)
})
