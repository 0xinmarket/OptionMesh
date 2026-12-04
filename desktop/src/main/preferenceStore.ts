import fs from 'node:fs'
import path from 'node:path'
import type { PreferenceExport, PreferenceNamespace } from '../shared/contracts.js'
import type { Logger } from './logger.js'

type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue }
type PreferenceDocument = PreferenceExport

const FILE_NAME = 'preferences.json'
const MAX_KEY_CHARS = 128
const MAX_VALUE_BYTES = 512_000
const MAX_DOCUMENT_BYTES = 2_000_000
const KEY_PATTERN = /^[A-Za-z0-9_.:-]{1,128}$/
const FORBIDDEN_TOKEN_PATTERN = /(license|activation|secret|token|password|key)/i
const ALLOWED_NAMESPACES = new Set<PreferenceNamespace>(['ui', 'training', 'contracts', 'charting', 'smoke'])

function emptyDocument(): PreferenceDocument {
  return { version: 1, namespaces: {} }
}

function byteLength(value: unknown): number {
  return Buffer.byteLength(JSON.stringify(value), 'utf8')
}

function validateNamespace(namespace: string): asserts namespace is PreferenceNamespace {
  if (!ALLOWED_NAMESPACES.has(namespace as PreferenceNamespace)) throw new Error(`Preference namespace is not allowlisted: ${namespace}`)
}

function validateKey(key: string): void {
  if (!KEY_PATTERN.test(key) || key.length > MAX_KEY_CHARS) throw new Error('Invalid preference key')
  if (FORBIDDEN_TOKEN_PATTERN.test(key)) throw new Error('Preference key is not allowed for secrets or activation state')
}

function assertJsonValue(value: unknown): asserts value is JsonValue {
  if (value === null) return
  if (typeof value === 'string' || typeof value === 'boolean') return
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('Preference value must be finite JSON')
    return
  }
  if (Array.isArray(value)) {
    value.forEach(assertJsonValue)
    return
  }
  if (typeof value === 'object') {
    for (const [key, child] of Object.entries(value)) {
      if (FORBIDDEN_TOKEN_PATTERN.test(key)) throw new Error('Preference object keys must not contain secrets or activation state')
      assertJsonValue(child)
    }
    return
  }
  throw new Error('Preference value must be JSON serializable')
}

function validateDocument(document: PreferenceExport): PreferenceDocument {
  if (document.version !== 1 || !document.namespaces || typeof document.namespaces !== 'object') throw new Error('Invalid preference export')
  const normalized = emptyDocument()
  for (const [namespace, values] of Object.entries(document.namespaces)) {
    validateNamespace(namespace)
    if (!values || typeof values !== 'object' || Array.isArray(values)) throw new Error('Invalid preference namespace payload')
    const namespaceValues: Record<string, JsonValue> = {}
    normalized.namespaces[namespace] = namespaceValues
    for (const [key, value] of Object.entries(values)) {
      validateKey(key)
      assertJsonValue(value)
      if (byteLength(value) > MAX_VALUE_BYTES) throw new Error('Preference value is too large')
      namespaceValues[key] = value
    }
  }
  if (byteLength(normalized) > MAX_DOCUMENT_BYTES) throw new Error('Preference export is too large')
  return normalized
}

function atomicWriteJson(filePath: string, value: PreferenceDocument): void {
  const encoded = JSON.stringify(value, null, 2)
  if (Buffer.byteLength(encoded, 'utf8') > MAX_DOCUMENT_BYTES) throw new Error('Preference store is too large')
  fs.mkdirSync(path.dirname(filePath), { recursive: true })
  const tmp = `${filePath}.${process.pid}.tmp`
  fs.writeFileSync(tmp, encoded, 'utf8')
  fs.renameSync(tmp, filePath)
}

export class PreferenceStore {
  private readonly filePath: string

  constructor(configRoot: string, private readonly logger: Logger) {
    this.filePath = path.join(configRoot, FILE_NAME)
  }

  get(namespace: string, key: string): JsonValue | null {
    validateNamespace(namespace)
    validateKey(key)
    return (this.read().namespaces[namespace]?.[key] as JsonValue | undefined) ?? null
  }

  set(namespace: string, key: string, value: unknown): { ok: true; value: JsonValue } {
    validateNamespace(namespace)
    validateKey(key)
    assertJsonValue(value)
    if (byteLength(value) > MAX_VALUE_BYTES) throw new Error('Preference value is too large')
    const document = this.read()
    const values = document.namespaces[namespace] ?? {}
    values[key] = value
    document.namespaces[namespace] = values
    atomicWriteJson(this.filePath, validateDocument(document))
    const stored = this.get(namespace, key)
    if (JSON.stringify(stored) !== JSON.stringify(value)) throw new Error('Preference write verification failed')
    return { ok: true, value }
  }

  export(): PreferenceExport {
    return this.read()
  }

  import(document: PreferenceExport): { ok: true; importedNamespaces: number } {
    const normalized = validateDocument(document)
    atomicWriteJson(this.filePath, normalized)
    return { ok: true, importedNamespaces: Object.keys(normalized.namespaces).length }
  }

  private read(): PreferenceDocument {
    if (!fs.existsSync(this.filePath)) return emptyDocument()
    try {
      const raw = fs.readFileSync(this.filePath, 'utf8')
      if (Buffer.byteLength(raw, 'utf8') > MAX_DOCUMENT_BYTES) throw new Error('Preference store is too large')
      return validateDocument(JSON.parse(raw) as PreferenceExport)
    } catch (error) {
      this.quarantineCorruptFile(error)
      return emptyDocument()
    }
  }

  private quarantineCorruptFile(error: unknown): void {
    this.logger.warn('Preference store could not be read and will be quarantined', { error: String(error) })
    try {
      const quarantinePath = `${this.filePath}.corrupt-${Date.now()}`
      fs.renameSync(this.filePath, quarantinePath)
    } catch (renameError) {
      this.logger.warn('Preference store quarantine failed', { error: String(renameError) })
    }
  }
}

export const preferenceStoreInternals = { validateDocument, ALLOWED_NAMESPACES }
