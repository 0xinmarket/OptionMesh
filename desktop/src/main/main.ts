import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { randomUUID } from 'node:crypto'
import { app, BrowserWindow, dialog, ipcMain, net, powerMonitor, protocol, session, shell } from 'electron'
import { registerAppProtocol, registerPrivilegedAppScheme } from './appProtocol.js'
import { ApiBridge } from './apiBridge.js'
import { installCacheSeed } from './cacheSeed.js'
import { DesktopCacheStore } from './cacheStore.js'
import { EngineSupervisor } from './engineSupervisor.js'
import { PreferenceStore } from './preferenceStore.js'
import { loadDesktopReleaseConfig } from './releaseConfig.js'
import { RotatingFileLogger } from './logger.js'
import { createRuntimePaths } from './runtimePaths.js'
import { frontendBuildStatus } from './frontendBuild.js'
import { configureSessionSecurity, configureWindowSecurity, requireTrustedIpcEvent } from './security.js'
import { createWindowsUpdater, DesktopUpdates, launchWindowsInstaller, type UpdateAdapter } from './updates.js'

registerPrivilegedAppScheme(protocol)

const APP_ID = 'com.optionmesh.terminal'
let mainWindow: BrowserWindow | null = null
let supervisor: EngineSupervisor | null = null
let apiBridge: ApiBridge | null = null
let quitting = false
let preparingUpdate = false
let updateExitReady = false
let rendererSaveReady = false
let preparation: { id: string; finish(ok: boolean): void } | null = null
const compiledMainDir = path.dirname(fileURLToPath(import.meta.url))

if (process.platform === 'win32') {
  app.setAppUserModelId(APP_ID)
}
app.enableSandbox()

if (!app.isPackaged && process.env.OPTIONMESH_USER_DATA_ROOT) {
  app.setPath('userData', path.resolve(process.env.OPTIONMESH_USER_DATA_ROOT))
}

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
}

app.on('second-instance', () => {
  if (!mainWindow) return
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.focus()
})

function prepareRendererSave(window: BrowserWindow, reason: 'quit' | 'update') {
  const id = randomUUID()
  const receipt = new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      preparation = null
      reject(new Error('Save receipt timed out'))
    }, 15_000)
    timer.unref()
    preparation = { id, finish: (ok) => {
      clearTimeout(timer)
      preparation = null
      if (ok) resolve(); else reject(new Error('Document has unsaved changes'))
    } }
    try { window.webContents.send('optionmesh:updates:prepare', id, reason) } catch { preparation.finish(false) }
  })
  return {
    receipt,
    cancel: () => {
      if (!window.isDestroyed() && !window.webContents.isDestroyed()) {
        window.webContents.send('optionmesh:updates:prepare', id, 'cancel')
      }
    }
  }
}

function createWindow(icon: string): BrowserWindow {
  const window = new BrowserWindow({
    width: 1440,
    height: 960,
    minWidth: 1024,
    minHeight: 720,
    show: true,
    backgroundColor: '#050505',
    icon,
    webPreferences: {
      preload: path.resolve(compiledMainDir, '..', 'preload', 'preload.cjs'),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true
    }
  })
  configureWindowSecurity(window, shell)
  window.on('close', (event) => {
    if (supervisor && !updateExitReady) {
      event.preventDefault()
      app.quit()
    }
  })
  return window
}

async function boot(): Promise<void> {
  const paths = createRuntimePaths(app)
  const logger = new RotatingFileLogger({ filePath: path.join(paths.logRoot, 'optionmesh-desktop.log') })
  const frontendBuild = frontendBuildStatus(paths.frontendRoot, !app.isPackaged)
  if (!app.isPackaged && frontendBuild.state !== 'CURRENT') logger.warn('Frontend build is stale or unverified; rebuild explicitly', { frontendBuild })
  configureSessionSecurity(session.defaultSession)
  registerAppProtocol(protocol, net, paths.frontendRoot, logger)
  let releaseConfig: ReturnType<typeof loadDesktopReleaseConfig> = null
  try {
    releaseConfig = loadDesktopReleaseConfig({ isPackaged: app.isPackaged, resourcesPath: process.resourcesPath })
  } catch {
    logger.error('Updates disabled: invalid packaged release configuration')
  }

  const detectedDevPython = path.resolve(
    path.dirname(paths.pythonEntryPoint), '..', 'windows', '.venv-build', 'Scripts', 'python.exe'
  )
  const developmentPython = process.env.OPTIONMESH_DEV_PYTHON
    || (!app.isPackaged && fs.existsSync(detectedDevPython) ? detectedDevPython : '')
  const supervisorOptions = { app, paths, logger, ...(developmentPython ? { pythonExecutable: developmentPython } : {}) }
  supervisor = new EngineSupervisor(supervisorOptions)

  const bridge = new ApiBridge(supervisor, fetch, frontendBuild)
  apiBridge = bridge
  bridge.register(ipcMain)
  const preferenceStore = new PreferenceStore(paths.configRoot, logger)
  const cacheStore = new DesktopCacheStore(paths.cacheRoot, {
    softLimitBytes: Number(process.env.OPTIONMESH_CACHE_SOFT_LIMIT_BYTES || 2.5 * 1024 ** 3),
    hardLimitBytes: Number(process.env.OPTIONMESH_CACHE_HARD_LIMIT_BYTES || 3 * 1024 ** 3)
  })
  let updateAdapter: UpdateAdapter | null = null
  const updateChannel = app.isPackaged && process.platform === 'win32' && releaseConfig?.updates.enabled && !releaseConfig.diagnosticUnsigned
    ? releaseConfig.updates.channel
    : undefined
  if (updateChannel && updateChannel !== 'beta') {
    try { updateAdapter = createWindowsUpdater(process.resourcesPath, updateChannel) } catch {
      logger.error('Updates disabled: signed distribution configuration is missing or invalid')
    }
  }
  const updates = new DesktopUpdates({
    adapter: updateAdapter,
    ...(updateChannel === 'beta' ? { githubBeta: { fetch: net.fetch.bind(net), openExternal: shell.openExternal.bind(shell) } } : {}),
    launchInstaller: launchWindowsInstaller,
    quitForUpdate: () => app.quit(),
    installedVersion: app.getVersion(),
    online: () => net.isOnline(),
    publish: (state) => {
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('optionmesh:updates:status', state)
    },
    prepare: async () => {
      if (quitting || !mainWindow || mainWindow.isDestroyed()) throw new Error('No active document for update')
      preparingUpdate = true
      await prepareRendererSave(mainWindow, 'update').receipt
      bridge.setStopping(true)
      await supervisor!.shutdown()
      updateExitReady = true
    },
    recover: (message) => {
      preparingUpdate = false
      if (updateExitReady) {
        logger.warn('Update installation failed after durable shutdown; restarting the installed version')
        dialog.showErrorBox('OptionMesh update could not be installed', message ?? 'Restarting the currently installed version.')
        app.relaunch()
        app.exit(0)
        return
      }
      updateExitReady = false
      if (!quitting) bridge.setStopping(false)
    }
  })
  for (const [name, action] of Object.entries({
    status: () => {
      // The terminal subscribes to save requests before its initial status call.
      rendererSaveReady = true
      return updates.status()
    },
    check: () => updates.check(),
    download: () => updates.download(),
    install: () => updates.install()
  })) {
    ipcMain.handle(`optionmesh:updates:${name}`, (event) => { requireTrustedIpcEvent(event); return action() })
  }
  ipcMain.handle('optionmesh:updates:prepared', (event, id: unknown, ok: unknown) => {
    requireTrustedIpcEvent(event)
    if (typeof id === 'string' && typeof ok === 'boolean' && preparation?.id === id) preparation.finish(ok)
  })
  ipcMain.handle('optionmesh:preferences:get', (event, request: { namespace: string; key: string }) => {
    requireTrustedIpcEvent(event)
    return { value: preferenceStore.get(request.namespace, request.key) }
  })
  ipcMain.handle('optionmesh:preferences:set', (event, request: { namespace: string; key: string; value: unknown }) => {
    requireTrustedIpcEvent(event)
    return preferenceStore.set(request.namespace, request.key, request.value)
  })
  ipcMain.handle('optionmesh:preferences:export', (event) => {
    requireTrustedIpcEvent(event)
    return preferenceStore.export()
  })
  ipcMain.handle('optionmesh:preferences:import', (event, document: Parameters<PreferenceStore['import']>[0]) => {
    requireTrustedIpcEvent(event)
    return preferenceStore.import(document)
  })
  ipcMain.handle('optionmesh:cache:status', (event) => {
    requireTrustedIpcEvent(event)
    return cacheStore.status()
  })
  ipcMain.handle('optionmesh:cache:usage', (event) => {
    requireTrustedIpcEvent(event)
    return cacheStore.usage()
  })
  ipcMain.handle('optionmesh:cache:clear', (event, request: { scope: 'runtime' | 'market' | 'all' }) => {
    requireTrustedIpcEvent(event)
    return cacheStore.clear(request)
  })
  ipcMain.on('optionmesh:network-changed', (event) => {
    try {
      requireTrustedIpcEvent(event)
      void supervisor?.onResumeOrNetworkChange()
    } catch {
      logger.warn('Rejected network-change IPC from untrusted sender')
    }
  })

  mainWindow = createWindow(paths.appIcon)
  void installCacheSeed(paths.cacheRoot, paths.cacheSeedRoot, logger)
    .then(() => { if (!quitting && !updateExitReady) return supervisor?.start() })
    .catch((error: unknown) => {
      logger.error('Engine supervisor failed to start', { error: error instanceof Error ? error.message : String(error) })
    })
  await mainWindow.loadURL('app://optionmesh/index.html')
  if (updateAdapter || updateChannel === 'beta') {
    const check = () => { if (net.isOnline()) void updates.check() }
    const firstCheck = setTimeout(check, 3_000)
    const subsequentChecks = setInterval(check, 6 * 60 * 60 * 1000)
    firstCheck.unref()
    subsequentChecks.unref()
    app.once('will-quit', () => { clearTimeout(firstCheck); clearInterval(subsequentChecks); updates.dispose() })
  }

  powerMonitor.on('resume', () => {
    void supervisor?.onResumeOrNetworkChange()
  })
}

app.whenReady().then(boot).catch((error: unknown) => {
  console.error('OptionMesh desktop boot failed', error)
  app.exit(1)
})

app.on('before-quit', (event) => {
  if (updateExitReady) return
  if (!supervisor) return
  event.preventDefault()
  if (quitting || preparingUpdate) return
  quitting = true
  const current = supervisor
  const save = rendererSaveReady && mainWindow && !mainWindow.isDestroyed()
    ? prepareRendererSave(mainWindow, 'quit')
    : null
  void (save?.receipt ?? Promise.resolve()).then(() => {
    apiBridge?.setStopping(true)
    return current.shutdown()
  }).then(
    () => {
      supervisor = null
      app.exit(0)
    },
    (error: unknown) => {
      console.error('OptionMesh could not shut down cleanly', error)
      quitting = false
      apiBridge?.setStopping(false)
      save?.cancel()
      dialog.showErrorBox('OptionMesh could not finish saving',
        'The terminal is still open. Check that your Academy notes and preferences are saved, then close again. If the problem persists, check the available disk space and the local diagnostics.')
    }
  )
})

app.on('window-all-closed', () => {
  app.quit()
})
