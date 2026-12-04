import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { loadDesktopReleaseConfig } from '../src/main/releaseConfig.js'

const roots: string[] = []

afterEach(() => {
  for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true })
})

function root(): string {
  const value = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-release-config-'))
  roots.push(value)
  return value
}

describe('desktop release config', () => {
  function load(config: unknown, isPackaged = true) {
    const resourcesPath = root()
    fs.writeFileSync(path.join(resourcesPath, 'desktop-config.json'), JSON.stringify(config))
    return loadDesktopReleaseConfig({ isPackaged, resourcesPath })
  }

  it('accepts versioned signed stable and qualification channels without an activation property', () => {
    for (const channel of ['stable', 'qualification']) {
      const config = { version: 3, diagnosticUnsigned: false, updates: { enabled: true, channel } }
      expect(load(config)).toEqual(config)
    }
  })

  it('ignores packaged configuration in development', () => {
    expect(load({ version: 3, diagnosticUnsigned: false, updates: { enabled: true, channel: 'stable' } }, false)).toBeNull()
    expect(loadDesktopReleaseConfig({ isPackaged: true, resourcesPath: root() })).toBeNull()
  })

  it('accepts a packaged public beta with the manual GitHub channel', () => {
    const config = { version: 3, diagnosticUnsigned: false, updates: { enabled: true, channel: 'beta' } }
    expect(load(config)).toEqual(config)
    expect(() => load({ ...config, diagnosticUnsigned: true })).toThrow()
  })

  it('keeps diagnostic builds inert and rejects legacy endpoints or inconsistent channels', () => {
    const config = { version: 3, diagnosticUnsigned: true, updates: { enabled: false, channel: 'stable' } }
    expect(load(config)).toEqual(config)
    for (const invalid of [
      { ...config, version: 2 },
      { ...config, licenseEndpoint: 'https://example.test/activate' },
      { ...config, updates: { enabled: true, channel: 'stable' } },
      { ...config, updates: { enabled: false, channel: 'qualification' } },
    ]) expect(() => load(invalid)).toThrow()
  })

  it('accepts a UTF-8 BOM written by legacy Windows PowerShell', () => {
    const resourcesPath = root()
    const config = { version: 3, diagnosticUnsigned: true, updates: { enabled: false, channel: 'stable' } }
    fs.writeFileSync(path.join(resourcesPath, 'desktop-config.json'), '﻿' + JSON.stringify(config))
    expect(loadDesktopReleaseConfig({ isPackaged: true, resourcesPath })).toEqual(config)
  })
})
