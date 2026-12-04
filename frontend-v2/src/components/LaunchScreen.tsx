import optionMeshEmblem from '../../../branding/logos/svg/optionmesh-emblem-white.svg?url'
import optionMeshWordmark from '../../../branding/logos/svg/optionmesh-wordmark-white.svg?url'
import { clientTimeZone } from '../lib/format'
import type { StartupPreloadProgress } from '../lib/startupPreload'

export type LaunchPhase = 'connecting' | 'synchronizing' | 'preparing' | 'ready' | 'error'

type LaunchScreenProps = { phase: LaunchPhase; publicVenues?: number; progress?: StartupPreloadProgress | null; error?: string | null; onRetry: () => void }

const phaseCopy: Record<Exclude<LaunchPhase, 'error'>, string> = {
  connecting: 'CONNECTING TO LOCAL TERMINAL',
  synchronizing: 'SYNCHRONIZING RAW + AGGREGATED MARKET CONTEXT',
  preparing: 'PREPARING TERMINAL MODULES',
  ready: 'MARKET CONTEXT READY',
}

export function LaunchScreen({ phase, publicVenues, progress, error, onRetry }: LaunchScreenProps) {
  const isError = phase === 'error'
  const status = isError ? error ?? 'LOCAL SERVICE UNAVAILABLE' : phaseCopy[phase]
  const progressTotal = progress?.total ?? 0
  const progressDone = progress ? Math.min(progress.total, progress.completed + progress.failed) : 0
  const progressPercent = progressTotal ? Math.round((progressDone / progressTotal) * 100) : 0
  const detail = isError
    ? 'Check the local API, then synchronize again.'
    : phase === 'connecting'
      ? 'Opening local market-data channels'
      : phase === 'preparing'
        ? `${progress?.current ?? 'Loading chart and terminal code'} · ${progressDone}/${progressTotal || startupModuleTotalFallback} modules checked`
        : `${publicVenues ?? 0} public venues · GEX datasets prepared before terminal access`
  return <section className={`launch-screen ${phase === 'ready' ? 'is-leaving' : ''}`} aria-live="polite" aria-label="OptionMesh startup">
    <div className="launch-flux" />
    <div className="launch-content">
      <div className="launch-mark"><img src={optionMeshEmblem} alt="" /><img src={optionMeshWordmark} alt="OptionMesh" /></div>
      <div className="launch-status"><span className={isError ? 'is-error' : ''} />{status}</div>
      <div className="launch-trace" aria-hidden="true"><i /></div>
      {phase === 'preparing' && progressTotal > 0 && <div className="launch-progress" role="progressbar" aria-label="Terminal module preparation progress" aria-valuemin={0} aria-valuemax={progressTotal} aria-valuenow={progressDone}>
        <span className="launch-progress-track"><i style={{ transform: `scaleX(${progressPercent / 100})` }} /></span><b>{progressDone}/{progressTotal}</b>
      </div>}
      <p>{detail}</p>
      {isError && <button type="button" onClick={onRetry}>RETRY SYNCHRONIZATION</button>}
    </div>
    <div className="launch-footer"><span>OPTIONMESH TERMINAL</span><span>PUBLIC MARKET DATA · LOCAL {clientTimeZone()}</span></div>
  </section>
}

const startupModuleTotalFallback = 17
