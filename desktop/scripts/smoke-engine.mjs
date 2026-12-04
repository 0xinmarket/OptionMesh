import { execFileSync, spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { verifyAgentReads } from './smoke-agent-cli.mjs'

const engine = process.argv[2]
if (!engine || !fs.existsSync(engine)) throw new Error('Usage: node smoke-engine.mjs <optionmesh-engine.exe>')

const env = { ...process.env, PYTHONHOME: '', PYTHONPATH: '' }
const tls = execFileSync(engine, ['--check-tls'], { encoding: 'utf8', env, timeout: 20_000, windowsHide: true })
if (tls.trim() !== 'TLS contexts initialized') throw new Error('Frozen engine TLS context check failed')

const checkCli = process.argv.includes('--cli')
const sandbox = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-frozen-smoke-é-'))
const root = checkCli ? path.join(sandbox, 'optionmesh-desktop') : sandbox
const cli = path.join(path.dirname(path.resolve(engine)), 'optionmesh.exe')
if (checkCli) {
  const seed = path.join(root, 'cache', 'latest', 'normalized', 'deribit', 'instrument_catalog')
  fs.mkdirSync(seed, { recursive: true })
  fs.copyFileSync(fileURLToPath(new URL('../test/fixtures/agent-catalog.parquet', import.meta.url)), path.join(seed, 'latest.parquet'))
}
const secret = randomBytes(32).toString('base64url')

const port = await new Promise((resolve, reject) => {
  const server = net.createServer()
  server.once('error', reject)
  server.listen(0, '127.0.0.1', () => {
    const address = server.address()
    if (!address || typeof address === 'string') return reject(new Error('Could not reserve loopback port'))
    server.close((error) => error ? reject(error) : resolve(address.port))
  })
})

const child = spawn(engine, [
  '--host', '127.0.0.1', '--port', String(port),
  '--data-root', path.join(root, 'data'),
  '--cache-root', path.join(root, 'cache'),
  '--config-root', path.join(root, 'config'),
  '--log-root', path.join(root, 'logs')
], {
  shell: false,
  windowsHide: true,
  env: { ...env, ...(checkCli ? {
    HTTP_PROXY: 'http://127.0.0.1:1', HTTPS_PROXY: 'http://127.0.0.1:1',
    ALL_PROXY: 'http://127.0.0.1:1', NO_PROXY: 'localhost,127.0.0.1'
  } : {}), OPTIONMESH_DESKTOP_SECRET: secret }
})

let output = ''
let stderr = ''
child.stdout.on('data', (chunk) => { output = (output + chunk.toString('utf8')).slice(-64_000) })
child.stderr.on('data', (chunk) => { stderr = (stderr + chunk.toString('utf8')).slice(-64_000) })

async function waitForReady() {
  const deadline = Date.now() + 30_000
  while (Date.now() < deadline) {
    for (const line of output.split(/\r?\n/)) {
      try {
        const ready = JSON.parse(line)
        if (ready.event === 'ENGINE_READY' && ready.host === '127.0.0.1' && ready.port === port && ready.desktop === true && (ready.pid === child.pid || ready.launcher_pid === child.pid)) return ready
      } catch { /* Ignore non-protocol output. */ }
    }
    if (child.exitCode !== null) throw new Error(`Frozen engine exited before READY (${child.exitCode}): ${stderr.replaceAll(secret, '[redacted]')}`)
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`Frozen engine READY timeout: ${stderr.replaceAll(secret, '[redacted]')}`)
}

try {
  const started = performance.now()
  const ready = await waitForReady()
  const unauthenticated = await fetch(`http://127.0.0.1:${port}/api/desktop/health`)
  if (unauthenticated.status !== 401) throw new Error(`Expected unauthenticated 401, got ${unauthenticated.status}`)
  const health = await fetch(`http://127.0.0.1:${port}/api/desktop/health`, { headers: { 'X-OptionMesh-Desktop-Secret': secret } })
  if (!health.ok || (await health.json()).ok !== true) throw new Error('Authenticated frozen health check failed')
  if (checkCli) await verifyAgentReads(cli, root, secret)
  const shutdown = await fetch(`http://127.0.0.1:${port}/api/desktop/shutdown`, { method: 'POST', headers: { 'X-OptionMesh-Desktop-Secret': secret } })
  if (!shutdown.ok) throw new Error(`Frozen shutdown failed (${shutdown.status})`)
  await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('Frozen engine did not exit after shutdown')), 20_000)
    child.once('exit', (code) => { clearTimeout(timeout); code === 0 ? resolve() : reject(new Error(`Frozen engine exited ${code}`)) })
  })
  console.log(JSON.stringify({ ok: true, tlsReady: true, readyMs: Math.round(performance.now() - started), pid: ready.pid, port, root }))
  if (checkCli) await verifyAgentReads(cli, root, secret, { stopped: true })
} catch (error) {
  // Keep the diagnostic local to this disposable profile.
  fs.writeFileSync(path.join(root, 'smoke-stderr.txt'), stderr.replaceAll(secret, '[redacted]'))
  console.error(`Isolated smoke diagnostics: ${root}`)
  throw error
} finally {
  if (child.exitCode === null) child.kill()
}
