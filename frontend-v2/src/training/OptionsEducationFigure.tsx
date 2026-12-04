import type { CSSProperties, ReactNode } from 'react'
import './options-education-figures.css'

type Tone = 'flux' | 'call' | 'put' | 'ochre' | 'turquoise' | 'neutral'

function ToneKey({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`education-key is-${tone}`}><i aria-hidden="true" />{children}</span>
}

function PlotFrame({ children, xLabel, yLabel, legend }: {
  children: ReactNode
  xLabel: string
  yLabel: string
  legend?: ReactNode
}) {
  return <div className="education-plot">
    <div className="education-plot-y">{yLabel}</div>
    <div className="education-plot-stage">{children}</div>
    <div className="education-plot-x">{xLabel}</div>
    {legend && <div className="education-plot-legend">{legend}</div>}
  </div>
}

function ContractAnatomy() {
  const terms = [
    ['Underlying', 'Reference asset'],
    ['Strike', 'Contract level'],
    ['Expiry', 'End of the right'],
    ['Premium', 'Price of the option'],
  ]
  return <div className="education-contract">
    <ol className="education-contract-terms">
      {terms.map(([term, definition], index) => <li key={term}>
        <span>{String(index + 1).padStart(2, '0')}</span>
        <div><strong>{term}</strong><small>{definition}</small></div>
      </li>)}
    </ol>
    <div className="education-rights" aria-label="Asymmetric rights of an option contract">
      <article className="is-call"><span>BUYER</span><strong>Right, not obligation</strong><p>Pays the premium to obtain a conditional right.</p></article>
      <div className="education-rights-link" aria-hidden="true"><i /><b>ONE CONTRACT</b><i /></div>
      <article className="is-put"><span>SELLER</span><strong>Corresponding obligation</strong><p>Receives the premium and bears the contractual obligation.</p></article>
    </div>
  </div>
}

function MoneynessFigure() {
  return <div className="education-moneyness">
    <div className="education-numberline" aria-label="Spot and strike on a shared price axis">
      <span className="education-numberline-zone is-left">LOWER PRICES</span>
      <i className="education-marker is-spot" style={{ '--marker': '42%' } as CSSProperties}><b>SPOT</b><small>Current underlying level</small></i>
      <i className="education-marker is-strike" style={{ '--marker': '68%' } as CSSProperties}><b>STRIKE</b><small>Contractual level</small></i>
      <span className="education-numberline-zone is-right">HIGHER PRICES</span>
    </div>
    <div className="education-moneyness-table">
      <div><strong>CALL</strong><span className="is-call">ITM when spot is above strike</span><span>ATM near strike</span><span className="is-put">OTM when spot is below strike</span></div>
      <div><strong>PUT</strong><span className="is-call">ITM when spot is below strike</span><span>ATM near strike</span><span className="is-put">OTM when spot is above strike</span></div>
    </div>
  </div>
}

function PayoffFigure() {
  return <PlotFrame xLabel="UNDERLYING PRICE AT EXPIRY  Sₜ" yLabel="PAYOFF" legend={<><ToneKey tone="call">Call payoff</ToneKey><ToneKey tone="put">Put payoff</ToneKey><ToneKey tone="neutral">Strike K</ToneKey></>}>
    <svg viewBox="0 0 760 300" aria-hidden="true">
      <path className="axis" d="M70 245H730M90 25V265" />
      <path className="grid" d="M90 190H730M90 135H730M90 80H730M250 25V245M410 25V245M570 25V245" />
      <path className="curve call" d="M90 220H410L710 40" />
      <path className="curve put" d="M90 40L410 220H710" />
      <path className="strike" d="M410 25V245" />
      <circle className="point" cx="410" cy="220" r="7" />
    </svg>
    <span className="education-chart-label is-call" style={{ left: '82%', top: '15%' }}>CALL</span>
    <span className="education-chart-label is-put" style={{ left: '14%', top: '15%' }}>PUT</span>
    <span className="education-chart-label is-strike" style={{ left: '52%', top: '87%' }}>K</span>
  </PlotFrame>
}

function ParityFigure() {
  return <div className="education-parity">
    <div className="education-parity-equation" aria-label="Call minus put equals spot minus present value of strike">
      <div className="is-call"><span>LONG CALL</span><strong>C</strong></div>
      <b>−</b>
      <div className="is-put"><span>LONG PUT</span><strong>P</strong></div>
      <b>=</b>
      <div className="is-ochre"><span>SPOT</span><strong>S₀</strong></div>
      <b>−</b>
      <div className="is-flux"><span>DISCOUNTED STRIKE</span><strong>Ke<sup>−rT</sup></strong></div>
    </div>
    <div className="education-condition-row"><span>Same underlying</span><span>Same strike</span><span>Same expiry</span><span>European exercise</span></div>
  </div>
}

function TreeFigure() {
  const nodes = [
    ['S₀', 8, 50, 'neutral'], ['S₀u', 34, 19, 'call'], ['S₀d', 34, 81, 'put'],
    ['S₀u²', 68, 8, 'call'], ['S₀ud', 68, 50, 'flux'], ['S₀d²', 68, 92, 'put'],
  ]
  return <div className="education-tree">
    <svg viewBox="0 0 760 300" aria-hidden="true">
      <path className="tree-line" d="M85 150L275 55M85 150L275 245M300 55L540 25M300 55L540 150M300 245L540 150M300 245L540 275" />
    </svg>
    {nodes.map(([label, x, y, tone]) => <span key={label} className={`education-tree-node is-${tone}`} style={{ left: `${x}%`, top: `${y}%` }}><strong>{label}</strong></span>)}
    <div className="education-tree-note"><strong>RECOMBINATION</strong><span>Up then down reaches the same middle node as down then up.</span></div>
  </div>
}

function SmileFigure() {
  return <PlotFrame xLabel="STRIKE  K" yLabel="IMPLIED VOLATILITY" legend={<><ToneKey tone="flux">One expiry</ToneKey><ToneKey tone="ochre">ATM region</ToneKey></>}>
    <svg viewBox="0 0 760 300" aria-hidden="true">
      <path className="axis" d="M70 245H730M90 25V265" />
      <path className="grid" d="M90 190H730M90 135H730M90 80H730M250 25V245M410 25V245M570 25V245" />
      <path className="curve flux" d="M110 72C205 112 270 188 410 203C540 187 615 105 705 62" />
      <path className="atm-band" d="M410 25V245" />
    </svg>
    <span className="education-chart-label is-neutral" style={{ left: '16%', top: '17%' }}>LEFT WING</span>
    <span className="education-chart-label is-ochre" style={{ left: '52%', top: '72%' }}>ATM</span>
    <span className="education-chart-label is-neutral" style={{ left: '82%', top: '15%' }}>RIGHT WING</span>
  </PlotFrame>
}

function GreeksFigure() {
  const greeks = [
    ['Δ', 'Delta', 'Spot changes', '∂V / ∂S', 'call'],
    ['Γ', 'Gamma', 'Delta changes with spot', '∂²V / ∂S²', 'turquoise'],
    ['𝒱', 'Vega', 'Volatility changes', '∂V / ∂σ', 'flux'],
    ['Θ', 'Theta', 'Time passes', '∂V / ∂t', 'ochre'],
    ['ρ', 'Rho', 'Rates change', '∂V / ∂r', 'neutral'],
  ]
  return <div className="education-greeks">
    <div className="education-greeks-question"><span>LOCAL QUESTION</span><strong>What happens to option value if one input moves slightly?</strong></div>
    <div className="education-greeks-list">
      {greeks.map(([symbol, name, question, derivative, tone]) => <article key={name} className={`is-${tone}`}>
        <b>{symbol}</b><div><strong>{name}</strong><span>{question}</span></div><code>{derivative}</code>
      </article>)}
    </div>
  </div>
}

function TimeDecayFigure() {
  return <PlotFrame xLabel="TIME MOVING TOWARD EXPIRY" yLabel="TIME VALUE" legend={<><ToneKey tone="ochre">Illustrative decay</ToneKey><ToneKey tone="neutral">Not a constant rate</ToneKey></>}>
    <svg viewBox="0 0 760 300" aria-hidden="true">
      <path className="axis" d="M70 245H730M90 25V265" />
      <path className="grid" d="M90 190H730M90 135H730M90 80H730M250 25V245M410 25V245M570 25V245" />
      <path className="curve ochre" d="M110 55C340 62 545 95 705 228" />
      <path className="expiry-line" d="M705 25V245" />
    </svg>
    <span className="education-chart-label is-neutral" style={{ left: '25%', top: '22%' }}>SLOWER CHANGE</span>
    <span className="education-chart-label is-ochre" style={{ left: '76%', top: '58%' }}>STEEPER LOCALLY</span>
    <span className="education-chart-label is-strike" style={{ left: '90%', top: '87%' }}>EXPIRY</span>
  </PlotFrame>
}

function ModelInputsFigure() {
  const inputs = [['S', 'Spot'], ['K', 'Strike'], ['T', 'Time'], ['σ', 'Volatility'], ['r', 'Rate'], ['q', 'Carry']]
  return <div className="education-model">
    <div className="education-model-inputs">{inputs.map(([symbol, name]) => <div key={symbol}><strong>{symbol}</strong><span>{name}</span></div>)}</div>
    <div className="education-flow-arrow"><i /><span>INPUTS + ASSUMPTIONS</span><i /></div>
    <div className="education-model-engine"><span>VALUATION MODEL</span><strong>f(S, K, T, σ, r, q)</strong><small>Conditional calculation</small></div>
    <div className="education-flow-arrow"><i /><span>OUTPUT</span><i /></div>
    <div className="education-model-output"><span>THEORETICAL VALUE</span><strong>V</strong><small>Not an observed quote</small></div>
  </div>
}

function InversionFigure() {
  return <div className="education-inversion">
    <div className="education-inversion-flow">
      <article><span>OBSERVED INPUT</span><strong>Option price</strong><small>Market quote or selected price</small></article>
      <div className="education-inversion-solver"><i /><div><span>NUMERICAL SOLVER</span><strong>Find σ such that model price = observed price</strong></div><i /></div>
      <article className="is-flux"><span>SOLVED OUTPUT</span><strong>Implied volatility</strong><small>A model-implied value</small></article>
    </div>
    <div className="education-convergence"><span>LOW σ</span><i><b /></i><span>PRICE MATCH</span><i><b /></i><span>HIGH σ</span></div>
  </div>
}

function SurfaceFigure() {
  const verticals = Array.from({ length: 10 }, (_, index) => {
    const x = 95 + index * 59
    const bend = Math.abs(index - 4.5) * 7
    return `M${x} 238C${x - 16} ${190 - bend} ${x + 18} ${112 - bend} ${x + 75} ${67 + bend}`
  })
  const horizontals = Array.from({ length: 8 }, (_, index) => {
    const y = 226 - index * 22
    return `M${90 + index * 11} ${y}C250 ${y - 34} 460 ${y + 28} ${690 - index * 5} ${y - 42}`
  })
  return <div className="education-surface">
    <svg viewBox="0 0 760 320" aria-hidden="true">
      <path className="surface-axis" d="M80 255L650 255L720 205M80 255V42" />
      {horizontals.map((path, index) => <path className="surface-line is-time" d={path} key={`h-${index}`} />)}
      {verticals.map((path, index) => <path className="surface-line is-strike" d={path} key={`v-${index}`} />)}
      <path className="surface-atm" d="M385 236C374 182 405 110 461 69" />
    </svg>
    <span className="education-surface-axis is-y">IMPLIED VOLATILITY</span>
    <span className="education-surface-axis is-x">STRIKE</span>
    <span className="education-surface-axis is-z">TIME TO EXPIRY</span>
    <div className="education-surface-legend"><ToneKey tone="flux">ATM path</ToneKey><ToneKey tone="turquoise">Strike slices</ToneKey><ToneKey tone="neutral">Expiry slices</ToneKey></div>
  </div>
}

function DensityFigure() {
  return <PlotFrame xLabel="TERMINAL UNDERLYING LEVEL" yLabel="RISK-NEUTRAL DENSITY" legend={<><ToneKey tone="turquoise">Pricing distribution</ToneKey><ToneKey tone="neutral">Not a direct forecast</ToneKey></>}>
    <svg viewBox="0 0 760 300" aria-hidden="true">
      <defs><linearGradient id="density-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#89c6b3" stopOpacity=".34"/><stop offset="1" stopColor="#89c6b3" stopOpacity=".02"/></linearGradient></defs>
      <path className="axis" d="M70 245H730M90 25V265" />
      <path className="grid" d="M90 190H730M90 135H730M90 80H730M250 25V245M410 25V245M570 25V245" />
      <path className="density-area" d="M105 240C205 238 260 213 330 102C365 46 410 40 447 92C515 189 565 232 710 240V245H105Z" />
      <path className="curve turquoise" d="M105 240C205 238 260 213 330 102C365 46 410 40 447 92C515 189 565 232 710 240" />
      <path className="forward-line" d="M405 25V245" />
    </svg>
    <span className="education-chart-label is-turquoise" style={{ left: '53%', top: '13%' }}>DENSITY</span>
    <span className="education-chart-label is-neutral" style={{ left: '52%', top: '87%' }}>FORWARD REGION</span>
  </PlotFrame>
}

function ExposureFigure() {
  const rows = [
    ['Contract 1', 62, 'call'], ['Contract 2', -38, 'put'], ['Contract 3', 84, 'call'],
    ['Contract 4', -55, 'put'], ['Contract 5', 31, 'call'],
  ]
  return <div className="education-exposure">
    <div className="education-exposure-head"><span>CONTRACT-LEVEL CONTRIBUTION</span><strong>Explicit sign convention + scale + multiplier</strong></div>
    <div className="education-exposure-chart">
      {rows.map(([label, value, tone]) => <div className="education-exposure-row" key={String(label)}>
        <span>{label}</span><div><i className={`is-${tone}`} style={{ '--value': `${Math.abs(Number(value))}%`, '--side': Number(value) >= 0 ? 'right' : 'left' } as CSSProperties} /></div><b>{Number(value) > 0 ? '+' : ''}{value}</b>
      </div>)}
    </div>
    <div className="education-exposure-net"><span>AGGREGATE</span><strong>Σ contributionᵢ</strong><small>Meaning depends on the stated sign convention.</small></div>
  </div>
}

function SpreadFigure() {
  return <div className="education-spread">
    <div className="education-quote-head"><span>OBSERVED QUOTE</span><strong>The fill is interpreted relative to bid and ask.</strong></div>
    <div className="education-spread-axis">
      <article className="is-put"><span>BID</span><strong>$4.80</strong><small>Highest displayed buy quote</small></article>
      <div className="education-spread-line"><i className="is-fill" style={{ left: '68%' }}><b>FILL</b><small>$5.14</small></i><span>OBSERVED SPREAD</span></div>
      <article className="is-call"><span>ASK</span><strong>$5.30</strong><small>Lowest displayed sell quote</small></article>
    </div>
    <div className="education-spread-notes"><span>Near bid</span><span>Midpoint</span><span>Near ask</span></div>
  </div>
}

function ValidationFigure() {
  const checks = [
    ['01', 'Identity', 'Underlying, contract, venue and timestamp'],
    ['02', 'Units', 'Currency, multiplier and normalization'],
    ['03', 'Bounds', 'Economic and numerical admissibility'],
    ['04', 'Assumptions', 'Model, rate, carry and sign convention'],
    ['05', 'Stability', 'Recalculation and sensitivity checks'],
  ]
  return <div className="education-validation">
    {checks.map(([number, title, description], index) => <article key={title} className={index === checks.length - 1 ? 'is-final' : ''}>
      <span>{number}</span><div><strong>{title}</strong><small>{description}</small></div><i aria-hidden="true">✓</i>
    </article>)}
  </div>
}

const figures = [
  ContractAnatomy, MoneynessFigure, PayoffFigure, ParityFigure, TreeFigure,
  SmileFigure, GreeksFigure, TimeDecayFigure, ModelInputsFigure, InversionFigure,
  SurfaceFigure, DensityFigure, ExposureFigure, SpreadFigure, ValidationFigure,
]

export function OptionsEducationFigure({ part }: { part: number }) {
  const Figure = figures[part] ?? ContractAnatomy
  return <div className={`education-figure education-figure-part-${part}`}><Figure /></div>
}
