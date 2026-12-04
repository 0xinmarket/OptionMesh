// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import type { useTrainingState } from './storage'

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root | undefined
let training: ReturnType<typeof useTrainingState>

async function mount() {
  vi.resetModules()
  const { useTrainingState } = await import('./storage')
  function Probe() { training = useTrainingState(); return <span>{training.state.notes.lesson}</span> }
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => { root!.render(<Probe />) })
  return host
}

afterEach(async () => {
  await act(async () => { root?.unmount() })
  window.localStorage.clear()
  delete window.optionmesh
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

test('keeps the draft and reports error when browser storage is unavailable', async () => {
  const host = await mount()
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Full', 'QuotaExceededError') })
  await act(async () => { training.saveNote('lesson', 'do not lose this draft') })
  expect(host.textContent).toBe('do not lose this draft')
  expect(training.saveStatus).toBe('error')
})

test('requires the desktop receipt and retries without discarding the draft', async () => {
  const set = vi.fn().mockRejectedValueOnce(new Error('Disk unavailable')).mockImplementation(async ({ value }) => ({ ok: true, value }))
  window.optionmesh = { preferences: { set } } as unknown as NonNullable<typeof window.optionmesh>
  await mount()
  await act(async () => { training.saveNote('lesson', 'retained') })
  expect(training.saveStatus).toBe('error')
  expect(training.state.notes.lesson).toBe('retained')
  await act(async () => { training.retrySave() })
  expect(training.saveStatus).toBe('saved')
  expect(set).toHaveBeenCalledTimes(2)
})

test('serializes writes, coalesces pending edits and never confirms an older draft', async () => {
  const receipts: Array<() => void> = []
  const set = vi.fn(({ value }) => new Promise((resolve) => { receipts.push(() => resolve({ ok: true, value })) }))
  window.optionmesh = { preferences: { set } } as unknown as NonNullable<typeof window.optionmesh>
  await mount()
  await act(async () => {
    training.saveNote('lesson', 'a')
    training.saveNote('lesson', 'ab')
    training.saveNote('lesson', 'abc')
    training.toggleCompleted('lesson')
  })
  expect(set).toHaveBeenCalledTimes(1)
  expect(training.saveStatus).toBe('saving')
  await act(async () => { receipts.shift()!() })
  expect(set).toHaveBeenCalledTimes(2)
  expect(training.saveStatus).toBe('saving')
  expect(JSON.parse(set.mock.calls[1][0].value)).toMatchObject({ notes: { lesson: 'abc' }, progress: { lesson: 'completed' } })
  await act(async () => { receipts.shift()!() })
  expect(training.saveStatus).toBe('saved')
})

test('does not confirm an oversized note, and does not overwrite stored progress', async () => {
  const host = await mount()
  const original = JSON.stringify({ version: 1, progress: { old: 'completed' }, notes: {}, lastLessonId: null })
  window.localStorage.setItem('optionmesh.training.v1', original)
  await act(async () => { window.dispatchEvent(new StorageEvent('storage', { key: 'optionmesh.training.v1' })) })
  await act(async () => { training.saveNote('lesson', 'x'.repeat(260_000)) })
  expect(host.textContent).toHaveLength(260_000)
  expect(training.saveStatus).toBe('error')
  expect(window.localStorage.getItem('optionmesh.training.v1')).toBe(original)
})
