import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export interface ElectronAppPaths {
  isPackaged: boolean
  getPath(name: 'userData'): string
}

export interface DesktopRuntimePaths {
  userDataRoot: string
  dataRoot: string
  cacheRoot: string
  configRoot: string
  logRoot: string
  frontendRoot: string
  engineExecutable: string
  pythonEntryPoint: string
  appIcon: string
  cacheSeedRoot: string
}

function repoRootFromSource(): string {
  return path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..')
}

function ensureDirectory(directory: string): string {
  fs.mkdirSync(directory, { recursive: true })
  return directory
}

export function createRuntimePaths(app: ElectronAppPaths, resourcesPath = process.resourcesPath): DesktopRuntimePaths {
  if (process.platform !== 'win32' && process.env.OPTIONMESH_DESKTOP_ALLOW_NON_WINDOWS !== '1') {
    throw new Error('OptionMesh desktop shell is supported only on Windows x64 for this pilot')
  }

  const userDataRoot = path.resolve(app.getPath('userData'))
  const dataRoot = ensureDirectory(path.join(userDataRoot, 'data'))
  const cacheRoot = ensureDirectory(path.join(userDataRoot, 'cache'))
  const configRoot = ensureDirectory(path.join(userDataRoot, 'config'))
  const logRoot = ensureDirectory(path.join(userDataRoot, 'logs'))

  if (app.isPackaged) {
    return {
      userDataRoot,
      dataRoot,
      cacheRoot,
      configRoot,
      logRoot,
      frontendRoot: path.join(resourcesPath, 'frontend'),
      engineExecutable: path.join(resourcesPath, 'engine', 'optionmesh-engine.exe'),
      pythonEntryPoint: '',
      appIcon: path.join(resourcesPath, 'icon.png'),
      cacheSeedRoot: path.join(resourcesPath, 'cache-seed')
    }
  }

  const repoRoot = repoRootFromSource()
  const cacheSeedRoot = process.env.OPTIONMESH_CACHE_SEED_ROOT
    ? path.resolve(process.env.OPTIONMESH_CACHE_SEED_ROOT)
    : ''
  return {
    userDataRoot,
    dataRoot,
    cacheRoot,
    configRoot,
    logRoot,
    frontendRoot: path.join(repoRoot, 'frontend-v2', 'dist'),
    engineExecutable: '',
    pythonEntryPoint: path.join(repoRoot, 'packaging', 'python', 'entrypoint.py'),
    appIcon: path.join(repoRoot, 'desktop', 'build', 'icons', 'optionmesh-desktop-flux-white.png'),
    cacheSeedRoot
  }
}
