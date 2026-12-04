import { createHash } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { installCacheSeed, cacheSeedInternals, type CacheSeedManifest } from '../src/main/cacheSeed.js'
import { MemoryLogger } from '../src/main/logger.js'

const roots: string[] = []

function root(prefix: string): string {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), prefix))
  roots.push(directory)
  return directory
}

function hash(value: string | Buffer): string {
  return createHash('sha256').update(value).digest('hex')
}

function writeSeed(seedRoot: string, files: Record<string, string>): CacheSeedManifest {
  const payloadRoot = path.join(seedRoot, 'payload')
  const entries = Object.entries(files).map(([relativePath, content]) => {
    const target = path.join(payloadRoot, relativePath)
    fs.mkdirSync(path.dirname(target), { recursive: true })
    fs.writeFileSync(target, content)
    return { path: relativePath, bytes: Buffer.byteLength(content), sha256: hash(content) }
  })
  const manifest: CacheSeedManifest = {
    version: 1,
    createdAtUtc: '2026-09-09T00:00:00.000Z',
    source: 'unit-test',
    totalBytes: entries.reduce((total, file) => total + file.bytes, 0),
    fileCount: entries.length,
    files: entries,
  }
  fs.writeFileSync(path.join(seedRoot, 'cache-seed-manifest.json'), JSON.stringify(manifest))
  return manifest
}

afterEach(() => {
  for (const directory of roots.splice(0)) fs.rmSync(directory, { recursive: true, force: true })
})

describe('cache seed installation', () => {
  it('copies verified seed files into the user cache and records a marker', async () => {
    const seedRoot = root('optionmesh-seed-')
    const cacheRoot = root('optionmesh-cache-')
    writeSeed(seedRoot, { 'latest/derived/all/market_trades/latest.parquet': 'seed-data' })

    const result = await installCacheSeed(cacheRoot, seedRoot, new MemoryLogger())

    expect(result).toMatchObject({ installed: true, copiedFiles: 1, skippedFiles: 0, bytesCopied: 9 })
    expect(fs.readFileSync(path.join(cacheRoot, 'latest/derived/all/market_trades/latest.parquet'), 'utf8')).toBe('seed-data')
    expect(JSON.parse(fs.readFileSync(path.join(cacheRoot, '.optionmesh-cache-seed.json'), 'utf8'))).toMatchObject({ version: 1 })
  })

  it('does not overwrite existing user cache files', async () => {
    const seedRoot = root('optionmesh-seed-')
    const cacheRoot = root('optionmesh-cache-')
    writeSeed(seedRoot, { 'latest/raw/binance/trades/latest.json': 'seed-data' })
    const existing = path.join(cacheRoot, 'latest/raw/binance/trades/latest.json')
    fs.mkdirSync(path.dirname(existing), { recursive: true })
    fs.writeFileSync(existing, 'user-data')

    const result = await installCacheSeed(cacheRoot, seedRoot, new MemoryLogger())

    expect(result).toMatchObject({ installed: false, copiedFiles: 0, skippedFiles: 1 })
    expect(fs.readFileSync(existing, 'utf8')).toBe('user-data')
  })

  it('rejects unsafe manifest paths', () => {
    expect(() => cacheSeedInternals.validateManifest({
      version: 1,
      createdAtUtc: '2026-09-09T00:00:00.000Z',
      source: 'unit-test',
      totalBytes: 1,
      fileCount: 1,
      files: [{ path: '../outside.txt', bytes: 1, sha256: hash('x') }],
    })).toThrow('Unsafe cache seed path')
  })

  it('rejects duplicate paths and inconsistent byte totals', () => {
    const entry = { path: 'latest/raw/binance/trades/latest.json', bytes: 1, sha256: hash('x') }
    expect(() => cacheSeedInternals.validateManifest({
      version: 1,
      createdAtUtc: '2026-09-09T00:00:00.000Z',
      source: 'unit-test',
      totalBytes: 2,
      fileCount: 2,
      files: [entry, { ...entry, path: entry.path.toUpperCase() }],
    })).toThrow('Duplicate cache seed path')
    expect(() => cacheSeedInternals.validateManifest({
      version: 1,
      createdAtUtc: '2026-09-09T00:00:00.000Z',
      source: 'unit-test',
      totalBytes: 2,
      fileCount: 1,
      files: [entry],
    })).toThrow('Cache seed byte total is invalid')
  })

  it('enforces the 150 MiB installer seed budget', () => {
    expect(() => cacheSeedInternals.validateManifest({
      version: 1,
      createdAtUtc: '2026-09-09T00:00:00.000Z',
      source: 'unit-test',
      totalBytes: 150 * 1024 ** 2 + 1,
      fileCount: 1,
      files: [{ path: 'runtime/views/oversized.json', bytes: 150 * 1024 ** 2 + 1, sha256: hash('x') }],
    })).toThrow('Cache seed is too large')
  })
})
