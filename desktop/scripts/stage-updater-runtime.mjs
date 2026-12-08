import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { cpSync, existsSync, lstatSync, readFileSync, writeFileSync } from 'node:fs'
import { basename, join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const supportedUpdater = '6.8.12'
const expectedAppUpdaterSha256 = 'fa84d63206cb5a8e7c0d98c96c5cf287d0a1d6e51e916983736edb59d8bd43c0'
const supportedFile = new URL('./updater-lazy-value.cjs', import.meta.url)
const packagePath = /^node_modules\/(?:@[^/.]+\/)?[^/.][^/]*(?:\/node_modules\/(?:@[^/.]+\/)?[^/.][^/]*)*$/

export function stageUpdaterRuntime(desktopRoot, appRoot) {
  const desktop = resolve(desktopRoot)
  const app = resolve(appRoot)
  const lock = JSON.parse(readFileSync(join(desktop, 'package-lock.json'), 'utf8'))
  assert.ok(!existsSync(join(app, 'node_modules')), 'The standalone updater staging directory must be empty.')
  assert.equal(lock.packages['node_modules/electron-updater'].version, supportedUpdater)

  for (const [relative, info] of Object.entries(lock.packages)) {
    if (!relative || info.dev || relative === 'node_modules/lazy-val') continue
    assert.match(relative, packagePath)
    assert.ok(!relative.includes('\\') && !relative.includes(':'))
    const source = join(desktop, relative)
    if (info.optional && !existsSync(source)) continue
    assert.ok(!lstatSync(source).isSymbolicLink(), 'Updater dependencies must come from the pinned installation.')
    const metadata = JSON.parse(readFileSync(join(source, 'package.json'), 'utf8'))
    assert.equal(metadata.version, info.version, relative)
    cpSync(source, join(app, relative), { recursive: true,
      filter: entry => entry === source || basename(entry) !== 'node_modules' })
  }

  const updater = join(app, 'node_modules', 'electron-updater')
  const metadataPath = join(updater, 'package.json')
  const metadata = JSON.parse(readFileSync(metadataPath, 'utf8'))
  assert.equal(metadata.dependencies['lazy-val'], '^1.0.5')
  delete metadata.dependencies['lazy-val']
  writeFileSync(metadataPath, JSON.stringify(metadata, null, 2) + '\n')

  const entry = join(updater, 'out', 'AppUpdater.js')
  const code = readFileSync(entry)
  assert.equal(createHash('sha256').update(code).digest('hex'), expectedAppUpdaterSha256,
    'The pinned upstream updater changed; review its deferred-value calls before packaging.')
  writeFileSync(entry, code.toString('utf8').replace('require("lazy-val")', 'require("./updater-lazy-value.cjs")'))
  writeFileSync(join(updater, 'out', 'updater-lazy-value.cjs'), readFileSync(supportedFile))
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  assert.equal(process.argv.length, 4, 'Pass the compiled desktop dependency root and staging app root.')
  stageUpdaterRuntime(process.argv[2], process.argv[3])
}