import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import type { UpdateDownloadedEvent } from 'electron-updater'
import type { DesktopUpdateState } from '../shared/contracts.js'

export const distributionRepository = { provider: 'github', owner: '0xinmarket', repo: 'OptionMesh' } as const
const qualificationRepository = 'OptionMesh-Release-Qualification'
const installerName = 'OptionMesh-Windows-x64.exe'
const githubRepoPath = `${distributionRepository.owner}/${distributionRepository.repo}`
const githubReleaseRoot = `https://github.com/${githubRepoPath}/releases`
const numericVersion = /^(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})$/
type ReleaseFetch = (url: string, init: RequestInit) => Promise<Response>

function githubInstallerUrl(version: string): string {
  return `${githubReleaseRoot}/download/v${version}/${installerName}`
}

function compareVersions(left: string, right: string): number {
  const [major, minor, patch] = left.split('.').map(Number)
  const [rightMajor, rightMinor, rightPatch] = right.split('.').map(Number)
  return (major! - rightMajor!) || (minor! - rightMinor!) || (patch! - rightPatch!)
}

async function findGitHubBeta(installed: string, fetchRelease: ReleaseFetch) {
  const response = await fetchRelease(`https://api.github.com/repos/${githubRepoPath}/releases?per_page=20`, {
    headers: { Accept: 'application/vnd.github+json' }, redirect: 'error', signal: AbortSignal.timeout(8000)
  })
  if (!response.ok || !numericVersion.test(installed)) throw new Error('Public beta information is unavailable')
  const releases: unknown = await response.json()
  if (!Array.isArray(releases)) throw new Error('Invalid public beta information')
  let latest: { version: string; notes?: string } | undefined
  for (const entry of releases as Array<Record<string, unknown> | null>) {
    if (!entry || entry.draft !== false || entry.prerelease !== true || typeof entry.tag_name !== 'string' || !entry.tag_name.startsWith('v')) continue
    const tag = entry.tag_name
    const version = tag.slice(1)
    if (!numericVersion.test(version) || compareVersions(version, latest?.version ?? installed) <= 0) continue
    const files = Array.isArray(entry.assets) ? (entry.assets as Array<Record<string, unknown> | null>) : []
    const assets = files.filter((asset) => asset?.name === installerName)
    const asset = assets[0]
    if (assets.length !== 1 || asset?.state !== 'uploaded' || typeof asset.size !== 'number' || asset.size <= 0 ||
        asset.browser_download_url !== githubInstallerUrl(version)) continue
    latest = { version, ...(typeof entry.body === 'string' ? { notes: entry.body.slice(0, 4000) } : {}) }
  }
  return latest
}

export interface UpdateAdapter {
  checkForUpdates(): Promise<unknown>
  downloadUpdate(): Promise<unknown>
  verifyReadyUpdate(version: string): Promise<string>
  on(event: string, listener: (...args: unknown[]) => void): unknown
}

export function launchWindowsInstaller(file: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const installer = spawn(file, ['--updated', '/S', '--force-run'], {
      detached: true, stdio: 'ignore', windowsHide: true
    })
    installer.once('error', reject)
    installer.once('spawn', () => {
      installer.unref()
      resolve()
    })
  })
}

export async function verifyUpdatePayload(file: string, expected: { size?: number; sha512: string }): Promise<void> {
  const stat = await fs.promises.lstat(file)
  if (!stat.isFile() || stat.size !== expected.size) throw new Error('Downloaded installer size does not match')
  const hash = createHash('sha512')
  for await (const chunk of fs.createReadStream(file) as AsyncIterable<Buffer>) hash.update(chunk)
  if (hash.digest('base64') !== expected.sha512) throw new Error('Downloaded installer checksum does not match')
}

export function createWindowsUpdater(resourcesPath: string, channel: 'stable' | 'qualification' = 'stable'): UpdateAdapter {
  const configPath = path.join(resourcesPath, 'desktop-updates.json')
  const file = fs.statSync(configPath)
  if (!file.isFile() || file.size > 16_384) throw new Error('Update configuration is unavailable')
  const config = JSON.parse(fs.readFileSync(configPath, 'utf8')) as Record<string, unknown>
  const qualification = channel === 'qualification'
  const allowed = new Set(['provider', 'owner', 'repo', 'publisherName', 'updaterCacheDirName', ...(qualification ? ['private'] : [])])
  if (!config || Object.keys(config).some((key) => !allowed.has(key)) || config.provider !== distributionRepository.provider ||
      config.owner !== distributionRepository.owner || config.repo !== (qualification ? qualificationRepository : distributionRepository.repo) ||
      (qualification && (config.private !== true || !(process.env.GH_TOKEN || process.env.GITHUB_TOKEN))) ||
      !Array.isArray(config.publisherName) || config.publisherName.length === 0 || config.publisherName.length > 8 ||
      config.publisherName.some((name: unknown) => typeof name !== 'string' || !name.trim() || name.length > 256) ||
      config.updaterCacheDirName !== (qualification ? 'optionmesh-terminal-qualification-updater' : 'optionmesh-terminal-updater')) {
    throw new Error('Update identity is not approved')
  }
  const { NsisUpdater } = createRequire(import.meta.url)('electron-updater') as typeof import('electron-updater')
  const updater = new NsisUpdater()
  // JSON is valid YAML; the SDK reads this same file for publisher verification.
  updater.updateConfigPath = configPath
  updater.autoDownload = false
  updater.autoInstallOnAppQuit = false
  updater.allowPrerelease = false
  updater.allowDowngrade = false
  updater.disableWebInstaller = true
  // The official filename is identical across releases. Use the complete verified installer.
  updater.disableDifferentialDownload = true
  updater.logger = null
  const supportsUpdate = updater.isUpdateSupported
  updater.isUpdateSupported = (info) => {
    const file = info.files?.[0]
    if (info.files?.length !== 1 || file?.url !== installerName ||
        typeof file.size !== 'number' || !Number.isSafeInteger(file.size) || file.size <= 0 || file.size >= 2 * 1024 ** 3 ||
        typeof file.sha512 !== 'string' || file.sha512.length !== 88 || Buffer.from(file.sha512, 'base64').length !== 64 ||
        Buffer.from(file.sha512, 'base64').toString('base64') !== file.sha512) {
      throw new Error('Unexpected release asset')
    }
    return supportsUpdate(info)
  }
  let downloaded: UpdateDownloadedEvent | undefined
  updater.on('update-available', () => { downloaded = undefined })
  updater.on('update-downloaded', (event) => { downloaded = event })
  return Object.assign(updater, {
    async verifyReadyUpdate(version: string) {
      if (!downloaded || downloaded.version !== version || path.basename(downloaded.downloadedFile) !== installerName) {
        throw new Error('The downloaded release does not match the offered version')
      }
      const { downloadedFile, files: [file] } = downloaded
      if (!file) throw new Error('Downloaded installer integrity metadata is missing')
      await verifyUpdatePayload(downloadedFile, file)
      // The SDK can reuse an existing cache entry without its download-time signature check.
      if (await updater.verifyUpdateCodeSignature(config.publisherName as string[], downloadedFile) !== null) {
        throw new Error('Downloaded installer publisher is invalid')
      }
      return downloadedFile
    }
  })
}

export class DesktopUpdates {
  private state: DesktopUpdateState
  private active: Promise<DesktopUpdateState> | null = null
  private disposed = false

  constructor(private readonly options: {
    adapter: UpdateAdapter | null
    githubBeta?: { fetch: ReleaseFetch; openExternal(url: string): Promise<void> }
    publish(state: DesktopUpdateState): void
    prepare(): Promise<void>
    recover(message?: string): void
    launchInstaller(file: string): Promise<void>
    quitForUpdate(): void
    installedVersion?: string
    online?(): boolean
  }) {
    this.state = { phase: options.adapter || options.githubBeta ? 'idle' : 'disabled' }
    const adapter = options.adapter
    if (!adapter) return
    adapter.on('update-available', (value) => {
      if (this.state.phase !== 'checking') return
      const { version, releaseNotes } = (value ?? {}) as { version?: unknown; releaseNotes?: unknown }
      if (typeof version !== 'string' || version.length > 64 || !/^\d+\.\d+\.\d+$/.test(version)) {
        this.fail('Update information could not be verified.')
      } else this.set({ phase: 'available', version, ...(typeof releaseNotes === 'string' ? { notes: releaseNotes.slice(0, 4000) } : {}) })
    })
    adapter.on('update-not-available', () => { if (this.state.phase === 'checking') this.set({ phase: 'idle' }) })
    adapter.on('download-progress', (value) => {
      const percent = (value as { percent?: unknown } | null)?.percent
      if (this.state.phase === 'downloading' && typeof percent === 'number' && Number.isFinite(percent)) {
        this.set({ ...this.state, percent: Math.max(0, Math.min(100, percent)) })
      }
    })
    adapter.on('update-downloaded', () => {
      if (this.state.phase === 'downloading') {
        const { version, notes } = this.state
        this.set({ phase: 'downloaded', ...(version ? { version } : {}), ...(notes ? { notes } : {}) })
      }
    })
    adapter.on('error', () => this.fail('Update operation failed. Your installed version is unchanged.'))
  }

  status(): DesktopUpdateState {
    return {
      ...this.state,
      ...(this.options.installedVersion ? { installedVersion: this.options.installedVersion } : {}),
      ...(this.options.githubBeta ? { manualOnGitHub: true } : {})
    }
  }

  private set(state: DesktopUpdateState): void {
    if (this.disposed) return
    this.state = state
    this.options.publish(this.status())
  }

  private fail(message: string): void {
    if (this.disposed) return
    if (this.state.phase === 'installing') this.options.recover(message)
    this.set({ phase: 'error', message })
  }

  private run(action: () => Promise<void>): Promise<DesktopUpdateState> {
    if (this.active) return this.active
    if ((!this.options.adapter && !this.options.githubBeta) || this.disposed) return Promise.resolve(this.status())
    this.active = action().catch(() => this.fail('Update operation failed. Your installed version is unchanged.'))
      .then(() => this.status()).finally(() => { this.active = null })
    return this.active
  }

  check(): Promise<DesktopUpdateState> {
    if (!this.options.githubBeta && ['available', 'downloading', 'downloaded', 'installing'].includes(this.state.phase)) return Promise.resolve(this.status())
    return this.run(async () => {
      if (this.options.online?.() === false) {
        this.set({ phase: 'error', message: 'Offline. Try again when you are connected.' })
        return
      }
      this.set({ phase: 'checking' })
      if (this.options.githubBeta) {
        const latest = await findGitHubBeta(this.options.installedVersion ?? '', this.options.githubBeta.fetch)
        this.set(latest ? { phase: 'available', ...latest } : { phase: 'idle' })
        return
      }
      await this.options.adapter!.checkForUpdates()
      if (this.state.phase === 'checking') this.fail('Update information is unavailable. Try again later.')
    })
  }

  download(): Promise<DesktopUpdateState> {
    if (this.state.phase !== 'available') return Promise.resolve(this.status())
    if (this.active) return this.active.then(() => this.download())
    const { version, notes } = this.state
    return this.run(async () => {
      if (this.options.githubBeta && version) {
        try {
          await this.options.githubBeta.openExternal(githubInstallerUrl(version))
          this.set({ phase: 'available', version, ...(notes ? { notes } : {}) })
        } catch {
          this.set({ ...this.state, message: 'Could not start the installer download. Try again.' })
        }
        return
      }
      this.set({ phase: 'downloading', ...(version ? { version } : {}), ...(notes ? { notes } : {}), percent: 0 })
      await this.options.adapter!.downloadUpdate()
      if (this.state.phase === 'downloading') this.fail('The download could not be verified. Try again later.')
    })
  }

  install(): Promise<DesktopUpdateState> {
    if (this.options.githubBeta || this.state.phase !== 'downloaded' || !this.state.version) return Promise.resolve(this.status())
    if (this.active) return this.active.then(() => this.install())
    const { version, notes } = this.state
    return this.run(async () => {
      const candidate = { ...(version ? { version } : {}), ...(notes ? { notes } : {}) }
      this.set({ phase: 'installing', ...candidate })
      try { await this.options.prepare() } catch {
        this.options.recover()
        this.set({ phase: 'downloaded', ...candidate, message: 'Saving was not confirmed. Finish saving and retry.' })
        return
      }
      if (this.disposed || this.state.phase !== 'installing') { this.options.recover(); return }
      let installer: string
      try { installer = await this.options.adapter!.verifyReadyUpdate(version) } catch {
        this.fail('The update file could not be verified. Check for the update again.')
        return
      }
      if (this.disposed || this.state.phase !== 'installing') { this.options.recover(); return }
      try { await this.options.launchInstaller(installer) } catch {
        this.fail('The update installer could not be started. Try again.')
        return
      }
      this.options.quitForUpdate()
    })
  }

  dispose(): void { this.disposed = true }
}
