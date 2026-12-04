import { expect, test } from '@playwright/test'
import { installTerminalNetwork, waitForTerminalReady, expectCleanHarness } from './support/network'

test('Delta Flow uses branded menus with unchanged choices and keyboard navigation', async ({ page }, info) => {
  const harness = await installTerminalNetwork(page)
  await page.goto('/?page=delta-flow&mode=RAW&ticker=BTC')
  await waitForTerminalReady(page)
  const root = page.locator('.delta-flow-controls')
  await expect(root.locator('select')).toHaveCount(0)
  const range = root.getByRole('button', { name: 'time range', exact: true })
  const interval = root.getByRole('button', { name: 'interval', exact: true })
  for (const scale of [1, 1.25, 1.5]) {
    await page.evaluate(value => { document.documentElement.style.zoom = String(value) }, scale)
    for (const [trigger, label, choices] of [
      [range, 'time range', ['1 day', '3 days', '7 days', '14 days', '30 days']],
      [interval, 'interval', ['1 min', '5 min', '10 min', '15 min', '30 min', '60 min']],
    ] as const) {
      await trigger.click()
      const menu = page.getByRole('listbox', { name: `${label} options` })
      await expect(menu.getByRole('option')).toHaveText([...choices])
      await expect(menu.getByRole('option', { selected: true })).toHaveCount(1)
      expect(await menu.evaluate(element => getComputedStyle(element).backgroundColor)).toBe('rgb(9, 9, 12)')
      expect(await menu.getByRole('option', { selected: true }).evaluate(element => getComputedStyle(element).backgroundImage)).toContain('linear-gradient')
      const rect = await menu.boundingBox()
      expect(rect!.x).toBeGreaterThanOrEqual(0)
      expect(rect!.x + rect!.width).toBeLessThanOrEqual(page.viewportSize()!.width)
      await page.screenshot({ path: info.outputPath(`${label}-${scale}.png`) })
      await page.keyboard.press('Escape')
      await expect(menu).toBeHidden()
      await expect(trigger).toBeFocused()
    }
  }
  await range.press('End')
  await expect(page.getByRole('option', { name: '30 days', exact: true })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(range).toHaveText('30 days')
  await expect(range).toBeFocused()
  await interval.click()
  await page.getByRole('option', { name: '15 min', exact: true }).click()
  await expect(interval).toHaveText('15 min')
  await expect.poll(() => harness.apiCalls.filter(call => call.path === '/api/v1/delta-flow').at(-1)?.search).toContain('days=30')
  await expect.poll(() => harness.apiCalls.filter(call => call.path === '/api/v1/delta-flow').at(-1)?.search).toContain('interval_minutes=15')
  await interval.press('ArrowDown')
  await expect(page.getByRole('option', { name: '30 min', exact: true })).toBeFocused()
  await page.keyboard.press('ArrowUp')
  await expect(page.getByRole('option', { name: '15 min', exact: true })).toBeFocused()
  await page.keyboard.press('Home')
  await expect(page.getByRole('option', { name: '1 min', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await range.click()
  await page.getByRole('heading', { name: 'Delta Flow', exact: true }).click()
  await expect(page.getByRole('listbox', { name: 'time range options' })).toBeHidden()
  expectCleanHarness(harness)
})
