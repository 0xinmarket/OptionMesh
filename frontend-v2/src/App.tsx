import { venueLabel } from './lib/venueLabel'
import { UiSessionBoundary, uiSessionKey, hasUiSettings } from './lib/uiSession'
import { Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import optionMeshEmblem from '../../branding/logos/svg/optionmesh-emblem-white.svg?url'
import optionMeshWordmark from '../../branding/logos/svg/optionmesh-wordmark-white.svg?url'
import liveOptionsFlowIcon from '../../branding/icons/sidebar/live-options-flow.svg?raw'
import optionsScreenerIcon from '../../branding/icons/sidebar/options-screener.svg?raw'
import oiExplorerIcon from '../../branding/icons/sidebar/oi-explorer.svg?raw'
import flowAlertsIcon from '../../branding/icons/sidebar/flow-alerts.svg?raw'
import intervalFlowIcon from '../../branding/icons/sidebar/interval-flow.svg?raw'
import odteFlowIcon from '../../branding/icons/sidebar/0dte-flow.svg?raw'
import contractLookupIcon from '../../branding/icons/sidebar/contract-look-up.svg?raw'
import marketTideIcon from '../../branding/icons/sidebar/market-tide.svg?raw'
import overviewIcon from '../../branding/icons/sidebar/overview.svg?raw'
import optionsChainIcon from '../../branding/icons/sidebar/options-chain.svg?raw'
import gexIcon from '../../branding/icons/sidebar/gex-dex-vanna-charm.svg?raw'
import venueExposureIcon from '../../branding/icons/sidebar/venue-exposure.svg?raw'
import exposureTableIcon from '../../branding/icons/sidebar/exposure-table.svg?raw'
import deltaFlowIcon from '../../branding/icons/sidebar/delta-flow.svg?raw'
import chartingToolIcon from '../../branding/icons/sidebar/charting-tool.svg?raw'
import volatilityIndexIcon from '../../branding/icons/sidebar/volatility-index.svg?raw'
import volatilityIcon from '../../branding/icons/sidebar/volatility.svg?raw'
import trainingIcon from '../../branding/icons/sidebar/training.svg?raw'
import { LaunchScreen, type LaunchPhase } from './components/LaunchScreen'
import optionMeshLicense from '../../LICENSE?raw'
import { TickerLogo } from './components/TickerLogo'
import { ModuleErrorBoundary } from './components/ModuleErrorBoundary'
import { api, type Bootstrap, type Candles, type ChainSnapshot, type DataMode, type InstrumentCatalog } from './lib/api'
import { clientTimeZone, terminalTime } from './lib/format'
import { catalogResource, optionChainQuotesResource, preloadPageData, volatilityChainResource, volatilityDisplayResource } from './lib/marketResources'
import { preloadableLazy } from './lib/preloadableLazy'
import { preloadStartupModules, type StartupPreloadProgress, type StartupPreloadTask } from './lib/startupPreload'
import { getResourceSnapshot, loadResource, preloadResource, useTerminalResource } from './lib/terminalStore'
import { immediateIdlePreloadNeighbors } from './lib/idleModulePreload'
import { useMarketUpdateStream } from './lib/useMarketUpdates'
import { desktopBridge, isDesktopRuntime, type DesktopEngineStatus } from './lib/desktopBridge'
import { setDesktopBackedLocalStorage, synchronizeDesktopPreferences } from './lib/desktopPreferences'
import { DesktopUpdates } from './components/DesktopUpdates'
import { terminalTrainingLessons } from './training/terminalLessons'
import {
  normalizeTerminalUrlState,
  normalizeUrlTicker,
  parseTerminalUrlState,
  writeTerminalUrlState,
  type TerminalPage,
  type TerminalUrlState,
} from './lib/urlState'

type GexWarmup = { raw: ChainSnapshot; aggregate: ChainSnapshot; candles: Candles }
type PartialWarmup = Partial<GexWarmup>
type Page = TerminalPage
type MarketTicker = { symbol: 'BTC' | 'ETH' | 'SOL'; close: number | null }
type SearchResult = { label: string; detail: string; page: Page; query?: string; underlying?: string; kind: 'underlying' | 'contract' | 'module' }
type PreloadHandle = { cancel: () => void; promise: Promise<unknown> }
const enabledPages = new Set<string>(['gex', 'options-chain', 'overview', 'options-screener', 'live-flow', 'flow-alerts', 'interval-flow', 'odte-flow', 'oi-explorer', 'contract-lookup', 'market-tide', 'periscope', 'exposures', 'delta-flow', 'charting', 'volatility-index', 'volatility', 'training'])
const [licenseOpening = '', ...licenseBlocks] = optionMeshLicense.trim().split(/\r?\n\s*\r?\n/)
const [, ...licenseIntro] = licenseOpening.split(/\r?\n/)
const licenseSectionLabels = new Map([
  ['Personal use', 'For personal use'],
  ['Modifications and sharing', 'Editing and sharing'],
  ['Professional and commercial use', 'Professional use'],
  ['Third-party components', 'Third-party software'],
])

const gexModule = preloadableLazy(() => import('./modules/GexModule').then((module) => ({ default: module.GexModule })))
const optionsChainModule = preloadableLazy(() => import('./modules/OptionsChainModule').then((module) => ({ default: module.OptionsChainModule })))
const overviewModule = preloadableLazy(() => import('./modules/OverviewModule').then((module) => ({ default: module.OverviewModule })))
const optionsScreenerModule = preloadableLazy(() => import('./modules/OptionsScreenerModule').then((module) => ({ default: module.OptionsScreenerModule })))
const flowModule = preloadableLazy(() => import('./modules/FlowModule').then((module) => ({ default: module.FlowModule })))
const flowAlertsModule = preloadableLazy(() => import('./modules/FlowAlertsModule').then((module) => ({ default: module.FlowAlertsModule })))
const intervalFlowModule = preloadableLazy(() => import('./modules/IntervalFlowModule').then((module) => ({ default: module.IntervalFlowModule })))
const zeroDteFlowModule = preloadableLazy(() => import('./modules/ZeroDteFlowModule').then((module) => ({ default: module.ZeroDteFlowModule })))
const oiExplorerModule = preloadableLazy(() => import('./modules/OIExplorerModule').then((module) => ({ default: module.OIExplorerModule })))
const contractLookupModule = preloadableLazy(() => import('./modules/ContractLookupModule').then((module) => ({ default: module.ContractLookupModule })))
const marketTideModule = preloadableLazy(() => import('./modules/MarketTideModule').then((module) => ({ default: module.MarketTideModule })))
const venueExposureModule = preloadableLazy(() => import('./modules/VenueExposureModule').then((module) => ({ default: module.VenueExposureModule })))
const exposureTableModule = preloadableLazy(() => import('./modules/ExposureTableModule').then((module) => ({ default: module.ExposureTableModule })))
const deltaFlowModule = preloadableLazy(() => import('./modules/DeltaFlowModule').then((module) => ({ default: module.DeltaFlowModule })))
const chartingToolModule = preloadableLazy(() => import('./modules/ChartingToolModule').then((module) => ({ default: module.ChartingToolModule })))
const volatilityIndexModule = preloadableLazy(() => import('./modules/VolatilityIndexModule').then((module) => ({ default: module.VolatilityIndexModule })))
const volatilityModule = preloadableLazy(() => import('./modules/VolatilityModule').then((module) => ({ default: module.VolatilityModule })))
const trainingModule = preloadableLazy(() => import('./modules/TrainingModule').then((module) => ({ default: module.TrainingModule })))

const GexModule = gexModule.Component
const OptionsChainModule = optionsChainModule.Component
const OverviewModule = overviewModule.Component
const OptionsScreenerModule = optionsScreenerModule.Component
const FlowModule = flowModule.Component
const FlowAlertsModule = flowAlertsModule.Component
const IntervalFlowModule = intervalFlowModule.Component
const ZeroDteFlowModule = zeroDteFlowModule.Component
const OIExplorerModule = oiExplorerModule.Component
const ContractLookupModule = contractLookupModule.Component
const MarketTideModule = marketTideModule.Component
const VenueExposureModule = venueExposureModule.Component
const ExposureTableModule = exposureTableModule.Component
const DeltaFlowModule = deltaFlowModule.Component
const ChartingToolModule = chartingToolModule.Component
const VolatilityIndexModule = volatilityIndexModule.Component
const VolatilityModule = volatilityModule.Component
const TrainingModule = trainingModule.Component

const pageModuleLoaders: Record<Page, () => Promise<unknown>> = {
  gex: gexModule.preload,
  'options-chain': optionsChainModule.preload,
  overview: overviewModule.preload,
  'options-screener': optionsScreenerModule.preload,
  'live-flow': flowModule.preload,
  'flow-alerts': flowAlertsModule.preload,
  'interval-flow': intervalFlowModule.preload,
  'odte-flow': zeroDteFlowModule.preload,
  'oi-explorer': oiExplorerModule.preload,
  'contract-lookup': contractLookupModule.preload,
  'market-tide': marketTideModule.preload,
  periscope: venueExposureModule.preload,
  exposures: exposureTableModule.preload,
  'delta-flow': deltaFlowModule.preload,
  charting: chartingToolModule.preload,
  'volatility-index': volatilityIndexModule.preload,
  volatility: volatilityModule.preload,
  training: trainingModule.preload,
}

function preloadPageCode(page: Page) {
  return pageModuleLoaders[page]().catch(() => undefined)
}

const startupCodePreloadOrder = [
  { page: 'gex', label: 'GEX / DEX / VANNA / CHARM', critical: true },
  { page: 'charting', label: 'CHARTING TOOL' },
  { page: 'periscope', label: 'VENUE EXPOSURE' },
  { page: 'exposures', label: 'EXPOSURE TABLE' },
  { page: 'volatility-index', label: 'VOLATILITY INDEX' },
  { page: 'volatility', label: 'VOLATILITY' },
  { page: 'overview', label: 'MARKET OVERVIEW' },
  { page: 'options-chain', label: 'OPTIONS CHAIN' },
  { page: 'live-flow', label: 'LIVE OPTIONS FLOW' },
  { page: 'options-screener', label: 'OPTIONS SCREENER' },
  { page: 'flow-alerts', label: 'FLOW ALERTS' },
  { page: 'interval-flow', label: 'INTERVAL FLOW' },
  { page: 'odte-flow', label: '0DTE FLOW' },
  { page: 'oi-explorer', label: 'OI EXPLORER' },
  { page: 'contract-lookup', label: 'CONTRACT LOOK-UP' },
  { page: 'market-tide', label: 'MARKET TIDE' },
  { page: 'delta-flow', label: 'DELTA FLOW' },
] satisfies Array<{ page: Page; label: string; critical?: boolean }>

function startupCodePreloadTasks(page: Page): StartupPreloadTask[] {
  const item = startupCodePreloadOrder.find((candidate) => candidate.page === page)
    ?? { page, label: page.toUpperCase(), critical: true }
  return [{
    id: item.page,
    label: item.label,
    critical: true,
    preload: () => pageModuleLoaders[item.page](),
  }]
}

const moduleFallback = <main className="gex-pending"><p>Loading market data…</p></main>
const unavailableDataset = <main className="gex-pending"><p>The selected dataset is temporarily unavailable. Other terminal modules remain accessible.</p></main>

const nav = [
  ['OPTIONS FLOW', [['live-flow', 'Live Options Flow', 'overview'], ['options-screener', 'Options Screener', 'table'], ['oi-explorer', 'OI Explorer', 'table'], ['flow-alerts', 'Flow Alerts', 'delta'], ['interval-flow', 'Interval Flow', 'overview'], ['odte-flow', '0DTE Flow', 'delta'], ['contract-lookup', 'Contract Look-Up', 'chain'], ['market-tide', 'Market Tide', 'gex']]],
  ['TICKERS', [['overview', 'Overview', 'overview'], ['options-chain', 'Options Chain', 'chain'], ['gex', 'GEX / DEX / Vanna / Charm', 'gex']]],
  ['PERISCOPE', [['periscope', 'Venue Exposure', 'eye'], ['exposures', 'Exposure Table', 'table'], ['delta-flow', 'Delta Flow', 'delta']]],
  ['TOOLS', [['charting', 'Charting Tool', 'overview'], ['volatility-index', 'Volatility Index', 'volatility'], ['volatility', 'Volatility', 'volatility']]],
  ['ACADEMY', [['training', 'Academy', 'training']]],
] as const

const navigationPageOrder = nav.flatMap(([, items]) => items.map(([id]) => id as Page))

function idlePreloadOrder(current: Page) {
  return immediateIdlePreloadNeighbors(navigationPageOrder, current, { excluded: ['training'] })
}

const sidebarIcons: Record<string, string> = {
  'live-flow': liveOptionsFlowIcon, 'options-screener': optionsScreenerIcon, 'oi-explorer': oiExplorerIcon, 'flow-alerts': flowAlertsIcon,
  'interval-flow': intervalFlowIcon, 'odte-flow': odteFlowIcon, 'contract-lookup': contractLookupIcon, 'market-tide': marketTideIcon,
  overview: overviewIcon, 'options-chain': optionsChainIcon, gex: gexIcon, periscope: venueExposureIcon, exposures: exposureTableIcon,
  'delta-flow': deltaFlowIcon, charting: chartingToolIcon, 'volatility-index': volatilityIndexIcon, volatility: volatilityIcon,
  training: trainingIcon,
}

const moduleSearchItems: SearchResult[] = [
  { label: 'BTC Market Overview', detail: 'MODULE · MARKET STRUCTURE', page: 'overview', kind: 'module' },
  { label: 'Options Screener', detail: 'MODULE · CONTRACT DISCOVERY', page: 'options-screener', kind: 'module' },
  { label: 'BTC Options Chain', detail: 'MODULE · OPTIONS', page: 'options-chain', kind: 'module' },
  { label: 'GEX / DEX / Vanna / Charm', detail: 'MODULE · EXPOSURE', page: 'gex', kind: 'module' },
  { label: 'Live Options Flow', detail: 'MODULE · OBSERVED PRINTS', page: 'live-flow', kind: 'module' },
  { label: 'Flow Alerts', detail: 'MODULE · OBSERVED PATTERNS', page: 'flow-alerts', kind: 'module' },
  { label: 'Interval Flow', detail: 'MODULE · FIVE-MINUTE BUCKETS', page: 'interval-flow', kind: 'module' },
  { label: '0DTE Flow', detail: 'MODULE · EXPIRY TIDE', page: 'odte-flow', kind: 'module' },
  { label: 'OI Explorer', detail: 'MODULE · OPEN INTEREST', page: 'oi-explorer', kind: 'module' },
  { label: 'Contract Look-Up', detail: 'MODULE · CONTRACT CONTEXT', page: 'contract-lookup', kind: 'module' },
  { label: 'Market Tide', detail: 'MODULE · PREMIUM AND OPEN INTEREST', page: 'market-tide', kind: 'module' },
  { label: 'Venue Exposure', detail: 'MODULE · PUBLIC OI MODEL', page: 'periscope', kind: 'module' },
  { label: 'Exposure Table', detail: 'MODULE · STRIKE × EXPIRY MATRIX', page: 'exposures', kind: 'module' },
  { label: 'Delta Flow', detail: 'MODULE · SIGNED DELTA NOTIONAL', page: 'delta-flow', kind: 'module' },
  { label: 'Charting Tool', detail: 'MODULE · PUBLIC OHLCV', page: 'charting', kind: 'module' },
  { label: 'Volatility Index', detail: 'MODULE · MODEL-FREE EXPECTED VOLATILITY', page: 'volatility-index', kind: 'module' },
  { label: 'Volatility', detail: 'MODULE · IMPLIED VOLATILITY STRUCTURE', page: 'volatility', kind: 'module' },
  { label: 'Academy', detail: 'MODULE · OPTIONMESH AND OPTIONS CURRICULA', page: 'training', kind: 'module' },
]

function catalogText(value: unknown) {
  return value == null ? '' : String(value).trim()
}

function Icon({ id }: { id: string }) {
  return <span className="sidebar-module-icon" aria-hidden="true" dangerouslySetInnerHTML={{ __html: sidebarIcons[id] ?? overviewIcon }} />
}

function latestClose(candles: Candles) {
  const close = candles.records.at(-1)?.close
  return typeof close === 'number' && Number.isFinite(close) ? close : null
}

function tickersFromQuotes(quotes: Record<string, unknown> | undefined) {
  if (!quotes) return null
  const symbols: MarketTicker['symbol'][] = ['BTC', 'ETH', 'SOL']
  return symbols.map((symbol) => {
    const value = Number(quotes[symbol])
    return { symbol, close: Number.isFinite(value) && value > 0 ? value : null }
  })
}

function retainLastTickerPrices(current: MarketTicker[], incoming: MarketTicker[]) {
  const previous = new Map(current.map((ticker) => [ticker.symbol, ticker.close]))
  return incoming.map((ticker) => ({
    ...ticker,
    close: ticker.close ?? previous.get(ticker.symbol) ?? null,
  }))
}

function TerminalApp({ engineReady = true }: { engineReady?: boolean } = {}) {
  const initialUrlState = useMemo(() => parseTerminalUrlState(window.location.href), [])
  const routeStateRef = useRef<TerminalUrlState>(initialUrlState)
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null)
  const [warmupCandles, setWarmupCandles] = useState<Candles | null>(null)
  const [launchPhase, setLaunchPhase] = useState<LaunchPhase>('connecting')
  const [launchProgress, setLaunchProgress] = useState<StartupPreloadProgress | null>(null)
  const [bootError, setBootError] = useState<string | null>(null)
  const [showLaunch, setShowLaunch] = useState(engineReady && navigator.onLine)
  const [online, setOnline] = useState(() => navigator.onLine)
  const aboutDialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const updateNetwork = () => setOnline(navigator.onLine)
    window.addEventListener('online', updateNetwork)
    window.addEventListener('offline', updateNetwork)
    return () => {
      window.removeEventListener('online', updateNetwork)
      window.removeEventListener('offline', updateNetwork)
    }
  }, [])
  const [mode, setModeValue] = useState<DataMode>(initialUrlState.mode)
  const [page, setPage] = useState<Page>(initialUrlState.page)
  const [globalTicker, setGlobalTicker] = useState(initialUrlState.ticker)
  const [rawVenues, setRawVenues] = useState<string[]>([])
  const moduleUiScope = uiSessionKey(page, page === 'training' ? '' : mode, page === 'training' ? '' : globalTicker, rawVenues)
  const [terminalNow, setTerminalNow] = useState(() => new Date())
  const [timeZone] = useState(clientTimeZone)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    const stored = window.localStorage.getItem('optionmesh.sidebar-collapsed')
    return stored == null ? window.innerWidth < 1024 : stored === 'true'
  })
  const [sidebarTooltip, setSidebarTooltip] = useState<{ label: string; left: number; top: number } | null>(null)
  const [marketTickers, setMarketTickers] = useState<MarketTicker[]>([])
  const [searchQuery, setSearchQuery] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchActiveIndex, setSearchActiveIndex] = useState(0)
  const [searchCatalog, setSearchCatalog] = useState<InstrumentCatalog | null>(null)
  const [searchCatalogLoading, setSearchCatalogLoading] = useState(false)
  const [contractLookupTarget, setContractLookupTarget] = useState<{ query: string; underlying?: string; token: number } | null>(null)
  const [optionsChainSymbol, setOptionsChainSymbol] = useState(initialUrlState.ticker)
  const [gexInitialTicker, setGexInitialTicker] = useState(initialUrlState.ticker)
  const [trainingContext, setTrainingContext] = useState<{
    lessonId: string
    label: string
    returnState: TerminalUrlState
  } | null>(null)
  const searchComboboxId = useId()
  const searchListboxId = useId()
  const sidebarTooltipId = useId()
  const searchRef = useRef<HTMLInputElement>(null)
  const terminalSearchRef = useRef<HTMLDivElement>(null)
  const sidebarToggleRef = useRef<HTMLButtonElement>(null)
  const lastHealthRefreshRef = useRef(0)
  const lastWarmupCycleRef = useRef<string | null>(null)
  const idlePreloadsRef = useRef<PreloadHandle[]>([])
  const marketUpdates = useMarketUpdateStream(bootstrap?.session_id, Boolean(bootstrap))
  // Read seeds from the shared store instead of retaining another generation
  // in App state. Screens without chain consumers do not hold these tables.
  const needsChainSeed = page === 'gex' || page === 'overview' || (searchOpen && !searchCatalog)
  const warmup: PartialWarmup = {
    candles: warmupCandles ?? undefined,
    raw: needsChainSeed ? getResourceSnapshot<ChainSnapshot>(volatilityChainResource('RAW', bootstrap?.session_id ?? '', rawVenues, globalTicker).key).value ?? undefined : undefined,
    aggregate: needsChainSeed ? getResourceSnapshot<ChainSnapshot>(volatilityChainResource('AGGREGATED', bootstrap?.session_id ?? '', rawVenues, globalTicker).key).value ?? undefined : undefined,
  }

  const loadSearchCatalog = useCallback(() => {
    if (!bootstrap || searchCatalog || searchCatalogLoading) return
    setSearchCatalogLoading(true)
    void api.catalog(bootstrap.session_id)
      .then(setSearchCatalog)
      .catch(() => undefined)
      .finally(() => setSearchCatalogLoading(false))
  }, [bootstrap, searchCatalog, searchCatalogLoading])

  useEffect(() => {
    if (page === 'overview' || page === 'market-tide' || page === 'options-chain' || page === 'delta-flow' || page === 'periscope' || page === 'exposures' || page === 'volatility') loadSearchCatalog()
  }, [loadSearchCatalog, page])

  const refreshMarketTickers = useCallback(async (btcSeed?: Candles) => {
    const quotes = await Promise.allSettled([
      btcSeed && btcSeed.symbol === 'BTC' ? Promise.resolve(btcSeed) : api.candles('BTC', '1d', 50),
      api.candles('ETH', '1d', 50),
      api.candles('SOL', '1d', 50),
    ])
    const symbols: MarketTicker['symbol'][] = ['BTC', 'ETH', 'SOL']
    const next = quotes.map((result, index) => ({ symbol: symbols[index], close: result.status === 'fulfilled' ? latestClose(result.value) : null }))
    setMarketTickers((current) => retainLastTickerPrices(current, next))
  }, [])

  const refreshMarketQuotes = useCallback(async () => {
    const snapshot = await api.quotes()
    const next = tickersFromQuotes(snapshot.quotes)
    if (next) setMarketTickers((current) => retainLastTickerPrices(current, next))
  }, [])

  const toggleSidebar = useCallback(() => {
    setSidebarTooltip(null)
    setSidebarCollapsed((current) => {
      const next = !current
      window.localStorage.setItem('optionmesh.sidebar-collapsed', String(next))
      void setDesktopBackedLocalStorage('optionmesh.sidebar-collapsed', String(next))
      return next
    })
  }, [])

  const showSidebarTooltip = (label: string, button: HTMLButtonElement) => {
    if (!sidebarCollapsed) return
    const bounds = button.getBoundingClientRect()
    setSidebarTooltip({ label, left: bounds.right + 10, top: Math.max(20, Math.min(window.innerHeight - 20, bounds.top + bounds.height / 2)) })
  }

  const applyGlobalTicker = useCallback((value: string) => {
    const ticker = normalizeUrlTicker(value)
    setGlobalTicker(ticker)
    setOptionsChainSymbol(ticker)
    setGexInitialTicker(ticker)
  }, [])

  const applyUrlState = useCallback((value: Partial<TerminalUrlState>, historyMode?: 'push' | 'replace') => {
    const next = normalizeTerminalUrlState({ ...routeStateRef.current, ...value })
    const current = routeStateRef.current
    const changed = next.page !== current.page || next.mode !== current.mode || next.ticker !== current.ticker
    routeStateRef.current = next
    setPage(next.page)
    setModeValue(next.mode)
    applyGlobalTicker(next.ticker)
    if (historyMode && (changed || historyMode === 'replace')) writeTerminalUrlState(next, historyMode)
  }, [applyGlobalTicker])

  const setMode = useCallback((next: DataMode) => {
    applyUrlState({ mode: next }, 'push')
  }, [applyUrlState])

  const setRouteTicker = useCallback((next: string) => {
    applyUrlState({ ticker: next }, 'push')
  }, [applyUrlState])

  useEffect(() => {
    applyUrlState(parseTerminalUrlState(window.location.href), 'replace')
    const onPopState = () => applyUrlState(parseTerminalUrlState(window.location.href))
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [applyUrlState])

  const preloadPage = useCallback((target: Page) => {
    void preloadPageCode(target)
  }, [])

  const openPage = useCallback((target: Page) => {
    if (target === 'training') setTrainingContext(null)
    void preloadPageCode(target)
    applyUrlState({ page: target }, 'push')
  }, [applyUrlState])

  const openTrainingForCurrentPage = useCallback(() => {
    const lessonId = terminalTrainingLessons[page]
    if (!lessonId) return
    setTrainingContext({
      lessonId,
      label: moduleSearchItems.find((item) => item.page === page)?.label ?? 'le module',
      returnState: routeStateRef.current,
    })
    void preloadPageCode('training')
    applyUrlState({ page: 'training' }, 'push')
  }, [applyUrlState, page])

  const returnFromTraining = useCallback(() => {
    const target = trainingContext?.returnState
    setTrainingContext(null)
    if (target) applyUrlState(target, 'push')
  }, [applyUrlState, trainingContext])

  useEffect(() => {
    if (!bootstrap || showLaunch) return
    // The mounted consumer restores its exact descriptor; do not preload defaults over it.
    if (hasUiSettings(moduleUiScope)) return
    const handles = preloadPageData(page, { mode, sessionId: bootstrap.session_id, rawVenues, symbol: globalTicker }, 'visible')
    handles.forEach((handle) => void handle.promise.catch(() => undefined))
    return () => handles.forEach((handle) => handle.cancel())
  }, [bootstrap?.session_id, globalTicker, mode, moduleUiScope, page, rawVenues, showLaunch])

  const boot = useCallback(() => {
    setBootError(null)
    setWarmupCandles(null)
    setLaunchProgress(null)
    setShowLaunch(!isDesktopRuntime())
    setLaunchPhase('connecting')
    void (async () => {
      if (!engineReady) return
      if (routeStateRef.current.page === 'training') {
        setLaunchPhase('preparing')
        await preloadPageCode('training')
        setLaunchPhase('ready')
        window.setTimeout(() => setShowLaunch(false), 520)
        void api.bootstrap().then((bootData) => {
          setBootstrap(bootData)
          setRawVenues(bootData.market_venues)
          void api.health(bootData.session_id).then(setBootstrap).catch(() => undefined)
        }).catch(() => undefined)
        return
      }
      try {
        const bootData = await api.bootstrap()
        const startupTicker = routeStateRef.current.ticker
        setBootstrap(bootData)
        setRawVenues(bootData.market_venues)
        setLaunchPhase('synchronizing')
        // Each factual input paints independently. A slow inactive scope must
        // not hold navigation or the other modules behind the startup overlay.
        void Promise.allSettled([
          loadResource(volatilityChainResource('RAW', bootData.session_id, bootData.market_venues, startupTicker)),
          loadResource(volatilityChainResource('AGGREGATED', bootData.session_id, bootData.market_venues, startupTicker)),
          api.candles(startupTicker, '1d', 365).then((candles) => {
            if (routeStateRef.current.ticker === startupTicker) setWarmupCandles(candles)
            void refreshMarketTickers(candles)
          }),
        ])
        void api.health(bootData.session_id).then(setBootstrap).catch(() => undefined)
        setLaunchPhase('preparing')
        await preloadStartupModules(startupCodePreloadTasks(routeStateRef.current.page), {
          concurrency: 1,
          minDurationMs: 120,
          timeoutMs: 2_000,
          onProgress: setLaunchProgress,
        })
        setLaunchPhase('ready')
        window.setTimeout(() => setShowLaunch(false), 520)
      } catch (reason) {
        setBootError(reason instanceof Error ? reason.message : 'The local terminal could not synchronize its market context.')
        setLaunchPhase('error')
        if (isDesktopRuntime()) setShowLaunch(false)
      }
    })()
  }, [engineReady, refreshMarketTickers])

  useEffect(() => { boot() }, [boot])
  useEffect(() => {
    if (!bootstrap || showLaunch) return
    let cancelled = false
    let startupTimer: number | null = null
    let spacingTimer: number | null = null
    let idleCallback: number | null = null
    const idleCodeQueue = idlePreloadOrder(page)
    const performanceSensitive = page === 'live-flow' || page === 'periscope' || page === 'delta-flow'

    const clearSpacingTimer = () => {
      if (spacingTimer == null) return
      window.clearTimeout(spacingTimer)
      spacingTimer = null
    }
    const clearIdleCallback = () => {
      if (idleCallback == null) return
      if (typeof window.cancelIdleCallback === 'function') window.cancelIdleCallback(idleCallback)
      idleCallback = null
    }
    const scheduleNextCodePreload = (delayMs: number) => {
      if (cancelled || !idleCodeQueue.length) return
      clearSpacingTimer()
      spacingTimer = window.setTimeout(() => {
        spacingTimer = null
        if (cancelled) return
        const runNext = () => {
          idleCallback = null
          if (cancelled) return
          const target = idleCodeQueue.shift()
          if (!target) return
          void preloadPageCode(target).finally(() => scheduleNextCodePreload(650))
        }
        if (typeof window.requestIdleCallback === 'function') {
          clearIdleCallback()
          idleCallback = window.requestIdleCallback(runNext)
        } else {
          spacingTimer = window.setTimeout(() => {
            spacingTimer = null
            runNext()
          }, 120)
        }
      }, delayMs)
    }

    startupTimer = window.setTimeout(() => {
      if (performanceSensitive) return
      const catalogHandle = preloadResource(catalogResource(bootstrap.session_id), { priority: 'idle' })
      idlePreloadsRef.current = [catalogHandle]
      void catalogHandle.promise.catch(() => undefined)
      void catalogHandle.promise.then((value) => {
        if (!cancelled && value && typeof value === 'object' && 'instruments' in value) setSearchCatalog(value as InstrumentCatalog)
      }).catch(() => undefined)
      scheduleNextCodePreload(1_500)
    }, 3_000)
    return () => {
      cancelled = true
      if (startupTimer != null) window.clearTimeout(startupTimer)
      clearSpacingTimer()
      clearIdleCallback()
      idlePreloadsRef.current.forEach((handle) => handle.cancel())
      idlePreloadsRef.current = []
    }
  }, [bootstrap?.session_id, page, showLaunch])
  useEffect(() => { const timer = window.setInterval(() => setTerminalNow(new Date()), 1_000); return () => window.clearInterval(timer) }, [])
  useEffect(() => {
    const timer = window.setInterval(() => { void refreshMarketTickers() }, 30_000)
    return () => window.clearInterval(timer)
  }, [refreshMarketTickers])
  useEffect(() => {
    if (!bootstrap) return
    const sessionId = bootstrap.session_id
    const timer = window.setInterval(() => { void api.health(sessionId).then(setBootstrap).catch(() => undefined) }, 30_000)
    return () => window.clearInterval(timer)
  }, [bootstrap?.session_id])
  useEffect(() => {
    if (!bootstrap || !marketUpdates.lastMessage) return
    const snapshot = marketUpdates.lastMessage
    const quotedTickers = tickersFromQuotes(snapshot.quotes)
    if (quotedTickers) setMarketTickers((current) => retainLastTickerPrices(current, quotedTickers))
    const sessionId = bootstrap.session_id
    const now = Date.now()
    if (now - lastHealthRefreshRef.current >= 5_000) {
      lastHealthRefreshRef.current = now
      void api.health(sessionId).then(setBootstrap).catch(() => undefined)
    }
    if (snapshot.type !== 'market_snapshot' || snapshot.source !== 'collector' || !snapshot.last_cycle_at) return
    const cycle = String(snapshot.last_cycle_at)
    if (lastWarmupCycleRef.current == null) {
      lastWarmupCycleRef.current = cycle
      return
    }
    if (lastWarmupCycleRef.current === cycle) return
    lastWarmupCycleRef.current = cycle
    const activeTicker = routeStateRef.current.ticker
    const activePage = routeStateRef.current.page
    if (snapshotBackedPages.has(activePage)) {
      const descriptor = (activePage === 'volatility' ? volatilityDisplayResource : volatilityChainResource)(routeStateRef.current.mode, sessionId, rawVenues, activeTicker)
      void loadResource(descriptor, { force: true }).catch(() => undefined)
    }
    void Promise.allSettled([
      api.candles(activeTicker, '1d', 365),
    ]).then(([candles]) => {
      if (candles.status === 'fulfilled' && routeStateRef.current.ticker === activeTicker) setWarmupCandles(candles.value)
      if (candles.status === 'fulfilled') void refreshMarketQuotes().catch(() => refreshMarketTickers(candles.value))
    })
  }, [bootstrap?.session_id, marketUpdates.lastMessage, rawVenues, refreshMarketQuotes, refreshMarketTickers])
  useEffect(() => {
    const focusSearch = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); searchRef.current?.focus(); setSearchOpen(true); setSearchActiveIndex(0); loadSearchCatalog() }
    }
    window.addEventListener('keydown', focusSearch)
    return () => window.removeEventListener('keydown', focusSearch)
  }, [loadSearchCatalog])

  const normalizedSearch = searchQuery.trim().toLowerCase()
  const searchResults = useMemo<SearchResult[]>(() => {
    if (!normalizedSearch) return []
    const results: SearchResult[] = []
    const seen = new Set<string>()
    const add = (item: SearchResult) => {
      const key = `${item.kind}:${item.label.toUpperCase()}`
      if (!seen.has(key)) { seen.add(key); results.push(item) }
    }
    const instrumentRows = searchCatalog?.instruments ?? warmup?.raw?.records ?? []
    const underlyingCoverage = new Map<string, string[]>()
    Object.entries(searchCatalog?.coverage ?? {}).forEach(([symbol, venues]) => underlyingCoverage.set(symbol.toUpperCase(), venues))
    instrumentRows.forEach((row) => {
      const underlying = catalogText(row.underlying).toUpperCase()
      const exchange = catalogText(row.exchange).toLowerCase()
      if (underlying && !['USD', 'USDC', 'USDT'].includes(underlying)) {
        const venues = underlyingCoverage.get(underlying) ?? []
        if (exchange && !venues.includes(exchange)) venues.push(exchange)
        underlyingCoverage.set(underlying, venues)
      }
    })
    underlyingCoverage.forEach((venues, symbol) => {
      if (`${symbol} ${venues.join(' ')}`.toLowerCase().includes(normalizedSearch)) {
        const sourceList = [...new Set(venues.map((venue) => venueLabel(venue)))].sort().join(' · ')
        add({ label: symbol, detail: `UNDERLYING · ${venues.length} PUBLIC VENUE${venues.length === 1 ? '' : 'S'}${sourceList ? ` · ${sourceList}` : ''}`, page: 'contract-lookup', query: symbol, underlying: symbol, kind: 'underlying' })
      }
    })
    instrumentRows.some((row) => {
      const instrument = catalogText(row.instrument ?? row.instrument_name)
      const underlying = catalogText(row.underlying).toUpperCase()
      const exchange = catalogText(row.exchange).toUpperCase()
      const expiry = catalogText(row.expiry)
      if (instrument && `${instrument} ${underlying} ${exchange} ${expiry}`.toLowerCase().includes(normalizedSearch)) {
        add({ label: instrument, detail: `CONTRACT · ${exchange || 'PUBLIC'}${expiry ? ` · ${expiry}` : ''}`, page: 'contract-lookup', query: instrument, underlying, kind: 'contract' })
      }
      return results.length >= 12
    })
    moduleSearchItems.forEach((item) => {
      if (`${item.label} ${item.detail}`.toLowerCase().includes(normalizedSearch)) add(item)
    })
    return results.slice(0, 16)
  }, [normalizedSearch, searchCatalog, warmup])

  useEffect(() => {
    setSearchActiveIndex((index) => searchResults.length ? Math.min(Math.max(index, 0), searchResults.length - 1) : 0)
  }, [searchResults.length])

  useEffect(() => {
    const closeSearch = (event: PointerEvent) => {
      if (event.target instanceof Node && !terminalSearchRef.current?.contains(event.target)) setSearchOpen(false)
    }
    window.addEventListener('pointerdown', closeSearch)
    return () => window.removeEventListener('pointerdown', closeSearch)
  }, [])

  const selectSearchResult = (item: SearchResult) => {
    if (item.query) {
      setContractLookupTarget({ query: item.query, underlying: item.underlying, token: Date.now() })
      applyUrlState({ page: item.page, ticker: item.underlying ?? item.query }, 'push')
    } else {
      openPage(item.page)
    }
    setSearchOpen(false)
    setSearchQuery('')
    setSearchActiveIndex(0)
  }
  const activeSearchResult = searchOpen && normalizedSearch ? searchResults[searchActiveIndex] : undefined
  const activeSearchId = activeSearchResult ? `${searchListboxId}-option-${searchActiveIndex}` : undefined
  const backendFeedState = (bootstrap?.service_state ?? 'SYNCHRONIZING').toUpperCase()
  const transportFeedState = (bootstrap?.transport_state ?? '').toUpperCase()
  const realtimeFeedConnected = transportFeedState === 'CONNECTED' && marketUpdates.socketState === 'OPEN'
  const feedState = !online ? 'LIVE DATA UNAVAILABLE'
    : !engineReady || bootError ? 'LOCAL ENGINE UNAVAILABLE'
    : realtimeFeedConnected
    ? 'LIVE'
    : bootstrap && marketUpdates.socketState !== 'OPEN' && backendFeedState === 'LIVE'
      ? 'RECONNECTING'
      : backendFeedState
  const feedIsLive = feedState === 'LIVE'
  const snapshotBackedPages = new Set<Page>(['overview', 'gex', 'volatility', 'contract-lookup', 'market-tide', 'options-chain'])
  const headerChainDescriptor = useMemo(() => (page === 'volatility' ? volatilityDisplayResource : page === 'options-chain' ? optionChainQuotesResource : volatilityChainResource)(mode, bootstrap?.session_id ?? '', rawVenues, globalTicker), [page, mode, bootstrap?.session_id, rawVenues, globalTicker])
  const headerChain = useTerminalResource(headerChainDescriptor, { enabled: Boolean(bootstrap) && snapshotBackedPages.has(page) })
  const activeSnapshot = headerChain.value ?? warmup?.[mode === 'RAW' ? 'raw' : 'aggregate']
  const rawOnlyPages = new Set<Page>(['live-flow', 'flow-alerts', 'odte-flow'])
  const rawOnlyPage = rawOnlyPages.has(page)
  const snapshotContext = snapshotBackedPages.has(page) && activeSnapshot && normalizeUrlTicker(activeSnapshot.symbol, '') === globalTicker ? activeSnapshot : null
  const moduleManagedPages = new Set<Page>(['charting', 'volatility-index', 'live-flow', 'flow-alerts', 'interval-flow', 'odte-flow', 'options-screener', 'periscope', 'exposures', 'delta-flow', 'oi-explorer', 'training', 'gex'])
  const marketWidePages = new Set<Page>(['live-flow', 'flow-alerts', 'interval-flow', 'options-screener', 'oi-explorer'])
  const contextTicker = page === 'training' ? 'ACADEMY' : marketWidePages.has(page) ? 'ALL' : globalTicker
  const activeVenues = page === 'training' ? 'LOCAL STATIC CONTENT' : snapshotContext?.venues.length ? snapshotContext.venues.map((venue) => venueLabel(venue)).join(' + ') : moduleManagedPages.has(page) ? 'SOURCE IN MODULE' : 'NO MATCHING SNAPSHOT'
  const activeFreshness = page === 'training' ? 'CONTENT V1.0' : snapshotContext?.updated_at ? `UPDATED ${terminalTime(snapshotContext.updated_at)}` : moduleManagedPages.has(page) ? 'FRESHNESS IN MODULE' : 'SNAPSHOT UNAVAILABLE'
  const contextMode = (
    page === 'training' ? 'READ'
      : page === 'charting' ? 'PUBLIC SPOT'
      : rawOnlyPage ? 'RAW'
        : mode
  )
  const activeScope = snapshotContext?.scope ?? (
    page === 'training' ? '2 CURRICULA'
      : page === 'charting' ? 'PUBLIC SPOT OHLCV'
        : page === 'volatility-index' ? `${mode} PUBLIC OPTIONS STRIP`
          : page === 'options-screener' ? `${mode} PUBLIC OPTION CHAIN`
            : page === 'live-flow' || page === 'flow-alerts' || page === 'odte-flow' ? 'RAW PUBLIC OPTION PRINTS'
              : page === 'interval-flow' ? `${mode} PUBLIC OPTION PRINTS`
              : page === 'periscope' || page === 'exposures' ? `${mode} PUBLIC OI MODEL`
                : page === 'delta-flow' ? `${mode} PUBLIC DELTA FLOW`
                  : page === 'oi-explorer' ? `${mode} PUBLIC OI TABLE`
                    : activeSnapshot ? 'UPDATING' : 'WAITING FOR DATA'
  )
  const terminalModule = (() => {
    if (page === 'training') return <TrainingModule initialLessonId={trainingContext?.lessonId} onReturnToModule={trainingContext ? returnFromTraining : null} returnLabel={trainingContext?.label} />
    if (!bootstrap) {
      if (!online || bootError) return <main className="gex-pending" role="status"><p>{bootError ? 'Local market context unavailable.' : 'Live data unavailable. Waiting for the local market context.'}</p>{bootError && <button type="button" onClick={boot}>Retry</button>}</main>
      return moduleFallback
    }
    const sessionId = bootstrap.session_id
    switch (page) {
      case 'options-screener': return <OptionsScreenerModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} />
      case 'oi-explorer': return <OIExplorerModule mode={mode} snapshot={activeSnapshot} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} />
      case 'volatility': return <VolatilityModule mode={mode} snapshot={activeSnapshot} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'charting': return <ChartingToolModule sessionId={sessionId} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'volatility-index': return <VolatilityIndexModule sessionId={sessionId} mode={mode} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'live-flow': return <FlowModule sessionId={sessionId} rawVenues={rawVenues} />
      case 'flow-alerts': return <FlowAlertsModule sessionId={sessionId} rawVenues={rawVenues} />
      case 'interval-flow': return <IntervalFlowModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} onLiveFlow={() => openPage('live-flow')} />
      case 'odte-flow': return <ZeroDteFlowModule sessionId={sessionId} rawVenues={rawVenues} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} onLiveFlow={() => openPage('live-flow')} onIntervalFlow={() => openPage('interval-flow')} />
      case 'periscope': return <VenueExposureModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'exposures': return <ExposureTableModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'delta-flow': return <DeltaFlowModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'gex': return <GexModule sessionId={sessionId} mode={mode} seed={warmup ?? {}} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} initialTicker={gexInitialTicker} onTickerChange={setRouteTicker} />
    }
    if (!activeSnapshot) return unavailableDataset
    switch (page) {
      case 'overview': return warmup?.candles ? <OverviewModule mode={mode} snapshot={activeSnapshot} candles={warmup.candles} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} onOptionsChain={(symbol) => { applyUrlState({ page: 'options-chain', ticker: symbol }, 'push') }} onGex={(symbol) => { applyUrlState({ page: 'gex', ticker: symbol }, 'push') }} /> : unavailableDataset
      case 'contract-lookup': return <ContractLookupModule mode={mode} snapshot={activeSnapshot} catalog={searchCatalog} sessionId={sessionId} rawVenues={rawVenues} initialQuery={contractLookupTarget?.query} initialUnderlying={contractLookupTarget?.underlying ?? globalTicker} selectionToken={contractLookupTarget?.token} onSymbolChange={setRouteTicker} />
      case 'market-tide': return <MarketTideModule mode={mode} snapshot={activeSnapshot} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />
      case 'options-chain': return <OptionsChainModule mode={mode} snapshot={activeSnapshot} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} initialSymbol={optionsChainSymbol} catalog={searchCatalog} onSymbolChange={setRouteTicker} />
      default: return moduleFallback
    }
  })()

  const contextGroup = page === 'training' ? 'ACADEMY'
    : page === 'charting' || page === 'volatility-index' || page === 'volatility' ? 'TOOLS'
      : page === 'periscope' || page === 'exposures' || page === 'delta-flow' ? 'PERISCOPE'
        : page === 'live-flow' || page === 'options-screener' || page === 'flow-alerts' || page === 'interval-flow' || page === 'odte-flow' || page === 'oi-explorer' || page === 'contract-lookup' || page === 'market-tide' ? 'OPTIONS FLOW'
          : 'TICKERS'
  const contextPageName = page === 'training' ? 'ACADEMY'
    : page === 'overview' ? `${globalTicker} MARKET OVERVIEW`
    : moduleSearchItems.find((item) => item.page === page)?.label.toUpperCase() ?? 'OPTIONS CHAIN'

  return <div className="terminal-app">
    <div className="flux-field" />
    <aside className="viewport-compatibility-notice" role="status" aria-live="polite">
      <b>DESKTOP VIEW RECOMMENDED</b>
      <span>OptionMesh is designed for viewports at least 1024 px wide. Some tables and charts require horizontal scrolling on this screen.</span>
    </aside>
    <aside className={`sidebar${sidebarCollapsed ? ' is-collapsed' : ''}`}>
      <div className="brand">{sidebarCollapsed ? <span className="brand-emblem"><img src={optionMeshEmblem} alt="OptionMesh emblem" /></span> : <img className="brand-lockup" src={optionMeshWordmark} alt="OptionMesh" />}</div>
      <button ref={sidebarToggleRef} type="button" className="sidebar-toggle" onClick={toggleSidebar} aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}><svg viewBox="0 0 16 16" aria-hidden="true"><path d={sidebarCollapsed ? 'm6 3 5 5-5 5' : 'm10 3-5 5 5 5'} /></svg><span>{sidebarCollapsed ? 'Expand navigation' : 'Collapse navigation'}</span></button>
      <nav className="primary-nav" aria-label="Terminal navigation" onScroll={() => setSidebarTooltip(null)}>{nav.map(([group, items]) => <section key={group}><p>{group}</p>{items.map(([id, label]) => {
        const enabled = enabledPages.has(id)
        const current = id === page
        const activate = () => { setSidebarTooltip(null); if (enabled) openPage(id as Page) }
        return <button key={id} className={current ? 'is-active' : enabled ? 'is-ready' : 'is-disabled'} aria-current={current ? 'page' : undefined} aria-disabled={!enabled} aria-label={label} aria-describedby={sidebarCollapsed && sidebarTooltip?.label === label ? sidebarTooltipId : undefined} data-status={current ? 'CURRENT MODULE' : enabled ? 'READY' : 'REBUILDING'} onPointerEnter={(event) => { showSidebarTooltip(label, event.currentTarget); if (enabled) preloadPage(id as Page) }} onPointerLeave={() => setSidebarTooltip(null)} onFocus={(event) => { showSidebarTooltip(label, event.currentTarget); if (enabled) preloadPage(id as Page) }} onBlur={() => setSidebarTooltip(null)} onPointerUp={(event) => { if (event.isPrimary && event.button === 0) activate() }} onClick={(event) => { if (event.detail === 0) activate() }}><Icon id={id} /><span>{label}</span></button>
      })}</section>)}</nav>
      <DesktopUpdates />
      <button type="button" className="desktop-about-button" aria-label="About & License" title="About & License" onClick={() => aboutDialog.current?.showModal()}>ⓘ</button>
      <footer><b>DATA SOURCES</b><span>{bootstrap ? `${bootstrap.market_venues.length} PUBLIC VENUES` : 'LOADING'}</span><span>{bootError ? 'MARKET DATA UNAVAILABLE' : `LOCAL TIME · ${timeZone}`}</span></footer>
    </aside>
    {sidebarCollapsed && sidebarTooltip && createPortal(<span id={sidebarTooltipId} className="sidebar-floating-tooltip" role="tooltip" style={{ left: sidebarTooltip.left, top: sidebarTooltip.top }}>{sidebarTooltip.label}</span>, document.body)}
    <section className="terminal-shell">
      <header className="topbar">
        <div ref={terminalSearchRef} className="terminal-search"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="4.5"/><path d="m12 12 4 4"/></svg><input id={searchComboboxId} ref={searchRef} value={searchQuery} role="combobox" aria-autocomplete="list" aria-controls={searchListboxId} aria-expanded={searchOpen && Boolean(normalizedSearch)} aria-activedescendant={activeSearchId} autoComplete="off" spellCheck={false} onFocus={() => { setSearchOpen(true); setSearchActiveIndex(0); loadSearchCatalog() }} onChange={(event) => { setSearchQuery(event.target.value); setSearchOpen(true); setSearchActiveIndex(0); loadSearchCatalog() }} onKeyDown={(event) => {
          if (event.key === 'ArrowDown') { event.preventDefault(); setSearchOpen(true); setSearchActiveIndex((index) => searchResults.length ? Math.min(index + 1, searchResults.length - 1) : 0); return }
          if (event.key === 'ArrowUp') { event.preventDefault(); setSearchOpen(true); setSearchActiveIndex((index) => searchResults.length ? Math.max(index - 1, 0) : 0); return }
          if (event.key === 'Home') { event.preventDefault(); setSearchActiveIndex(0); return }
          if (event.key === 'End') { event.preventDefault(); setSearchActiveIndex(Math.max(0, searchResults.length - 1)); return }
          if (event.key === 'Enter') { event.preventDefault(); if (activeSearchResult) selectSearchResult(activeSearchResult); return }
          if (event.key === 'Escape') { event.preventDefault(); setSearchOpen(false); searchRef.current?.blur() }
        }} placeholder="Search underlying, contract or module" aria-label="Search underlying, contract or module" /><kbd>CTRL K</kbd>{searchOpen && normalizedSearch && <div id={searchListboxId} className="terminal-search-results" role="listbox" aria-label="Search results">{searchResults.length ? searchResults.map((item, index) => <button id={`${searchListboxId}-option-${index}`} type="button" role="option" tabIndex={-1} aria-selected={searchActiveIndex === index} className={searchActiveIndex === index ? 'is-active' : ''} key={`${item.kind}-${item.label}-${item.detail}`} onMouseDown={(event) => event.preventDefault()} onPointerMove={() => setSearchActiveIndex(index)} onFocus={() => setSearchActiveIndex(index)} onClick={() => selectSearchResult(item)}><b>{item.label}</b><span>{item.detail}</span></button>) : <p role="status">{searchCatalogLoading ? 'Loading assets and contracts…' : 'No matching underlying, contract or module'}</p>}</div>}</div>
        <div className="market-ticker-strip" aria-label="Live market prices">{(['BTC', 'ETH', 'SOL'] as const).map((symbol) => {
          const ticker = marketTickers.find((item) => item.symbol === symbol)
          const price = ticker?.close != null ? `$${new Intl.NumberFormat('en-US', { maximumFractionDigits: ticker.close >= 1_000 ? 0 : 2 }).format(ticker.close)}` : '—'
          return <span key={symbol} className={`market-ticker market-ticker-${symbol.toLowerCase()}`}><TickerLogo symbol={symbol} size={17} treatment="market" /><span>{symbol}</span><b>{price}</b></span>
        })}</div>
        <div className={`feed${feedIsLive ? ' is-live' : ''}`}><b>DATA FEED</b><span className="feed-state">{feedState}</span><i>·</i><span className="feed-clock">LOCAL · {timeZone} · {terminalTime(terminalNow)}</span></div>
      </header>
      <nav className="workspace-tabs" aria-label="Workspace">
        <button type="button" className={page === 'overview' ? 'current' : ''} onPointerEnter={() => preloadPage('overview')} onFocus={() => preloadPage('overview')} onClick={() => openPage('overview')}>OVERVIEW</button>
        <button type="button" className={page === 'live-flow' || page === 'options-screener' ? 'current' : ''} onPointerEnter={() => preloadPage('live-flow')} onFocus={() => preloadPage('live-flow')} onClick={() => openPage('live-flow')}>FLOW</button>
        <button type="button" className={page === 'options-chain' ? 'current' : ''} onPointerEnter={() => preloadPage('options-chain')} onFocus={() => preloadPage('options-chain')} onClick={() => openPage('options-chain')}>OPTION CHAIN</button>
        <button type="button" className={page === 'gex' ? 'current' : ''} onPointerEnter={() => preloadPage('gex')} onFocus={() => preloadPage('gex')} onClick={() => openPage('gex')}>GEX</button>
        <button type="button" className={page === 'periscope' || page === 'exposures' || page === 'delta-flow' ? 'current' : ''} onPointerEnter={() => preloadPage('periscope')} onFocus={() => preloadPage('periscope')} onClick={() => openPage('periscope')}>VENUES</button>
        <button type="button" className={page === 'volatility-index' || page === 'volatility' ? 'current' : ''} onPointerEnter={() => preloadPage('volatility')} onFocus={() => preloadPage('volatility')} onClick={() => openPage('volatility')}>VOLATILITY</button>
        {page !== 'training' && <div className="mode-switch" aria-label="Market data mode"><button className={rawOnlyPage || mode === 'RAW' ? 'is-current' : ''} onClick={() => setMode('RAW')} disabled={rawOnlyPage}>RAW</button>{!rawOnlyPage && <button className={mode === 'AGGREGATED' ? 'is-current' : ''} onClick={() => setMode('AGGREGATED')}>AGG</button>}</div>}
      </nav>
      <div className="context-row"><b>{contextTicker}</b><i>/</i><b>{contextGroup}</b><i>/</i><b>{contextPageName}</b><i>/</i><span>{contextMode} · {activeVenues}</span><i>/</i><em>{activeScope} · {activeFreshness}</em>{page !== 'training' && terminalTrainingLessons[page] && <button type="button" className="context-training-link" onClick={openTrainingForCurrentPage}>Understand this screen</button>}</div>
      <UiSessionBoundary key={moduleUiScope} scope={moduleUiScope}><ModuleErrorBoundary resetKey={`${page}:${mode}`} onRetry={() => { void preloadPageCode(page) }}><Suspense fallback={moduleFallback}>{terminalModule}</Suspense></ModuleErrorBoundary></UiSessionBoundary>
    </section>
    {showLaunch && <LaunchScreen phase={launchPhase} publicVenues={bootstrap?.market_venues.length} progress={launchProgress} error={bootError} onRetry={boot} />}
    <dialog ref={aboutDialog} className="desktop-about-dialog" aria-labelledby="desktop-about-title">
      <header className="desktop-about-header">
        <h2 id="desktop-about-title">OptionMesh license</h2>
        <p>{licenseIntro.join(' ')}</p>
        <form method="dialog">
          <button type="submit" autoFocus aria-label="Close">
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8m0-8-8 8" /></svg>
          </button>
        </form>
      </header>
      <div className="desktop-about-content" role="region" aria-label="License terms" tabIndex={0}>
        <dl>
          {licenseBlocks.map((block) => {
            const [heading, ...lines] = block.split(/\r?\n/)
            const label = heading.replace(/^\d+\.\s+/, '')
            return <div key={heading}><dt>{licenseSectionLabels.get(label) ?? label}</dt><dd>{lines.join(' ')}</dd></div>
          })}
        </dl>
      </div>
    </dialog>
  </div>
}

export function App() {
  if (!isDesktopRuntime()) return <TerminalApp />
  return <DesktopApp />
}

function DesktopApp() {
  const [preferencesReady, setPreferencesReady] = useState(false)
  const [preferencesError, setPreferencesError] = useState<string | null>(null)
  const onPreferencesReady = useCallback(() => setPreferencesReady(true), [])
  if (!preferencesReady) return <DesktopPreferenceGate onReady={onPreferencesReady} onError={setPreferencesError} error={preferencesError} />
  return <DesktopEngineGate />
}

function DesktopPreferenceGate({ onReady, onError, error }: { onReady: () => void; onError: (error: string | null) => void; error: string | null }) {
  useEffect(() => {
    let cancelled = false
    void synchronizeDesktopPreferences().then(() => {
      if (cancelled) return
      onError(null)
      onReady()
    }).catch((reason: unknown) => {
      if (cancelled) return
      onError(reason instanceof Error ? reason.message : 'Desktop preferences could not be prepared.')
    })
    return () => { cancelled = true }
  }, [onError, onReady])

  return <LaunchScreen phase={error ? 'error' : 'connecting'} error={error ?? 'PREPARING DESKTOP PREFERENCES'} onRetry={() => { onError(null); void synchronizeDesktopPreferences().then(onReady).catch((reason: unknown) => onError(reason instanceof Error ? reason.message : 'Desktop preferences could not be prepared.')) }} />
}

function DesktopEngineGate() {
  const [status, setStatus] = useState<DesktopEngineStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(() => {
    const bridge = desktopBridge()
    if (!bridge) {
      setError('OptionMesh desktop bridge is unavailable.')
      return
    }
    void bridge.engine.status().then((next) => {
      setStatus(next)
      setError(null)
    }).catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : 'The local engine status could not be read.')
    })
  }, [])

  const retry = useCallback(() => {
    const bridge = desktopBridge()
    if (!bridge) {
      setError('OptionMesh desktop bridge is unavailable.')
      return
    }
    void bridge.engine.retry().then((next) => {
      setStatus(next)
      setError(null)
    }).catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : 'The local engine could not be restarted.')
    })
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  useEffect(() => {
    if (status?.ready && !status.degraded) return undefined
    const timer = window.setInterval(refresh, 2_000)
    return () => window.clearInterval(timer)
  }, [refresh, status?.degraded, status?.ready])

  const failed = status?.state === 'FAILED' || status?.state === 'STOPPED' || status?.degraded || Boolean(error)
  return <>
    {status?.frontendBuild && status.frontendBuild.state !== 'CURRENT' && <div role="status" style={{ color: '#d9bf58', background: '#08090d', padding: '8px 16px', fontSize: 12 }}>
      FRONTEND BUILD {status.frontendBuild.state} · Rebuild explicitly to display current source changes.
    </div>}
    {failed && <div role="status" className="desktop-local-engine-status">
      {error ?? status?.lastError ?? 'Local engine unavailable.'} <button type="button" onClick={retry}>Retry local engine</button>
    </div>}
    <TerminalApp engineReady={Boolean(status?.ready && !status.degraded)} />
  </>
}
