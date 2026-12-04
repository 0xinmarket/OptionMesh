export type StartupPreloadTask = Readonly<{
  id: string
  label: string
  critical?: boolean
  preload: () => Promise<unknown>
}>

export type StartupPreloadProgress = Readonly<{
  completed: number
  failed: number
  total: number
  current: string | null
}>

export type StartupPreloadResult = Readonly<{
  completed: string[]
  failed: string[]
  timedOut: boolean
  criticalFailed: string[]
  criticalPending: string[]
}>

type StartupPreloadOptions = Readonly<{
  concurrency?: number
  minDurationMs?: number
  timeoutMs?: number
  now?: () => number
  wait?: (delayMs: number) => Promise<void>
  onProgress?: (progress: StartupPreloadProgress) => void
}>

const defaultNow = () => (typeof performance === 'undefined' ? Date.now() : performance.now())
const defaultWait = (delayMs: number) => new Promise<void>((resolve) => {
  globalThis.setTimeout(resolve, Math.max(0, delayMs))
})

export async function preloadStartupModules(tasks: StartupPreloadTask[], options: StartupPreloadOptions = {}): Promise<StartupPreloadResult> {
  const concurrency = Math.max(1, Math.floor(options.concurrency ?? 2))
  const minDurationMs = Math.max(0, options.minDurationMs ?? 0)
  const timeoutMs = options.timeoutMs ?? 4_800
  const now = options.now ?? defaultNow
  const wait = options.wait ?? defaultWait
  const startedAt = now()
  const completed = new Set<string>()
  const failed = new Set<string>()
  const total = tasks.length
  let nextIndex = 0
  let active = 0
  let timedOut = false
  let returned = false
  let resolveDone: () => void = () => undefined
  const done = new Promise<void>((resolve) => { resolveDone = resolve })

  const report = (current: string | null) => {
    if (returned) return
    options.onProgress?.({ completed: completed.size, failed: failed.size, total, current })
  }

  const settleIfDone = () => {
    if (active === 0 && (nextIndex >= tasks.length || timedOut)) resolveDone()
  }

  const startNext = () => {
    while (!timedOut && active < concurrency && nextIndex < tasks.length) {
      const task = tasks[nextIndex]
      nextIndex += 1
      active += 1
      report(task.label)
      void Promise.resolve()
        .then(task.preload)
        .then(() => { completed.add(task.id) })
        .catch(() => { failed.add(task.id) })
        .finally(() => {
          active -= 1
          report(null)
          startNext()
          settleIfDone()
        })
    }
    settleIfDone()
  }

  report(null)
  startNext()

  if (Number.isFinite(timeoutMs) && timeoutMs > 0) {
    await Promise.race([
      done,
      wait(timeoutMs).then(() => { timedOut = true }),
    ])
  } else {
    await done
  }

  returned = true
  const elapsedMs = Math.max(0, now() - startedAt)
  if (elapsedMs < minDurationMs) await wait(minDurationMs - elapsedMs)

  const criticalFailed = tasks
    .filter((task) => task.critical && failed.has(task.id))
    .map((task) => task.id)
  const criticalPending = tasks
    .filter((task) => task.critical && !completed.has(task.id) && !failed.has(task.id))
    .map((task) => task.id)

  return {
    completed: [...completed],
    failed: [...failed],
    timedOut,
    criticalFailed,
    criticalPending,
  }
}
