import { execFile, spawn, type ChildProcessWithoutNullStreams, type SpawnOptionsWithoutStdio } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { setTimeout as delay } from 'node:timers/promises'
import type { EngineStatus, EngineStateName } from '../shared/contracts.js'
import type { Logger } from './logger.js'
import { reserveLoopbackPort } from './ports.js'
import type { DesktopRuntimePaths, ElectronAppPaths } from './runtimePaths.js'

export interface ReadyPayload {
  event: 'ENGINE_READY'
  host: '127.0.0.1'
  port: number
  pid: number
  launcher_pid?: number
  desktop: true
}

export interface EngineSupervisorOptions {
  app: Pick<ElectronAppPaths, 'isPackaged'>
  paths: DesktopRuntimePaths
  logger: Logger
  pythonExecutable?: string
  readyTimeoutMs?: number
  shutdownTimeoutMs?: number
  maxRestarts?: number
  backoffMs?: number
  maxOutputBufferBytes?: number
  spawnProcess?: SpawnProcess
  reservePort?: () => Promise<number>
  fetchImpl?: typeof fetch
  sleep?: (milliseconds: number) => Promise<void>
}

export type SpawnProcess = (
  command: string,
  args: readonly string[],
  options: SpawnOptionsWithoutStdio
) => ChildProcessWithoutNullStreams

const READY_TIMEOUT_MS = 20_000
const SHUTDOWN_TIMEOUT_MS = 4_000
// Uvicorn drains for 15s; one in-flight tape write and its accepted tail
// need up to 90s under concurrent disk load, plus a 5s margin.
const GRACEFUL_SHUTDOWN_TIMEOUT_MS = 110_000
const MAX_RESTARTS = 3
const BACKOFF_MS = 500
const SECRET_BYTES = 32
const MAX_OUTPUT_BUFFER_BYTES = 64_000
const DESKTOP_SECRET_HEADER = 'X-OptionMesh-Desktop-Secret'

function parseReadyLine(line: string, expectedPort: number, expectedPid?: number): ReadyPayload | null {
  let decoded: unknown
  try {
    decoded = JSON.parse(line)
  } catch {
    return null
  }
  if (!decoded || typeof decoded !== 'object') return null
  const payload = decoded as Partial<ReadyPayload>
  const pid = payload.pid
  const launcherPid = payload.launcher_pid
  const ownsReadyProcess = expectedPid === undefined || pid === expectedPid || launcherPid === expectedPid
  if (
    payload.event === 'ENGINE_READY' &&
    payload.host === '127.0.0.1' &&
    payload.port === expectedPort &&
    payload.desktop === true &&
    Number.isInteger(pid) &&
    pid !== undefined &&
    pid > 0 &&
    ownsReadyProcess
  ) {
    return payload as ReadyPayload
  }
  return null
}

function normalizeLineBuffer(buffer: string, chunk: Buffer, maxBytes: number): { lines: string[]; rest: string; truncated: boolean } {
  const combined = buffer + chunk.toString('utf8')
  const truncated = combined.length > maxBytes
  const bounded = truncated ? combined.slice(-maxBytes) : combined
  const parts = bounded.split(/\r?\n/)
  return { lines: parts.slice(0, -1), rest: parts.at(-1) ?? '', truncated }
}

function createSecret(): string {
  return randomBytes(SECRET_BYTES).toString('base64url')
}

async function terminateProcessTree(child: ChildProcessWithoutNullStreams): Promise<boolean> {
  if (process.platform !== 'win32' || !child.pid) {
    try {
      return child.kill()
    } catch {
      return false
    }
  }
  return await new Promise<boolean>((resolve) => {
    execFile(
      'taskkill.exe',
      ['/pid', String(child.pid), '/t', '/f'],
      { windowsHide: true },
      (error) => {
        if (!error || child.exitCode !== null || child.signalCode !== null) {
          resolve(true)
          return
        }
        try {
          resolve(child.kill())
        } catch {
          resolve(false)
        }
      }
    )
  })
}

export class EngineSupervisor {
  private readonly options: Required<Omit<EngineSupervisorOptions, 'pythonExecutable'>> & { pythonExecutable: string }
  private readonly gracefulShutdownTimeoutMs: number
  private child: ChildProcessWithoutNullStreams | null = null
  private state: EngineStateName = 'STOPPED'
  private port: number | null = null
  private secret: string | null = null
  private restartCount = 0
  private lastError: string | undefined
  private stopping = false
  private startupReady: Promise<boolean> | null = null
  private operation: Promise<unknown> = Promise.resolve()

  constructor(options: EngineSupervisorOptions) {
    this.gracefulShutdownTimeoutMs = options.shutdownTimeoutMs ?? GRACEFUL_SHUTDOWN_TIMEOUT_MS
    this.options = {
      app: options.app,
      paths: options.paths,
      logger: options.logger,
      pythonExecutable: options.pythonExecutable ?? '',
      readyTimeoutMs: options.readyTimeoutMs ?? READY_TIMEOUT_MS,
      shutdownTimeoutMs: options.shutdownTimeoutMs ?? SHUTDOWN_TIMEOUT_MS,
      maxRestarts: options.maxRestarts ?? MAX_RESTARTS,
      backoffMs: options.backoffMs ?? BACKOFF_MS,
      maxOutputBufferBytes: options.maxOutputBufferBytes ?? MAX_OUTPUT_BUFFER_BYTES,
      spawnProcess: options.spawnProcess ?? spawn,
      reservePort: options.reservePort ?? reserveLoopbackPort,
      fetchImpl: options.fetchImpl ?? fetch,
      sleep: options.sleep ?? delay
    }
  }

  status(): EngineStatus {
    const result: EngineStatus = {
      state: this.state,
      ready: this.state === 'READY',
      degraded: this.state === 'DEGRADED',
      restartCount: this.restartCount
    }
    if (this.lastError) result.lastError = this.lastError
    if (this.child?.pid) result.pid = this.child.pid
    return result
  }

  baseUrl(): string {
    if (!this.port) throw new Error('Engine is not ready')
    return `http://127.0.0.1:${this.port}`
  }

  desktopHeaders(): Record<string, string> {
    if (!this.secret) throw new Error('Engine secret is not available')
    return { [DESKTOP_SECRET_HEADER]: this.secret }
  }

  websocketProtocol(): string {
    if (!this.secret) throw new Error('Engine secret is not available')
    return `optionmesh.desktop.${this.secret}`
  }

  async start(): Promise<EngineStatus> {
    if (this.stopping && this.child && this.child.exitCode === null && this.child.signalCode === null) return this.status()
    this.stopping = false
    return await this.enqueue(async () => {
      if (this.stopping) return this.status()
      if (this.child || this.state === 'STARTING' || this.state === 'READY') return this.status()
      await this.spawnWithBudget()
      return this.status()
    })
  }

  async retry(): Promise<EngineStatus> {
    if (this.stopping && this.child && this.child.exitCode === null && this.child.signalCode === null) return this.status()
    this.stopping = false
    return await this.enqueue(async () => {
      if (this.stopping) return this.status()
      this.restartCount = 0
      this.lastError = undefined
      const current = this.child
      if (current) {
        const killed = await this.killAndWait(current, this.options.shutdownTimeoutMs)
        if (!killed) {
          this.state = 'FAILED'
          this.lastError = 'Engine did not exit before user retry'
          return this.status()
        }
        if (this.child === current) this.child = null
      }
      await this.spawnWithBudget()
      return this.status()
    })
  }

  async onResumeOrNetworkChange(): Promise<void> {
    await this.enqueue(async () => {
      if (this.stopping) return
      if (this.state === 'READY') {
        const healthy = await this.health()
        if (this.stopping) return
        if (healthy) return
        this.state = 'DEGRADED'
        this.lastError = 'Engine health check failed after resume/network change'
      }
      if (this.state === 'DEGRADED' || this.state === 'FAILED') {
        await this.restartWithBudget()
      }
    })
  }

  async shutdown(): Promise<void> {
    // Stop must not queue behind a health check or a restart backoff.
    this.stopping = true
    const child = this.child
    if (!child) {
      this.state = 'STOPPED'
      return
    }
    const deadline = performance.now() + this.gracefulShutdownTimeoutMs
    if (this.port && this.secret) {
      let readinessTimer: NodeJS.Timeout | undefined
      try {
        if (this.startupReady) {
          // Wait only for this child's listener, never for a queued health check or restart.
          await Promise.race([
            this.startupReady,
            new Promise<never>((_, reject) => {
              readinessTimer = setTimeout(() => reject(new Error('Engine readiness was not confirmed before shutdown')), this.gracefulShutdownTimeoutMs)
            }),
          ])
        }
        if (child.exitCode === null && child.signalCode === null) {
          const remaining = deadline - performance.now()
          if (remaining <= 0) throw new Error('Engine shutdown deadline expired')
          const response = await this.options.fetchImpl(`${this.baseUrl()}/api/desktop/shutdown`, {
            method: 'POST',
            headers: this.desktopHeaders(),
            signal: AbortSignal.timeout(Math.ceil(remaining))
          })
          if (!response.ok) throw new Error('Engine refused shutdown: durable completion was not confirmed')
        }
      } catch (error) {
        this.options.logger.warn('Graceful engine shutdown request failed', { error: String(error) })
        if (child.exitCode === null && child.signalCode === null) {
          this.state = 'FAILED'
          this.lastError = 'Shutdown not confirmed; engine retained to preserve pending data. Close again to retry.'
          throw new Error(this.lastError)
        }
      } finally {
        clearTimeout(readinessTimer)
      }
    }
    const exited = await this.waitForExit(child, Math.max(0, deadline - performance.now()))
    if (!exited) {
      this.state = 'FAILED'
      this.lastError = 'Shutdown not confirmed; engine retained to preserve pending data. Close again to retry.'
      throw new Error(this.lastError)
    }
    if (child.exitCode !== 0 || child.signalCode !== null) {
      if (this.child === child) this.child = null
      this.state = 'FAILED'
      this.lastError = 'Engine exited without a successful durable shutdown'
      throw new Error(this.lastError)
    }
    if (this.child === child) this.child = null
    this.state = 'STOPPED'
  }

  private async enqueue<T>(work: () => Promise<T>): Promise<T> {
    const next = this.operation.then(work, work)
    this.operation = next.catch(() => undefined)
    return await next
  }

  private async spawnWithBudget(): Promise<void> {
    while (!this.stopping) {
      const ready = await this.spawnOnce()
      if (ready) return
      if (this.restartCount >= this.options.maxRestarts) {
        this.state = 'FAILED'
        this.lastError = this.lastError ?? 'Engine restart budget exhausted'
        return
      }
      this.restartCount += 1
      this.state = 'RESTARTING'
      await this.options.sleep(this.options.backoffMs * this.restartCount)
    }
  }

  private async restartWithBudget(): Promise<void> {
    if (this.stopping) return
    if (this.restartCount >= this.options.maxRestarts) {
      this.state = 'FAILED'
      this.lastError = 'Engine restart budget exhausted'
      return
    }
    const current = this.child
    if (current) {
      const killed = await this.killAndWait(current, this.options.shutdownTimeoutMs)
      if (!killed) {
        this.state = 'FAILED'
        this.lastError = 'Engine did not exit before restart'
        return
      }
      if (this.child === current) this.child = null
    }
    while (!this.stopping) {
      if (this.restartCount >= this.options.maxRestarts) {
        this.state = 'FAILED'
        this.lastError = 'Engine restart budget exhausted'
        return
      }
      this.restartCount += 1
      this.state = 'RESTARTING'
      await this.options.sleep(this.options.backoffMs * this.restartCount)
      const ready = await this.spawnOnce()
      if (ready) return
    }
  }

  private async spawnOnce(): Promise<boolean> {
    this.state = this.restartCount > 0 ? 'RESTARTING' : 'STARTING'
    this.port = await this.options.reservePort()
    if (this.stopping) return true
    this.secret = createSecret()
    const logger = this.options.logger.child([this.secret])
    const command = this.command()
    const args = this.args(this.port)
    logger.info('Starting OptionMesh engine', { command, packaged: this.options.app.isPackaged })
    const child = this.options.spawnProcess(command, args, {
      shell: false,
      windowsHide: true,
      stdio: 'pipe',
      env: this.childEnvironment()
    })
    this.child = child

    this.startupReady = this.waitForReady(child, this.port, logger)
    const ready = await this.startupReady
    this.startupReady = null
    if (this.stopping) return true
    if (!ready) {
      const killed = await this.killAndWait(child, this.options.shutdownTimeoutMs)
      if (this.child === child) this.child = null
      if (!killed) {
        this.state = 'FAILED'
        this.lastError = 'Engine did not exit after failed startup'
        return true
      }
      return false
    }
    const healthy = await this.health()
    if (this.stopping) return true
    if (!healthy) {
      this.state = 'DEGRADED'
      this.lastError = 'Engine READY emitted but authenticated health failed'
      const killed = await this.killAndWait(child, this.options.shutdownTimeoutMs)
      if (this.child === child) this.child = null
      if (!killed) {
        this.state = 'FAILED'
        this.lastError = 'Engine did not exit after failed health check'
        return true
      }
      return false
    }
    this.state = 'READY'
    this.lastError = undefined
    this.attachExitRestart(child)
    return true
  }

  private command(): string {
    if (this.options.app.isPackaged) return this.options.paths.engineExecutable
    return this.options.pythonExecutable || process.env.OPTIONMESH_DEV_PYTHON || 'python'
  }

  private args(port: number): string[] {
    const common = [
      '--host',
      '127.0.0.1',
      '--port',
      String(port),
      '--data-root',
      this.options.paths.dataRoot,
      '--cache-root',
      this.options.paths.cacheRoot,
      '--config-root',
      this.options.paths.configRoot,
      '--log-root',
      this.options.paths.logRoot
    ]
    if (this.options.app.isPackaged) return common
    return [this.options.paths.pythonEntryPoint, ...common]
  }

  private childEnvironment(): NodeJS.ProcessEnv {
    const env: NodeJS.ProcessEnv = {
      ...process.env,
      // ponytail: one BLAS worker by default; preserve explicit native-pool tuning.
      OPENBLAS_NUM_THREADS: process.env.OPENBLAS_NUM_THREADS || process.env.GOTO_NUM_THREADS || process.env.OMP_NUM_THREADS || '1',
      OPTIONMESH_DESKTOP_SECRET: this.secret ?? '',
      OPTIONMESH_DATA_ROOT: this.options.paths.dataRoot,
      OPTIONMESH_CACHE_ROOT: this.options.paths.cacheRoot,
      OPTIONMESH_CONFIG_ROOT: this.options.paths.configRoot,
      OPTIONMESH_LOG_ROOT: this.options.paths.logRoot
    }
    if (this.options.app.isPackaged) {
      delete env.PYTHONHOME
      delete env.PYTHONPATH
    }
    return env
  }

  private async waitForReady(child: ChildProcessWithoutNullStreams, expectedPort: number, logger: Logger): Promise<boolean> {
    let stdoutBuffer = ''
    let stderrBuffer = ''
    return await new Promise<boolean>((resolve) => {
      let settled = false
      const finish = (value: boolean, error?: string): void => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        if (error) {
          this.lastError = error
          logger.error(error)
        }
        resolve(value)
      }
      const timer = setTimeout(() => finish(false, 'Engine READY timeout'), this.options.readyTimeoutMs)
      child.stdout.on('data', (chunk: Buffer) => {
        const parsed = normalizeLineBuffer(stdoutBuffer, chunk, this.options.maxOutputBufferBytes)
        stdoutBuffer = parsed.rest
        if (parsed.truncated) logger.warn('engine stdout buffer truncated')
        for (const line of parsed.lines) {
          const ready = parseReadyLine(line, expectedPort, child.pid)
          if (ready) {
            finish(true)
          } else if (line.includes('ENGINE_READY')) {
            finish(false, 'Invalid ENGINE_READY payload')
          } else if (line.trim()) {
            logger.info('engine stdout', { line })
          }
        }
      })
      child.stderr.on('data', (chunk: Buffer) => {
        const parsed = normalizeLineBuffer(stderrBuffer, chunk, this.options.maxOutputBufferBytes)
        stderrBuffer = parsed.rest
        if (parsed.truncated) logger.warn('engine stderr buffer truncated')
        for (const line of parsed.lines) {
          if (line.trim()) logger.warn('engine stderr', { line })
        }
      })
      child.once('exit', (code, signal) => finish(false, `Engine exited before READY: code=${code ?? 'null'} signal=${signal ?? 'null'}`))
      child.once('error', (error) => finish(false, `Engine spawn error: ${error.message}`))
    })
  }

  private attachExitRestart(child: ChildProcessWithoutNullStreams): void {
    child.once('exit', () => {
      if (this.stopping || this.child !== child) return
      this.child = null
      this.state = 'DEGRADED'
      void this.enqueue(async () => {
        if (!this.stopping && !this.child) await this.restartWithBudget()
      })
    })
  }

  private async health(): Promise<boolean> {
    if (!this.port || !this.secret) return false
    try {
      const response = await this.options.fetchImpl(`${this.baseUrl()}/api/desktop/health`, {
        method: 'GET',
        headers: this.desktopHeaders(),
        signal: AbortSignal.timeout(2_000)
      })
      if (!response.ok) return false
      const body = (await response.json()) as { ok?: unknown }
      return body.ok === true
    } catch {
      return false
    }
  }

  private async waitForExit(child: ChildProcessWithoutNullStreams, timeoutMs: number): Promise<boolean> {
    if (child.exitCode !== null || child.signalCode !== null) return true
    return await new Promise<boolean>((resolve) => {
      let settled = false
      const finish = (value: boolean): void => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        resolve(value)
      }
      const timer = setTimeout(() => finish(false), timeoutMs)
      child.once('exit', () => finish(true))
    })
  }

  private async killAndWait(child: ChildProcessWithoutNullStreams, timeoutMs: number): Promise<boolean> {
    if (child.exitCode !== null || child.signalCode !== null) return true
    const accepted = await terminateProcessTree(child)
    if (!accepted) {
      this.options.logger.warn('Engine process-tree kill failed', { pid: child.pid })
      return false
    }
    return await this.waitForExit(child, timeoutMs)
  }
}

export const engineSupervisorInternals = { parseReadyLine, normalizeLineBuffer }
