import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'

export interface FrontendBuildStatus {
  state: 'CURRENT' | 'STALE' | 'UNVERIFIED'
  compiledAt?: string
  sourceSha256?: string
  assets?: string[]
}

/** Read once at boot; diagnostics never compile or change the frontend. */
export function frontendBuildStatus(frontendRoot: string, development: boolean): FrontendBuildStatus {
  try {
    const manifest = JSON.parse(fs.readFileSync(path.join(frontendRoot, 'build-identity.json'), 'utf8')) as Partial<{
      version: number; compiled_at: string; source_sha256: string
      assets: Record<string, string>; sources: Record<string, string>
    }>
    if (manifest.version !== 1 || typeof manifest.compiled_at !== 'string'
      || typeof manifest.source_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(manifest.source_sha256)
      || !manifest.assets || !manifest.sources) return { state: 'UNVERIFIED' }
    const safe = (name: string) => !path.isAbsolute(name) && !name.split(/[\\/]/).some((part) => part === '..')
    const matches = (root: string, entries: Record<string, string>) => Object.entries(entries).every(([name, digest]) =>
      safe(name) && createHash('sha256').update(fs.readFileSync(path.join(root, name))).digest('hex') === digest)
    const assetsMatch = matches(frontendRoot, manifest.assets)
    const sourcesMatch = !development || matches(path.dirname(frontendRoot), manifest.sources)
    return { state: assetsMatch && sourcesMatch ? 'CURRENT' : 'STALE', compiledAt: manifest.compiled_at,
      sourceSha256: manifest.source_sha256, assets: Object.keys(manifest.assets) }
  } catch {
    return { state: 'UNVERIFIED' }
  }
}
