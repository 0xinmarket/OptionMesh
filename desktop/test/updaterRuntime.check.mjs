import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { test } from 'node:test'
import lazy from '../scripts/updater-lazy-value.cjs'
import { stageUpdaterRuntime } from '../scripts/stage-updater-runtime.mjs'

test('defers work and shares the same promise between consumers', async () => {
  let calls = 0
  const deferred = new lazy.Lazy(() => Promise.resolve(++calls))
  assert.equal(calls, 0)
  const first = deferred.value
  assert.strictEqual(first, deferred.value)
  assert.equal(await first, 1)
  assert.equal(calls, 1)
})

test('preserves a rejected promise and can recreate the calculation', async () => {
  const deferred = new lazy.Lazy(() => Promise.reject(new Error('configuration could not be read')))
  await assert.rejects(deferred.value, /could not be read/)
  assert.strictEqual(deferred.value, deferred.value)
  const replacement = new lazy.Lazy(() => Promise.resolve('next configuration'))
  assert.equal(await replacement.value, 'next configuration')
})

test('stages the pinned NSIS updater without the third-party deferred value package', t => {
  const parent = realpathSync(tmpdir())
  const app = mkdtempSync(join(parent, 'optionmesh-updater-runtime-'))
  t.after(() => {
    assert.equal(dirname(realpathSync(app)), parent)
    rmSync(app, { recursive: true })
  })
  stageUpdaterRuntime(resolve(import.meta.dirname, '..'), app)
  const updater = join(app, 'node_modules', 'electron-updater')
  assert.equal(existsSync(join(app, 'node_modules', 'lazy-val')), false)
  const metadata = JSON.parse(readFileSync(join(updater, 'package.json'), 'utf8'))
  assert.equal(metadata.dependencies['lazy-val'], undefined)
  const require = createRequire(join(updater, 'package.json'))
  const { NsisUpdater } = require(updater)
  assert.equal(typeof NsisUpdater, 'function')
})