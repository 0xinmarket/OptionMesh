import { expect, type Page, type Route, type WebSocketRoute } from '@playwright/test'
import {
  bootstrapFixture,
  candleFrame,
  candlesFixture,
  catalogFixture,
  chainFixture,
  e2eSessionId,
  fixtureUpdatedAt,
  liveFlowFixture,
  marketSnapshotFrame,
  quotesFixture,
  volatilityIndexFixture,
} from '../fixtures/market-fixtures'
import type { DataMode } from '../../src/lib/api'

type PageProblem = { type: 'console' | 'pageerror'; message: string }
type ApiCall = { method: string; path: string; search: string; sessionHeader?: string }
type SocketCall = { url: string; protocols: string[]; route: WebSocketRoute }
type UnexpectedSocket = { url: string }

export type TerminalHarness = {
  apiCalls: ApiCall[]
  unhandledApiRequests: string[]
  sessionViolations: string[]
  externalRequests: string[]
  mockedExternalRequests: string[]
  viteSockets: UnexpectedSocket[]
  marketSockets: SocketCall[]
  candleSockets: SocketCall[]
  unexpectedSockets: UnexpectedSocket[]
  problems: PageProblem[]
}

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({ status, json: body })
}

function modeParam(url: URL): DataMode {
  return url.searchParams.get('mode') === 'AGGREGATED' ? 'AGGREGATED' : 'RAW'
}

const publicEndpoints = new Set(['/api/v1/bootstrap', '/api/v1/quotes', '/api/v1/candles'])
const sessionEndpoints = new Set(['/api/v1/health', '/api/v1/catalog', '/api/v1/chain', '/api/v1/market-chain', '/api/v1/live-flow', '/api/v1/flow-alerts', '/api/v1/interval-flow', '/api/v1/odte-flow', '/api/v1/option-volume-history', '/api/v1/contract-print-history', '/api/v1/venue-exposure/profile', '/api/v1/venue-summary', '/api/v1/exposure-table', '/api/v1/delta-flow', '/api/v1/volatility-index'])

async function fulfillApi(route: Route, harness: TerminalHarness) {
  const request = route.request()
  const url = new URL(request.url())
  const method = request.method().toUpperCase()
  const sessionHeader = request.headers()['x-terminal-session']
  harness.apiCalls.push({ method, path: url.pathname, search: url.search, sessionHeader })
  if (method !== 'GET') {
    harness.unhandledApiRequests.push(`${method} ${url.pathname}${url.search}`)
    await json(route, { detail: `Unhandled E2E API method: ${method} ${url.pathname}` }, 405)
    return
  }
  if (sessionEndpoints.has(url.pathname) && sessionHeader !== e2eSessionId) {
    harness.sessionViolations.push(`${method} ${url.pathname}${url.search} used X-Terminal-Session=${sessionHeader ?? '<missing>'}`)
    await json(route, { detail: `Protected E2E API request missing the expected X-Terminal-Session header: ${url.pathname}` }, 401)
    return
  }
  if (!sessionEndpoints.has(url.pathname) && !publicEndpoints.has(url.pathname)) {
    harness.unhandledApiRequests.push(`${method} ${url.pathname}${url.search}`)
    await json(route, { detail: `Unhandled E2E API request: ${method} ${url.pathname}${url.search}` }, 599)
    return
  }

  if (url.pathname === '/api/v1/bootstrap' || url.pathname === '/api/v1/health') {
    await json(route, bootstrapFixture)
    return
  }
  if (url.pathname === '/api/v1/catalog') {
    await json(route, catalogFixture)
    return
  }
  if (url.pathname === '/api/v1/quotes') {
    await json(route, quotesFixture)
    return
  }
  if (url.pathname === '/api/v1/candles') {
    await json(route, candlesFixture(
      (url.searchParams.get('symbol') ?? 'BTC').toUpperCase(),
      url.searchParams.get('interval') ?? '1d',
    ))
    return
  }
  if (url.pathname === '/api/v1/chain') {
    await json(route, chainFixture((url.searchParams.get('symbol') ?? 'BTC').toUpperCase(), modeParam(url)))
    return
  }
  if (url.pathname === '/api/v1/market-chain') {
    await json(route, chainFixture('BTC', modeParam(url)))
    return
  }
  if (url.pathname === '/api/v1/live-flow') {
    await json(route, liveFlowFixture())
    return
  }
  if (url.pathname === '/api/v1/flow-alerts') {
    const observed = liveFlowFixture().trades[0]!
    await json(route, {
      symbol: 'ALL',
      scope: 'RAW PUBLIC OPTION ALERTS',
      venues: ['deribit', 'okx'],
      updated_at: fixtureUpdatedAt,
      diagnostics: { real_option_prints: 3 },
      alerts: [{
        ...observed,
        rule: 'RepeatedHits',
        count: 3,
        bid_volume: 49,
        ask_volume: 51,
        bid_premium_usd: 49_000,
        ask_premium_usd: 51_000,
        mark_iv: 58.4,
      }],
    })
    return
  }
  if (url.pathname === '/api/v1/interval-flow') {
    const observed = liveFlowFixture().trades[0]!
    await json(route, {
      symbol: 'ALL',
      scope: 'RAW PUBLIC FIVE-MINUTE OPTION FLOW',
      venues: ['deribit', 'okx'],
      updated_at: fixtureUpdatedAt,
      rows: Array.from({ length: 4 }, (_, index) => ({
        ...observed,
        bucket: new Date(Date.parse(fixtureUpdatedAt) - index * 300_000).toISOString(),
        volume: 8 + index * 3,
        net_premium_usd: 42_000 + index * 11_000,
        premium_usd: 84_000 + index * 13_000,
        ask_volume: 6 + index,
        bid_volume: 2 + index,
        avg_fill: 3_880 + index * 8,
      })),
    })
    return
  }
  if (url.pathname === '/api/v1/odte-flow') {
    const observed = liveFlowFixture().trades[0]!
    const trades = Array.from({ length: 8 }, (_, index) => ({
      ...observed,
      timestamp: new Date(Date.parse(fixtureUpdatedAt) - (7 - index) * 300_000).toISOString(),
      instrument: 'BTC-31AUG26-85200-' + (index % 2 ? 'C' : 'P'),
      expiry: '2026-08-31',
      dte: 0.2,
      strike: 85_200,
      option_type: index % 2 ? 'C' : 'P',
      side: index % 3 ? 'ASK' : 'BID',
      size: 2 + index,
      premium_usd: 18_000 + index * 2_500,
    }))
    await json(route, {
      symbol: 'BTC',
      scope: 'RAW PUBLIC ZERO-DTE OPTION FLOW',
      venues: ['deribit', 'okx'],
      updated_at: fixtureUpdatedAt,
      trades,
    })
    return
  }
  if (url.pathname === '/api/v1/option-volume-history') {
    const symbol = (url.searchParams.get('symbol') ?? 'BTC').toUpperCase()
    const intervalMinutes = Number(url.searchParams.get('interval_minutes') ?? '5')
    await json(route, {
      symbol,
      scope: 'RAW PUBLIC OPTION VOLUME HISTORY',
      venues: ['deribit', 'okx'],
      updated_at: bootstrapFixture.service_state === 'LIVE' ? '2026-08-31T12:00:00.000Z' : null,
      interval_minutes: Number.isFinite(intervalMinutes) ? intervalMinutes : 5,
      records: [
        { timestamp: '2026-08-31T11:50:00.000Z', call_volume: 8, put_volume: 5, net_premium: 84_000, prints: 2 },
        { timestamp: '2026-08-31T11:55:00.000Z', call_volume: 12, put_volume: 7, net_premium: 121_000, prints: 3 },
        { timestamp: '2026-08-31T12:00:00.000Z', call_volume: 18, put_volume: 9, net_premium: 175_950, prints: 4 },
      ],
    })
    return
  }
  if (url.pathname === '/api/v1/contract-print-history') {
    const symbol = (url.searchParams.get('symbol') ?? 'BTC').toUpperCase()
    await json(route, { ...liveFlowFixture(), symbol })
    return
  }
  if (url.pathname === '/api/v1/venue-summary') {
    const symbol = (url.searchParams.get('symbol') ?? 'BTC').toUpperCase()
    await json(route, {
      symbol,
      scope: 'RAW PUBLIC VENUE EXPOSURE SUMMARY',
      venues: ['deribit', 'okx'],
      state: 'LIVE',
      updated_at: bootstrapFixture.service_state === 'LIVE' ? '2026-08-31T12:00:00.000Z' : null,
      assumption: 'Deterministic E2E venue summary fixture.',
      rows: [
        { exchange: 'deribit', contracts: 32, gex: 2_350_000, dex: 1_240_000, vanna: -420_000, charm: 118_000, oi_notional_usd: 48_200_000, volume_notional_usd: 8_450_000 },
        { exchange: 'okx', contracts: 18, gex: -890_000, dex: 620_000, vanna: 210_000, charm: -64_000, oi_notional_usd: 21_600_000, volume_notional_usd: 3_120_000 },
      ],
    })
    return
  }
  if (url.pathname === '/api/v1/venue-exposure/profile') {
    const symbol = (url.searchParams.get('symbol') ?? 'BTC').toUpperCase()
    const greek = url.searchParams.get('greek') ?? 'gamma'
    const dteMax = Number(url.searchParams.get('dte_max') ?? '3650')
    const display = url.searchParams.get('display') === 'change' ? 'change' : 'absolute'
    const lookback = Number(url.searchParams.get('lookback_minutes') ?? '0')
    await json(route, {
      symbol,
      scope: 'RAW PUBLIC VENUE EXPOSURE PROFILE',
      venues: ['deribit', 'okx'],
      state: 'LIVE',
      sync_state: 'READY',
      freshness: 'LIVE',
      data_age_seconds: 10,
      updated_at: bootstrapFixture.service_state === 'LIVE' ? '2026-08-31T12:00:00.000Z' : null,
      meta: {
        exposure_coverage: {
          connected_venues: ['deribit', 'okx'], contributor_venues: ['deribit'],
          excluded_by_venue: { okx: 18 }, total_rows: 50, eligible_rows: 32,
          missing_oi: 18, missing_iv: 0, missing_spot: 0, missing_multiplier: 0,
        },
      },
      assumption: 'Deterministic E2E venue profile fixture.',
      greek,
      display,
      lookback_minutes: Number.isFinite(lookback) ? lookback : 0,
      compared_at: display === 'change' ? '2026-08-31T11:50:00.000Z' : null,
      expiry: null,
      available_expiries: ['2026-09-26', '2026-12-31'],
      dte_max: Number.isFinite(dteMax) ? dteMax : 3650,
      spot: symbol === 'ETH' ? 4_650 : symbol === 'SOL' ? 205 : 85_000,
      gamma_flip: symbol === 'ETH' ? 4_700 : symbol === 'SOL' ? 210 : 84_500,
      rows: [
        { strike: symbol === 'ETH' ? 4_400 : symbol === 'SOL' ? 190 : 80_000, expiry: '2026-09-26', value: -740_000, call: 260_000, put: -1_000_000, previous: -710_000, change: -30_000, contracts: 14, venues: 'deribit' },
        { strike: symbol === 'ETH' ? 4_650 : symbol === 'SOL' ? 205 : 85_000, expiry: '2026-09-26', value: 1_320_000, call: 1_540_000, put: -220_000, previous: 1_110_000, change: 210_000, contracts: 21, venues: 'deribit,okx' },
        { strike: symbol === 'ETH' ? 4_900 : symbol === 'SOL' ? 220 : 90_000, expiry: '2026-12-31', value: 890_000, call: 970_000, put: -80_000, previous: 930_000, change: -40_000, contracts: 15, venues: 'okx' },
      ],
      source_rows: [
        { exchange: 'deribit', contracts: 32, gex: 2_350_000, dex: 1_240_000, vanna: -420_000, charm: 118_000, oi_notional_usd: 48_200_000, volume_notional_usd: 8_450_000 },
        { exchange: 'okx', contracts: 18, gex: null, dex: null, vanna: null, charm: null, oi_notional_usd: null, volume_notional_usd: 3_120_000 },
      ],
      history: [
        { timestamp: '2026-08-31T11:50:00.000Z', value: 820_000, spot: symbol === 'ETH' ? 4_620 : symbol === 'SOL' ? 202 : 84_200 },
        { timestamp: '2026-08-31T11:55:00.000Z', value: 1_020_000, spot: symbol === 'ETH' ? 4_640 : symbol === 'SOL' ? 204 : 84_700 },
        { timestamp: '2026-08-31T12:00:00.000Z', value: 1_470_000, spot: symbol === 'ETH' ? 4_650 : symbol === 'SOL' ? 205 : 85_000 },
      ],
    })
    return
  }
  if (url.pathname === '/api/v1/exposure-table') {
    const symbol = (url.searchParams.get('symbol') ?? 'BTC').toUpperCase()
    const greek = url.searchParams.get('greek') ?? 'gamma'
    const strikes = [80_000, 85_000, 90_000]
    const expiries = ['2026-09-26', '2026-12-31']
    const cells = expiries.flatMap((expiry, expiryIndex) => strikes.map((strike, strikeIndex) => ({
      strike,
      expiry,
      dte: expiryIndex ? 122 : 26,
      value: (strikeIndex - 1) * 620_000 + expiryIndex * 180_000,
      call: 740_000 + strikeIndex * 120_000,
      put: -680_000 + expiryIndex * 90_000,
      contracts: 12 + strikeIndex + expiryIndex,
      venues: 'deribit,okx',
    })))
    await json(route, {
      symbol,
      scope: 'RAW PUBLIC EXPOSURE MATRIX',
      venues: ['deribit', 'okx'],
      state: 'LIVE',
      updated_at: fixtureUpdatedAt,
      assumption: 'Deterministic E2E public-OI exposure fixture.',
      greek,
      spot: 85_200,
      available_expiries: expiries,
      dte_min: 0,
      dte_max: 3650,
      minimum: -620_000,
      maximum: 800_000,
      coverage: { source_contracts: 50, usable_contracts: 48, strikes: 3, expiries: 2, expected_cells: 6, observed_cells: 6, missing_cells: 0, coverage_ratio: 1 },
      cells,
    })
    return
  }
  if (url.pathname === '/api/v1/delta-flow') {
    const rows = Array.from({ length: 8 }, (_, index) => {
      const bucket = new Date(Date.parse(fixtureUpdatedAt) - (7 - index) * 300_000).toISOString()
      return [
        { bucket, option_type: 'CALL', signed_delta_usd: 125_000 + index * 9_000, premium_usd: 42_000 + index * 2_000, spot_price: 85_000 + index * 25 },
        { bucket, option_type: 'PUT', signed_delta_usd: -86_000 - index * 6_000, premium_usd: 31_000 + index * 1_500, spot_price: 85_000 + index * 25 },
      ]
    }).flat()
    await json(route, {
      symbol: 'BTC',
      scope: 'RAW PUBLIC SIGNED DELTA FLOW',
      venues: ['deribit', 'okx'],
      state: 'LIVE',
      updated_at: fixtureUpdatedAt,
      interval_minutes: Number(url.searchParams.get('interval_minutes') ?? '5'),
      rows,
    })
    return
  }
  if (url.pathname === '/api/v1/volatility-index') {
    await json(route, volatilityIndexFixture((url.searchParams.get('symbol') ?? 'BTC').toUpperCase(), modeParam(url)))
    return
  }

  harness.unhandledApiRequests.push(`${method} ${url.pathname}${url.search}`)
  await json(route, { detail: `Unhandled E2E API request: ${method} ${url.pathname}${url.search}` }, 599)
}

function recordSocket(ws: WebSocketRoute, target: SocketCall[]) {
  const call = { url: ws.url(), protocols: ws.protocols(), route: ws }
  target.push(call)
  return call
}

export async function installTerminalNetwork(page: Page): Promise<TerminalHarness> {
  const harness: TerminalHarness = {
    apiCalls: [],
    unhandledApiRequests: [],
    sessionViolations: [],
    externalRequests: [],
    mockedExternalRequests: [],
    viteSockets: [],
    marketSockets: [],
    candleSockets: [],
    unexpectedSockets: [],
    problems: [],
  }

  page.on('console', (message) => {
    if (message.type() !== 'error') return
    harness.problems.push({ type: 'console', message: message.text() })
  })
  page.on('pageerror', (error) => {
    harness.problems.push({ type: 'pageerror', message: error.message })
  })
  page.on('websocket', (socket) => {
    const url = new URL(socket.url())
    if (
      url.hostname === '127.0.0.1' &&
      url.port === (process.env.OPTIONMESH_E2E_PORT ?? '5175') &&
      (url.pathname === '/api/v1/ws/market-updates' || url.pathname === '/api/v1/ws/candles')
    )
      return
    if (url.hostname === '127.0.0.1' && url.pathname === '/' && url.searchParams.has('token')) {
      harness.viteSockets.push({ url: socket.url() })
      return
    }
    harness.unexpectedSockets.push({ url: socket.url() })
  })

  await page.route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.hostname === '127.0.0.1' && url.port === (process.env.OPTIONMESH_E2E_PORT ?? '5175')) {
      if (url.pathname.startsWith('/api/')) {
        await fulfillApi(route, harness)
        return
      }
      await route.continue()
      return
    }
    if (
      url.hostname === 'cdn.simpleicons.org'
      || (url.hostname === 'cdn.jsdelivr.net' && url.pathname.startsWith('/npm/cryptocurrency-icons@0.18.1/svg/color/'))
      || (url.hostname === 's2.coinmarketcap.com' && url.pathname.startsWith('/static/img/coins/64x64/'))
    ) {
      harness.mockedExternalRequests.push(`${request.method()} ${request.url()}`)
      await route.fulfill({
        status: 200,
        contentType: url.pathname.endsWith('.png') ? 'image/png' : 'image/svg+xml',
        body: url.pathname.endsWith('.png')
          ? Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/6X7XioAAAAASUVORK5CYII=', 'base64')
          : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="8" fill="#627eea"/></svg>',
      })
      return
    }
    harness.externalRequests.push(`${request.method()} ${request.url()}`)
    await route.abort('blockedbyclient')
  })

  await page.routeWebSocket('/api/v1/ws/market-updates', (ws) => {
    const call = recordSocket(ws, harness.marketSockets)
    expect(call.url).not.toContain(e2eSessionId)
    expect(call.protocols).toEqual(['optionmesh.v1', `optionmesh.session.${e2eSessionId}`])
    ws.send(JSON.stringify(marketSnapshotFrame(harness.marketSockets.length)))
  })

  await page.routeWebSocket('/api/v1/ws/candles*', (ws) => {
    const call = recordSocket(ws, harness.candleSockets)
    expect(call.url).not.toContain(e2eSessionId)
    expect(call.protocols).toEqual(['optionmesh.v1', `optionmesh.session.${e2eSessionId}`])
    const url = new URL(call.url)
    ws.send(JSON.stringify(candleFrame(
      (url.searchParams.get('symbol') ?? 'BTC').toUpperCase(),
      url.searchParams.get('interval') ?? '1d',
    )))
  })

  return harness
}

export async function waitForTerminalReady(page: Page) {
  await expect(page.getByLabel('OptionMesh startup')).toBeHidden({ timeout: 12_000 })
  await expect(page.getByRole('navigation', { name: 'Terminal navigation' })).toBeVisible()
  await expect(page.locator('.terminal-shell')).toBeVisible()
}

export function expectCleanHarness(harness: TerminalHarness) {
  expect(harness.unhandledApiRequests, 'all /api requests must be backed by explicit E2E fixtures').toEqual([])
  expect(harness.sessionViolations, 'protected /api requests must carry the exact E2E terminal session header').toEqual([])
  expect(harness.externalRequests, 'the E2E browser must not call external HTTP resources').toEqual([])
  for (const socket of harness.viteSockets) {
    expect(socket.url, 'Vite HMR tokens must not contain the OptionMesh session id').not.toContain(e2eSessionId)
  }
  expect(harness.unexpectedSockets, 'the E2E browser must not open unexpected WebSockets').toEqual([])
  expect(harness.problems, 'no unexpected browser console errors or page errors').toEqual([])
}
