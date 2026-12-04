import { createHash } from 'node:crypto'
import fs from 'node:fs'
import fsp from 'node:fs/promises'
import path from 'node:path'
import type { Logger } from './logger.js'

const MANIFEST_FILE = 'cache-seed-manifest.json'
const PAYLOAD_DIR = 'payload'
const MARKER_FILE = '.optionmesh-cache-seed.json'
const MAX_SEED_FILES = 20_000
// The seed is shipped inside the installer. Keep its cost predictable and
// small enough for a first Windows install while still warming the heavy views.
const MAX_SEED_BYTES = 150 * 1024 ** 2

export interface CacheSeedFile {
  path: string
  bytes: number
  sha256: string
}

export interface CacheSeedManifest {
  version: 1
  createdAtUtc: string
  source: string
  totalBytes: number
  fileCount: number
  files: CacheSeedFile[]
}

export interface CacheSeedInstallResult {
  installed: boolean
  reason?: string
  copiedFiles: number
  skippedFiles: number
  bytesCopied: number
}

function ensureRelativePath(relativePath: string): string {
  const normalized = path.normalize(relativePath)
  if (!relativePath || normalized.startsWith('..') || path.isAbsolute(normalized)) {
    throw new Error(`Unsafe cache seed path: ${relativePath}`)
  }
  return normalized
}

function ensureInside(root: string, target: string): string {
  const resolvedRoot = path.resolve(root)
  const resolvedTarget = path.resolve(target)
  const relative = path.relative(resolvedRoot, resolvedTarget)
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) {
    throw new Error(`Unsafe cache seed target: ${resolvedTarget}`)
  }
  return resolvedTarget
}

async function sha256(filePath: string): Promise<string> {
  const hash = createHash('sha256')
  const stream = fs.createReadStream(filePath)
  for await (const chunk of stream as AsyncIterable<Buffer>) hash.update(chunk)
  return hash.digest('hex')
}

function seedId(manifest: CacheSeedManifest): string {
  const hash = createHash('sha256')
  for (const file of manifest.files) {
    hash.update(file.path)
    hash.update('\0')
    hash.update(String(file.bytes))
    hash.update('\0')
    hash.update(file.sha256)
    hash.update('\0')
  }
  return hash.digest('hex')
}

function validateManifest(document: unknown): CacheSeedManifest {
  if (!document || typeof document !== 'object') throw new Error('Cache seed manifest is invalid')
  const manifest = document as Partial<CacheSeedManifest>
  if (manifest.version !== 1 || !Array.isArray(manifest.files)) throw new Error('Cache seed manifest version is unsupported')
  if (!Number.isInteger(manifest.fileCount) || manifest.fileCount !== manifest.files.length) throw new Error('Cache seed file count is invalid')
  if (manifest.files.length > MAX_SEED_FILES) throw new Error('Cache seed contains too many files')
  const totalBytes = Number(manifest.totalBytes)
  if (!Number.isFinite(totalBytes) || totalBytes < 0 || totalBytes > MAX_SEED_BYTES) throw new Error('Cache seed is too large')
  const seen = new Set<string>()
  let observedTotal = 0
  for (const file of manifest.files) {
    if (!file || typeof file !== 'object') throw new Error('Cache seed file entry is invalid')
    ensureRelativePath(file.path)
    const canonicalPath = path.normalize(file.path).toLowerCase()
    if (seen.has(canonicalPath)) throw new Error(`Duplicate cache seed path: ${file.path}`)
    seen.add(canonicalPath)
    if (!Number.isSafeInteger(file.bytes) || file.bytes < 0) throw new Error(`Invalid cache seed size: ${file.path}`)
    observedTotal += file.bytes
    if (observedTotal > MAX_SEED_BYTES) throw new Error('Cache seed is too large')
    if (!/^[a-f0-9]{64}$/i.test(file.sha256)) throw new Error(`Invalid cache seed checksum: ${file.path}`)
  }
  if (observedTotal !== totalBytes) throw new Error('Cache seed byte total is invalid')
  return manifest as CacheSeedManifest
}

async function readManifest(cacheSeedRoot: string): Promise<CacheSeedManifest | null> {
  const manifestPath = path.join(cacheSeedRoot, MANIFEST_FILE)
  try {
    return validateManifest(JSON.parse(await fsp.readFile(manifestPath, 'utf8')))
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null
    throw error
  }
}

async function alreadyInstalled(cacheRoot: string, currentSeedId: string): Promise<boolean> {
  try {
    const marker = JSON.parse(await fsp.readFile(path.join(cacheRoot, MARKER_FILE), 'utf8')) as { seedId?: unknown }
    return marker.seedId === currentSeedId
  } catch {
    return false
  }
}

async function writeMarker(cacheRoot: string, currentSeedId: string, result: CacheSeedInstallResult): Promise<void> {
  const markerPath = path.join(cacheRoot, MARKER_FILE)
  await fsp.writeFile(markerPath, JSON.stringify({
    version: 1,
    seedId: currentSeedId,
    installedAtUtc: new Date().toISOString(),
    copiedFiles: result.copiedFiles,
    skippedFiles: result.skippedFiles,
    bytesCopied: result.bytesCopied
  }), 'utf8')
}

export async function installCacheSeed(cacheRoot: string, cacheSeedRoot: string, logger: Pick<Logger, 'info' | 'warn'>): Promise<CacheSeedInstallResult> {
  const emptyResult: CacheSeedInstallResult = { installed: false, copiedFiles: 0, skippedFiles: 0, bytesCopied: 0 }
  if (!cacheSeedRoot) return { ...emptyResult, reason: 'not-configured' }
  const manifest = await readManifest(cacheSeedRoot)
  if (!manifest || manifest.files.length === 0) return { ...emptyResult, reason: 'empty' }
  const currentSeedId = seedId(manifest)
  if (await alreadyInstalled(cacheRoot, currentSeedId)) return { ...emptyResult, reason: 'already-installed' }

  const payloadRoot = path.join(cacheSeedRoot, PAYLOAD_DIR)
  await fsp.mkdir(cacheRoot, { recursive: true })
  let copiedFiles = 0
  let skippedFiles = 0
  let bytesCopied = 0
  for (const file of manifest.files) {
    const relative = ensureRelativePath(file.path)
    const source = ensureInside(payloadRoot, path.join(payloadRoot, relative))
    const target = ensureInside(cacheRoot, path.join(cacheRoot, relative))
    const sourceStat = await fsp.lstat(source)
    if (!sourceStat.isFile()) throw new Error(`Cache seed entry is not a file: ${file.path}`)
    if (sourceStat.size !== file.bytes) throw new Error(`Cache seed size mismatch: ${file.path}`)
    const observedHash = await sha256(source)
    if (observedHash.toLowerCase() !== file.sha256.toLowerCase()) throw new Error(`Cache seed checksum mismatch: ${file.path}`)
    try {
      await fsp.lstat(target)
      skippedFiles += 1
      continue
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
    }
    await fsp.mkdir(path.dirname(target), { recursive: true })
    await fsp.copyFile(source, target, fs.constants.COPYFILE_EXCL)
    copiedFiles += 1
    bytesCopied += file.bytes
  }
  const result = { installed: copiedFiles > 0, copiedFiles, skippedFiles, bytesCopied }
  await writeMarker(cacheRoot, currentSeedId, result)
  logger.info('Cache seed installation checked', result)
  if (skippedFiles > 0) logger.warn('Cache seed preserved existing user cache files', { skippedFiles })
  return result
}

export const cacheSeedInternals = { ensureRelativePath, ensureInside, seedId, validateManifest }
