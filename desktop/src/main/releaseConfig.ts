import fs from 'node:fs'
import path from 'node:path'

export interface DesktopReleaseConfig {
  version: 3
  diagnosticUnsigned: boolean
  updates: { enabled: boolean; channel: 'stable' | 'qualification' | 'beta' }
}

const CONFIG_FILE = 'desktop-config.json'
const MAX_CONFIG_BYTES = 16_384

export function loadDesktopReleaseConfig(options: {
  isPackaged: boolean
  resourcesPath: string
}): DesktopReleaseConfig | null {
  if (!options.isPackaged) return null

  const filePath = path.join(options.resourcesPath, CONFIG_FILE)
  if (!fs.existsSync(filePath)) return null
  const stat = fs.statSync(filePath)
  if (!stat.isFile() || stat.size > MAX_CONFIG_BYTES) throw new Error('Packaged desktop configuration is invalid')
  const raw = fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, '')
  const decoded = JSON.parse(raw) as Partial<DesktopReleaseConfig>
  if (!decoded || Object.keys(decoded).some((key) => !['version', 'diagnosticUnsigned', 'updates'].includes(key)) ||
      decoded.version !== 3 || typeof decoded.diagnosticUnsigned !== 'boolean' || typeof decoded.updates?.enabled !== 'boolean' ||
      decoded.updates.enabled === decoded.diagnosticUnsigned ||
      (decoded.updates.channel !== 'stable' && decoded.updates.channel !== 'qualification' && decoded.updates.channel !== 'beta') ||
      (decoded.diagnosticUnsigned && decoded.updates.channel !== 'stable')) {
    throw new Error('Packaged desktop configuration has an unsupported version')
  }
  return { version: 3, diagnosticUnsigned: decoded.diagnosticUnsigned, updates: decoded.updates }
}
