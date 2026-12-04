import { _electron as electron } from 'playwright'
import { expect } from '@playwright/test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'

const [executablePath, mode, ...extra] = process.argv.slice(2)
if (!executablePath || !fs.existsSync(executablePath) || (mode && mode !== '--legacy-profile') || extra.length) {
  throw new Error('Usage: node smoke-packaged.mjs <packaged-exe> [--legacy-profile]')
}
const legacyProfile = mode === '--legacy-profile'

const artifactRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-packaged-smoke-'))
const userDataRoot = path.join(artifactRoot, 'user data é')
const cleanEnv = Object.fromEntries(Object.entries(process.env).filter(([key]) => key.toLowerCase() !== 'path' && !key.startsWith('OPTIONMESH_')))
delete cleanEnv.PYTHONHOME
delete cleanEnv.PYTHONPATH
const windowsRoot = process.env.SystemRoot ?? 'C:\\Windows'
cleanEnv.PATH = [path.dirname(executablePath), path.join(windowsRoot, 'System32'), windowsRoot].join(path.delimiter)

async function withPackagedProfile(check) {
  const app = await electron.launch({ executablePath, args: [`--user-data-dir=${userDataRoot}`], env: cleanEnv, acceptDownloads: true, timeout: 45_000 })
  let window
  try {
    const actualProfile = await app.evaluate(({ app }) => app.getPath('userData'))
    assert.equal(path.resolve(actualProfile), path.resolve(userDataRoot), 'Packaged browser did not use the isolated profile.')
    window = await app.firstWindow({ timeout: 30_000 })
    await check(window)
    await expect.poll(() => window.evaluate(async () => (await window.optionmesh?.engine.status())?.ready), { timeout: 60_000 }).toBe(true)
    const bootstrap = await window.evaluate(() => window.optionmesh.api.request({ path: '/api/v1/bootstrap' }))
    assert.equal(bootstrap.ok, true, 'Packaged engine did not answer the authenticated bootstrap request')
    const cli = path.join(path.dirname(executablePath), 'resources', 'engine', 'optionmesh.exe')
    const status = JSON.parse(execFileSync(cli, ['status'], {
      env: { ...cleanEnv, OPTIONMESH_CLI_PROFILE: userDataRoot }, encoding: 'utf8', windowsHide: true, timeout: 65000
    }))
    assert.ok(status.ok && status.data.api_revision === bootstrap.data.api_revision,
      'The shipped CLI and graphical terminal must read the same isolated engine revision')
  } catch (error) {
    console.error('Packaged profile check failed before shutdown:', error)
    throw error
  } finally {
    if (window && !legacyProfile) await window.evaluate(() => { Reflect.deleteProperty(navigator, 'onLine') }).catch(() => undefined)
    await app.close()
  }
}

if (legacyProfile) {
  const { DatabaseSync } = await import('node:sqlite')
  const configRoot = path.join(userDataRoot, 'config')
  const cacheRoot = path.join(userDataRoot, 'cache')
  const note = 'Legacy profile qualification note'
  const lesson = 'OM-00.01'
  const training = { version: 1, progress: { [lesson]: 'completed' }, notes: { [lesson]: note }, lastLessonId: lesson }
  const timestampMs = Math.floor((Date.now() - 3 * 86_400_000) / 180_000) * 180_000
  const drawingKey = 'optionmesh.charting.lightweight-layout.v1'
  const charting = JSON.stringify({ BTC: [{
    id: 'legacy-btc-trend', type: 'trend-line',
    anchors: [{ time: timestampMs / 1000, price: 79000 }, { time: timestampMs / 1000 + 180, price: 79006.125 }],
    style: { lineColor: '#9aa8ff', lineWidth: 2 }, options: { visible: true, locked: false, zIndex: 0 },
  }] })
  const preferences = { version: 1, namespaces: {
    ui: { 'sidebar-collapsed': 'true' }, training: { 'state-v1': JSON.stringify(training) },
    charting: { 'lightweight-layout-v1': charting },
  } }
  fs.mkdirSync(configRoot, { recursive: true })
  fs.mkdirSync(cacheRoot, { recursive: true })
  fs.writeFileSync(path.join(configRoot, 'preferences.json'), JSON.stringify(preferences), { flag: 'wx' })
  const timestampNs = BigInt(timestampMs) * 1_000_000n
  const candle = { source: 'BYBIT', symbol: 'BTC', interval: '3m', timestamp: new Date(timestampMs).toISOString(),
    open: 79000, high: 79012, low: 78998, close: 79006.125, volume: 0.125 }
  const database = path.join(cacheRoot, 'market_state.sqlite3')
  const fixture = new DatabaseSync(database)
  try {
    // The v0.1.2 candles schema. The packaged engine opens it and initializes the other tables.
    fixture.exec(`CREATE TABLE candles (
      source TEXT NOT NULL, symbol TEXT NOT NULL, interval_name TEXT NOT NULL,
      timestamp_ns INTEGER NOT NULL, payload_json TEXT NOT NULL,
      PRIMARY KEY(source, symbol, interval_name, timestamp_ns)
    ) WITHOUT ROWID`)
    fixture.prepare('INSERT INTO candles VALUES (?, ?, ?, ?, ?)').run(candle.source, candle.symbol, candle.interval, timestampNs, JSON.stringify(candle))
  } finally {
    fixture.close()
  }
  for (const boot of [1, 2]) {
    await withPackagedProfile(async (window) => {
      await window.getByRole('navigation', { name: 'Terminal navigation' }).waitFor({ timeout: 30_000 })
      await expect.poll(() => window.evaluate(async () => (await window.optionmesh?.engine.status())?.ready), { timeout: 60_000 }).toBe(true)
      await window.locator('.sidebar.is-collapsed').waitFor({ timeout: 15_000 })
      await window.getByRole('button', { name: 'Academy', exact: true }).click()
      await window.getByRole('heading', { name: 'Academy', exact: true }).waitFor()
      await window.locator('.training-resume-line').click()
      await window.getByRole('button', { name: 'Lesson completed', exact: true }).waitFor()
      const notesToggle = window.getByRole('button', { name: 'My notes', exact: true })
      if (await notesToggle.isVisible()) await notesToggle.click()
      const notes = window.getByRole('textbox', { name: /Notes for Lesson 1\.1/ })
      await notes.waitFor({ state: 'visible' })
      assert.equal(await notes.inputValue(), note)
      const restored = await window.evaluate(() => window.optionmesh.preferences.get({ namespace: 'training', key: 'state-v1' }))
      assert.deepEqual(JSON.parse(restored.value), training)
      await expect.poll(() => window.evaluate(async (key) => {
        const layout = await window.optionmesh.preferences.get({ namespace: 'charting', key: 'lightweight-layout-v1' })
        return { windows: layout.value, renderer: localStorage.getItem(key) }
      }, drawingKey)).toEqual({ windows: charting, renderer: charting })
      if (boot === 1) {
        const history = await window.evaluate(() => window.optionmesh.api.request({
          path: '/api/v1/candles', query: { symbol: 'BTC', interval: '3m', limit: 50 }
        }))
        assert.equal(history.ok, true, `Could not load the legacy candle through the packaged API: ${history.error ?? history.data?.detail ?? history.status}`)
        assert.match(history.data.source, /LOCAL CACHE/)
        assert.ok(history.data.records.some((row) => Date.parse(row.timestamp) === timestampMs && row.close === candle.close),
          'The legacy candle is missing from the packaged API response')
        // The second launch must restore the drawing from Windows preferences.
        await window.evaluate(key => localStorage.removeItem(key), drawingKey)
        assert.equal(await window.evaluate(key => localStorage.getItem(key), drawingKey), null)
      }
    })
    const stored = JSON.parse(fs.readFileSync(path.join(configRoot, 'preferences.json'), 'utf8'))
    assert.equal(stored.namespaces.charting['lightweight-layout-v1'], charting)
    const persisted = new DatabaseSync(database, { readOnly: true })
    try {
      const row = persisted.prepare('SELECT payload_json FROM candles WHERE source=? AND symbol=? AND interval_name=? AND timestamp_ns=?')
        .get(candle.source, candle.symbol, candle.interval, timestampNs)
      assert.deepEqual(row && JSON.parse(row.payload_json), candle, 'The legacy record did not survive shutdown and restart')
    } finally {
      persisted.close()
    }
  }
  console.log(JSON.stringify({ ok: true, artifactRoot, packagedLaunches: 2, legacyPreferences: true, legacyAcademy: true, legacyCandle: true, legacyCharting: true }))
} else {
  await withPackagedProfile(async (window) => {
    await window.evaluate(() => {
      // Keep the actual loopback transport available to the isolated engine.
      Object.defineProperty(navigator, 'onLine', { configurable: true, value: false })
      globalThis.dispatchEvent(new Event('offline'))
    })
    await window.getByRole('navigation', { name: 'Terminal navigation' }).waitFor({ timeout: 30_000 })
    await window.getByText('LIVE DATA UNAVAILABLE', { exact: true }).waitFor({ timeout: 10_000 })
    await window.getByRole('button', { name: 'About & License' }).click()
    const about = window.getByRole('dialog', { name: 'OptionMesh license' })
    await about.getByRole('region', { name: 'License terms' }).getByText(/analyzing and managing your own investments/).waitFor()
    await about.getByRole('button', { name: 'Close', exact: true }).click()
    await window.getByRole('button', { name: 'Academy', exact: true }).click()
    await window.getByRole('heading', { name: 'Academy', exact: true }).waitFor()
    const progress = await window.getByRole('progressbar').evaluateAll((bars) => bars.map((bar) => bar.getAttribute('aria-valuenow')))
    if (progress.length < 2 || progress.some((value) => value !== '0')) throw new Error('New Academy profile must start at zero.')
    await window.screenshot({ path: path.join(artifactRoot, 'packaged-academy-offline.png'), fullPage: true })
    await window.locator('.training-course-optionmesh').getByRole('button', { name: 'View syllabus', exact: true }).click()
    const [download] = await Promise.all([
      window.waitForEvent('download', { timeout: 15_000 }),
      window.getByRole('link', { name: 'Download Chapter 1 revision sheet as PDF', exact: true }).first().click(),
    ])
    const filename = 'optionmesh-revision-optionmesh-chapter-01.pdf'
    assert.equal(download.suggestedFilename(), filename)
    const pdf = path.join(artifactRoot, filename)
    await download.saveAs(pdf)
    assert.equal(fs.readFileSync(pdf).subarray(0, 5).toString('ascii'), '%PDF-', 'Academy returned an invalid PDF')
  })
  console.log(JSON.stringify({ ok: true, artifactRoot, rendererOffline: true, embeddedPdf: true, embeddedEngineReady: true }))
}
