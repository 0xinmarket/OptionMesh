import type { OptionMeshDesktopApi } from './desktopBridge'
import { flushDesktopPreferences } from './desktopPreferences'

export function listenForUpdatePreparation(updates: OptionMeshDesktopApi['updates'], preparing: (reason: 'quit' | 'update' | null) => void): () => void {
  let active: { id: string; reason: 'quit' | 'update'; unlock: () => void } | null = null
  const release = () => { active?.unlock(); active = null; preparing(null) }
  const offStatus = updates.onStatus((state) => { if (active?.reason === 'update' && state.phase !== 'installing') release() })
  const offPrepare = updates.onPrepare((id, reason) => {
    if (reason === 'cancel') {
      if (active?.id === id) release()
      return
    }
    if (active) { void updates.prepared(id, false).catch(() => undefined); return }
    const root = document.querySelector<HTMLElement>('.terminal-app')
    const focused = document.activeElement
    const inert = root?.hasAttribute('inert') ?? false
    root?.setAttribute('inert', '')
    const stopShortcut = (event: KeyboardEvent) => { event.preventDefault(); event.stopImmediatePropagation() }
    window.addEventListener('keydown', stopShortcut, true)
    const unlock = () => {
      if (!inert) root?.removeAttribute('inert')
      window.removeEventListener('keydown', stopShortcut, true)
      if (focused instanceof HTMLElement && focused.isConnected) focused.focus()
    }
    active = { id, reason, unlock }
    preparing(reason)
    void (async () => {
      try {
        await flushDesktopPreferences()
        // Existing dirty-draft guards (including Academy) veto quit and restart.
        const event = new Event('beforeunload', { cancelable: true })
        if (!window.dispatchEvent(event)) throw new Error('Unsaved changes')
        if (active?.id === id) await updates.prepared(id, true)
      } catch {
        if (active?.id === id) {
          release()
          await updates.prepared(id, false).catch(() => undefined)
        }
      }
    })()
  })
  return () => { offPrepare(); offStatus(); release() }
}
