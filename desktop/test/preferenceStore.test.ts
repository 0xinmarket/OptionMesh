import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { MemoryLogger } from '../src/main/logger.js'
import { PreferenceStore } from '../src/main/preferenceStore.js'

function root() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-prefs-'))
}

describe('PreferenceStore', () => {
  it('writes atomically, reads back, and exports only allowlisted preference namespaces', () => {
    const configRoot = root()
    const store = new PreferenceStore(configRoot, new MemoryLogger())

    expect(store.set('ui', 'sidebar-collapsed', 'true')).toEqual({ ok: true, value: 'true' })
    expect(store.get('ui', 'sidebar-collapsed')).toBe('true')
    expect(store.export()).toEqual({ version: 1, namespaces: { ui: { 'sidebar-collapsed': 'true' } } })
    expect(JSON.stringify(store.export())).not.toMatch(/license|activation|secret|token/i)
  })

  it('rejects unknown namespaces, secret-like keys, non-json values, and oversized values', () => {
    const store = new PreferenceStore(root(), new MemoryLogger())

    expect(() => store.set('unknown', 'x', true)).toThrow('namespace')
    expect(() => store.set('ui', 'license-token', 'x')).toThrow('secrets')
    expect(() => store.set('ui', 'bad', undefined)).toThrow('JSON')
    expect(() => store.set('training', 'state-v1', 'x'.repeat(513_000))).toThrow('too large')
  })

  it('quarantines corrupt preference files and continues with an empty store', () => {
    const configRoot = root()
    fs.writeFileSync(path.join(configRoot, 'preferences.json'), '{not-json', 'utf8')
    const store = new PreferenceStore(configRoot, new MemoryLogger())

    expect(store.get('ui', 'sidebar-collapsed')).toBeNull()
    expect(fs.existsSync(path.join(configRoot, 'preferences.json'))).toBe(false)
    expect(fs.readdirSync(configRoot).some((name) => name.startsWith('preferences.json.corrupt-'))).toBe(true)
    const quarantined = fs.readdirSync(configRoot).find((name) => name.startsWith('preferences.json.corrupt-'))!
    expect(fs.readFileSync(path.join(configRoot, quarantined), 'utf8')).toBe('{not-json')
  })

  it.each([
    ['writeFileSync', 'ENOSPC'],
    ['renameSync', 'EPERM'],
  ] as const)('preserves saved Academy state after %s fails with %s', (operation, code) => {
    const configRoot = root()
    const store = new PreferenceStore(configRoot, new MemoryLogger())
    const saved = JSON.stringify({ completedLessonIds: ['lesson-1'], notes: { 'lesson-1': 'saved note' } })
    store.set('training', 'state-v1', saved)
    const filePath = path.join(configRoot, 'preferences.json')
    const original = fs.readFileSync(filePath, 'utf8')
    const fault = vi.spyOn(fs, operation).mockImplementationOnce(() => { throw Object.assign(new Error(code), { code }) })
    try {
      expect(() => store.set('training', 'state-v1', 'new draft')).toThrow(code)
      expect(fs.readFileSync(filePath, 'utf8')).toBe(original)
      expect(new PreferenceStore(configRoot, new MemoryLogger()).get('training', 'state-v1')).toBe(saved)
    } finally { fault.mockRestore() }
  })

  it('preserves saved preferences after an oversized write or invalid import', () => {
    const configRoot = root()
    const store = new PreferenceStore(configRoot, new MemoryLogger())
    store.set('training', 'state-v1', 'saved note')
    const filePath = path.join(configRoot, 'preferences.json')
    const original = fs.readFileSync(filePath, 'utf8')
    expect(() => store.set('training', 'state-v1', 'x'.repeat(513_000))).toThrow('too large')
    expect(() => store.import({ version: 2, namespaces: {} } as never)).toThrow('Invalid preference export')
    expect(fs.readFileSync(filePath, 'utf8')).toBe(original)
    expect(new PreferenceStore(configRoot, new MemoryLogger()).get('training', 'state-v1')).toBe('saved note')
  })

  it('validates imports and refuses activation-shaped payloads', () => {
    const store = new PreferenceStore(root(), new MemoryLogger())

    expect(store.import({ version: 1, namespaces: { contracts: { bookmarks: '[]' } } })).toEqual({ ok: true, importedNamespaces: 1 })
    expect(() => store.import({ version: 1, namespaces: { ui: { activationToken: 'nope' } } })).toThrow('secrets')
  })
})
