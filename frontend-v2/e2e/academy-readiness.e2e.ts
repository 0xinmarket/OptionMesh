import { expect, test } from '@playwright/test'
import { expectCleanHarness, installTerminalNetwork, waitForTerminalReady } from './support/network'

for (const zoom of [1, 1.25, 1.5]) test(`Academy reader remains contained at ${zoom}`, async ({ page }, testInfo) => {
  test.setTimeout(90_000)
  const harness = await installTerminalNetwork(page)
  const rows = []
  // Wide layout keeps the notes column visible, including at application zoom 150%.
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.goto('/?page=training')
  await waitForTerminalReady(page)
  await page.evaluate(z => { document.documentElement.style.zoom = String(z) }, zoom)
  for (const course of ['optionmesh', 'options']) {
    await page.locator(`.training-course-${course}`).getByRole('button', { name: 'View syllabus' }).click()
    const lessons = page.locator('.training-program-register > section > div > button')
    expect(await lessons.count()).toBe(course === 'optionmesh' ? 42 : 80)
    for (const sample of ['first', 'quantitative', 'last']) {
      const target = sample === 'first' ? lessons.first() : sample === 'last' ? lessons.last() : lessons.filter({ hasText: course === 'optionmesh'
        ? 'Why does the sign assumption change the whole map?' : 'What does the BSM partial differential equation express?' }).first()
      const title = await target.locator('strong').innerText()
      await target.click()
      const reading = page.locator('.training-reading-pane')
      await expect(reading.locator('h1')).toHaveText(title)
      await expect(reading.locator('.katex-error')).toHaveCount(0)
      const result = await reading.evaluate(p => ({ title: p.querySelector('h1')?.textContent, math: p.querySelectorAll('math').length, overflow: p.scrollWidth - p.clientWidth,
        outside: [...p.querySelectorAll('*')].filter(e => e.scrollWidth > e.clientWidth + 1)
          .slice(0, 20).map(e => ({ tag: e.tagName, class: e.className, width: e.clientWidth, scroll: e.scrollWidth, text: e.textContent?.slice(0, 90) })) }))
      if (course === 'options' && sample === 'quantitative') expect(result.math).toBeGreaterThan(0)
      rows.push({ course, sample, zoom, ...result })
      if (result.overflow > 1) {
        console.log('OVERFLOW', JSON.stringify(result))
        await testInfo.attach('overflow-cause', { body: JSON.stringify(result), contentType: 'application/json' })
      }
      expect(result.overflow, `${course}/${sample} overflows`).toBeLessThanOrEqual(1)
      await page.locator('.training-reader-crumbs button').nth(1).click()
    }
    await page.getByRole('button', { name: 'Both courses', exact: true }).click()
  }
  await testInfo.attach('reader-containment', { body: JSON.stringify(rows), contentType: 'application/json' })
  expectCleanHarness(harness)
})

test('Academy keeps an unsaved draft, retries, and makes the notes drawer keyboard-safe', async ({ page }) => {
  const harness = await installTerminalNetwork(page)
  await page.setViewportSize({ width: 1200, height: 850 })
  await page.goto('/?page=training')
  await waitForTerminalReady(page)
  await page.getByRole('button', { name: 'Quick start', exact: true }).click()
  await page.locator('.training-lesson-footer button').last().focus()
  await page.keyboard.press('Tab')
  expect(await page.locator('.training-notes-pane').evaluate(p => p.contains(document.activeElement))).toBe(false)
  const toggle = page.getByRole('button', { name: 'My notes', exact: true })
  await toggle.click()
  await expect(page.getByRole('button', { name: 'Close notes' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(toggle).toBeFocused()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  await page.evaluate(() => {
    const original = Storage.prototype.setItem
    Object.defineProperty(window, '__restoreAcademyStorage', { configurable: true, value: () => { Storage.prototype.setItem = original } })
    Storage.prototype.setItem = function (key, value) {
      if (key === 'optionmesh.training.v1') throw new DOMException('Isolated quota failure', 'QuotaExceededError')
      original.call(this, key, value)
    }
  })
  const notes = page.getByRole('textbox', { name: /Notes for Lesson 1\.1/ })
  await notes.fill('Isolated readiness draft')
  await expect(notes).toHaveValue('Isolated readiness draft')
  await expect(page.locator('.training-note-state')).toHaveText('NOT SAVED · DRAFT KEPT IN THIS SESSION')
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('optionmesh.training.v1') ?? '{}').notes?.['OM-00.01'])).toBeUndefined()
  await page.evaluate(() => (window as unknown as { __restoreAcademyStorage: () => void }).__restoreAcademyStorage())
  await page.getByRole('button', { name: 'Retry saving' }).click()
  await expect(page.locator('.training-note-state')).toHaveText('SAVED ON THIS DEVICE')
  await page.reload()
  await waitForTerminalReady(page)
  await page.getByRole('button', { name: 'Continue', exact: false }).click()
  await toggle.click()
  await expect(notes).toHaveValue('Isolated readiness draft')
  expectCleanHarness(harness)
})
