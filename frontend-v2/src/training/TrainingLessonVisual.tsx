import { useRef, useState } from 'react'
import { useModalOverlay } from '../lib/useModalOverlay'
import type { TrainingLesson } from './content'
import { OptionsEducationFigure } from './OptionsEducationFigure'
import './training-visuals.css'

const screenshotSources = import.meta.glob('./media/screenshots/*.png', {
  query: '?url',
  import: 'default',
  eager: true,
}) as Record<string, string>

type Callout = { label: string; x: number; y: number }
type ScreenshotConfig = { page: string; title: string; caption: string; callouts: Callout[] }

const screenshotLessons: Record<string, ScreenshotConfig> = {
  'OM-03.01': { page: 'options-screener', title: 'Options Screener', caption: 'Rank observed contracts while keeping venue, expiry and missing fields visible.', callouts: [{ label: 'Scope and source state', x: 51, y: 12 }, { label: 'Filters change the observed set', x: 32, y: 24 }, { label: 'Comparable contract rows', x: 59, y: 55 }] },
  'OM-03.02': { page: 'options-chain', title: 'Options Chain', caption: 'Read expiry first, then use the strike spine to compare calls and puts at the same level.', callouts: [{ label: 'Expiry navigator', x: 43, y: 21 }, { label: 'Calls and puts share one strike', x: 51, y: 48 }, { label: 'Quotes retain bid and ask', x: 77, y: 61 }] },
  'OM-03.04': { page: 'contract-lookup', title: 'Contract Look-Up', caption: 'Move from one contract identifier to its quote, Greeks, activity and provenance.', callouts: [{ label: 'Contract identity', x: 30, y: 18 }, { label: 'Observed quote', x: 38, y: 42 }, { label: 'Source and freshness', x: 78, y: 22 }] },
  'OM-04.01': { page: 'live-flow', title: 'Live Options Flow', caption: 'Each row is an observed public print; selection is informational and never an order action.', callouts: [{ label: 'Mode and active scope', x: 70, y: 10 }, { label: 'One observed print', x: 46, y: 39 }, { label: 'Venue provenance', x: 91, y: 52 }] },
  'OM-04.04': { page: 'interval-flow', title: 'Interval Flow', caption: 'Time buckets organize observed prints without turning them into a directional signal.', callouts: [{ label: 'Bucket definition', x: 28, y: 19 }, { label: 'Call and put components', x: 45, y: 46 }, { label: 'Observed totals', x: 77, y: 28 }] },
  'OM-04.05': { page: 'odte-flow', title: '0DTE Flow', caption: 'The screen groups the nearest eligible expiry and states when true same-day contracts are absent.', callouts: [{ label: 'Active expiry scope', x: 72, y: 16 }, { label: 'Observed print families', x: 29, y: 46 }, { label: 'Underlying context', x: 54, y: 34 }] },
  'OM-04.06': { page: 'flow-alerts', title: 'Flow Alerts', caption: 'Rule labels describe observed conditions; they are not recommendations or predictions.', callouts: [{ label: 'Rule and filter scope', x: 34, y: 21 }, { label: 'Descriptive condition', x: 61, y: 44 }, { label: 'Source venue', x: 91, y: 43 }] },
  'OM-05.01': { page: 'oi-explorer', title: 'OI Explorer', caption: 'Compare current and retained open interest while keeping unavailable history explicit.', callouts: [{ label: 'Snapshot date', x: 29, y: 16 }, { label: 'Current versus retained OI', x: 42, y: 42 }, { label: 'Call and put sides', x: 77, y: 42 }] },
  'OM-05.03': { page: 'market-tide', title: 'Market Tide', caption: 'Read the chart as a time-organized description of observed options activity.', callouts: [{ label: 'Time window', x: 31, y: 20 }, { label: 'Observed flow layers', x: 48, y: 52 }, { label: 'Price context', x: 76, y: 36 }] },
  'OM-06.01': { page: 'overview', title: 'Market Overview', caption: 'Start with identity, scope and freshness before reading any metric or chart.', callouts: [{ label: 'Ticker and market scope', x: 25, y: 14 }, { label: 'Factual snapshot', x: 50, y: 29 }, { label: 'Evidence before interpretation', x: 70, y: 56 }] },
  'OM-06.02': { page: 'charting', title: 'Charting Tool', caption: 'Price charts provide underlying context; drawings and indicators remain user-controlled overlays.', callouts: [{ label: 'Underlying and interval', x: 28, y: 15 }, { label: 'Observed OHLCV', x: 49, y: 46 }, { label: 'Display tools', x: 79, y: 22 }] },
  'OM-07.01': { page: 'gex', title: 'GEX / DEX / Vanna / Charm', caption: 'Exposure panels are model-derived proxies built from public open interest and Greeks.', callouts: [{ label: 'Model and source disclosure', x: 47, y: 18 }, { label: 'Strike distribution', x: 38, y: 49 }, { label: 'Proxy limits remain visible', x: 78, y: 31 }] },
  'OM-07.03': { page: 'periscope', title: 'Venue Exposure', caption: 'Compare venues only after checking coverage, units and the selected Greek proxy.', callouts: [{ label: 'Venue coverage', x: 32, y: 19 }, { label: 'Comparable exposure profile', x: 49, y: 50 }, { label: 'Selected measure', x: 79, y: 23 }] },
  'OM-07.04': { page: 'exposures', title: 'Exposure Table', caption: 'The heat map aligns expiry and strike buckets; empty cells stay unavailable.', callouts: [{ label: 'Greek and unit', x: 28, y: 18 }, { label: 'Expiry × strike matrix', x: 51, y: 49 }, { label: 'Color scale with labels', x: 85, y: 34 }] },
  'OM-07.05': { page: 'delta-flow', title: 'Delta Flow', caption: 'Signed delta is an analytical transformation of retained public prints, not observed positioning.', callouts: [{ label: 'Window and bucket', x: 31, y: 20 }, { label: 'Price context', x: 48, y: 39 }, { label: 'Signed transformed flow', x: 67, y: 62 }] },
  'OM-08.01': { page: 'volatility', title: 'Volatility', caption: 'Separate the current surface, historical snapshots and model-derived comparisons.', callouts: [{ label: 'Ticker and surface mode', x: 31, y: 16 }, { label: 'Strike and expiry dimensions', x: 51, y: 48 }, { label: 'Risk-neutral disclosure', x: 75, y: 27 }] },
  'OM-08.03': { page: 'volatility-index', title: 'Volatility Index', caption: 'The index interpolates an explicit horizon from eligible option terms and factual quotes.', callouts: [{ label: 'Target horizon', x: 36, y: 18 }, { label: 'Eligible term strip', x: 48, y: 48 }, { label: 'Coverage state', x: 80, y: 19 }] },
}

function screenshotUrl(page: string) {
  return Object.entries(screenshotSources).find(([source]) => source.endsWith(`/optionmesh-${page}.png`))?.[1]
}

function ScreenshotVisual({ config }: { config: ScreenshotConfig }) {
  const [expanded, setExpanded] = useState(false)
  const overlayRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  useModalOverlay({ active: expanded, rootRef: overlayRef, initialFocusRef: closeRef, onDismiss: () => setExpanded(false), restoreFocusTo: triggerRef.current })
  const src = screenshotUrl(config.page)
  if (!src) return null

  const frame = (large = false) => <figure className={`training-screen-figure${large ? ' is-large' : ''}`}>
    <img src={src} alt={`${config.title} terminal capture showing the regions explained below.`} loading={large ? 'eager' : 'lazy'} />
    {config.callouts.map((callout, index) => <span className="training-screen-callout" style={{ left: `${callout.x}%`, top: `${callout.y}%` }} key={callout.label}><b>{index + 1}</b><em>{callout.label}</em></span>)}
  </figure>

  return <section className="training-lesson-visual training-terminal-visual" aria-label={`${config.title} annotated terminal capture`}>
    <header><div><span>TERMINAL WALKTHROUGH</span><h2>{config.title}</h2></div><b>REAL OPTIONMESH CAPTURE</b></header>
    <button ref={triggerRef} type="button" className="training-screen-open" onClick={() => setExpanded(true)} aria-label={`Open a large annotated view of ${config.title}`}>{frame()}</button>
    <div className="training-visual-legend">{config.callouts.map((callout, index) => <p key={callout.label}><b>{index + 1}</b>{callout.label}</p>)}</div>
    <footer><p>{config.caption}</p><span>AGGREGATED BTC · CAPTURED 1 SEP 2026 · EDUCATIONAL ANNOTATIONS</span></footer>
    {expanded && <div ref={overlayRef} className="training-media-lightbox" role="dialog" aria-modal="true" aria-label={`${config.title} large annotated terminal capture`}>
      <button ref={closeRef} type="button" className="training-media-close" onClick={() => setExpanded(false)}>Close large view</button>
      {frame(true)}
      <p>{config.caption}</p>
    </div>}
  </section>
}

const conceptCopy: Record<number, { title: string; caption: string }> = {
  0: { title: 'Anatomy of an option contract', caption: 'One contract links an underlying, a strike, an expiry, a premium and two asymmetric rights and obligations.' },
  1: { title: 'Price, strike and moneyness', caption: 'Moneyness is a relationship between spot and strike. It is not a forecast.' },
  2: { title: 'Payoff at expiry', caption: 'The kink at the strike comes from the max function. Premium is separate from payoff.' },
  3: { title: 'Put–call parity', caption: 'A no-arbitrage identity connects calls, puts, spot, strike and discounting under shared terms.' },
  4: { title: 'A recombining price tree', caption: 'The same middle node can be reached by an up–down or down–up path.' },
  5: { title: 'Volatility smile', caption: 'Implied volatility may differ across strikes even for one expiry.' },
  6: { title: 'The Greeks as local sensitivities', caption: 'Each Greek answers a different “what changes if…” question around the current state.' },
  7: { title: 'Time value decay', caption: 'Time value can decay non-linearly as expiry approaches; theta is a local sensitivity.' },
  8: { title: 'Model inputs and option value', caption: 'A model combines market inputs and assumptions. Its output is conditional on both.' },
  9: { title: 'Implied volatility inversion', caption: 'The observed option price is the input; implied volatility is the value solved by the model.' },
  10: { title: 'From one quote to a volatility surface', caption: 'Strike and time form the mesh; each valid option quote contributes one model-implied point.' },
  11: { title: 'Risk-neutral distribution', caption: 'Risk-neutral probabilities are pricing objects, not direct real-world forecasts.' },
  12: { title: 'From contracts to aggregate exposure', caption: 'Contract-level sensitivities are scaled, signed under an explicit convention and then aggregated.' },
  13: { title: 'Bid, ask and observed fill', caption: 'The spread describes available quotes; a fill location helps describe aggressor-side evidence.' },
  14: { title: 'A disciplined validation chain', caption: 'Identity, units, bounds, assumptions and numerical stability are checked before interpretation.' },
}

function OptionsConceptVisual({ lesson }: { lesson: TrainingLesson }) {
  const part = Number(lesson.partId.match(/\d+/)?.[0] ?? 0)
  const copy = conceptCopy[part] ?? conceptCopy[0]
  return <section className="training-lesson-visual training-concept-visual" aria-label={`${copy.title}. ${copy.caption}`}>
    <header><div><span>CONCEPT DIAGRAM</span><h2>{copy.title}</h2></div><b>THEORETICAL · NOT TO SCALE</b></header>
    <figure className="training-concept-canvas"><OptionsEducationFigure part={part} /></figure>
    <footer><p>{copy.caption}</p><span>DETERMINISTIC VECTOR FIGURE · NO LIVE DATA</span></footer>
  </section>
}

export function TrainingLessonVisual({ lesson }: { lesson: TrainingLesson }) {
  const screenshot = screenshotLessons[lesson.id]
  if (screenshot) return <ScreenshotVisual config={screenshot} />
  if (lesson.id.startsWith('OPT-')) return <OptionsConceptVisual lesson={lesson} />
  return null
}
