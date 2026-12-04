import { createHash, randomUUID } from 'node:crypto'
import { EventEmitter } from 'node:events'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { createWindowsUpdater, DesktopUpdates, launchWindowsInstaller, verifyUpdatePayload } from '../src/main/updates.js'

function fixture() {
  const installer = 'OptionMesh-Windows-x64.exe'
  const adapter = Object.assign(new EventEmitter(), {
    checkForUpdates: vi.fn(async () => { adapter.emit('update-available', { version: '0.1.3' }) }),
    downloadUpdate: vi.fn(async () => { adapter.emit('download-progress', { percent: 60 }); adapter.emit('update-downloaded') }),
    verifyReadyUpdate: vi.fn(async () => installer),
  })
  const prepare = vi.fn(async () => undefined)
  const recover = vi.fn()
  const publish = vi.fn()
  const launchInstaller = vi.fn<(file: string) => Promise<void>>(async () => undefined)
  const quitForUpdate = vi.fn()
  const service = new DesktopUpdates({ adapter, prepare, recover, publish, launchInstaller, quitForUpdate })
  return { adapter, prepare, recover, publish, service, launchInstaller, quitForUpdate, installer }
}

describe('Windows update preparation', () => {
  it('opens only the exact installer of the newest published beta', async () => {
    const repo = 'https://github.com/0xinmarket/OptionMesh/releases'
    const release = (version: string) => ({
      tag_name: `v${version}`, body: 'Beta notes', draft: false, prerelease: true,
      assets: [{ name: 'OptionMesh-Windows-x64.exe', state: 'uploaded', size: 10,
        browser_download_url: `${repo}/download/v${version}/OptionMesh-Windows-x64.exe` }]
    })
    const fetch = vi.fn(async () => new Response(JSON.stringify([
      { ...release('0.2.0'), draft: true }, { ...release('0.3.0'), prerelease: false },
      { ...release('0.4.0'), assets: [{ ...release('0.4.0').assets[0], browser_download_url: 'https://example.test/installer.exe' }] },
      { ...release('0.5.0'), assets: release('0.6.0').assets },
      release('0.1.9'), release('0.1.10'), release('0.1.4')
    ])))
    const openExternal = vi.fn(async () => undefined)
    const prepare = vi.fn(async () => undefined)
    const launchInstaller = vi.fn()
    const service = new DesktopUpdates({ adapter: null, installedVersion: '0.1.5', githubBeta: { fetch, openExternal },
      prepare, launchInstaller, publish: vi.fn(), recover: vi.fn(), quitForUpdate: vi.fn() })

    expect(await service.check()).toMatchObject({ phase: 'available', manualOnGitHub: true, version: '0.1.10', notes: 'Beta notes' })
    expect(fetch).toHaveBeenCalledWith('https://api.github.com/repos/0xinmarket/OptionMesh/releases?per_page=20',
      expect.objectContaining({ redirect: 'error' }))
    expect(openExternal).not.toHaveBeenCalled()
    expect(await service.download()).toMatchObject({ phase: 'available', version: '0.1.10' })
    expect(openExternal).toHaveBeenCalledExactlyOnceWith(`${repo}/download/v0.1.10/OptionMesh-Windows-x64.exe`)
    await service.install()
    expect(prepare).not.toHaveBeenCalled()
    expect(launchInstaller).not.toHaveBeenCalled()
  })

  it('keeps the beta retry available after an unavailable or empty public feed', async () => {
    const fetch = vi.fn(async () => new Response('[]')).mockResolvedValueOnce(new Response(null, { status: 404 }))
    const openExternal = vi.fn(async () => undefined)
    const service = new DesktopUpdates({ adapter: null, installedVersion: '0.1.5', githubBeta: { fetch, openExternal },
      prepare: vi.fn(), launchInstaller: vi.fn(), publish: vi.fn(), recover: vi.fn(), quitForUpdate: vi.fn() })
    expect(await service.check()).toMatchObject({ phase: 'error', manualOnGitHub: true })
    expect(await service.check()).toMatchObject({ phase: 'idle', manualOnGitHub: true })
    expect(openExternal).not.toHaveBeenCalled()
  })

  it('keeps unconfigured builds inert', async () => {
    const prepare = vi.fn()
    const service = new DesktopUpdates({ adapter: null, prepare, recover: vi.fn(), publish: vi.fn(), launchInstaller: vi.fn(), quitForUpdate: vi.fn() })
    expect(await service.check()).toEqual({ phase: 'disabled' })
    expect(await service.download()).toEqual({ phase: 'disabled' })
    expect(await service.install()).toEqual({ phase: 'disabled' })
    expect(prepare).not.toHaveBeenCalled()
  })

  it('does not download on discovery, or install on download, and drains before installing', async () => {
    const f = fixture()
    await f.service.check()
    expect(f.service.status()).toEqual({ phase: 'available', version: '0.1.3' })
    expect(f.adapter.downloadUpdate).not.toHaveBeenCalled()
    await f.service.download()
    expect(f.service.status()).toEqual({ phase: 'downloaded', version: '0.1.3' })
    expect(f.launchInstaller).not.toHaveBeenCalled()
    await f.service.install()
    expect(f.prepare.mock.invocationCallOrder[0]).toBeLessThan(f.adapter.verifyReadyUpdate.mock.invocationCallOrder[0]!)
    expect(f.adapter.verifyReadyUpdate.mock.invocationCallOrder[0]).toBeLessThan(f.launchInstaller.mock.invocationCallOrder[0]!)
    expect(f.launchInstaller.mock.invocationCallOrder[0]).toBeLessThan(f.quitForUpdate.mock.invocationCallOrder[0]!)
    expect(f.adapter.verifyReadyUpdate).toHaveBeenCalledExactlyOnceWith('0.1.3')
    expect(f.launchInstaller).toHaveBeenCalledExactlyOnceWith(f.installer)
  })

  it('shares concurrent checks and ignores a late discovery while downloading', async () => {
    const f = fixture()
    let complete!: () => void
    f.adapter.checkForUpdates.mockImplementation(() => new Promise<void>((resolve) => { complete = resolve }))
    const a = f.service.check()
    const b = f.service.check()
    expect(f.adapter.checkForUpdates).toHaveBeenCalledTimes(1)
    f.adapter.emit('update-available', { version: '0.1.3' })
    const download = f.service.download()
    complete()
    await Promise.all([a, b, download])
    f.adapter.emit('update-available', { version: '0.1.2' })
    expect(f.service.status()).toEqual({ phase: 'downloaded', version: '0.1.3' })
    expect(f.adapter.downloadUpdate).toHaveBeenCalledTimes(1)
  })

  it('keeps the downloaded candidate when saving is refused, without installation', async () => {
    const f = fixture()
    await f.service.check(); await f.service.download()
    f.prepare.mockRejectedValueOnce(new Error('writer refused'))
    await f.service.install()
    expect(f.service.status()).toMatchObject({ phase: 'downloaded', message: expect.stringContaining('Saving was not confirmed') })
    expect(f.launchInstaller).not.toHaveBeenCalled()
    expect(f.quitForUpdate).not.toHaveBeenCalled()
    expect(f.recover).toHaveBeenCalledTimes(1)
    await f.service.install()
    expect(f.launchInstaller).toHaveBeenCalledTimes(1)
  })

  it('recovers after an installation error and never exposes raw diagnostic content', async () => {
    const f = fixture()
    await f.service.check(); await f.service.download()
    f.launchInstaller.mockRejectedValueOnce(new Error('secret-token/path'))
    await f.service.install()
    expect(f.recover).toHaveBeenCalledExactlyOnceWith('The update installer could not be started. Try again.')
    expect(f.quitForUpdate).not.toHaveBeenCalled()
    expect(f.service.status().phase).toBe('error')
    expect(JSON.stringify(f.service.status())).not.toContain('secret-token')
  })

  it('waits for Windows to start the installer before quitting', async () => {
    const f = fixture()
    await f.service.check(); await f.service.download()
    let reportStarted!: () => void
    const requested = new Promise<void>((resolve) => {
      f.launchInstaller.mockImplementationOnce(() => {
        const started = new Promise<void>((acknowledge) => { reportStarted = acknowledge })
        resolve()
        return started
      })
    })
    const installing = f.service.install()
    await requested
    expect(f.quitForUpdate).not.toHaveBeenCalled()
    reportStarted()
    await installing
    expect(f.quitForUpdate).toHaveBeenCalledTimes(1)
  })

  it('rejects a process launch that the OS does not start', async () => {
    const missing = path.join(os.tmpdir(), `optionmesh-no-installer-${randomUUID()}.exe`)
    await expect(launchWindowsInstaller(missing)).rejects.toMatchObject({ code: 'ENOENT' })
  })

  it('refuses to start the installer if its cached file changed after download', async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-update-content-'))
    try {
      const f = fixture()
      const file = path.join(root, 'OptionMesh-Windows-x64.exe')
      const payload = Buffer.from('synthetic candidate')
      const expected = { size: payload.length, sha512: createHash('sha512').update(payload).digest('base64') }
      fs.writeFileSync(file, payload)
      await verifyUpdatePayload(file, expected)
      await f.service.check()
      await f.service.download()
      f.prepare.mockImplementationOnce(async () => { fs.writeFileSync(file, Buffer.alloc(payload.length)) })
      f.adapter.verifyReadyUpdate.mockImplementationOnce(async () => {
        await verifyUpdatePayload(file, expected)
        return file
      })
      expect(await f.service.install()).toMatchObject({ phase: 'error', message: expect.stringContaining('could not be verified') })
      expect(f.launchInstaller).not.toHaveBeenCalled()
      expect(f.quitForUpdate).not.toHaveBeenCalled()
      expect(f.recover).toHaveBeenCalledTimes(1)
    } finally { fs.rmSync(root, { recursive: true, force: true }) }
  })

  it('handles empty metadata, rejection and malformed progress without fabricated success', async () => {
    const f = fixture()
    f.adapter.checkForUpdates.mockImplementationOnce(async () => { f.adapter.emit('update-available', {}) })
    expect((await f.service.check()).phase).toBe('error')
    f.adapter.checkForUpdates.mockRejectedValueOnce(new Error('offline'))
    expect((await f.service.check()).phase).toBe('error')
    await f.service.check()
    f.adapter.downloadUpdate.mockImplementationOnce(async () => { f.adapter.emit('download-progress', { percent: NaN }) })
    expect((await f.service.download()).phase).toBe('error')
    expect(f.launchInstaller).not.toHaveBeenCalled()
  })

  it('ignores events after disposal', async () => {
    const f = fixture()
    f.service.dispose()
    f.adapter.emit('error', new Error('late'))
    await f.service.check()
    expect(f.publish).not.toHaveBeenCalled()
  })

  it('fails closed without pinned publisher and repository configuration', () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-updates-test-'))
    try {
      expect(() => createWindowsUpdater(root)).toThrow()
      for (const config of [
        { provider: 'generic', url: 'https://attacker.invalid' },
        { provider: 'github', owner: '0xinmarket', repo: 'OptionMesh-Releases', publisherName: [] },
        { provider: 'github', owner: '0xinmarket', repo: 'OptionMesh-Releases', publisherName: ['Publisher'], token: 'secret' },
      ]) {
        fs.writeFileSync(path.join(root, 'desktop-updates.json'), JSON.stringify(config))
        expect(() => createWindowsUpdater(root)).toThrow('identity is not approved')
      }
    } finally { fs.rmSync(root, { recursive: true, force: true }) }
  })
})
