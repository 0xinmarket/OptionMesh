import { _electron as electron } from 'playwright'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const repoRoot = path.resolve(import.meta.dirname, '..', '..')
const desktopRoot = path.resolve(import.meta.dirname, '..')
const artifactRoot = path.resolve(process.env.OPTIONMESH_SMOKE_ARTIFACTS ?? path.join(repoRoot, 'desktop', 'artifacts', 'electron-smoke', new Date().toISOString().replace(/[:.]/g, '-')))
const userDataRoot = path.resolve(process.env.OPTIONMESH_SMOKE_USER_DATA ?? path.join(os.tmpdir(), 'optionmesh-electron-smoke', path.basename(artifactRoot)))
const logs = []
const openApps = new Set()
const scaleFactor = Number(process.env.OPTIONMESH_SMOKE_SCALE_FACTOR ?? '1')

if (![1, 1.25, 1.5].includes(scaleFactor)) {
  throw new Error('OPTIONMESH_SMOKE_SCALE_FACTOR must be 1, 1.25 or 1.5')
}

function log(message, details = {}) {
  const entry = { at: new Date().toISOString(), message, ...details }
  logs.push(entry)
  console.log(JSON.stringify(entry))
}

function pythonExecutable() {
  const configured = process.env.OPTIONMESH_SMOKE_PYTHON ?? process.env.OPTIONMESH_DEV_PYTHON
  if (configured) return configured
  const packagedVenv = path.join(repoRoot, 'packaging', 'windows', '.venv-build', 'Scripts', 'python.exe')
  return fs.existsSync(packagedVenv) ? packagedVenv : 'python'
}

function sanitizedEnvironment() {
  const environment = Object.fromEntries(Object.entries(process.env).filter(([key]) => key.toLowerCase() !== 'path'))
  if (process.platform === 'win32') {
    const windowsRoot = process.env.SystemRoot ?? 'C:\\Windows'
    environment.PATH = [path.join(desktopRoot, 'node_modules', 'electron', 'dist'), path.join(windowsRoot, 'System32'), windowsRoot].join(path.delimiter)
  } else {
    environment.PATH = process.env.PATH ?? ''
  }
  return environment
}

function isProcessAlive(pid) {
  if (!pid) return false
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}

async function launch(sequence) {
  const start = performance.now()
  const app = await electron.launch({
    args: [desktopRoot, `--user-data-dir=${userDataRoot}`, `--force-device-scale-factor=${scaleFactor}`],
    env: {
      ...sanitizedEnvironment(),
      OPTIONMESH_USER_DATA_ROOT: userDataRoot,
      OPTIONMESH_DEV_PYTHON: pythonExecutable(),
      OPTIONMESH_DESKTOP_ALLOW_NON_WINDOWS: '1'
    },
    timeout: 45_000
  })
  openApps.add(app)
  const window = await app.firstWindow({ timeout: 30_000 })
  const devicePixelRatio = await window.evaluate(() => window.devicePixelRatio)
  if (Math.abs(devicePixelRatio - scaleFactor) > 0.05) {
    throw new Error(`expected devicePixelRatio ${scaleFactor}, received ${devicePixelRatio}`)
  }
  window.on('console', (message) => log('renderer console', { sequence, type: message.type(), text: message.text().replace(/license|secret|token/ig, '[redacted]') }))
  log('electron window ready', { sequence, scaleFactor, devicePixelRatio, ms: Math.round(performance.now() - start) })
  return { app, window, start }
}

async function closeAndVerify(app, window, sequence) {
  const status = await window.evaluate(async () => window.optionmesh?.engine.status())
  const pid = status?.pid
  await app.close()
  openApps.delete(app)
  await new Promise((resolve) => setTimeout(resolve, 1_000))
  if (isProcessAlive(pid)) throw new Error(`sidecar pid ${pid} is still alive after launch ${sequence}`)
  log('electron closed cleanly', { sequence, sidecarPid: pid ?? null })
}

async function closeOpenApps() {
  for (const app of [...openApps]) {
    try {
      await app.close()
    } catch {
      // The process may already be gone; the final sidecar check below is authoritative.
    } finally {
      openApps.delete(app)
    }
  }
}

function persistLogs() {
  fs.mkdirSync(artifactRoot, { recursive: true })
  fs.writeFileSync(path.join(artifactRoot, 'smoke-log.json'), JSON.stringify(logs, null, 2), 'utf8')
}

async function main() {
  fs.mkdirSync(artifactRoot, { recursive: true })
  fs.mkdirSync(userDataRoot, { recursive: true })
  log('smoke artifacts', { artifactRoot, userDataRoot })

  const first = await launch(1)
  await first.window.locator('.terminal-app').waitFor({ timeout: 120_000 })
  await first.window.getByLabel('OptionMesh startup').waitFor({ state: 'hidden', timeout: 120_000 })
  await first.window.screenshot({ path: path.join(artifactRoot, '02-terminal-first-launch.png'), fullPage: true })
  const oiStarted = performance.now()
  await first.window.getByRole('button', { name: 'OI Explorer' }).click()
  await first.window.locator('.oi-workbench').waitFor({ timeout: 15_000 })
  await first.window.locator('.oi-foot').getByText('CONTRACTS WITH FRESH OI').waitFor({ timeout: 15_000 })
  await first.window.locator('.oi-table tbody .oi-asset').first().waitFor({ timeout: 120_000 })
  const oiFirstRowMs = Math.round(performance.now() - oiStarted)
  await first.window.screenshot({ path: path.join(artifactRoot, '02-oi-explorer.png'), fullPage: true })
  log('OI Explorer rendered factual option rows', { ms: oiFirstRowMs, coverage: await first.window.locator('.oi-head small').innerText() })
  const aggregatedStarted = performance.now()
  await first.window.getByRole('button', { name: 'AGG', exact: true }).click()
  await first.window.locator('.oi-foot').getByText('CONTRACTS WITH FRESH OI').waitFor({ timeout: 15_000 })
  await first.window.locator('.oi-foot').getByText('DISPLAYING').waitFor({ timeout: 15_000 })
  await first.window.locator('.oi-table tbody .oi-asset').first().waitFor({ timeout: 15_000 })
  log('OI Explorer aggregated rendered', { ms: Math.round(performance.now() - aggregatedStarted), tickers: await first.window.locator('.oi-table tbody .oi-asset').count() })
  await first.window.evaluate(async () => {
    await window.optionmesh?.preferences.set({ namespace: 'smoke', key: 'last-launch', value: 'first-launch-persisted' })
  })
  log('first launch opened the terminal', { ms: Math.round(performance.now() - first.start) })
  await closeAndVerify(first.app, first.window, 1)

  const second = await launch(2)
  await second.window.locator('.terminal-app').waitFor({ timeout: 120_000 })
  await second.window.getByLabel('OptionMesh startup').waitFor({ state: 'hidden', timeout: 120_000 })
  const preference = await second.window.evaluate(async () => window.optionmesh?.preferences.get({ namespace: 'smoke', key: 'last-launch' }))
  if (preference?.value !== 'first-launch-persisted') throw new Error('desktop preference was not persisted across launches')
  await second.window.screenshot({ path: path.join(artifactRoot, '03-terminal-second-launch.png'), fullPage: true })
  log('second launch restored preference', { ms: Math.round(performance.now() - second.start) })
  await closeAndVerify(second.app, second.window, 2)

  log('smoke complete', { artifactRoot })
  persistLogs()
}

await main().catch(async (error) => {
  await closeOpenApps()
  persistLogs()
  console.error(error)
  process.exitCode = 1
})
