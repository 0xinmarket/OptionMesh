import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { DesktopCacheStore, cacheStoreInternals } from '../src/main/cacheStore.js'

function root() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-cache-'))
}

describe('DesktopCacheStore', () => {
  it('reports cache usage and plan thresholds without exposing the absolute cache root', async () => {
    const cacheRoot = root()
    fs.mkdirSync(path.join(cacheRoot, 'runtime'), { recursive: true })
    fs.writeFileSync(path.join(cacheRoot, 'runtime', 'a.bin'), Buffer.alloc(16))
    const store = new DesktopCacheStore(cacheRoot, { softLimitBytes: 10, hardLimitBytes: 20 })

    const status = await store.status()

    expect(status).toMatchObject({
      bytes: 16,
      files: 1,
      softLimitBytes: 10,
      hardLimitBytes: 20,
      overSoftLimit: true,
      overHardLimit: false,
      clearScopes: ['runtime', 'market', 'all']
    })
    expect(status).not.toHaveProperty('cacheRoot')
  })

  it('clears only allowlisted disposable cache directories below CACHE_ROOT', async () => {
    const cacheRoot = root()
    fs.mkdirSync(path.join(cacheRoot, 'runtime'), { recursive: true })
    fs.mkdirSync(path.join(cacheRoot, 'raw'), { recursive: true })
    fs.mkdirSync(path.join(cacheRoot, '..', 'config'), { recursive: true })
    fs.writeFileSync(path.join(cacheRoot, 'runtime', 'a.bin'), Buffer.alloc(12))
    fs.writeFileSync(path.join(cacheRoot, 'raw', 'b.bin'), Buffer.alloc(8))
    fs.writeFileSync(path.join(cacheRoot, '..', 'config', 'preferences.json'), 'durable')
    const store = new DesktopCacheStore(cacheRoot)

    await expect(store.clear({ scope: 'runtime' })).resolves.toMatchObject({ ok: true, removedFiles: 1, scope: 'runtime' })

    expect(fs.existsSync(path.join(cacheRoot, 'runtime'))).toBe(false)
    expect(fs.existsSync(path.join(cacheRoot, 'raw', 'b.bin'))).toBe(true)
    expect(fs.readFileSync(path.join(cacheRoot, '..', 'config', 'preferences.json'), 'utf8')).toBe('durable')
  })

  it('does not follow directory links outside CACHE_ROOT while clearing', async () => {
    const cacheRoot = root()
    const outsideRoot = root()
    fs.mkdirSync(path.join(cacheRoot, 'runtime'), { recursive: true })
    fs.writeFileSync(path.join(outsideRoot, 'keep.bin'), Buffer.alloc(9))
    const linkPath = path.join(cacheRoot, 'runtime', 'outside-link')
    try {
      fs.symlinkSync(outsideRoot, linkPath, 'junction')
    } catch (error) {
      if (typeof error === 'object' && error !== null && 'code' in error && (error.code === 'EPERM' || error.code === 'EACCES')) return
      throw error
    }
    const store = new DesktopCacheStore(cacheRoot)

    await expect(store.clear({ scope: 'runtime' })).resolves.toMatchObject({ ok: true, scope: 'runtime' })

    expect(fs.existsSync(path.join(outsideRoot, 'keep.bin'))).toBe(true)
  })

  it('rejects unknown scopes and unsafe paths', async () => {
    const store = new DesktopCacheStore(root())

    await expect(store.clear({ scope: 'licenses' as 'runtime' })).rejects.toThrow('allowlisted')
    expect(() => cacheStoreInternals.ensureInside('C:/safe/cache', 'C:/safe/config/activation.json')).toThrow('Unsafe cache path')
  })
})
