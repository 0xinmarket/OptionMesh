import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createHash } from 'node:crypto'
import { expect, test } from 'vitest'
import { frontendBuildStatus } from '../src/main/frontendBuild.js'

test('checks compiled assets and development sources without rebuilding', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-build-'))
  const dist = path.join(root, 'dist')
  try {
    fs.mkdirSync(dist)
    fs.writeFileSync(path.join(root, 'source.ts'), 'current')
    fs.writeFileSync(path.join(dist, 'entry.js'), 'asset')
    const hash = (text: string) => createHash('sha256').update(text).digest('hex')
    fs.writeFileSync(path.join(dist, 'build-identity.json'), JSON.stringify({ version: 1, compiled_at: '2026-10-01T00:00:00Z',
      source_sha256: hash('identity'), sources: { 'source.ts': hash('current') }, assets: { 'entry.js': hash('asset') } }))
    expect(frontendBuildStatus(dist, true).state).toBe('CURRENT')
    fs.writeFileSync(path.join(root, 'source.ts'), 'changed')
    expect(frontendBuildStatus(dist, true).state).toBe('STALE')
    expect(frontendBuildStatus(dist, false).state).toBe('CURRENT')
    fs.writeFileSync(path.join(dist, 'entry.js'), 'changed')
    expect(frontendBuildStatus(dist, false).state).toBe('STALE')
    fs.unlinkSync(path.join(dist, 'build-identity.json'))
    expect(frontendBuildStatus(dist, true).state).toBe('UNVERIFIED')
  } finally { fs.rmSync(root, { recursive: true, force: true }) }
})
