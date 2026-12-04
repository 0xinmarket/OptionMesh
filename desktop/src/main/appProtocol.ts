import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import type { Net, Protocol } from 'electron'
import type { Logger } from './logger.js'

export const APP_CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "frame-ancestors 'none'",
  "form-action 'none'"
].join('; ')

export function registerPrivilegedAppScheme(protocol: Pick<Protocol, 'registerSchemesAsPrivileged'>): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: 'app',
      privileges: {
        standard: true,
        secure: true,
        supportFetchAPI: true,
        corsEnabled: false
      }
    }
  ])
}

function safeFrontendPath(frontendRoot: string, requestUrl: string): string | null {
  const url = new URL(requestUrl)
  if (url.protocol !== 'app:' || url.hostname !== 'optionmesh') return null
  let decoded: string
  try {
    decoded = decodeURIComponent(url.pathname)
  } catch {
    return null
  }
  if (requestUrl.includes('..') || decoded.split('/').includes('..')) return null
  const requested = decoded === '/' ? '/index.html' : decoded
  const candidate = path.resolve(frontendRoot, `.${requested}`)
  const relative = path.relative(frontendRoot, candidate)
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) return null
  if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate
  if (path.extname(decoded)) return null
  return path.join(frontendRoot, 'index.html')
}

function withSecurityHeaders(response: Response): Response {
  const headers = new Headers(response.headers)
  headers.set('content-security-policy', APP_CONTENT_SECURITY_POLICY)
  headers.set('x-content-type-options', 'nosniff')
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers
  })
}

export function registerAppProtocol(
  protocol: Pick<Protocol, 'handle'>,
  net: Pick<Net, 'fetch'>,
  frontendRoot: string,
  logger: Logger
): void {
  protocol.handle('app', async (request) => {
    const target = safeFrontendPath(frontendRoot, request.url)
    if (!target || !fs.existsSync(target)) {
      logger.warn('app protocol rejected or frontend missing', { url: request.url })
      return new Response('<!doctype html><title>OptionMesh</title><main>OptionMesh desktop shell is starting.</main>', {
        status: target ? 503 : 404,
        headers: {
          'content-type': 'text/html; charset=utf-8',
          'content-security-policy': APP_CONTENT_SECURITY_POLICY,
          'x-content-type-options': 'nosniff'
        }
      })
    }
    return withSecurityHeaders(await net.fetch(pathToFileURL(target).toString()))
  })
}

export const appProtocolInternals = { safeFrontendPath, withSecurityHeaders }
