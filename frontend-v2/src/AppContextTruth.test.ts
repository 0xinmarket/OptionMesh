import { describe, expect, test } from 'vitest'
import appSource from './App.tsx?raw'

describe('global context bar truth', () => {
  test('keeps the self-loading Volatility module mounted while the header scope changes', () => {
    expect(appSource.indexOf("case 'volatility': return <VolatilityModule")).toBeLessThan(appSource.indexOf('if (!activeSnapshot) return unavailableDataset'))
  })
  test('warms the shared chain resources without retaining separate chains in App state', () => {
    expect(appSource).not.toContain('api.chain(')
    expect(appSource).not.toContain('setWarmup(')
    expect(appSource).toContain("loadResource(volatilityChainResource('RAW', bootData.session_id, bootData.market_venues, startupTicker))")
    expect(appSource).toContain("loadResource(volatilityChainResource('AGGREGATED', bootData.session_id, bootData.market_venues, startupTicker))")
    expect(appSource).toContain('getResourceSnapshot<ChainSnapshot>')
    expect(appSource).toContain('if (snapshotBackedPages.has(activePage))')
  })
  test('mounts the terminal and presents the narrow-screen compatibility notice accessibly', () => {
    expect(appSource).toContain('export function App()')
    expect(appSource).toContain('return <TerminalApp />')
    expect(appSource).toContain('return stored == null ? window.innerWidth < 1024 : stored === \'true\'')
    expect(appSource).toContain('className="viewport-compatibility-notice" role="status" aria-live="polite"')
  })

  test('does not borrow warmup snapshot scope when the global ticker differs', () => {
    expect(appSource).toContain("normalizeUrlTicker(activeSnapshot.symbol, '') === globalTicker")
    expect(appSource).toContain("const snapshotBackedPages = new Set<Page>(['overview', 'gex', 'volatility', 'contract-lookup', 'market-tide', 'options-chain'])")
    expect(appSource).toContain('FRESHNESS IN MODULE')
    expect(appSource).toContain('SOURCE IN MODULE')
    expect(appSource).toContain('SNAPSHOT UNAVAILABLE')
    expect(appSource).not.toContain('bootstrap?.market_venues.length ?? 0')
  })

  test('renders a factual mode label for pages that ignore the global mode', () => {
    expect(appSource).toContain('const contextMode = (')
    expect(appSource).toContain("page === 'charting' ? 'PUBLIC SPOT'")
    expect(appSource).toContain("const rawOnlyPages = new Set<Page>(['live-flow', 'flow-alerts', 'odte-flow'])")
    expect(appSource).toContain(": rawOnlyPage ? 'RAW'")
    expect(appSource).toContain("page === 'interval-flow' ? `${mode} PUBLIC OPTION PRINTS`")
    expect(appSource).toContain('<span>{contextMode} · {activeVenues}</span>')
    expect(appSource).not.toContain('<span>{mode} · {activeVenues}</span>')
  })

  test('renders ALL for market-wide pages and passes route ticker to ticker-selectable modules', () => {
    expect(appSource).toContain("const marketWidePages = new Set<Page>(['live-flow', 'flow-alerts', 'interval-flow', 'options-screener', 'oi-explorer'])")
    expect(appSource).toContain("const contextTicker = page === 'training' ? 'ACADEMY' : marketWidePages.has(page) ? 'ALL' : globalTicker")
    expect(appSource).toContain('<b>{contextTicker}</b>')
    expect(appSource).not.toContain('<b>{globalTicker}</b><i>/</i><b>{page ===')
    expect(appSource).toContain('<IntervalFlowModule mode={mode} sessionId={sessionId} rawVenues={rawVenues}')
    expect(appSource).toContain("{!rawOnlyPage && <button className={mode === 'AGGREGATED' ? 'is-current' : ''}")
    expect(appSource).toContain('<ZeroDteFlowModule sessionId={sessionId} rawVenues={rawVenues} initialSymbol={globalTicker} onSymbolChange={setRouteTicker}')
    expect(appSource).toContain('<VenueExposureModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />')
    expect(appSource).toContain('<ExposureTableModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />')
    expect(appSource).toContain('<DeltaFlowModule mode={mode} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />')
    expect(appSource).toContain('<VolatilityIndexModule sessionId={sessionId} mode={mode} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />')
    expect(appSource).toContain("page !== 'training' && <div className=\"mode-switch\"")
    expect(appSource).toContain('<VolatilityModule mode={mode} snapshot={activeSnapshot} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />')
    expect(appSource).toContain('<MarketTideModule mode={mode} snapshot={activeSnapshot} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues} catalog={searchCatalog} initialSymbol={globalTicker} onSymbolChange={setRouteTicker} />')
    expect(appSource).toContain('<OverviewModule mode={mode} snapshot={activeSnapshot} candles={warmup.candles} sessionId={sessionId} rawVenues={rawVenues} availableVenues={bootstrap.market_venues} onRawVenuesChange={setRawVenues}')
    expect(appSource).toContain('initialUnderlying={contractLookupTarget?.underlying ?? globalTicker}')
  })
})
