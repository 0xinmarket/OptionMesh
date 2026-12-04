import fs from 'node:fs'
import path from 'node:path'

export interface Logger {
  info(message: string, details?: Record<string, unknown>): void
  warn(message: string, details?: Record<string, unknown>): void
  error(message: string, details?: Record<string, unknown>): void
  child(extraRedactions: string[]): Logger
}

export interface LoggerOptions {
  filePath: string
  maxBytes?: number
  maxFiles?: number
  redactions?: string[]
  now?: () => Date
}

const DEFAULT_MAX_BYTES = 1_000_000
const DEFAULT_MAX_FILES = 5

function redactText(value: string, redactions: readonly string[]): string {
  let result = value
  for (const secret of redactions) {
    if (secret.length > 0) {
      result = result.split(secret).join('[redacted]')
    }
  }
  return result
}

function serialize(details: Record<string, unknown> | undefined, redactions: readonly string[]): string {
  if (!details) return ''
  try {
    return ` ${redactText(JSON.stringify(details), redactions)}`
  } catch {
    return ' {"details":"[unserializable]"}'
  }
}

function redactUnknown(value: unknown, redactions: readonly string[]): unknown {
  if (typeof value === 'string') return redactText(value, redactions)
  if (Array.isArray(value)) return value.map((item) => redactUnknown(item, redactions))
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, redactUnknown(item, redactions)])
    )
  }
  return value
}

export class RotatingFileLogger implements Logger {
  private readonly filePath: string
  private readonly maxBytes: number
  private readonly maxFiles: number
  private readonly redactions: string[]
  private readonly now: () => Date

  constructor(options: LoggerOptions) {
    this.filePath = options.filePath
    this.maxBytes = options.maxBytes ?? DEFAULT_MAX_BYTES
    this.maxFiles = options.maxFiles ?? DEFAULT_MAX_FILES
    this.redactions = [...(options.redactions ?? [])]
    this.now = options.now ?? (() => new Date())
    fs.mkdirSync(path.dirname(this.filePath), { recursive: true })
  }

  child(extraRedactions: string[]): Logger {
    return new RotatingFileLogger({
      filePath: this.filePath,
      maxBytes: this.maxBytes,
      maxFiles: this.maxFiles,
      redactions: [...this.redactions, ...extraRedactions],
      now: this.now
    })
  }

  info(message: string, details?: Record<string, unknown>): void {
    this.write('info', message, details)
  }

  warn(message: string, details?: Record<string, unknown>): void {
    this.write('warn', message, details)
  }

  error(message: string, details?: Record<string, unknown>): void {
    this.write('error', message, details)
  }

  private write(level: 'info' | 'warn' | 'error', message: string, details?: Record<string, unknown>): void {
    this.rotateIfNeeded()
    const line = `${this.now().toISOString()} ${level.toUpperCase()} ${redactText(message, this.redactions)}${serialize(details, this.redactions)}\n`
    fs.appendFileSync(this.filePath, line, { encoding: 'utf8' })
  }

  private rotateIfNeeded(): void {
    try {
      const stat = fs.statSync(this.filePath)
      if (stat.size < this.maxBytes) return
    } catch {
      return
    }

    for (let index = this.maxFiles - 1; index >= 1; index -= 1) {
      const source = `${this.filePath}.${index}`
      const target = `${this.filePath}.${index + 1}`
      if (fs.existsSync(source)) {
        if (index + 1 > this.maxFiles) fs.rmSync(source, { force: true })
        else fs.renameSync(source, target)
      }
    }
    fs.renameSync(this.filePath, `${this.filePath}.1`)
  }
}

export class MemoryLogger implements Logger {
  readonly entries: Array<{ level: string; message: string; details?: Record<string, unknown> }> = []
  private readonly redactions: string[]

  constructor(redactions: string[] = []) {
    this.redactions = redactions
  }

  child(extraRedactions: string[]): Logger {
    return new MemoryLogger([...this.redactions, ...extraRedactions])
  }

  info(message: string, details?: Record<string, unknown>): void {
    this.push('info', message, details)
  }

  warn(message: string, details?: Record<string, unknown>): void {
    this.push('warn', message, details)
  }

  error(message: string, details?: Record<string, unknown>): void {
    this.push('error', message, details)
  }

  private push(level: string, message: string, details?: Record<string, unknown>): void {
    const entry: { level: string; message: string; details?: Record<string, unknown> } = {
      level,
      message: redactText(message, this.redactions)
    }
    if (details !== undefined) entry.details = redactUnknown(details, this.redactions) as Record<string, unknown>
    this.entries.push(entry)
  }
}
