import { useCallback, useSyncExternalStore } from 'react'
import { setDesktopBackedLocalStorage } from '../lib/desktopPreferences'

export type LessonProgress = 'in-progress' | 'completed'

export type TrainingState = {
  version: 1
  progress: Record<string, LessonProgress>
  notes: Record<string, string>
  lastLessonId: string | null
}

const storageKey = 'optionmesh.training.v1'
const changeEvent = 'optionmesh-training-change'
const emptyState: TrainingState = { version: 1, progress: {}, notes: {}, lastLessonId: null }
let cachedRaw: string | null | undefined
let cachedState = emptyState
let saveStatus: 'idle' | 'saving' | 'saved' | 'error' = 'idle'
let pendingRaw: string | undefined
let writing = false

function warnBeforeUnload(event: BeforeUnloadEvent) {
  event.preventDefault()
  event.returnValue = ''
}

function publish() {
  window.dispatchEvent(new Event(changeEvent))
}

async function persistPending() {
  if (writing) return
  writing = true
  while (pendingRaw !== undefined) {
    const raw = pendingRaw
    pendingRaw = undefined
    const saved = await setDesktopBackedLocalStorage(storageKey, raw)
    // Only the latest complete state can acknowledge notes and progress together.
    if (pendingRaw === undefined) {
      saveStatus = saved ? 'saved' : 'error'
      if (saved) {
        cachedRaw = raw
        window.removeEventListener('beforeunload', warnBeforeUnload)
      }
      publish()
    }
  }
  writing = false
}

function readState(): TrainingState {
  if (typeof window === 'undefined') return emptyState
  if (saveStatus === 'saving' || saveStatus === 'error') return cachedState
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (raw === cachedRaw) return cachedState
    cachedRaw = raw
    const parsed = raw ? JSON.parse(raw) as Partial<TrainingState> : null
    cachedState = parsed?.version === 1
      ? {
          version: 1,
          progress: parsed.progress ?? {},
          notes: parsed.notes ?? {},
          lastLessonId: parsed.lastLessonId ?? null,
        }
      : emptyState
    return cachedState
  } catch {
    return cachedState
  }
}

function subscribe(callback: () => void) {
  const local = () => callback()
  const storage = (event: StorageEvent) => { if (event.key === storageKey) callback() }
  window.addEventListener(changeEvent, local)
  window.addEventListener('storage', storage)
  return () => {
    window.removeEventListener(changeEvent, local)
    window.removeEventListener('storage', storage)
  }
}

function writeState(next: TrainingState) {
  cachedState = next
  pendingRaw = JSON.stringify(next)
  saveStatus = 'saving'
  window.addEventListener('beforeunload', warnBeforeUnload)
  publish()
  void persistPending()
}

export function hasUnsavedTrainingState(): boolean {
  return saveStatus === 'saving' || saveStatus === 'error'
}

export function retryFailedTrainingSave(): void {
  if (saveStatus === 'error') writeState(cachedState)
}

export function useTrainingState() {
  const state = useSyncExternalStore(subscribe, readState, () => emptyState)
  const status = useSyncExternalStore(subscribe, () => saveStatus, () => 'idle' as const)
  const retrySave = useCallback(() => writeState(readState()), [])

  const update = useCallback((recipe: (current: TrainingState) => TrainingState) => {
    const current = readState()
    const next = recipe(current)
    if (next !== current) writeState(next)
  }, [])

  const openLesson = useCallback((lessonId: string) => update((current) => current.lastLessonId === lessonId && current.progress[lessonId] ? current : ({
    ...current,
    lastLessonId: lessonId,
    progress: current.progress[lessonId] ? current.progress : { ...current.progress, [lessonId]: 'in-progress' },
  })), [update])

  const toggleCompleted = useCallback((lessonId: string) => update((current) => ({
    ...current,
    lastLessonId: lessonId,
    progress: {
      ...current.progress,
      [lessonId]: current.progress[lessonId] === 'completed' ? 'in-progress' : 'completed',
    },
  })), [update])

  const saveNote = useCallback((lessonId: string, note: string) => update((current) => ({
    ...current,
    notes: { ...current.notes, [lessonId]: note },
  })), [update])

  return { state, openLesson, toggleCompleted, saveNote, saveStatus: status, retrySave }
}
