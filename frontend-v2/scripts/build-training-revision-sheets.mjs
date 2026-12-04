import { chromium } from '@playwright/test'
import { createRequire } from 'node:module'
import fs from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import katex from 'katex'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.resolve(scriptDir, '..')
const repoRoot = path.resolve(frontendRoot, '..')
const sourceRoot = path.join(repoRoot, 'docs', 'training', 'en-US')
const publicRoot = path.join(frontendRoot, 'public', 'training', 'revision-sheets')
const pdfOutputRoot = path.join(repoRoot, 'output', 'pdf', 'training-revision-sheets')
const htmlScratchRoot = path.join(repoRoot, 'tmp', 'pdfs', 'training-revision-sheets-html')
const fontRoot = path.join(frontendRoot, 'src', 'assets', 'fonts', 'futura')
const logoRoot = path.join(repoRoot, 'branding', 'logos', 'svg')
const katexCssUrl = pathToFileURL(path.join(frontendRoot, 'node_modules', 'katex', 'dist', 'katex.min.css')).href

const courses = [
  {
    id: 'optionmesh',
    title: 'Understand OptionMesh',
    description: 'Reading discipline, module scope, provenance and tool limitations.',
    sourcePrefix: 'OPTIONMESH',
    lessonPrefix: 'OM',
  },
  {
    id: 'options',
    title: 'Understand Options',
    description: 'Contracts, payoffs, volatility, Greeks and valuation models.',
    sourcePrefix: 'OPTIONS',
    lessonPrefix: 'OPT',
  },
]

function parseArgs(argv) {
  const args = { preview: false, outputOnly: false, courseId: null, partId: null, formulaLayout: 'auto', sheetStyle: 'academic' }
  for (let index = 0; index < argv.length; index += 1) {
    const value = argv[index]
    if (value === '--preview') args.preview = true
    else if (value === '--output-only') args.outputOnly = true
    else if (value === '--course') args.courseId = argv[++index] ?? null
    else if (value === '--part') args.partId = argv[++index] ?? null
    else if (value === '--formula-layout') args.formulaLayout = argv[++index] ?? null
    else if (value === '--sheet-style') args.sheetStyle = argv[++index] ?? null
    else throw new Error(`Unknown argument: ${value}`)
  }
  if (args.preview && (!args.courseId || !args.partId)) throw new Error('--preview requires --course <optionmesh|options> and --part <NN>')
  if (args.preview && args.outputOnly) throw new Error('--output-only is for release checks, not previews')
  if (args.courseId && !courses.some((course) => course.id === args.courseId)) throw new Error(`Unknown course: ${args.courseId}`)
  if (args.partId && !/^\d{2}$/.test(args.partId)) throw new Error(`Invalid part id: ${args.partId}`)
  if (!['auto', 'list', 'grid'].includes(args.formulaLayout)) throw new Error(`Invalid formula layout: ${args.formulaLayout}`)
  if (!['editorial', 'academic'].includes(args.sheetStyle)) throw new Error(`Invalid sheet style: ${args.sheetStyle}`)
  if (!args.preview && args.formulaLayout !== 'auto') throw new Error('Production sheets use --formula-layout auto; list and grid are preview-only overrides')
  if (!args.preview && args.sheetStyle !== 'academic') throw new Error('Production revision sheets use the validated academic style')
  return args
}

function normalizeText(value) {
  return value
    .replace(/\r\n/g, '\n')
    .replace(/[\u2010-\u2015\u2212]/g, '-')
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/[\u201C\u201D]/g, '"')
    .replace(/\u00A0/g, ' ')
}

function escapeHtml(value) {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function stripMarkdown(value) {
  return normalizeText(value)
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/```[\s\S]*?```/g, '')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/<\/?[^>]+>/g, ' ')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s{0,3}>\s?/gm, '')
    .replace(/^\s*[-*+]\s+/gm, '')
    .replace(/^\s*\d+\.\s+/gm, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

function oneLine(value, fallback = '') {
  return stripMarkdown(value)
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .at(0) ?? fallback
}

function splitParagraphs(value, limit = 2) {
  return stripMarkdown(value)
    .split(/\n{2,}|\n(?=[A-Z0-9"'])/g)
    .map((line) => line.replace(/\s+/g, ' ').trim())
    .filter(Boolean)
    .slice(0, limit)
}

function lineValue(markdown, label) {
  const match = markdown.match(new RegExp(`^\\*\\*${label}\\s*:\\*\\*\\s*(.+)$`, 'mi'))
  return normalizeText(match?.[1] ?? '').trim()
}

function cleanLessonMarkdown(markdown) {
  return normalizeText(markdown)
    .replace(/^# Lesson \d+\.\d+ - .+\n+/, '')
    .replace(/^\*\*(?:Duration|Prerequisites|Formula|Formulas|Content version)\s*:\*\*.*(?:\n|$)/gim, '')
    .trim()
}

function extractSection(markdown, heading) {
  const source = normalizeText(markdown)
  const pattern = new RegExp(`^##\\s+${heading.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*$`, 'mi')
  const match = source.match(pattern)
  if (!match || match.index === undefined) return ''
  const start = match.index + match[0].length
  const next = source.slice(start).search(/^##\s+/m)
  return source.slice(start, next >= 0 ? start + next : source.length).trim()
}

function extractSubsections(section, limit) {
  const source = normalizeText(section)
  const matches = [...source.matchAll(/^###\s+(.+)$/gm)]
  if (!matches.length) return splitParagraphs(source, limit).map((text) => ({ title: text, detail: '' }))
  return matches.slice(0, limit).map((match, index) => {
    const start = (match.index ?? 0) + match[0].length
    const end = matches[index + 1]?.index ?? source.length
    return {
      title: oneLine(match[1], 'Review point'),
      detail: splitParagraphs(source.slice(start, end), 1).at(0) ?? '',
    }
  })
}

function extractDisplayFormulas(markdown) {
  const formulas = []
  for (const match of normalizeText(markdown).matchAll(/\$\$([\s\S]*?)\$\$/g)) {
    const formula = match[1].trim()
    if (formula && !formulas.includes(formula)) formulas.push(formula)
  }
  return formulas
}

function parsePart(course, filename, sourceValue) {
  const source = normalizeText(sourceValue)
  const partId = filename.match(/PART_(\d{2})/)?.[1] ?? '00'
  const heading = source.match(/^#\s+(.+)$/m)?.[1] ?? ''
  const title = heading
    .replace(/^OptionMesh Academy\s+-\s+Chapter\s+\d+\s*:\s*/i, '')
    .replace(/^(?:Final course|Final price)\s+-\s+/i, '')
    .replace(/^(?:OM-\d{2}\s*(?:part)?|Part\s+\d+)\s*:?\s*/i, '')
    .trim() || `Chapter ${Number(partId) + 1}`
  const lessonPattern = /^# Lesson (\d+)\.(\d+) - (.+)$/gm
  const matches = [...source.matchAll(lessonPattern)]
  const lessons = matches.map((match, index) => {
    const start = match.index ?? 0
    const nextLesson = matches[index + 1]?.index ?? source.length
    const candidate = source.slice(start, nextLesson)
    const trailing = candidate.search(/^# (?:Chapter \d+ review|Final review|Chapter quiz|Quiz|REV-|Guided summary|Guided synthesis|Validation grid|Final capstone|Final assessment)/mi)
    const lessonSource = trailing > 0 ? candidate.slice(0, trailing) : candidate
    const markdown = cleanLessonMarkdown(lessonSource)
    return {
      id: `${course.lessonPrefix}-${partId}.${String(index + 1).padStart(2, '0')}`,
      title: match[3].trim(),
      durationMinutes: Number(lineValue(lessonSource, 'Duration').match(/\d+/)?.[0] ?? 0),
      keyTakeaways: splitParagraphs(extractSection(markdown, 'Key takeaway'), 2),
      commonMistakes: extractSubsections(extractSection(markdown, 'Common mistakes'), 3),
      questions: extractSubsections(extractSection(markdown, 'Check your understanding'), 3),
      formulas: extractDisplayFormulas(lessonSource),
    }
  })
  return { id: partId, title, lessons }
}

async function readSvg(name) {
  return fs.readFile(path.join(logoRoot, name), 'utf8')
}

function stemFor(courseId, partId) {
  const chapterNumber = String(Number(partId) + 1).padStart(2, '0')
  return `optionmesh-revision-${courseId}-chapter-${chapterNumber}`
}

function renderInline(value) {
  const source = escapeHtml(normalizeText(value))
  return source.replace(/\$([^$\n]+)\$/g, (full, formula) => {
    try {
      return katex.renderToString(formula, {
        displayMode: false,
        output: 'htmlAndMathml',
        strict: 'error',
        throwOnError: true,
      })
    } catch {
      return full
    }
  })
}

function renderFormula(formula, context) {
  try {
    return katex.renderToString(formula, {
      displayMode: true,
      output: 'htmlAndMathml',
      strict: 'error',
      throwOnError: true,
    })
  } catch (error) {
    throw new Error(`KaTeX failed in ${context}: ${error.message}`)
  }
}

function formulaLegend(formula, lesson) {
  const compact = formula.replace(/\s+/g, '')
  const symbols = []
  const add = (condition, label) => {
    if (condition && !symbols.includes(label)) symbols.push(label)
  }
  add(/\\Pi/.test(formula), '$\\Pi$: net position result')
  add(/C_T/.test(formula), '$C_T$: gross call payoff at expiry')
  add(/P_T/.test(formula), '$P_T$: gross put payoff at expiry')
  add(/S_T/.test(formula), '$S_T$: underlying price at expiry')
  add(/S_0/.test(formula), '$S_0$: current underlying price')
  add(/(^|[^A-Za-z])V(?=[^A-Za-z]|$)/.test(formula), '$V$: option value')
  add(/(^|[^A-Za-z])S(?=[^A-Za-z]|$)/.test(formula), '$S$: underlying price')
  add(/(^|[^A-Z])K([^A-Z]|$)/.test(formula), '$K$: strike price')
  add(/\\sigma|sigma/.test(formula), '$\\sigma$: volatility input')
  add(/\\Delta\s*K_i/.test(formula), '$\\Delta K_i$: strike interval represented by quote $i$')
  add(/\\Delta(?!\s*K)|delta/.test(formula), '$\\Delta$: delta sensitivity')
  add(/\\Gamma|Gamma/.test(formula), '$\\Gamma$: gamma sensitivity')
  add(/\\Theta/.test(formula), '$\\Theta$: time-decay sensitivity')
  add(/\\mathcal\s*\{?V\}?|Vega/.test(formula), '$\\mathcal V$: vega sensitivity')
  add(/(^|[^A-Za-z])r([^a-z]|$)|rT/.test(formula), '$r$: financing or risk-free rate')
  add(/(^|[^A-Za-z])q([^a-z]|$)|qT/.test(formula), '$q$: carry or yield rate')
  add(/(^|[^A-Za-z])T([^A-Za-z]|$)|rT|qT|\\sqrt\s*T/.test(formula), '$T$: time to expiry')
  add(/(^|[^A-Za-z])F(?=[^A-Za-z]|$)/.test(formula), '$F$: forward level')
  add(/Q\(K_i\)/.test(formula), '$Q(K_i)$: out-of-the-money option quote')
  add(/Bid/.test(formula), '$Bid$: best bid')
  add(/Ask/.test(formula), '$Ask$: best ask')
  add(/(^|[^A-Z])OI([^A-Z]|$)/.test(formula), '$OI$: open interest')
  add(/\\max/.test(formula) && !/K_0=/.test(formula), '$\\max(\\cdot,0)$: non-negative floor')
  add(/K_0=\\max/.test(formula), '$\\max$: select the greatest strike meeting the condition')
  add(/0\.10/.test(formula), '$0.10$: contract multiplier in BTC')

  let reading = `Formalises the relationship introduced in "${lesson?.title ?? 'this chapter'}".`
  if (/\\mathrm\{age\}=/.test(formula)) reading = 'Subtract the data timestamp from the reading timestamp to measure freshness.'
  else if (/M=\(Bid\+Ask\)\/2/.test(compact) || /Mid=\\frac\{Bid\+Ask\}\{2\}/.test(compact)) reading = 'Average the best bid and ask to obtain the quoted midpoint.'
  else if (/Premium=/.test(formula)) reading = 'Convert option price, size and contract terms into premium notional.'
  else if (/Volume_\{window\}.*OI_\{snapshot\}/.test(formula)) reading = 'Compare window volume with snapshot open interest.'
  else if (/OI_\{USD\}=/.test(formula)) reading = 'Convert contract open interest into an underlying-price notional.'
  else if (/E_\{group/.test(formula)) reading = 'Aggregate signed Greek exposure across contracts after normalization.'
  else if (/DN=/.test(formula)) reading = 'Convert signed delta exposure into underlying-price notional.'
  else if (/Contribution_i/.test(formula)) reading = 'Weight each strike contribution by spacing, strike and option quote.'
  else if (/I_b=|I_\\tau=/.test(formula)) reading = 'Measure the absolute buy-sell imbalance within one volume bucket.'
  else if (/VPIN=/.test(formula)) reading = 'Average bucket imbalances across the selected rolling window.'
  else if (/CDF\(x\)=/.test(formula)) reading = 'Convert the current value into an empirical historical percentile.'
  else if (/\\Pi_\{\\mathrm\{long\}\}=/.test(formula)) reading = 'Subtract the premium paid from the holder payoff.'
  else if (/\\Pi_\{\\mathrm\{short\}\}=/.test(formula)) reading = 'Subtract the payoff owed from the premium received.'
  else if (/Flow_\{\\mathrm\{cash\}\}/.test(formula)) reading = 'Scale unit payoff by multiplier and quantity to obtain cash flow.'
  else if (/^V=V\(/.test(compact)) reading = 'Treat option value as a function of market and contract inputs.'
  else if (/C_T=\\max\(S_T-K/.test(compact)) reading = 'A call pays the positive part of final price minus strike.'
  else if (/P_T=\\max\(K-S_T/.test(compact)) reading = 'A put pays the positive part of strike minus final price.'
  else if (/Spread=Ask-Bid/.test(compact)) reading = 'Subtract bid from ask to measure the quoted spread.'
  else if (/Spread=Spot_\{observed\}-SettlementIndex/.test(compact)) reading = 'Compare observed spot with the settlement reference.'
  else if (/PV=FV/.test(formula)) reading = 'Discount a future value back to present value.'
  else if (/F_\{0,T\}=S_0/.test(formula) || /^F=S_0/.test(compact)) reading = 'Carry spot forward using rates, yield and time.'
  else if (/m=\\frac\{S_0\}\{K\}/.test(formula)) reading = 'Express moneyness as spot-to-strike and log strike-to-forward ratios.'
  else if (/C-P=/.test(formula)) reading = 'Link call and put prices through put-call parity.'
  else if (/S_u=S_0u/.test(formula)) reading = 'Define the one-step up and down underlying prices.'
  else if (/d<e\^/.test(formula)) reading = 'State the no-arbitrage ordering for a binomial step.'
  else if (/V_0=e\^/.test(formula)) reading = 'Discount the risk-neutral expected option value by one step.'
  else if (/S_0ud=S_0du/.test(formula)) reading = 'Show that an up-down tree recombines to the same node.'
  else if (/\\frac\{\\partialV\}\{\\partialt\}/.test(compact)) reading = 'State the Black-Scholes-Merton pricing partial differential equation.'
  else if (/d_1=/.test(formula)) reading = 'Standardize log-moneyness, carry, volatility and time into the first BSM term.'
  else if (/^C=S_0/.test(compact)) reading = 'Price a European call with the Black-Scholes-Merton formula.'
  else if (/f\(\\sigma\)=/.test(formula)) reading = 'Define implied volatility as the root matching model and market prices.'
  else if (/\\Delta=\\frac/.test(formula)) reading = 'Define delta as the first price derivative with respect to the underlying.'
  else if (/\\Gamma.*\\frac/.test(compact)) reading = 'Define gamma as the change in delta for an underlying-price move.'
  else if (/\\mathcal\{V\}=\\frac/.test(compact)) reading = 'Define vega as the price sensitivity to volatility.'
  else if (/operatorname\{Vanna\}/.test(formula)) reading = 'Measure how delta and vega change jointly with spot and volatility.'
  else if (/operatorname\{Vomma\}/.test(formula)) reading = 'Measure the curvature of option value with respect to volatility.'
  else if (/text\{Charm\}/.test(formula)) reading = 'Measure how delta changes as calendar time passes.'
  else if (/\\Delta V\\approx/.test(formula)) reading = 'Approximate a small option-value change with Greeks.'
  else if (/r_t=\\ln/.test(formula)) reading = 'Compute the continuously compounded return between observations.'
  else if (/\\bar r=/.test(formula)) reading = 'Average the observed return series.'
  else if (/\\sigma_\{ann\}=/.test(formula)) reading = 'Annualize periodic volatility using square-root-of-time scaling.'
  else if (/text\{Scale\}\(T\)/.test(formula)) reading = 'Approximate a one-standard-deviation price scale over horizon T.'
  else if (/Skew_\{25/.test(formula)) reading = 'Measure 25-delta skew as put IV minus call IV.'
  else if (/F=K\+e/.test(formula)) reading = 'Infer the forward level from call-put parity at one strike.'
  else if (/\\sigma\^2\(T\)=/.test(formula)) reading = 'Aggregate option quotes into a model-free variance estimate.'
  else if (/\\sigma\^2_\{target|\\sigma\^2_\{cible/.test(formula)) reading = 'Interpolate total variance between two maturities.'
  else if (/K_0=\\max/.test(formula)) reading = 'Choose the highest listed strike not above the forward.'
  else if (/Position=100/.test(formula)) reading = 'Locate the fill between bid and ask as a percentage of the spread.'
  else if (/DTE=/.test(formula)) reading = 'Convert the time remaining to expiry into days.'
  else if (/Payoff_\{quote\}=/.test(formula)) reading = 'Scale unit call payoff by the contract multiplier.'
  else if (/BaseQuantity=/.test(formula)) reading = 'Convert contract count into base-asset quantity.'
  else if (/DEX=/.test(formula)) reading = 'Scale open-interest notional by delta.'
  else if (/GEX_\{net\}/.test(formula)) reading = 'Sum contract-level gamma-exposure proxies at a chosen spot.'
  else if (/GEX=/.test(formula)) reading = 'Scale gamma, notional, spot and a one-percent move into a proxy exposure.'

  if (/\\times0\.10/.test(formula)) return {
    reading: 'Convert the payoff per BTC into the payoff for one contract.',
    symbols: symbols.join(' · '),
    scope: 'USD per contract. The multiplier is venue-specific.',
  }
  if (/C_T=\\max\(6/.test(formula)) return {
    reading: 'Apply the zero floor to the numerical price difference.',
    symbols: symbols.join(' · '),
    scope: 'USD per BTC. Gross payoff before premium.',
  }
  if (/S_T-K=/.test(formula)) return {
    reading: 'Subtract the strike from the final underlying price.',
    symbols: symbols.join(' · '),
    scope: 'USD per BTC before applying the zero floor.',
  }
  if (/C_T=\\max\(S_T-K/.test(formula)) return {
    reading: 'A call pays the positive part of final price minus strike.',
    symbols: symbols.join(' · '),
    scope: 'Currency per unit of underlying. Premium and multiplier excluded.',
  }
  if (/F=K\+e/.test(formula)) return {
    reading: 'Infer the forward level from call-put parity at one strike.',
    symbols: '$F$: forward level · $K$: strike · $r$: rate · $T$: time to expiry · $C(K)$ / $P(K)$: call / put quotes',
    scope: 'Price units. Call and put must share the same strike and expiry.',
  }
  if (/\\sigma\^2\(T\)=/.test(formula)) return {
    reading: 'Aggregate out-of-the-money option quotes into a model-free variance estimate.',
    symbols: '$T$: horizon · $K_i$: strike · $\\Delta K_i$: strike interval · $Q(K_i)$: OTM option quote · $F$: forward · $K_0$: reference strike',
    scope: 'Variance is in squared decimal-volatility units; strike intervals and quotes use price units.',
  }
  if (/\\sigma\^2_\{target/.test(formula)) return {
    reading: 'Interpolate total variance between two maturities.',
    symbols: '$\\sigma_j$: volatility at maturity $j$ · $T_j$: maturity $j$ · $w_j$: interpolation weight · $T_{target}$: target maturity',
    scope: 'Weights sum to one; volatility is decimal and time uses one consistent year fraction.',
  }
  if (/K_0=\\max/.test(formula)) return {
    reading: 'Choose the highest listed strike not above the forward.',
    symbols: '$K_0$: reference strike · $K_i$: listed strike $i$ · $F$: forward level · $\\max$: greatest eligible value',
    scope: 'All price terms must use the same quote currency and expiry.',
  }
  return {
    reading,
    symbols: symbols.slice(0, formula.length > 72 ? 3 : 5).join(' · ') || 'Definitions follow the notation introduced in the lesson.',
    scope: /DTE=|age=/.test(formula)
      ? 'Time unit stated in the expression and lesson.'
        : /VPIN|I_b=|I_\\tau=|CDF|Position=|m=\\frac|k=\\ln/.test(formula)
        ? 'Dimensionless ratio or percentage; verify scaling convention.'
        : /\\sigma\^2\(T\)|\\Delta\s*K_i/.test(formula)
          ? 'Variance uses squared decimal-volatility units; strike intervals use price units.'
        : /\\Delta(?!\s*K)|\\Gamma|\\Theta|\\mathcal|Vanna|Vomma|Charm|DEX|GEX/.test(formula)
          ? 'Sensitivity units depend on the Greek and reporting convention.'
          : 'Use the price, rate or notional unit stated in the lesson; verify scaling and convention.',
  }
}

function cleanQuestionTitle(value) {
  return normalizeText(value).replace(/^Question\s+\d+\s*-\s*/i, '').trim()
}

function questionText(question) {
  return cleanQuestionTitle(`${question.title}${question.detail ? ` - ${question.detail}` : ''}`)
}

function questionSkill(value) {
  const text = cleanQuestionTitle(value)
  if (/\bobserved|\bcalculated|\baggregated|\bRAW\b/i.test(text)) return 'Classify'
  if (/\bwhat is the payoff|\bcalculate\b|\bhow much|\bcompute\b/i.test(text)) return 'Calculate'
  if (/\bunderlying|\bstrike|\btype|\bwhich party/i.test(text)) return 'Identify'
  return 'Explain'
}

function selectBalancedEntries(entries, maxCount) {
  if (entries.length <= maxCount) return entries
  const selected = []
  const selectedEntries = new Set()
  const seenLessons = new Set()
  for (const entry of entries) {
    if (selected.length >= maxCount) break
    if (seenLessons.has(entry.lesson.id)) continue
    selected.push(entry)
    selectedEntries.add(entry)
    seenLessons.add(entry.lesson.id)
  }
  for (const entry of entries) {
    if (selected.length >= maxCount) break
    if (selectedEntries.has(entry)) continue
    selected.push(entry)
  }
  return selected
}

function formatMarkdown(course, part, entryCount, formulaCount) {
  const chapterNumber = Number(part.id) + 1
  const lessonNumber = (lesson) => `${chapterNumber}.${part.lessons.findIndex((candidate) => candidate.id === lesson.id) + 1}`
  const lines = [
    `# ${course.title} - Chapter ${chapterNumber}: ${part.title}`,
    '',
    `**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.`,
    '',
    `- Course: ${course.title}`,
    `- Chapter: ${chapterNumber}`,
    `- Lessons: ${entryCount}`,
    `- Formulas: ${formulaCount || 'No display formula required'}`,
    '',
    '## Course essentials',
    '',
  ]
  for (const lesson of part.lessons) {
    lines.push(`### ${lessonNumber(lesson)} - ${lesson.title}`, '')
    const takeaways = lesson.keyTakeaways.length ? lesson.keyTakeaways : ['Review the lesson title, source scope and reading contract before interpreting the screen or concept.']
    for (const takeaway of takeaways) lines.push(`- ${takeaway}`)
    lines.push('')
  }
  lines.push('## Formula deck', '')
  const formulas = part.lessons.flatMap((lesson) => lesson.formulas.map((formula) => ({ lesson, formula })))
  if (formulas.length) {
    for (const { lesson, formula } of formulas) {
      lines.push(`### ${lessonNumber(lesson)}`, '', '$$', formula, '$$', '')
    }
  } else {
    lines.push('No formula is required for this chapter. Focus on definitions, provenance, scope and reading discipline.', '')
  }
  lines.push('## Common misconceptions', '')
  for (const lesson of part.lessons) {
    for (const mistake of lesson.commonMistakes) {
      lines.push(`- **${lessonNumber(lesson)} - ${mistake.title}:** ${mistake.detail || 'Rewrite the idea with source, scope, unit and limitation before using it.'}`)
    }
  }
  lines.push('', '## Structured revision notes', '', 'Use these prompts to rebuild the chapter in your own words.', '')
  lines.push('- Definitions to retain:', '- Formulas to rebuild:', '- Questions to revisit:', '- Chapter summary:', '')
  lines.push('## One-page revision summary', '', '### Essential ideas', '')
  for (const lesson of part.lessons) {
    const takeaway = (lesson.keyTakeaways.length ? lesson.keyTakeaways : ['Review the lesson scope, source, unit and limitation.'])[0]
    lines.push(`- **${lessonNumber(lesson)}:** ${takeaway}`)
  }
  lines.push('', '### Key distinctions', '')
  for (const lesson of part.lessons) lines.push(`- **${lessonNumber(lesson)}:** ${lesson.keyTakeaways[1] || lesson.title}`)
  lines.push('')
  return `${lines.join('\n').replace(/\n{3,}/g, '\n\n')}\n`
}

function documentCss(sheetStyle = 'editorial') {
  const book = pathToFileURL(path.join(fontRoot, 'Futura-Book.woff2')).href
  const medium = pathToFileURL(path.join(fontRoot, 'Futura-Medium.woff2')).href
  const bold = pathToFileURL(path.join(fontRoot, 'Futura-Bold.woff2')).href
  const academicCss = sheetStyle === 'academic' ? `
    body.academic { color: #15233b; background: #ffffff; font-size: 9.5pt; }
    body.academic .watermark { inset: 39% 5%; opacity: .07; }
    body.academic .pdf-page { border-top: 1.2mm solid #2d2a85; }
    body.academic .page-masthead { min-height: 22mm; grid-template-columns: 48mm 1fr; border-bottom: .3mm solid #8290a8; padding: 4mm 0 4.5mm; }
    body.academic .page-masthead svg { width: 44mm; }
    body.academic .page-masthead div { display: grid; grid-template-columns: auto auto; align-content: start; justify-content: end; column-gap: 7mm; row-gap: 1.2mm; }
    body.academic .page-masthead b { grid-column: 1 / -1; color: #27366d; font-size: 7.6pt; letter-spacing: .08em; text-transform: uppercase; }
    body.academic .page-masthead span { color: #45536c; font-size: 6.6pt; }
    body.academic .page-masthead em { color: #6d7481; font-size: 6.4pt; font-style: normal; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
    body.academic .section-heading { position: relative; align-items: center; border-bottom: .65mm solid #aeb8c8; padding: 8mm 0 4mm; }
    body.academic .section-heading::before { top: auto; bottom: -1.05mm; width: var(--page-progress, 16.667%); height: 1.1mm; background: linear-gradient(90deg, #522a91 0%, #263c95 55%, #1b70d1 100%); }
    body.academic .section-heading h1 { max-width: none; color: #172a55; font-size: 23pt; letter-spacing: -.012em; line-height: 1.05; }
    body.academic .section-heading p { max-width: 74ch; color: #536078; font-size: 8.2pt; }
    body.academic .section-heading strong { width: 19mm; height: 9mm; border: .3mm solid #263c72; color: #263c72; font-size: 7pt; }
    body.academic .academic-band { display: grid; grid-template-columns: 1.1fr .8fr .8fr .8fr; margin-top: 4mm; border: .3mm solid #93a0b6; background: rgba(238,243,251,.78); }
    body.academic .academic-band div { min-height: 14mm; border-right: .2mm solid #aeb8c8; padding: 2.7mm 3.5mm; }
    body.academic .academic-band div:last-child { border-right: 0; }
    body.academic .academic-band span { display: block; color: #5f6a7f; font-size: 6pt; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
    body.academic .academic-band b { display: block; margin-top: 1mm; color: #172a55; font-size: 8.5pt; }
    body.academic .page-content { padding-top: 5mm; }
    body.academic .lesson-id, body.academic .item-label { color: #445c91; }
    body.academic .memory-list { border-color: #8190a8; }
    body.academic .memory-list { display: flex; flex-direction: column; }
    body.academic .memory-item { min-height: 39mm; grid-template-columns: 45mm 1fr; border-color: #b8c1cf; box-shadow: inset 1.4mm 0 #2d5ba5; padding-block: 5mm; }
    body.academic .memory-item h2 { color: #172a55; font-size: 12.5pt; }
    body.academic .memory-item li::marker { color: #5b42a5; }
    body.academic .memory-notice { border-color: #8290a8; }
    body.academic .academic-outcomes { display: grid; min-height: 45mm; grid-template-columns: 42mm 1fr; border-top: .3mm solid #8190a8; background: rgba(244,247,252,.58); padding: 5mm; }
    body.academic .academic-outcomes h2 { margin: 0; color: #263c72; font-size: 11pt; text-transform: uppercase; }
    body.academic .academic-outcomes ul { display: grid; grid-template-columns: 1fr 1fr; gap: 3mm 8mm; margin: 0; padding: 0; list-style: none; }
    body.academic .academic-outcomes li { position: relative; margin: 0; padding-left: 7mm; }
    body.academic .academic-outcomes li::before { position: absolute; top: .3mm; left: 0; width: 4mm; height: 4mm; border: .25mm solid #2c8b73; content: ""; }
    body.academic.dense-lessons .memory-item { min-height: 0; flex: 1; grid-template-columns: 52mm 1fr; gap: 4mm; padding-block: 2mm; }
    body.academic.dense-lessons .memory-item h2 { font-size: 8.8pt; line-height: 1.06; }
    body.academic.dense-lessons .memory-item ul { columns: 1; font-size: 7.5pt; line-height: 1.25; }
    body.academic.dense-lessons .academic-outcomes { min-height: 35mm; padding-block: 3.5mm; }
    body.academic.dense-lessons .academic-outcomes ul { gap: 1.5mm 6mm; font-size: 7.2pt; line-height: 1.25; }
    body.academic .formula-list { border-color: #8190a8; }
    body.academic .formula-grid-variant { border-color: #8190a8; }
    body.academic .formula-tile:nth-child(odd), body.academic .formula-tile:nth-last-child(n+3) { border-color: #aab5c5; }
    body.academic .formula-tile header, body.academic .formula-tile-legend { border-color: #b8c4d8; }
    body.academic .formula-tile header b, body.academic .formula-tile-legend b { color: #405589; }
    body.academic .formula-row { border-color: #aab5c5; padding-block: 3mm; }
    body.academic .formula-identity header { border-color: #b8c4d8; }
    body.academic .formula-identity header b { color: #263c72; }
    body.academic .formula-stage { background: rgba(238,243,251,.58); border-left: 1mm solid #5b42a5; }
    body.academic .formula-legend { border-color: #b8c4d8; }
    body.academic .formula-legend > div { border-color: #c2cad5; }
    body.academic .formula-legend > div > span { color: #405589; }
    body.academic .exam-strip { display: grid; grid-template-columns: 1.25fr .8fr .55fr .55fr; margin: 4mm 0 0; border: .3mm solid #263c72; }
    body.academic .exam-strip div { min-height: 13mm; border-right: .2mm solid #9ca9bc; padding: 2.4mm 3mm; }
    body.academic .exam-strip div:last-child { border-right: 0; }
    body.academic .exam-strip span { display: block; color: #58657b; font-size: 6pt; font-weight: 700; letter-spacing: .07em; text-transform: uppercase; }
    body.academic .exam-strip b { display: block; margin-top: 1.4mm; color: #172a55; font-size: 8.3pt; }
    body.academic .trap-grid { border-color: #9da8ba; }
    body.academic .trap-card { min-height: 32mm; border-color: #b6c0cf !important; }
    body.academic .trap-card .trap-mark { border: .3mm solid #bd394f; background: transparent; color: #bd394f; }
    body.academic .trap-card h2 { color: #7f2435; }
    body.academic .trap-card p::before { color: #2c745d; content: "Correct reasoning — "; font-size: 7pt; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; }
    body.academic .question-grid { border-color: #7184a4; }
    body.academic .question-card { min-height: 49mm; border-color: #aeb9c9 !important; grid-template-columns: 13mm 1fr; }
    body.academic .question-number { border: .3mm solid #263c72; background: #fff; color: #263c72; }
    body.academic .question-card h2 { margin-bottom: 1.7mm; }
    body.academic .question-meta { display: flex; justify-content: space-between; border-bottom: .2mm solid #c7ceda; padding-bottom: 1.4mm; color: #52617a; font-size: 6.3pt; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; }
    body.academic .answer-lines i { border-color: #b8c1cf; }
    body.academic .notes-intro { border-color: #8190a8; border-top-color: #5b42a5; }
    body.academic .notes-intro div:not(:last-child) { border-color: #aeb8c8; }
    body.academic .cornell-sheet { display: grid; min-height: 0; flex: 1; grid-template-columns: 43mm 1fr; grid-template-rows: 1fr 35mm; border: .3mm solid #8190a8; }
    body.academic .cornell-cues { border-right: .3mm solid #8190a8; padding: 4mm; }
    body.academic .cornell-notes { padding: 4mm; }
    body.academic .cornell-summary { grid-column: 1 / -1; border-top: .3mm solid #8190a8; padding: 4mm; }
    body.academic .cornell-sheet h2 { margin: 0 0 2mm; color: #263c72; font-size: 9pt; text-transform: uppercase; }
    body.academic .ruled i { display: block; height: 9mm; border-bottom: .2mm solid #c5ccd7; }
    body.academic .recap-grid { border-color: #8190a8; }
    body.academic .recap-block { border-color: #aeb8c8 !important; }
    body.academic .recap-block h2 { color: #172a55; }
    body.academic .recap-formulas { box-shadow: inset 0 .9mm #5b42a5; }
    body.academic .recap-traps { box-shadow: inset 0 .9mm #bd394f; }
    body.academic .recap-check { box-shadow: inset 0 .9mm #2c8b73; }
    body.academic .recap-check li { margin-left: 0; }
    body.academic .recap-check li::marker { color: #2c8b73; }
    body.academic .recap-notes { box-shadow: inset 0 .9mm #d09a36; }
  ` : ''
  return `
    @font-face { font-family: OptionMeshFutura; src: url("${book}") format("woff2"); font-weight: 400; }
    @font-face { font-family: OptionMeshFutura; src: url("${medium}") format("woff2"); font-weight: 600; }
    @font-face { font-family: OptionMeshFutura; src: url("${bold}") format("woff2"); font-weight: 700; }
    @page { size: A4; margin: 16mm 14mm 18mm; }
    * { box-sizing: border-box; }
    html, body { margin: 0; color: #171715; background: #fffdf8; font-family: OptionMeshFutura, Futura, "Century Gothic", sans-serif; }
    body { font-size: 9.7pt; line-height: 1.44; }
    .watermark { position: fixed; inset: 41% 7%; z-index: 0; display: grid; place-items: center; opacity: .055; pointer-events: none; }
    .watermark svg { width: 100%; height: auto; }
    main { position: relative; z-index: 1; }
    .pdf-page { position: relative; display: flex; height: 263mm; overflow: hidden; flex-direction: column; break-after: page; }
    .pdf-page:last-child { break-after: auto; }
    .page-masthead { display: grid; min-height: 19mm; align-items: start; grid-template-columns: 51mm 1fr; gap: 9mm; border-bottom: .35mm solid #bdb8ad; padding-bottom: 5mm; }
    .page-masthead svg { width: 47mm; height: auto; }
    .page-masthead div { display: flex; align-items: baseline; justify-content: flex-end; gap: 5mm; color: #5f5c55; text-align: right; }
    .page-masthead b { color: #171715; font-size: 8.5pt; }
    .page-masthead span { font-size: 6.6pt; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
    .section-heading { display: grid; align-items: end; grid-template-columns: 1fr auto; gap: 10mm; border-bottom: .5mm solid #171715; padding: 11mm 0 5mm; }
    .section-heading h1 { max-width: 16ch; margin: 0; font-size: 29pt; font-weight: 700; letter-spacing: -.025em; line-height: .98; }
    .section-heading p { max-width: 56ch; margin: 3mm 0 0; color: #656159; font-size: 8.8pt; line-height: 1.4; }
    .section-heading strong { display: grid; width: 15mm; height: 15mm; place-items: center; border: .25mm solid #c9c5bb; color: #4f4c46; font-size: 8pt; font-variant-numeric: tabular-nums; }
    .section-heading::before { position: absolute; top: 27.8mm; left: 0; width: var(--page-progress, 16.667%); height: 1.1mm; background: linear-gradient(90deg, #522a91 0%, #263c95 55%, #1b70d1 100%); content: ""; }
    .page-content { min-height: 0; flex: 1; padding-top: 7mm; }
    .lesson-id, .item-label { display: block; color: #6b675f; font-size: 6.5pt; font-weight: 700; letter-spacing: .075em; text-transform: uppercase; }
    h2, h3, p { orphans: 2; widows: 2; }
    ul { margin: 2mm 0 0; padding-left: 4.5mm; }
    li { margin: 1.2mm 0; }

    .memory-list { border: .3mm solid #cfcac0; }
    .memory-item { display: grid; min-height: 44mm; grid-template-columns: 42mm 1fr; gap: 8mm; border-bottom: .25mm solid #d5d1c7; padding: 6mm 0; }
    .memory-item { padding-inline: 5mm; }
    .memory-item:last-child { border-bottom: 0; }
    .memory-item h2 { margin: 1.7mm 0 0; font-size: 14pt; line-height: 1.12; }
    .memory-item ul { columns: 2; column-gap: 8mm; margin-top: 0; }
    .memory-item li { break-inside: avoid; }
    .memory-notice { display: flex; margin-top: auto; align-items: center; justify-content: space-between; gap: 8mm; border-top: .25mm solid #d5d1c7; padding: 4mm 0 0; color: #615d55; font-size: 7.8pt; }
    .memory-notice b { color: #2b285f; }

    .formula-list { display: flex; height: 100%; flex-direction: column; border: .3mm solid #bdb8ad; }
    .formula-row { display: flex; min-height: 0; flex: 1; flex-direction: column; gap: 2.5mm; border-bottom: .25mm solid #bdb8ad; padding: 3.5mm 5mm; }
    .formula-row:last-child { border-bottom: 0; }
    .formula-identity { display: flex; min-width: 0; flex-direction: column; }
    .formula-identity header { display: flex; align-items: baseline; justify-content: space-between; gap: 3mm; border-bottom: .2mm solid #d8d6ea; padding-bottom: 2mm; }
    .formula-identity header b { color: #2b285f; font-size: 7pt; }
    .formula-stage { display: grid; min-height: 15mm; flex: 1; place-items: center; padding: 2mm 0; }
    .formula-stage .katex-display { max-width: 100%; margin: 0; overflow: visible; text-align: center; }
    .formula-stage .katex-display > .katex { font-size: 14.5pt; white-space: nowrap; }
    .formula-row.is-long .formula-stage .katex-display > .katex { font-size: 10.5pt; }
    .formula-row.is-long { gap: 1mm; padding-block: 1.5mm; }
    .formula-row.is-long .formula-stage { min-height: 12mm; padding-block: 1mm; }
    .formula-row.is-long .formula-legend { padding-top: 1mm; }
    .formula-row.is-long .formula-legend > div > span { margin-bottom: .7mm; font-size: 5.8pt; }
    .formula-row.is-long .formula-legend > div > p { font-size: 6.8pt; line-height: 1.18; }
    .formula-legend { display: grid; min-width: 0; grid-template-columns: 1fr 1.35fr 1fr; gap: 0; border-top: .2mm solid #dfdacf; padding-top: 2.5mm; }
    .formula-legend > div { border-right: .2mm solid #dfdacf; padding: 0 3.5mm; }
    .formula-legend > div:first-child { padding-left: 0; }
    .formula-legend > div:last-child { border-right: 0; padding-right: 0; }
    .formula-legend > div > span { display: block; margin-bottom: 1.2mm; color: #67635b; font-size: 6.3pt; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
    .formula-legend > div > p { margin: 0; color: #38352f; font-size: 7.7pt; line-height: 1.3; }
    .formula-legend .katex { font-size: 1em; }
    .formula-grid-variant { display: grid; height: 100%; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); grid-auto-rows: 1fr; border: .3mm solid #bdb8ad; }
    .formula-tile { display: flex; min-width: 0; min-height: 0; overflow: hidden; flex-direction: column; padding: 4.5mm 5mm; }
    .formula-tile:nth-child(odd) { border-right: .25mm solid #bdb8ad; }
    .formula-tile:nth-last-child(n+3) { border-bottom: .25mm solid #bdb8ad; }
    .formula-tile header { display: flex; align-items: baseline; justify-content: space-between; gap: 3mm; border-bottom: .2mm solid #d8d6ea; padding-bottom: 2mm; }
    .formula-tile header b { color: #2b285f; font-size: 7pt; }
    .formula-tile .formula-stage { min-height: 32mm; }
    .formula-tile .formula-stage .katex-display > .katex { font-size: 14pt; line-height: 1.3; white-space: nowrap; }
    .formula-tile.is-long .formula-stage .katex-display > .katex { font-size: 12.25pt; }
    .formula-tile.is-expanded .formula-stage .katex-display > .katex { font-size: 13.25pt; }
    .formula-tile-legend { margin-top: auto; border-top: .2mm solid #dfdacf; padding-top: 3mm; }
    .formula-tile-legend p { margin: 0 0 2.2mm; color: #3d3933; font-size: 7.3pt; line-height: 1.28; }
    .formula-tile-legend p:last-child { margin-bottom: 0; }
    .formula-tile-legend b { color: #67635b; font-size: 6.1pt; letter-spacing: .07em; text-transform: uppercase; }
    .formula-tile-legend .katex { font-size: 1em; }
    .formula-empty { border: .25mm dashed #c9c5bb; padding: 7mm; color: #55524b; }

    .trap-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0; border: .3mm solid #bdb8ad; }
    .trap-card { display: grid; min-height: 34mm; grid-template-columns: 8mm 1fr; gap: 3mm; background: transparent; padding: 4mm; }
    .trap-card:nth-child(odd) { border-right: .25mm solid #bdb8ad; }
    .trap-card:nth-last-child(n+3) { border-bottom: .25mm solid #bdb8ad; }
    .trap-card .trap-mark { display: grid; width: 7mm; height: 7mm; place-items: center; background: #df7774; color: #fff; font-size: 9pt; font-weight: 700; }
    .trap-card h2 { margin: 1.3mm 0 1.8mm; font-size: 10.2pt; line-height: 1.18; }
    .trap-card p { margin: 0; color: #514e48; font-size: 8.8pt; line-height: 1.36; }

    .question-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0; border: .3mm solid #9fcbb9; }
    .question-card { display: grid; min-height: 53mm; grid-template-columns: 12mm 1fr; gap: 4mm; background: transparent; padding: 5mm; }
    .question-card:nth-child(odd) { border-right: .25mm solid #9fcbb9; }
    .question-card:nth-last-child(n+3) { border-bottom: .25mm solid #9fcbb9; }
    .question-number { display: grid; width: 10mm; height: 10mm; place-items: center; background: #73b99a; color: #fff; font-size: 8.5pt; font-weight: 700; }
    .question-card h2 { margin: 0 0 3.5mm; font-size: 10.5pt; line-height: 1.35; }
    .answer-lines i { display: block; height: 7mm; border-bottom: .2mm solid #d5d1c7; }

    .notes-intro { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0; margin-bottom: 6mm; border: .3mm solid #bdb8ad; border-top: .8mm solid #c9a45b; }
    .notes-intro div { padding: 4mm; }
    .notes-intro div:not(:last-child) { border-right: .25mm solid #bdb8ad; }
    .notes-intro b { display: block; margin-top: 1.4mm; font-size: 9pt; }
    .notes-lines { position: relative; flex: 1; border-top: .25mm solid #d5d1c7; }
    .notes-lines::before { position: absolute; top: 0; bottom: 0; left: 16mm; width: .25mm; background: rgba(223,119,116,.48); content: ""; }
    .notes-lines i { display: block; height: 10.5mm; border-bottom: .2mm solid #d5d1c7; }

    .recap-grid { display: grid; height: 100%; min-height: 0; grid-template-columns: 1.05fr .95fr; grid-template-rows: 1fr 1fr auto; gap: 0; border: .3mm solid #bdb8ad; }
    .recap-block { min-height: 0; overflow: hidden; background: transparent; padding: 5mm; }
    .recap-block:nth-child(1), .recap-block:nth-child(3) { border-right: .25mm solid #bdb8ad; }
    .recap-block:nth-child(1), .recap-block:nth-child(2) { border-bottom: .25mm solid #bdb8ad; }
    .recap-block h2 { margin: 0 0 3mm; font-size: 12pt; line-height: 1.15; }
    .recap-block ul { margin: 0; padding-left: 4mm; font-size: 7.8pt; line-height: 1.35; }
    .recap-block li { margin: 1.1mm 0; }
    .recap-formulas { padding-block: 4mm; box-shadow: inset 0 .8mm #2b285f; }
    .recap-formulas .mini-formula { display: grid; min-height: 14mm; place-items: center; border-top: .2mm solid #d8d6ea; }
    .recap-formulas .mini-formula:first-of-type { border-top: 0; }
    .recap-formulas .katex-display { margin: 1mm 0; }
    .recap-formulas .katex-display > .katex { font-size: 10.5pt; white-space: normal; }
    .recap-formulas .mini-formula.is-long .katex-display > .katex { font-size: 8.8pt; }
    .recap-traps { box-shadow: inset 0 .8mm #df7774; }
    .recap-check { box-shadow: inset 0 .8mm #73b99a; }
    .recap-notes { grid-column: 1 / -1; display: grid; min-height: 27mm; grid-template-columns: 32mm 1fr; gap: 5mm; border-top: .25mm solid #bdb8ad; box-shadow: inset 0 .8mm #c9a45b; }
    .recap-notes p { margin: 2mm 0 0; color: #625e56; font-size: 7.5pt; }
    .recap-note-lines i { display: block; height: 7mm; border-bottom: .2mm solid #d5d1c7; }
    ${academicCss}
  `
}

function resolveFormulaLayout(formulas, requestedLayout = 'auto') {
  if (requestedLayout !== 'auto') return requestedLayout
  if (formulas.length !== 4) return 'list'

  const isDense = (formula) => {
    const fractions = (formula.match(/\\frac/g) ?? []).length
    const derivatives = (formula.match(/\\partial/g) ?? []).length
    const explicitRows = (formula.match(/\\\\/g) ?? []).length
    const structured = /\\begin\{(?:aligned|gathered|cases|array|matrix)\}/.test(formula)
    const complexity = formula.length + fractions * 12 + derivatives * 8 + explicitRows * 28 + (structured ? 45 : 0)
    return complexity >= 118
  }

  return formulas.some(({ formula }) => isDense(formula)) ? 'grid' : 'list'
}

function renderHtml({ course, part, markdown, lockup, wordmark, formulaLayout = 'auto', sheetStyle = 'academic' }) {
  const allFormulas = part.lessons.flatMap((lesson) => lesson.formulas.map((formula) => ({ lesson, formula })))
  const formulas = selectBalancedEntries(allFormulas, 4)
  const resolvedFormulaLayout = resolveFormulaLayout(formulas, formulaLayout)
  const fallbackTakeaway = 'Review the lesson title, source scope and reading contract before interpreting the screen or concept.'
  const chapterNumber = Number(part.id) + 1
  const lessonNumber = (lesson) => `${chapterNumber}.${part.lessons.findIndex((candidate) => candidate.id === lesson.id) + 1}`
  const isAcademic = sheetStyle === 'academic'
  const showFormulaPage = !isAcademic || formulas.length > 0
  const totalPages = isAcademic ? (showFormulaPage ? 5 : 4) : 6
  const trapsPageIndex = isAcademic && !showFormulaPage ? '02' : '03'
  const notesPageIndex = isAcademic ? (showFormulaPage ? '04' : '03') : '05'
  const recapPageIndex = isAcademic ? (showFormulaPage ? '05' : '04') : '06'
  const totalMinutes = part.lessons.reduce((sum, lesson) => sum + lesson.durationMinutes, 0)
  const masthead = () => `<header class="page-masthead">${lockup}<div><b>OptionMesh Academy · Revision booklet</b><span>${escapeHtml(course.title)}</span><em>Chapter ${chapterNumber} · ${escapeHtml(part.title)}</em></div></header>`
  const heading = (index, title, description) => {
    const progress = `${(Number(index) / totalPages * 100).toFixed(3)}%`
    return `<header class="section-heading" style="--page-progress:${progress}"><div><h1>${title}</h1><p>${description}</p></div><strong>${index} / ${String(totalPages).padStart(2, '0')}</strong></header>`
  }
  const academicBand = () => isAcademic ? `<div class="academic-band"><div><span>Course</span><b>${escapeHtml(course.title)}</b></div><div><span>Chapter</span><b>${chapterNumber}</b></div><div><span>Level</span><b>Foundation</b></div><div><span>Study time</span><b>${totalMinutes || 30} min</b></div></div>` : ''
  const allTraps = part.lessons.flatMap((lesson) => lesson.commonMistakes.map((mistake) => ({ lesson, mistake })))
  const traps = selectBalancedEntries(allTraps, 8)
  const questions = part.lessons.flatMap((lesson) => lesson.questions.slice(0, 2).map((question) => ({ lesson, question })))
  const questionPage = isAcademic ? '' : `
    <section class="pdf-page page-questions">
      ${masthead()}
      ${heading('04', 'Quick self-check', 'Answer without reopening the lesson, then use the course to verify your reasoning.')}
      <div class="page-content question-grid">
        ${questions.map(({ lesson, question }, index) => `
          <article class="question-card">
            <div class="question-number">${String(index + 1).padStart(2, '0')}</div>
            <div><div class="question-meta"><span>Lesson ${lessonNumber(lesson)} · ${questionSkill(questionText(question))}</span><span>2 points</span></div><h2>${renderInline(question.title)}${question.detail ? ` - ${renderInline(question.detail)}` : ''}</h2><div class="answer-lines"><i></i><i></i><i></i></div></div>
          </article>
        `).join('')}
      </div>
    </section>`
  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>${escapeHtml(course.title)} - Chapter ${chapterNumber} revision sheet</title>
  <link rel="stylesheet" href="${katexCssUrl}">
  <style>${documentCss(sheetStyle)}</style>
</head>
<body class="${isAcademic ? `academic${part.lessons.length > 3 ? ' dense-lessons' : ''}` : 'editorial'}" data-formula-layout="${resolvedFormulaLayout}">
  <div class="watermark" aria-hidden="true">${wordmark}</div>
  <main>
    <section class="pdf-page page-memory">
      ${masthead()}
      ${heading('01', isAcademic ? 'Course essentials' : 'What to remember', isAcademic ? 'Learning objectives and essential knowledge, organised lesson by lesson.' : 'The essential definitions and reading rules from this chapter, arranged lesson by lesson.')}
      ${academicBand()}
      <div class="page-content memory-list">
        ${part.lessons.map((lesson) => `
          <article class="memory-item">
            <div><span class="lesson-id">LESSON ${lessonNumber(lesson)}</span><h2>${renderInline(lesson.title)}</h2></div>
            <ul>${(lesson.keyTakeaways.length ? lesson.keyTakeaways : [fallbackTakeaway]).slice(0, part.lessons.length > 3 ? 1 : 2).map((item) => `<li>${renderInline(item)}</li>`).join('')}</ul>
          </article>
        `).join('')}
        ${isAcademic ? `<section class="academic-outcomes"><h2>Learning outcomes</h2><ul>${part.lessons.map((lesson) => `<li>I can explain the essential idea from Lesson ${lessonNumber(lesson)} in my own words.</li>`).join('')}<li>I can distinguish a contractual fact from an observation, calculation or assumption.</li></ul></section>` : ''}
      </div>
      <footer class="memory-notice"><b>THEORY ONLY</b><span>Not a strategy, signal, forecast or recommendation.</span><span>${part.lessons.length} lessons</span></footer>
    </section>

    ${showFormulaPage ? `<section class="pdf-page page-formulas">
      ${masthead()}
      ${heading('02', 'Formula deck', isAcademic ? 'Reference formulas with a plain-language reading, symbol key, unit and validity limit.' : 'Academic notation preserved in full, with every symbol typeset for unambiguous review.')}
      ${academicBand()}
      <div class="page-content ${resolvedFormulaLayout === 'grid' ? 'formula-grid-variant' : 'formula-list'}">
      ${formulas.length ? formulas.map(({ lesson, formula }, index) => {
        const legend = formulaLegend(formula, lesson)
        return resolvedFormulaLayout === 'grid' ? `
        <article class="formula-tile${formula.length > 45 ? ' is-long' : ''}${course.id === 'options' && lessonNumber(lesson) === '12.4' ? ' is-expanded' : ''}">
          <header><span class="lesson-id">LESSON ${lessonNumber(lesson)}</span><b>FORMULA ${String(index + 1).padStart(2, '0')}</b></header>
          <div class="formula-stage">${renderFormula(formula, `${lesson.id} part ${part.id}`)}</div>
          <div class="formula-tile-legend">
            <p><b>Reads as</b> - ${renderInline(legend.reading)}</p>
            <p><b>Symbols</b> - ${renderInline(legend.symbols)}</p>
            <p><b>Unit / limit</b> - ${renderInline(legend.scope)}</p>
          </div>
        </article>
        ` : `
        <article class="formula-row${formula.length > 72 ? ' is-long' : ''}">
          <div class="formula-identity"><header><span class="lesson-id">LESSON ${lessonNumber(lesson)}</span><b>FORMULA ${String(index + 1).padStart(2, '0')}</b></header>
            <div class="formula-stage">${renderFormula(formula, `${lesson.id} part ${part.id}`)}</div>
          </div>
          <div class="formula-legend">
            <div><span>Reads as</span><p>${renderInline(legend.reading)}</p></div>
            <div><span>Symbols</span><p>${renderInline(legend.symbols)}</p></div>
            <div><span>Unit / limit</span><p>${renderInline(legend.scope)}</p></div>
          </div>
        </article>
      `}).join('') : '<p class="formula-empty">No display formula is required for this chapter. Focus on definitions, provenance, scope and reading discipline.</p>'}
      </div>
    </section>` : ''}

    <section class="pdf-page page-traps">
      ${masthead()}
      ${heading(trapsPageIndex, isAcademic ? 'Common misconceptions' : 'Common traps', isAcademic ? 'Incorrect statements corrected with the precise reasoning expected in the course.' : 'Frequent misconceptions paired with the precise reading that replaces them.')}
      ${academicBand()}
      <div class="page-content trap-grid">
        ${traps.map(({ lesson, mistake }) => `
          <article class="trap-card">
            <div class="trap-mark">×</div>
            <div><span class="lesson-id">LESSON ${lessonNumber(lesson)}</span>
              <h2>${renderInline(mistake.title)}</h2>
              <p>${renderInline(mistake.detail || 'Rewrite the idea with source, scope, unit and limitation before using it.')}</p>
            </div>
          </article>
        `).join('')}
      </div>
    </section>

    ${questionPage}

    <section class="pdf-page page-notes">
      ${masthead()}
      ${heading(notesPageIndex, isAcademic ? 'Structured revision notes' : 'Personal notes', isAcademic ? 'A Cornell-style page to record keywords, explanations and a final summary in your own words.' : 'Use this page as a durable review sheet: define, reformulate and record what still needs clarification.')}
      <div class="page-content" style="display:flex;flex-direction:column;">
        <div class="notes-intro"><div><span class="item-label">01</span><b>Definitions to retain</b></div><div><span class="item-label">02</span><b>${showFormulaPage ? 'Formulas to rebuild' : 'Ideas to connect'}</b></div><div><span class="item-label">03</span><b>Questions to revisit</b></div></div>
        ${isAcademic ? `<div class="cornell-sheet"><section class="cornell-cues"><h2>Keywords & questions</h2><div class="ruled">${Array.from({ length: 11 }, () => '<i></i>').join('')}</div></section><section class="cornell-notes"><h2>Explanations & examples</h2><div class="ruled">${Array.from({ length: 11 }, () => '<i></i>').join('')}</div></section><section class="cornell-summary"><h2>Chapter summary — in my own words</h2><div class="ruled"><i></i><i></i></div></section></div>` : `<div class="notes-lines" aria-hidden="true">${Array.from({ length: 14 }, () => '<i></i>').join('')}</div>`}
      </div>
    </section>

    <section class="pdf-page page-recap">
      ${masthead()}
      ${heading(recapPageIndex, isAcademic ? 'One-page revision summary' : 'One-page recap', isAcademic ? 'The full chapter condensed into one printable reference page for fast revision.' : 'The entire part compressed into one printable reference page for a fast review.')}
      ${academicBand()}
      <div class="page-content recap-grid">
        <section class="recap-block">
          <h2>Essential ideas</h2>
          <ul>${part.lessons.map((lesson) => `<li><b>${lessonNumber(lesson)}</b> - ${renderInline((lesson.keyTakeaways.length ? lesson.keyTakeaways : [fallbackTakeaway])[0])}</li>`).join('')}</ul>
        </section>
        <section class="recap-block recap-formulas">
          <h2>${formulas.length ? 'Formula essentials' : 'Concept essentials'}</h2>
          ${formulas.length ? [...formulas].sort((left, right) => left.formula.length - right.formula.length).slice(0, 3).map(({ lesson, formula }) => `<div class="mini-formula${formula.length > 72 ? ' is-long' : ''}" aria-label="Lesson ${lessonNumber(lesson)} formula">${renderFormula(formula, `${lesson.id} recap part ${part.id}`)}</div>`).join('') : '<p>This chapter is conceptual: retain its vocabulary, scope, reading rules and limits.</p>'}
        </section>
        <section class="recap-block recap-traps">
          <h2>Do not confuse</h2>
          <ul>${traps.slice(0, 6).map(({ lesson, mistake }) => `<li><b>${lessonNumber(lesson)}</b> - ${renderInline(mistake.title)}</li>`).join('')}</ul>
        </section>
        <section class="recap-block recap-check">
          <h2>${isAcademic ? 'Key distinctions' : 'Check yourself'}</h2>
          <ul>${isAcademic ? part.lessons.map((lesson) => `<li><b>${lessonNumber(lesson)}</b> - ${renderInline(lesson.keyTakeaways[1] || lesson.title)}</li>`).join('') : questions.slice(0, 5).map(({ question }) => `<li>${renderInline(question.title)}${question.detail ? ` - ${renderInline(question.detail)}` : ''}</li>`).join('')}</ul>
        </section>
        <section class="recap-block recap-notes">
          <div><h2>My final note</h2><p>${formulas.length ? 'One definition, one formula and one question to revisit.' : 'One definition, one key idea and one question to revisit.'}</p></div>
          <div class="recap-note-lines" aria-hidden="true"><i></i><i></i><i></i></div>
        </section>
      </div>
    </section>
  </main>
  <script type="application/json" id="source-markdown">${escapeHtml(markdown)}</script>
</body>
</html>`
}

async function loadParts(course) {
  const files = (await fs.readdir(sourceRoot))
    .filter((name) => name.startsWith(`${course.sourcePrefix}_PART_`) && name.endsWith('_FULL.md'))
    .sort()
  return Promise.all(files.map(async (filename) => parsePart(course, filename, await fs.readFile(path.join(sourceRoot, filename), 'utf8'))))
}

async function removeLegacyPartNamedAssets(root) {
  let names = []
  try {
    names = await fs.readdir(root)
  } catch (error) {
    if (error?.code === 'ENOENT') return
    throw error
  }
  const legacyPattern = /^optionmesh-revision-(?:optionmesh|options)-part-\d{2}\.(?:pdf|md|html)$/
  await Promise.all(names.filter((name) => legacyPattern.test(name)).map((name) => fs.rm(path.join(root, name))))
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const previewRoot = path.join(repoRoot, 'tmp', 'pdfs', 'revision-preview')
  const assetRoot = args.preview ? previewRoot : args.outputOnly ? path.join(htmlScratchRoot, 'output-only') : publicRoot
  const finalPdfRoot = args.preview ? previewRoot : pdfOutputRoot
  const htmlRoot = args.preview ? previewRoot : htmlScratchRoot
  const selectedCourses = args.courseId ? courses.filter((course) => course.id === args.courseId) : courses

  await fs.mkdir(assetRoot, { recursive: true })
  await fs.mkdir(finalPdfRoot, { recursive: true })
  await fs.mkdir(htmlRoot, { recursive: true })
  if (!args.preview) await Promise.all([
    removeLegacyPartNamedAssets(assetRoot),
    removeLegacyPartNamedAssets(pdfOutputRoot),
    removeLegacyPartNamedAssets(htmlScratchRoot),
  ])

  const lockup = await readSvg('optionmesh-lockup-flux.svg')
  const wordmark = await readSvg('optionmesh-wordmark-black.svg')
  const manifest = []
  const nativePdf = process.platform === 'win32'
  // Windows uses installed Electron, never the quarantined Playwright Chromium.
  const { _electron } = nativePdf ? await import(pathToFileURL(path.join(repoRoot, 'desktop/node_modules/playwright-core/index.mjs')).href) : {}
  const browser = nativePdf ? await _electron.launch({
    // Electron 44 installs the native binary on its first module resolution.
    executablePath: createRequire(path.join(repoRoot, 'desktop/package.json'))('electron'),
    args: [path.join(scriptDir, 'pdf-electron.cjs')],
    env: { ...process.env, OPTIONMESH_PDF_PROFILE: path.join(htmlRoot, 'electron-profile') },
  }) : await chromium.launch()

  try {
    for (const course of selectedCourses) {
      const parts = (await loadParts(course)).filter((part) => !args.partId || part.id === args.partId)
      if (args.partId && !parts.length) throw new Error(`Part ${args.partId} was not found for ${course.id}`)
      for (const part of parts) {
        const stem = stemFor(course.id, part.id)
        const previewSuffix = args.sheetStyle === 'academic' ? `academic-${args.formulaLayout}` : args.formulaLayout
        const assetStem = args.preview ? `${stem}-${previewSuffix}` : stem
        const formulas = part.lessons.flatMap((lesson) => lesson.formulas)
        const markdown = formatMarkdown(course, part, part.lessons.length, formulas.length)
        const mdPath = path.join(assetRoot, `${assetStem}.md`)
        const htmlPath = path.join(htmlRoot, `${assetStem}.html`)
        const publicPdfPath = path.join(assetRoot, `${assetStem}.pdf`)
        const outputPdfPath = path.join(finalPdfRoot, `${assetStem}.pdf`)
        const html = renderHtml({ course, part, markdown, lockup, wordmark, formulaLayout: args.formulaLayout, sheetStyle: args.sheetStyle })

        await fs.writeFile(mdPath, markdown, 'utf8')
        await fs.writeFile(htmlPath, html, 'utf8')

        const page = nativePdf ? await browser.firstWindow() : await browser.newPage({ viewport: { width: 1240, height: 1754 } })
        let resolvedFormulaLayout
        try {
        await page.goto(pathToFileURL(htmlPath).href, { waitUntil: 'networkidle' })
        await page.emulateMedia({ media: 'print' })
        resolvedFormulaLayout = await page.getAttribute('body', 'data-formula-layout')
        const layoutIssues = await page.evaluate(() => Array.from(document.querySelectorAll('.pdf-page')).flatMap((pdfPage, pageIndex) => {
          const pageRect = pdfPage.getBoundingClientRect()
          const issues = []
          if (pdfPage.scrollHeight > pdfPage.clientHeight + 3 || pdfPage.scrollWidth > pdfPage.clientWidth + 3) issues.push('page overflow')
          for (const element of pdfPage.querySelectorAll('.page-content, .memory-item, .formula-row, .formula-tile, .trap-card, .recap-block')) {
            const rect = element.getBoundingClientRect()
            if (element.scrollHeight > element.clientHeight + 3 || element.scrollWidth > element.clientWidth + 3) issues.push(`${element.className || element.tagName} internal overflow (${element.scrollWidth}x${element.scrollHeight} > ${element.clientWidth}x${element.clientHeight})`)
            if (rect.right > pageRect.right + 3 || rect.bottom > pageRect.bottom + 3) issues.push(`${element.className || element.tagName} outside page`)
          }
          return [...new Set(issues)].map((issue) => `page ${pageIndex + 1}: ${issue}`)
        }))
        if (layoutIssues.length) throw new Error(`${assetStem} has layout issues:\n- ${layoutIssues.join('\n- ')}`)
        const pdfOptions = {
          path: publicPdfPath,
          format: 'A4',
          printBackground: true,
          preferCSSPageSize: true,
          tagged: true,
          outline: true,
          displayHeaderFooter: true,
          headerTemplate: '<div></div>',
          footerTemplate: '<div style="width:100%;font-family:Futura,Arial,sans-serif;font-size:7px;color:#6d6b66;padding:0 14mm;display:flex;justify-content:space-between;"><span>OPTIONMESH ACADEMY - THEORY ONLY</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
        }
        if (nativePdf) {
          const window = await browser.browserWindow(page)
          const pdf = await window.evaluate(async (window, options) => {
            const { path: _path, format, tagged, outline, ...nativeOptions } = options
            return (await window.webContents.printToPDF({ ...nativeOptions, pageSize: format, generateTaggedPDF: tagged, generateDocumentOutline: outline })).toString('base64')
          }, pdfOptions)
          await fs.writeFile(publicPdfPath, Buffer.from(pdf, 'base64'))
          await window.dispose()
        } else await page.pdf(pdfOptions)
        } finally { if (nativePdf) await page.goto('about:blank'); else await page.close() }
        if (!args.preview) await fs.copyFile(publicPdfPath, outputPdfPath)

        manifest.push({
          courseId: course.id,
          courseTitle: course.title,
          partId: part.id,
          chapterNumber: Number(part.id) + 1,
          partTitle: part.title,
          lessonCount: part.lessons.length,
          formulaCount: formulas.length,
          pageCount: formulas.length > 0 ? 5 : 4,
          sheetStyle: 'academic',
          formulaLayout: resolvedFormulaLayout,
          templateVersion: 3,
          stem,
          pdfUrl: `/training/revision-sheets/${stem}.pdf`,
          markdownUrl: `/training/revision-sheets/${stem}.md`,
        })
      }
    }
  } finally {
    await browser.close()
  }

  if (args.preview || args.outputOnly) {
    if (args.outputOnly) {
      console.log(`Generated ${manifest.length} revision PDFs for validation in ${finalPdfRoot}`)
      return
    }
    console.log(`Generated ${manifest.length} preview revision sheet in ${previewRoot}`)
    return
  }

  const manifestPath = path.join(publicRoot, 'manifest.json')
  const previous = args.courseId || args.partId ? JSON.parse(await fs.readFile(manifestPath, 'utf8')).sheets : []
  const updated = new Set(manifest.map(sheet => sheet.stem))
  const sheets = [...previous.filter(sheet => !updated.has(sheet.stem)), ...manifest]
    .sort((a, b) => a.courseId.localeCompare(b.courseId) || a.partId.localeCompare(b.partId))
  await fs.writeFile(manifestPath, `${JSON.stringify({ generatedAt: new Date().toISOString(), sheets }, null, 2)}\n`, 'utf8')
  console.log(`Generated ${manifest.length} revision sheets in ${publicRoot}`)
}

await main()
