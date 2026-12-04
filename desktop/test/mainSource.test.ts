import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import vm from 'node:vm'
import { transpileModule } from 'typescript'

const mainSource = fs.readFileSync(path.join(process.cwd(), 'src/main/main.ts'), 'utf8')

it('cache seeding does not block the window and remains required before engine start', () => {
  expect(mainSource).not.toContain('await installCacheSeed(paths.cacheRoot, paths.cacheSeedRoot, logger)')
  expect(mainSource).toContain('void installCacheSeed(paths.cacheRoot, paths.cacheSeedRoot, logger)')
  expect(mainSource).toContain('if (!quitting && !updateExitReady) return supervisor?.start()')
})

describe('main process assembly', () => {
  it('registers sensitive IPC handlers before loading app:// into the visible shell', () => {
    expect(mainSource.indexOf('bridge.register(ipcMain)')).toBeGreaterThan(-1)
    expect(mainSource.indexOf("ipcMain.handle('optionmesh:preferences:get'")).toBeGreaterThan(-1)
    expect(mainSource.indexOf("ipcMain.handle('optionmesh:cache:status'")).toBeGreaterThan(-1)
    expect(mainSource.indexOf("await mainWindow.loadURL('app://optionmesh/index.html')")).toBeGreaterThan(-1)
    expect(mainSource.indexOf('bridge.register(ipcMain)')).toBeLessThan(mainSource.indexOf("await mainWindow.loadURL('app://optionmesh/index.html')"))
    expect(mainSource.indexOf("ipcMain.handle('optionmesh:preferences:get'")).toBeLessThan(mainSource.indexOf("await mainWindow.loadURL('app://optionmesh/index.html')"))
    expect(mainSource.indexOf("ipcMain.handle('optionmesh:cache:status'")).toBeLessThan(mainSource.indexOf("await mainWindow.loadURL('app://optionmesh/index.html')"))
  })

  it('starts the engine without an activation IPC or service', () => {
    expect(mainSource).not.toMatch(/LicenseStore|optionmesh:activation:|OPTIONMESH_LICENSE_ENDPOINT/)
    expect(mainSource).toContain('new ApiBridge(supervisor, fetch, frontendBuild)')
    expect(mainSource.indexOf('void installCacheSeed')).toBeLessThan(mainSource.indexOf("await mainWindow.loadURL('app://optionmesh/index.html')"))
  })

  it('creates a sandboxed isolated BrowserWindow without Node integration', () => {
    expect(mainSource).toContain('app.enableSandbox()')
    expect(mainSource).toContain("fileURLToPath(import.meta.url)")
    expect(mainSource).toContain("path.resolve(compiledMainDir, '..', 'preload', 'preload.cjs')")
    expect(mainSource).toContain('icon,')
    expect(mainSource).toContain('sandbox: true')
    expect(mainSource).toContain('contextIsolation: true')
    expect(mainSource).toContain('nodeIntegration: false')
  })

  it('sets a stable Windows AppUserModelID for taskbar grouping and shortcuts', () => {
    expect(mainSource).toContain("const APP_ID = 'com.optionmesh.terminal'")
    expect(mainSource).toContain('app.setAppUserModelId(APP_ID)')
  })

  it('only enables updates for a packaged Windows distribution', () => {
    expect(mainSource).toContain('loadDesktopReleaseConfig')
    expect(mainSource).toContain("app.isPackaged && process.platform === 'win32' && releaseConfig?.updates.enabled && !releaseConfig.diagnosticUnsigned")
  })

  it('auto-detects the isolated Windows build environment in development', () => {
    expect(mainSource).toContain("'.venv-build', 'Scripts', 'python.exe'")
    expect(mainSource).toContain('fs.existsSync(detectedDevPython)')
    expect(mainSource).toContain('OPTIONMESH_DEV_PYTHON')
  })

  it('keeps the window and engine available if durable shutdown cannot be confirmed', () => {
    expect(mainSource).toContain("console.error('OptionMesh could not shut down cleanly', error)")
    expect(mainSource).toContain('quitting = false')
    expect(mainSource).toContain('apiBridge?.setStopping(false)')
    expect(mainSource).toContain("dialog.showErrorBox('OptionMesh could not finish saving'")
  })

  it.each([false, true])('exits only after confirmed shutdown; refusal preserves runtime (refused=%s)', async (refused) => {
    const handlers = new Map<string, (event: { preventDefault(): void }) => void>()
    const current = { shutdown: vi.fn(async () => { if (refused) throw new Error('pending facts') }) }
    const context = {
      supervisor: current as typeof current | null, quitting: false, preparingUpdate: false, updateExitReady: false, rendererSaveReady: false,
      apiBridge: { setStopping: vi.fn() }, dialog: { showErrorBox: vi.fn() },
      console: { error: vi.fn() },
      app: { on: (name: string, handler: (event: { preventDefault(): void }) => void) => handlers.set(name, handler), exit: vi.fn(), quit: vi.fn() },
    }
    const source = mainSource.slice(mainSource.indexOf("app.on('before-quit'"))
    vm.runInNewContext(transpileModule(source, {}).outputText, context)
    const event = { preventDefault: vi.fn() }
    handlers.get('before-quit')!(event)
    handlers.get('before-quit')!(event)
    await new Promise<void>((resolve) => setImmediate(resolve))
    expect(event.preventDefault).toHaveBeenCalledTimes(2)
    expect(current.shutdown).toHaveBeenCalledTimes(1)
    if (refused) {
      expect(context.supervisor).toBe(current)
      expect(context.quitting).toBe(false)
      expect(context.app.exit).not.toHaveBeenCalled()
      expect(context.dialog.showErrorBox).toHaveBeenCalledTimes(1)
      expect(context.apiBridge.setStopping).toHaveBeenLastCalledWith(false)
    } else {
      expect(context.supervisor).toBeNull()
      expect(context.app.exit).toHaveBeenCalledWith(0)
    }
  })

  it.each([false, true])('waits for the renderer before stopping the engine (saved=%s)', async (saved) => {
    let finish!: (saved: boolean) => void
    const receipt = new Promise<void>((resolve, reject) => {
      finish = (ok) => { if (ok) resolve(); else reject(new Error('Unsaved Academy draft')) }
    })
    const cancel = vi.fn()
    const window = { isDestroyed: () => false }
    const context = {
      app: { on: vi.fn(), exit: vi.fn() },
      supervisor: { shutdown: vi.fn(async () => undefined) },
      mainWindow: window, quitting: false, preparingUpdate: false, updateExitReady: false, rendererSaveReady: true,
      prepareRendererSave: vi.fn(() => ({ receipt, cancel })),
      apiBridge: { setStopping: vi.fn() }, dialog: { showErrorBox: vi.fn() }, console: { error: vi.fn() }
    }
    const source = mainSource.slice(mainSource.indexOf("app.on('before-quit'"))
    vm.runInNewContext(transpileModule(source, {}).outputText, context)
    const onQuit = context.app.on.mock.calls.find(([name]) => name === 'before-quit')![1] as (event: { preventDefault(): void }) => void
    const current = context.supervisor
    onQuit({ preventDefault: vi.fn() })
    expect(context.prepareRendererSave).toHaveBeenCalledWith(window, 'quit')
    expect(current.shutdown).not.toHaveBeenCalled()
    expect(context.apiBridge.setStopping).not.toHaveBeenCalled()
    finish(saved)
    await new Promise<void>((resolve) => setImmediate(resolve))
    if (saved) {
      expect(current.shutdown).toHaveBeenCalledTimes(1)
      expect(context.app.exit).toHaveBeenCalledWith(0)
    } else {
      expect(current.shutdown).not.toHaveBeenCalled()
      expect(context.app.exit).not.toHaveBeenCalled()
      expect(cancel).toHaveBeenCalledOnce()
      expect(context.quitting).toBe(false)
    }
  })

  it('propagates fatal boot errors instead of leaving a headless process', () => {
    expect(mainSource).toContain('app.whenReady().then(boot).catch')
    expect(mainSource).toContain("console.error('OptionMesh desktop boot failed', error)")
    expect(mainSource).toContain('app.exit(1)')
  })
})
