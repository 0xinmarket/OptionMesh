// @vitest-environment jsdom

import { act } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { createRoot, type Root } from 'react-dom/client'
import { bundledTickerIconSymbols, normalizeTickerSymbol, tickerIconFor } from '../lib/tickerIcons'
import sourcesManifestRaw from '../assets/tickers/SOURCES.json?raw'
import adaSvg from '../assets/tickers/ada.svg?raw'
import avaxSvg from '../assets/tickers/avax.svg?raw'
import bnbSvg from '../assets/tickers/bnb.svg?raw'
import btcSvg from '../assets/tickers/btc.svg?raw'
import ccSvg from '../assets/tickers/cc.svg?raw'
import dogeSvg from '../assets/tickers/doge.svg?raw'
import ethSvg from '../assets/tickers/eth.svg?raw'
import hypeSvg from '../assets/tickers/hype.svg?raw'
import ltcSvg from '../assets/tickers/ltc.svg?raw'
import mntSvg from '../assets/tickers/mnt.svg?raw'
import solSvg from '../assets/tickers/sol.svg?raw'
import suiSvg from '../assets/tickers/sui.svg?raw'
import trxSvg from '../assets/tickers/trx.svg?raw'
import xautSvg from '../assets/tickers/xaut.svg?raw'
import xrpSvg from '../assets/tickers/xrp.svg?raw'
import zecSvg from '../assets/tickers/zec.svg?raw'
import tickerIconsSource from '../lib/tickerIcons.ts?raw'
import appSource from '../App.tsx?raw'
import chartingModuleSource from '../modules/TradingViewChartingModule.tsx?raw'
import chartingCssSource from '../modules/charting-tool.css?raw'
import contractDetailSource from '../modules/ContractDetail.tsx?raw'
import contractDetailCssSource from '../modules/contract-detail.css?raw'
import contractLookupModuleSource from '../modules/ContractLookupModule.tsx?raw'
import contractLookupCssSource from '../modules/contract-lookup.css?raw'
import flowAlertsModuleSource from '../modules/FlowAlertsModule.tsx?raw'
import flowAlertsCssSource from '../modules/flow-alerts.css?raw'
import flowModuleSource from '../modules/FlowModule.tsx?raw'
import flowModuleCssSource from '../modules/flow-module.css?raw'
import gexModuleSource from '../modules/GexModule.tsx?raw'
import gexModuleCssSource from '../modules/gex-module.css?raw'
import intervalFlowModuleSource from '../modules/IntervalFlowModule.tsx?raw'
import intervalFlowCssSource from '../modules/interval-flow.css?raw'
import oiExplorerModuleSource from '../modules/OIExplorerModule.tsx?raw'
import oiExplorerCssSource from '../modules/oi-explorer.css?raw'
import optionsScreenerModuleSource from '../modules/OptionsScreenerModule.tsx?raw'
import optionsScreenerCssSource from '../modules/options-screener.css?raw'
import overviewModuleSource from '../modules/OverviewModule.tsx?raw'
import overviewCssSource from '../modules/overview.css?raw'
import stockDetailSource from '../modules/StockDetail.tsx?raw'
import stockDetailCssSource from '../modules/stock-detail.css?raw'
import volatilityModuleSource from '../modules/VolatilityModule.tsx?raw'
import volatilityCssSource from '../modules/volatility.css?raw'
import zeroDteFlowModuleSource from '../modules/ZeroDteFlowModule.tsx?raw'
import zeroDteFlowCssSource from '../modules/zero-dte-flow.css?raw'
import stylesSource from '../styles.css?raw'
import tickerLogoSource from './TickerLogo.tsx?raw'
import { TickerLogo } from './TickerLogo'

let root: Root | null = null;
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const directOfficialSymbols = ['ADA', 'AVAX', 'BNB', 'BTC', 'CC', 'DOGE', 'ETH', 'HYPE', 'LTC', 'MNT', 'SOL', 'SUI', 'TRX', 'XAUT', 'XRP', 'ZEC'] as const
const sourceDirectoryDiscoveredSymbols = [...directOfficialSymbols, 'CL', 'XAG', 'XAU'] as const
const discoveredWithoutVerifiedLocalOfficialAsset = ['CL', 'XAG', 'XAU'] as const
const sourceTextBySymbol: Record<(typeof directOfficialSymbols)[number], string> = {
  ADA: adaSvg,
  AVAX: avaxSvg,
  BNB: bnbSvg,
  BTC: btcSvg,
  CC: ccSvg,
  DOGE: dogeSvg,
  ETH: ethSvg,
  HYPE: hypeSvg,
  LTC: ltcSvg,
  MNT: mntSvg,
  SOL: solSvg,
  SUI: suiSvg,
  TRX: trxSvg,
  XAUT: xautSvg,
  XRP: xrpSvg,
  ZEC: zecSvg,
}
const sourcesManifest = JSON.parse(sourcesManifestRaw) as {
  schema_version: number
  retrieved_at: string
  symbols: Record<string, { official_page: string; asset_url: string; mode: string; transformation: string; source_sha256?: string; final_sha256: string }>
}
const expectedManifestModes: Record<(typeof directOfficialSymbols)[number], string> = {
  ADA: 'icon-only-extraction',
  AVAX: 'verbatim',
  BNB: 'verbatim',
  BTC: 'icon-only-extraction',
  CC: 'icon-only-extraction',
  DOGE: 'icon-only-extraction-and-recolored',
  ETH: 'normalized-text',
  HYPE: 'icon-only-extraction-and-recolored',
  LTC: 'icon-only-extraction',
  MNT: 'icon-only-extraction',
  SOL: 'verbatim',
  SUI: 'icon-only-extraction',
  TRX: 'verbatim',
  XAUT: 'sanitized',
  XRP: 'sanitized',
  ZEC: 'icon-only-extraction-and-recolored',
}
const expectedSourceHashes: Record<(typeof directOfficialSymbols)[number], string> = {
  ADA: '0bf123fb0410180ea5f759bd31664fdb9939481e9ffb73279d192d1ae6a0058d',
  AVAX: '8843998a7b91875f3dc6027bd1383ccf97c3d1534d2f3e56d363706039146882',
  BNB: 'd7900a03d83ceae34baad83d470154ee1f88167ea466a0bbc822630b55c2ecbf',
  BTC: '785eb928cb63ebe7b8ab71d6930c277c3ad04fa6252ce667a939898bbb8882c6',
  CC: 'ed8540a4f61f5025eb0074766f84a0167b69c4281ae351c59f398a912be794d2',
  DOGE: '8ba3f3514987ad1642e3ac05bcaaf43dde06bb286cdb8cd1fcf2e1efe2651b44',
  ETH: '7320e64e211db747308cc3e546e5360d42f3790b7a14fba0504573790e17f124',
  HYPE: '2aa9a9cd8a3871231ce9241a9ca54bb678209bdc82bb23d0b00ca407123861fb',
  LTC: '9af8334893afd38d21e666f67097cfb156eec29a02bbea4d252970abfec26693',
  MNT: '5f62ec5b931d6845deb3e317c38e71a4e470f3ad3279ae0a0a5c864eb9d288b8',
  SOL: '3d3401109aa061dec40a8659f1847817a8e647f98de1e65e76e86a95bbe1f08a',
  SUI: 'd585f7eb21394c17ebfab1b240bf3f583ebb55185a2114ad823860c0d946b917',
  TRX: '8d48c2ffbd6255f5f027ee977609de5aa3c534db0a55ea03b6cd426700b86fe3',
  XAUT: 'd77122a3d04fee641ec5ce131d9ac390bdb0ee1247d002e75df7081aadd6c2d0',
  XRP: '36a51f79a166abff290e1472aa1ff5dcc8789b65775cfb8e7de32c698cc3eef8',
  ZEC: '6f6c9e5284da79f50bdb70c6c99071b2462e0dd8340315e79410641dffc339f8',
}
const expectedPathCounts: Record<(typeof directOfficialSymbols)[number], number> = {
  ADA: 30,
  AVAX: 3,
  BNB: 1,
  BTC: 1,
  CC: 204,
  DOGE: 1,
  ETH: 6,
  HYPE: 1,
  LTC: 1,
  MNT: 16,
  SOL: 1,
  SUI: 1,
  TRX: 1,
  XAUT: 2,
  XRP: 2,
  ZEC: 1,
}

async function sha256Hex(source: string) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(source))
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function visibleSvgMarkup(source: string) {
  return source
    .replace(/<defs[\s\S]*?<\/defs>/gi, '')
    .replace(/<clipPath\b[\s\S]*?<\/clipPath>/gi, '')
    .replace(/<mask\b[\s\S]*?<\/mask>/gi, '')
}

async function renderLogo(symbol: string, treatment?: 'coin' | 'market') {
  document.body.innerHTML = '<div id="root"></div>'
  const host = document.getElementById('root')
  if (!host) throw new Error('Missing test root')
  root = createRoot(host)
  await act(async () => {
    root?.render(<TickerLogo symbol={symbol} size={17} treatment={treatment} />)
  })
  return host
}

afterEach(async () => {
  await act(async () => {
    root?.unmount()
  })
  root = null
  document.body.innerHTML = ''
  delete window.optionmesh
})

describe('TickerLogo', () => {
  it('covers the direct official local asset set', () => {
    expect(bundledTickerIconSymbols).toEqual([...directOfficialSymbols].sort())
    for (const symbol of directOfficialSymbols) {
      expect(tickerIconFor(symbol)?.symbol).toBe(symbol)
    }
  })

  it('documents source-directory discovery coverage without inventing unverified official marks', () => {
    expect(sourceDirectoryDiscoveredSymbols).toEqual([
      'ADA', 'AVAX', 'BNB', 'BTC', 'CC', 'DOGE', 'ETH', 'HYPE', 'LTC', 'MNT', 'SOL', 'SUI', 'TRX', 'XAUT', 'XRP', 'ZEC', 'CL', 'XAG', 'XAU',
    ])
    for (const symbol of directOfficialSymbols) {
      expect(tickerIconFor(symbol)?.symbol).toBe(symbol)
      expect(sourcesManifest.symbols[symbol]).toBeTruthy()
    }
    for (const symbol of discoveredWithoutVerifiedLocalOfficialAsset) {
      expect(tickerIconFor(symbol)).toBeNull()
      expect(sourcesManifest.symbols[symbol]).toBeUndefined()
    }
  })

  it.each(bundledTickerIconSymbols)('uses a bundled local icon for %s in desktop mode', async (symbol) => {
    window.optionmesh = {} as typeof window.optionmesh

    const host = await renderLogo(symbol)

    const image = host.querySelector<HTMLImageElement>('.asset-logo img')
    expect(image?.getAttribute('src')).toMatch(/\.svg|data:image\/svg\+xml/)
    expect(image?.getAttribute('src')).not.toMatch(/^https?:\/\//)
    expect(host.querySelector('.asset-logo')?.textContent?.trim()).toBe('')
  })

  it.each(bundledTickerIconSymbols)('uses a bundled local icon for %s in browser mode', async (symbol) => {
    const host = await renderLogo(symbol)

    const image = host.querySelector<HTMLImageElement>('.asset-logo img')
    expect(image?.getAttribute('src')).toMatch(/\.svg|data:image\/svg\+xml/)
    expect(image?.getAttribute('src')).not.toMatch(/^https?:\/\//)
  })

  it.each(bundledTickerIconSymbols)('keeps official %s artwork transparent and unmasked by default', async (symbol) => {
    const host = await renderLogo(symbol)
    const shell = host.querySelector<HTMLElement>('.asset-logo')

    expect(shell?.classList.contains('asset-logo-market')).toBe(true)
    expect(shell?.style.background).toBe('transparent')
  })

  it.each([
    ['XBT', 'BTC'],
    ['WBTC', 'BTC'],
    ['WETH', 'ETH'],
  ])('keeps existing alias %s mapped to %s', (input, expected) => {
    expect(normalizeTickerSymbol(input)).toBe(expected)
    expect(tickerIconFor(input)?.symbol).toBe(expected)
  })

  it('keeps a sober local fallback for unknown symbols', async () => {
    const host = await renderLogo('UNKNOWN')
    const shell = host.querySelector<HTMLElement>('.asset-logo')

    expect(host.querySelector<HTMLImageElement>('.asset-logo img')).toBeNull()
    expect(shell?.textContent?.trim()).toBe('UN')
    expect(shell?.classList.contains('asset-logo-market')).toBe(true)
    expect(shell?.style.background).toBe('transparent')
  })

  it.each(discoveredWithoutVerifiedLocalOfficialAsset)('keeps discovered %s without verified artwork on the transparent fallback path', async (symbol) => {
    const host = await renderLogo(symbol)
    const shell = host.querySelector<HTMLElement>('.asset-logo')

    expect(tickerIconFor(symbol)).toBeNull()
    expect(host.querySelector<HTMLImageElement>('.asset-logo img')).toBeNull()
    expect(shell?.textContent?.trim()).toBe(symbol.slice(0, 2))
    expect(shell?.classList.contains('asset-logo-market')).toBe(true)
    expect(shell?.style.background).toBe('transparent')
  })

  it('uses the shared cutout ticker treatment in StockDetail without adding a local badge', () => {
    expect(stockDetailSource).toContain('<TickerLogo symbol={ticker} size={22} treatment="market" />')
    expect(stockDetailSource).not.toContain('className="asset-logo"')
    expect(stockDetailSource).not.toContain('border-radius:50%')
    expect(stylesSource + chartingCssSource + flowModuleCssSource + intervalFlowCssSource + oiExplorerCssSource + stockDetailCssSource).not.toMatch(/stock-detail-head h1 \.asset-logo/)
  })

  it('does not leave remote ticker icon URLs in the runtime icon consumers or CSS', () => {
    const combined = [
      tickerLogoSource,
      tickerIconsSource,
      appSource,
      chartingModuleSource,
      chartingCssSource,
      contractDetailSource,
      contractDetailCssSource,
      contractLookupModuleSource,
      contractLookupCssSource,
      flowAlertsModuleSource,
      flowAlertsCssSource,
      flowModuleSource,
      flowModuleCssSource,
      gexModuleSource,
      gexModuleCssSource,
      intervalFlowModuleSource,
      intervalFlowCssSource,
      oiExplorerModuleSource,
      oiExplorerCssSource,
      optionsScreenerModuleSource,
      optionsScreenerCssSource,
      overviewModuleSource,
      overviewCssSource,
      stockDetailSource,
      stockDetailCssSource,
      volatilityModuleSource,
      volatilityCssSource,
      zeroDteFlowModuleSource,
      zeroDteFlowCssSource,
      stylesSource,
    ].join('\n')

    expect(combined).not.toMatch(/CoinMarketCap|s2\.coinmarketcap\.com|cdn\.jsdelivr\.net|cdn\.simpleicons\.org|cryptocurrency-icons|simpleicons/i)
  })

  it('routes active ticker surfaces through TickerLogo while keeping commodities distinct', () => {
    expect(appSource).toContain('<TickerLogo symbol={symbol}')
    expect(chartingModuleSource).toContain("import { TickerLogo } from '../components/TickerLogo'")
    expect(chartingModuleSource).toContain('<TickerLogo symbol={code}')
    expect(chartingModuleSource).not.toContain('tickerIconFor')
    expect(contractDetailSource).toContain('<TickerLogo symbol={ticker} treatment="market"')
    expect(contractLookupModuleSource).toContain('<TickerLogo symbol={selectedSymbol}')
    expect(flowAlertsModuleSource).toContain('<TickerLogo symbol={ticker}')
    expect(oiExplorerModuleSource).toContain('<TickerLogo symbol={symbol}')
    expect(optionsScreenerModuleSource).toContain('<TickerLogo symbol={ticker}')
    expect(overviewModuleSource).toContain('<TickerLogo symbol={symbol}')
    expect(volatilityModuleSource).toContain('<UnderlyingSelect')
    expect(zeroDteFlowModuleSource).toContain('<UnderlyingSelect')
    expect(flowModuleSource).toContain('<TickerLogo symbol={symbol}')
    expect(intervalFlowModuleSource).toContain('<TickerLogo symbol={symbol}')
    expect(gexModuleSource).toContain('<TickerLogo symbol={ticker}')
    expect(gexModuleSource).toContain('<TickerLogo symbol={item}')
    expect(chartingModuleSource).toContain("['CL', 'XAG', 'XAU']")
    expect(chartingModuleSource).not.toContain("['CC', 'CL', 'XAG', 'XAU']")
  })

  it('keeps CC mapped as Canton Coin in charting instead of the legacy cocoa mark', () => {
    expect(chartingModuleSource).toContain("CC: 'Canton Coin'")
    expect(chartingModuleSource).not.toContain("CC: 'Cocoa'")
    expect(chartingModuleSource).not.toContain("['CC', 'CL', 'XAG', 'XAU']")
  })

  it('does not define a circular badge treatment for shared ticker logos', () => {
    const runtimeCss = [
      stylesSource,
      chartingCssSource,
      contractDetailCssSource,
      contractLookupCssSource,
      flowAlertsCssSource,
      flowModuleCssSource,
      gexModuleCssSource,
      intervalFlowCssSource,
      oiExplorerCssSource,
      optionsScreenerCssSource,
      overviewCssSource,
      stockDetailCssSource,
      volatilityCssSource,
      zeroDteFlowCssSource,
    ].join('\n')
    const localRuntimeCss = [
      chartingCssSource,
      contractDetailCssSource,
      contractLookupCssSource,
      flowAlertsCssSource,
      flowModuleCssSource,
      gexModuleCssSource,
      intervalFlowCssSource,
      oiExplorerCssSource,
      optionsScreenerCssSource,
      overviewCssSource,
      stockDetailCssSource,
      volatilityCssSource,
      zeroDteFlowCssSource,
    ].join('\n')

    expect(tickerLogoSource).not.toMatch(/style\.background/)
    expect(contractDetailSource).not.toContain('className="asset-logo"')
    expect(contractDetailCssSource).not.toMatch(/\.contract-detail[^{}]*\.asset-logo|\.asset-logo[^{]*\{[^}]*(?:background|box-shadow|border-radius)/)
    expect(runtimeCss).not.toMatch(/\.asset-logo[^{]*\{[^}]*border-radius:\s*50%/)
    expect(runtimeCss).not.toMatch(/\.asset-logo\s+img\s*\{[^}]*object-fit:\s*cover/)
    expect(localRuntimeCss).not.toMatch(/\.asset-logo[^{]*\{[^}]*(?:background(?!\s*:\s*transparent)|box-shadow|border-radius(?!\s*:\s*0)|border\s*:)/)
    expect(runtimeCss).not.toMatch(/\.tv-coin\.is-missing|\.flow-asset-mark|\.interval-token|\.gex-btc|\.ticker-logo/)
    expect(oiExplorerCssSource).not.toMatch(/\.oi-asset\s+i\b/)
  })

  it('keeps the source manifest aligned with bundled SVG hashes', async () => {
    expect(sourcesManifest.schema_version).toBe(1)
    expect(sourcesManifest.retrieved_at).toBe('2026-09-11')
    expect(Object.keys(sourcesManifest.symbols).sort()).toEqual([...directOfficialSymbols].sort())

    for (const symbol of directOfficialSymbols) {
      const entry = sourcesManifest.symbols[symbol]
      expect(entry.official_page).toMatch(/^https:\/\//)
      expect(entry.asset_url).toMatch(/^https:\/\//)
      expect(entry.mode).toBe(expectedManifestModes[symbol])
      expect(entry.transformation.trim().length).toBeGreaterThan(0)
      expect(entry.source_sha256).toBe(expectedSourceHashes[symbol])
      await expect(sha256Hex(sourceTextBySymbol[symbol])).resolves.toBe(entry.final_sha256)
    }

    expect(sourcesManifest.symbols.XAUT.official_page).toContain('gold.tether.to')
    expect(sourcesManifest.symbols.XAUT.asset_url).toContain('gold.tether.to')
    expect(sourcesManifest.symbols.XAUT.asset_url).not.toMatch(/usdt|tether\.to\/images/i)
  })

  it('keeps bundled SVGs passive and icon-only', () => {
    for (const symbol of directOfficialSymbols) {
      const source = sourceTextBySymbol[symbol]
      expect(source).not.toMatch(/<script|<image|<foreignObject|<text|<use\b|\son[a-z]+\s*=|\b(?:href|xlink:href)\s*=|xlink/i)
      expect(source).not.toMatch(/<(?:circle|ellipse)\b/i)
      expect(source.match(/<path\b/g)?.length ?? 0).toBe(expectedPathCounts[symbol])
    }

    expect(adaSvg).not.toContain('path30')
    expect(hypeSvg).not.toMatch(/21\.8777|Hyperliquid/i)
    expect(suiSvg).not.toMatch(/55\.1577|41\.9441|63\.0699|62\.5651/)
  })

  it('keeps verified official SVGs free of visible badge or contour geometry', () => {
    for (const symbol of directOfficialSymbols) {
      const visible = visibleSvgMarkup(sourceTextBySymbol[symbol])
      expect(visible).not.toMatch(/<(?:circle|ellipse|rect)\b/i)
      expect(visible).not.toMatch(/stroke=(?!["']none["'])[^\s>]+/i)
    }
  })
})
