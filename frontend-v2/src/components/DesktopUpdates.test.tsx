// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { DesktopUpdates } from './DesktopUpdates'
import type { DesktopUpdateState, OptionMeshDesktopApi } from '../lib/desktopBridge'
import { setDesktopBackedLocalStorage } from '../lib/desktopPreferences'

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let unmount: (() => void) | undefined
afterEach(() => { unmount?.(); delete window.optionmesh; document.body.innerHTML = ''; vi.restoreAllMocks() })

async function fixture(initial: DesktopUpdateState = { phase: 'idle' }) {
  const statuses = new Set<(state: DesktopUpdateState) => void>()
  const preparations = new Set<Parameters<OptionMeshDesktopApi['updates']['onPrepare']>[0]>()
  const updates: OptionMeshDesktopApi['updates'] = {
    status: vi.fn(async () => initial), check: vi.fn(async () => ({ phase: 'idle' as const })),
    download: vi.fn(async () => ({ phase: 'downloaded' as const, version: '0.1.3' })),
    install: vi.fn(async () => ({ phase: 'installing' as const })), prepared: vi.fn(async () => undefined),
    onStatus: (callback) => { statuses.add(callback); return () => { statuses.delete(callback) } },
    onPrepare: (callback) => { preparations.add(callback); return () => { preparations.delete(callback) } }
  }
  window.optionmesh = { updates } as OptionMeshDesktopApi
  const host = document.createElement('div')
  host.className = 'terminal-app'
  document.body.append(host)
  const root = createRoot(host)
  unmount = () => { act(() => root.unmount()); unmount = undefined }
  await act(async () => { root.render(<DesktopUpdates />) })
  return { host, updates, statuses, preparations }
}

test('does not offer an update in disabled builds', async () => {
  const f = await fixture({ phase: 'disabled' })
  expect(f.host.querySelector('button')).toBeNull()
  expect(f.updates.check).not.toHaveBeenCalled()
})

test('offers explicit download and install actions, and removes subscriptions', async () => {
  const f = await fixture({ phase: 'available', version: '0.1.3', installedVersion: '0.1.2', notes: '<img src="example.invalid"> Notes' })
  expect(f.host.querySelector('.has-update')?.getAttribute('aria-label')).toBe('Update available')
  expect(f.updates.download).not.toHaveBeenCalled()
  await act(async () => { f.host.querySelector('button')!.click() })
  const panel = document.querySelector<HTMLElement>('.desktop-update-panel')!
  expect(panel.textContent).toContain('Installed version · 0.1.2')
  expect(panel.textContent).toContain('Available version · 0.1.3')
  expect(panel.textContent).toContain('<img src="example.invalid"> Notes')
  expect(panel.querySelector('img')).toBeNull()
  await act(async () => { panel.querySelectorAll('button')[1]!.click() })
  expect(f.updates.download).toHaveBeenCalledTimes(1)
  expect(panel.textContent).toContain('Restart and install')
  expect(f.updates.install).not.toHaveBeenCalled()
  await act(async () => { panel.querySelectorAll('button')[1]!.click() })
  expect(f.updates.install).toHaveBeenCalledTimes(1)
  expect(panel.querySelectorAll('button')[1]!.disabled).toBe(true)
  unmount!()
  expect(f.statuses.size).toBe(0)
  expect(f.preparations.size).toBe(0)
})

test('offers a direct beta installer download without asking for a restart', async () => {
  const beta = { phase: 'available', manualOnGitHub: true, installedVersion: '0.1.5', version: '0.1.6' } as const
  const f = await fixture(beta)
  vi.mocked(f.updates.download).mockResolvedValueOnce(beta)
  expect(f.host.querySelector('.has-update')).not.toBeNull()
  await act(async () => { f.host.querySelector('button')!.click() })
  const panel = document.querySelector<HTMLElement>('.desktop-update-panel')!
  const action = panel.querySelectorAll('button')[1]!
  expect(action.textContent).toBe('Download installer')
  expect(panel.textContent).toContain('Save your work and close OptionMesh')
  await act(async () => { action.click() })
  expect(f.updates.download).toHaveBeenCalledTimes(1)
  expect(f.updates.install).not.toHaveBeenCalled()
  expect(panel.textContent).not.toContain('Restart and install')
})

test('waits for actual preference receipts before acknowledging, and restores input after refusal', async () => {
  const f = await fixture({ phase: 'downloaded' })
  let saved!: (value: { ok: true; value: string }) => void
  window.optionmesh!.preferences = { set: vi.fn(() => new Promise((resolve) => { saved = resolve })) } as unknown as OptionMeshDesktopApi['preferences']
  const write = setDesktopBackedLocalStorage('optionmesh.sidebar-collapsed', 'true')
  await act(async () => { f.preparations.forEach((callback) => callback('receipt-id', 'update')) })
  expect(f.host.hasAttribute('inert')).toBe(true)
  expect(document.querySelector('[role="alertdialog"]')).not.toBeNull()
  expect(f.updates.prepared).not.toHaveBeenCalled()
  await act(async () => { saved({ ok: true, value: 'true' }); await write })
  expect(f.updates.prepared).toHaveBeenCalledWith('receipt-id', true)
  await act(async () => { f.statuses.forEach((callback) => callback({ phase: 'downloaded', message: 'Saving refused' })) })
  expect(f.host.hasAttribute('inert')).toBe(false)
})

test('does not replace a newer event with an older command response', async () => {
  const f = await fixture()
  let finish!: (state: DesktopUpdateState) => void
  vi.mocked(f.updates.check).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve }))
  await act(async () => { f.host.querySelector('button')!.click() })
  await act(async () => { document.querySelector('.desktop-update-panel')!.querySelectorAll('button')[1]!.click() })
  await act(async () => { f.statuses.forEach((callback) => callback({ phase: 'available', version: '0.1.3' })) })
  await act(async () => { finish({ phase: 'idle' }) })
  expect(f.host.querySelector('.has-update')?.getAttribute('aria-label')).toBe('Update available')
  expect(document.querySelector('.desktop-update-panel')!.textContent).toContain('Available version · 0.1.3')
})

test.each(['update', 'quit'] as const)('respects the existing unsaved-draft veto during %s', async (reason) => {
  const f = await fixture({ phase: 'downloaded' })
  const draft = 'retained Academy draft'
  window.localStorage.setItem('qa-draft', draft)
  const veto = (event: Event) => event.preventDefault()
  window.addEventListener('beforeunload', veto)
  try {
    await act(async () => { f.preparations.forEach((callback) => callback('dirty-id', reason)) })
    expect(f.updates.prepared).toHaveBeenCalledWith('dirty-id', false)
    expect(window.localStorage.getItem('qa-draft')).toBe(draft)
    expect(f.host.hasAttribute('inert')).toBe(false)
  } finally { window.removeEventListener('beforeunload', veto); window.localStorage.removeItem('qa-draft') }
})

test('keeps the normal close locked until cancellation even when updates are disabled', async () => {
  const f = await fixture({ phase: 'disabled' })
  await act(async () => { f.preparations.forEach((callback) => callback('close-id', 'quit')) })
  expect(f.updates.prepared).toHaveBeenCalledWith('close-id', true)
  expect(f.host.hasAttribute('inert')).toBe(true)
  expect(f.host.querySelector('button')).toBeNull()
  expect(document.querySelector('[aria-label="Preparing to close"]')?.textContent).toContain('OptionMesh will close')
  await act(async () => {
    f.statuses.forEach((callback) => callback({ phase: 'disabled' }))
    f.preparations.forEach((callback) => callback('older-close', 'cancel'))
  })
  expect(f.host.hasAttribute('inert')).toBe(true)
  await act(async () => { f.preparations.forEach((callback) => callback('close-id', 'cancel')) })
  expect(f.host.hasAttribute('inert')).toBe(false)
  expect(document.querySelector('[role="alertdialog"]')).toBeNull()
})
