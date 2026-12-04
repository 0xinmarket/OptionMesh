import type { BrowserWindow, HandlerDetails, Session, Shell } from 'electron'

function isAllowedAppUrl(url: string): boolean {
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'app:' && parsed.hostname === 'optionmesh'
  } catch {
    return false
  }
}

function isAllowedExternalUrl(url: string): boolean {
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:'
  } catch {
    return false
  }
}

export function configureWindowSecurity(window: Pick<BrowserWindow, 'webContents'>, shell: Pick<Shell, 'openExternal'>): void {
  window.webContents.setWindowOpenHandler((details: HandlerDetails) => {
    if (isAllowedExternalUrl(details.url)) {
      void shell.openExternal(details.url)
    }
    return { action: 'deny' }
  })
  window.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedAppUrl(url)) event.preventDefault()
  })
}

export function configureSessionSecurity(session: Pick<Session, 'setPermissionRequestHandler'>): void {
  session.setPermissionRequestHandler((_webContents, _permission, callback) => {
    callback(false)
  })
}

export function isTrustedIpcEvent(event: { senderFrame?: { url?: string } | null }): boolean {
  return isAllowedAppUrl(event.senderFrame?.url ?? '')
}

export function requireTrustedIpcEvent(event: { senderFrame?: { url?: string } | null }): void {
  if (!isTrustedIpcEvent(event)) throw new Error('Untrusted IPC sender')
}

export const securityInternals = { isAllowedAppUrl, isAllowedExternalUrl, isTrustedIpcEvent }