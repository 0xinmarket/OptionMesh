import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { APP_CONTENT_SECURITY_POLICY, appProtocolInternals } from '../src/main/appProtocol.js'

describe('app protocol path safety', () => {
  it('serves only files under the frontend root and falls back to index for routes', () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-protocol-'))
    fs.writeFileSync(path.join(root, 'index.html'), '<html></html>')
    fs.mkdirSync(path.join(root, 'assets'))
    fs.writeFileSync(path.join(root, 'assets', 'app.js'), 'console.log(1)')

    expect(appProtocolInternals.safeFrontendPath(root, 'app://optionmesh/assets/app.js')).toBe(path.join(root, 'assets', 'app.js'))
    expect(appProtocolInternals.safeFrontendPath(root, 'app://optionmesh/workspace/chain')).toBe(path.join(root, 'index.html'))
    expect(appProtocolInternals.safeFrontendPath(root, 'app://optionmesh/assets/missing.js')).toBeNull()
    expect(appProtocolInternals.safeFrontendPath(root, 'app://optionmesh/../../secret.txt')).toBeNull()
    expect(appProtocolInternals.safeFrontendPath(root, 'https://optionmesh/assets/app.js')).toBeNull()
  })

  it('adds a restrictive CSP without unsafe-eval to app protocol responses', () => {
    const secured = appProtocolInternals.withSecurityHeaders(new Response('<html></html>', { status: 200 }))

    expect(secured.headers.get('content-security-policy')).toBe(APP_CONTENT_SECURITY_POLICY)
    expect(secured.headers.get('content-security-policy')).toContain("connect-src 'self'")
    expect(secured.headers.get('content-security-policy')).not.toContain('unsafe-eval')
    expect(secured.headers.get('x-content-type-options')).toBe('nosniff')
  })
})
