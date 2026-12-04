import fs from 'node:fs'
import { promises as fsp } from 'node:fs'
import path from 'node:path'
import type { CacheClearRequest, CacheStatus } from '../shared/contracts.js'

const DEFAULT_SOFT_LIMIT_BYTES = 2.5 * 1024 ** 3
const DEFAULT_HARD_LIMIT_BYTES = 3 * 1024 ** 3

const CLEAR_SCOPES = {
  runtime: ['runtime', 'responses', 'tmp'],
  market: ['raw', 'normalized', 'derived', 'aggregated', 'latest'],
  all: ['runtime', 'responses', 'tmp', 'raw', 'normalized', 'derived', 'aggregated', 'latest']
} as const

type CacheScope = keyof typeof CLEAR_SCOPES
type CacheUsage = { bytes: number; files: number }

const MAX_CACHE_ENTRIES = 250_000
const YIELD_EVERY_ENTRIES = 250

function isMissing(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'code' in error && error.code === 'ENOENT'
}

async function yieldToEventLoop(): Promise<void> {
  await new Promise<void>((resolve) => setImmediate(resolve))
}

function ensureInside(root: string, target: string): string {
  const resolvedRoot = path.resolve(root)
  const resolvedTarget = path.resolve(target)
  const relative = path.relative(resolvedRoot, resolvedTarget)
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) throw new Error('Unsafe cache path')
  return resolvedTarget
}

async function directoryUsage(root: string): Promise<CacheUsage> {
  let bytes = 0
  let files = 0
  if (!fs.existsSync(root)) return { bytes, files }
  const stack = [root]
  let entries = 0
  while (stack.length) {
    const current = stack.pop()
    if (!current) continue
    let children: fs.Dirent[]
    try {
      children = await fsp.readdir(current, { withFileTypes: true })
    } catch (error) {
      if (isMissing(error)) continue
      throw error
    }
    for (const entry of children) {
      const target = path.join(current, entry.name)
      entries += 1
      if (entries > MAX_CACHE_ENTRIES) throw new Error('Cache scan limit exceeded')
      const stat = await fsp.lstat(target)
      if (stat.isDirectory() && !stat.isSymbolicLink()) {
        stack.push(target)
      } else if (stat.isFile() || stat.isSymbolicLink()) {
        bytes += stat.size
        files += 1
      }
      if (entries % YIELD_EVERY_ENTRIES === 0) await yieldToEventLoop()
    }
  }
  return { bytes, files }
}

async function removeDisposableTree(root: string, cacheRoot: string): Promise<CacheUsage> {
  const target = ensureInside(cacheRoot, root)
  let bytes = 0
  let files = 0
  let entries = 0
  let initialStat: fs.Stats
  try {
    initialStat = await fsp.lstat(target)
  } catch (error) {
    if (isMissing(error)) return { bytes, files }
    throw error
  }

  if (!initialStat.isDirectory() || initialStat.isSymbolicLink()) {
    await fsp.unlink(target)
    return { bytes: initialStat.size, files: 1 }
  }

  const stack: Array<{ target: string; visited: boolean }> = [{ target, visited: false }]
  while (stack.length) {
    const current = stack.pop()
    if (!current) continue
    ensureInside(cacheRoot, current.target)
    if (current.visited) {
      await fsp.rmdir(current.target).catch((error: unknown) => {
        if (!isMissing(error)) throw error
      })
      continue
    }

    stack.push({ target: current.target, visited: true })
    let children: fs.Dirent[]
    try {
      children = await fsp.readdir(current.target, { withFileTypes: true })
    } catch (error) {
      if (isMissing(error)) continue
      throw error
    }
    for (const entry of children) {
      const child = ensureInside(cacheRoot, path.join(current.target, entry.name))
      entries += 1
      if (entries > MAX_CACHE_ENTRIES) throw new Error('Cache clear limit exceeded')
      const stat = await fsp.lstat(child)
      if (stat.isDirectory() && !stat.isSymbolicLink()) {
        stack.push({ target: child, visited: false })
      } else {
        await fsp.unlink(child).catch((error: unknown) => {
          if (!isMissing(error)) throw error
        })
        bytes += stat.size
        files += 1
      }
      if (entries % YIELD_EVERY_ENTRIES === 0) await yieldToEventLoop()
    }
  }
  return { bytes, files }
}

export class DesktopCacheStore {
  private readonly cacheRoot: string
  private readonly softLimitBytes: number
  private readonly hardLimitBytes: number
  private operation: Promise<unknown> = Promise.resolve()

  constructor(cacheRoot: string, limits?: { softLimitBytes?: number; hardLimitBytes?: number }) {
    this.cacheRoot = path.resolve(cacheRoot)
    this.softLimitBytes = limits?.softLimitBytes ?? DEFAULT_SOFT_LIMIT_BYTES
    this.hardLimitBytes = limits?.hardLimitBytes ?? DEFAULT_HARD_LIMIT_BYTES
  }

  private enqueue<T>(task: () => Promise<T>): Promise<T> {
    const run = this.operation.then(task, task)
    this.operation = run.then(
      () => undefined,
      () => undefined
    )
    return run
  }

  async status(): Promise<CacheStatus> {
    return this.enqueue(async () => {
      const usage = await directoryUsage(this.cacheRoot)
      return {
        bytes: usage.bytes,
        files: usage.files,
        softLimitBytes: this.softLimitBytes,
        hardLimitBytes: this.hardLimitBytes,
        overSoftLimit: usage.bytes > this.softLimitBytes,
        overHardLimit: usage.bytes > this.hardLimitBytes,
        clearScopes: Object.keys(CLEAR_SCOPES) as CacheScope[]
      }
    })
  }

  usage(): Promise<CacheStatus> {
    return this.status()
  }

  async clear(request: CacheClearRequest): Promise<{ ok: true; removedBytes: number; removedFiles: number; scope: CacheScope }> {
    return this.enqueue(async () => {
      const scope = request.scope
      if (!(scope in CLEAR_SCOPES)) throw new Error(`Cache scope is not allowlisted: ${scope}`)
      let removedBytes = 0
      let removedFiles = 0
      for (const directory of CLEAR_SCOPES[scope]) {
        const removed = await removeDisposableTree(path.join(this.cacheRoot, directory), this.cacheRoot)
        removedBytes += removed.bytes
        removedFiles += removed.files
      }
      await fsp.mkdir(this.cacheRoot, { recursive: true })
      return {
        ok: true,
        removedBytes,
        removedFiles,
        scope
      }
    })
  }
}

export const cacheStoreInternals = { CLEAR_SCOPES, ensureInside, directoryUsage, removeDisposableTree }
