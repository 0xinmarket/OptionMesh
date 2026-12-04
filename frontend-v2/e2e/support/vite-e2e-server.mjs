import http from 'node:http'
import { createServer as createViteServer } from 'vite'

const host = '127.0.0.1'
const port = Number(process.env.OPTIONMESH_E2E_PORT ?? 5175)
let closing = false

const vite = await createViteServer({
  configFile: './vite.config.ts',
  mode: 'e2e',
  server: {
    middlewareMode: true,
    hmr: false,
  },
})

const server = http.createServer((request, response) => {
  if (request.method === 'POST' && request.url === '/__e2e__/shutdown') {
    response.writeHead(200, { 'content-type': 'text/plain; charset=utf-8' })
    response.end('ok')
    setImmediate(() => void shutdown())
    return
  }
  vite.middlewares(request, response)
})

server.on('error', (error) => {
  console.error(error)
  process.exitCode = 1
})

server.listen(port, host, () => {
  console.log(`OptionMesh E2E Vite server listening at http://${host}:${port}`)
})

async function shutdown() {
  if (closing) return
  closing = true
  const forceExit = setTimeout(() => process.exit(0), 5_000)
  forceExit.unref()
  await vite.close().catch(() => undefined)
  server.close(() => process.exit(0))
}

process.on('SIGINT', () => void shutdown())
process.on('SIGTERM', () => void shutdown())
