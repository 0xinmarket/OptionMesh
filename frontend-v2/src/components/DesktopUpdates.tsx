import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { desktopBridge, type DesktopUpdateState } from '../lib/desktopBridge'
import { listenForUpdatePreparation } from '../lib/desktopUpdates'
import { hasUnsavedTrainingState, retryFailedTrainingSave } from '../training/storage'
import './desktop-updates.css'

export function DesktopUpdates() {
  const updates = desktopBridge()?.updates
  const [state, setState] = useState<DesktopUpdateState>({ phase: 'disabled' })
  const [preparing, setPreparing] = useState<'quit' | 'update' | null>(null)
  const [open, setOpen] = useState(false)
  const [confirmAcademy, setConfirmAcademy] = useState(false)
  const panelId = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const notice = useRef<HTMLDivElement>(null)
  const revision = useRef(0)
  useEffect(() => {
    if (!updates) return
    let current = true
    let received = false
    const off = updates.onStatus((next) => { revision.current++; received = true; if (current) setState(next) })
    const offPrepare = listenForUpdatePreparation(updates, (value) => { if (current) setPreparing(value) })
    void updates.status().then((next) => { if (current && !received) setState(next) }).catch(() => undefined)
    return () => { current = false; off(); offPrepare() }
  }, [updates])
  useEffect(() => { if (preparing) notice.current?.focus() }, [preparing])
  if (!updates || (state.phase === 'disabled' && !preparing)) return null
  const labels: Record<DesktopUpdateState['phase'], string> = {
    disabled: '', idle: 'Check for updates', checking: 'Checking for updates…',
    available: state.manualOnGitHub ? 'Download installer' : 'Download',
    downloading: `Downloading · ${Math.floor(state.percent ?? 0)} %`,
    downloaded: 'Restart and install', installing: 'Saving and restarting…', error: 'Try again'
  }
  const busy = ['checking', 'downloading', 'installing'].includes(state.phase)
  const run = (action: () => Promise<DesktopUpdateState>) => {
    const started = revision.current
    void action().then((next) => { if (revision.current === started) setState(next) }).catch(() => {
      if (revision.current === started) setState((previous) => ({ ...previous, phase: 'error', message: 'Update service unavailable.' }))
    })
  }
  const close = () => { setOpen(false); setConfirmAcademy(false); trigger.current?.focus() }
  const act = () => {
    if (state.phase === 'available') run(updates.download)
    else if (state.phase !== 'downloaded') run(updates.check)
    else if (hasUnsavedTrainingState()) setConfirmAcademy(true)
    else run(updates.install)
  }
  const candidateAvailable = ['available', 'downloading', 'downloaded'].includes(state.phase)
  return <>
    {state.phase !== 'disabled' && <div className="desktop-updates">
      <button ref={trigger} type="button" className={`desktop-update-button${candidateAvailable ? ' has-update' : ''}`}
        onClick={() => { if (open) close(); else setOpen(true) }}
        aria-expanded={open} aria-controls={open ? panelId : undefined}
        title={candidateAvailable ? 'Update available' : 'Updates'}
        aria-label={candidateAvailable ? 'Update available' : 'Updates'}>
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4v11m-4-4 4 4 4-4" /></svg>
      </button>
    </div>}
    {open && createPortal(<section id={panelId} className="desktop-update-panel" aria-label="OptionMesh updates"
      onKeyDown={(event) => { if (event.key === 'Escape') { event.preventDefault(); close() } }}>
      <header><b>Updates</b><button type="button" onClick={close}>Close</button></header>
      <p>Installed version · {state.installedVersion ?? '—'}</p>
      {state.version && <p>Available version · {state.version}</p>}
      {state.notes && <pre aria-label="What’s new">{state.notes}</pre>}
      {state.manualOnGitHub && state.phase === 'available' && <p>Save your work and close OptionMesh before running the installer.</p>}
      {state.phase === 'downloading' && <progress aria-label="Download progress" max={100} value={state.percent ?? 0} />}
      {state.message && <p role="status">{state.message}</p>}
      {confirmAcademy ? <>
        <p role="status">An Academy draft has unsaved changes.</p>
        <button type="button" onClick={() => {
          setConfirmAcademy(false)
          retryFailedTrainingSave()
          run(updates.install)
        }}>Save and continue</button>
        <button type="button" onClick={() => setConfirmAcademy(false)}>Cancel</button>
      </> : <button type="button" disabled={busy} onClick={act}>{labels[state.phase]}</button>}
    </section>, document.body)}
    {preparing && createPortal(<div className="desktop-update-backdrop"><div ref={notice} tabIndex={-1} role="alertdialog" aria-modal="true" aria-label={preparing === 'quit' ? 'Preparing to close' : 'Preparing update'}><b>Saving your work</b><p>OptionMesh will {preparing === 'quit' ? 'close' : 'restart'} only after saving is confirmed.</p></div></div>, document.body)}
  </>
}
