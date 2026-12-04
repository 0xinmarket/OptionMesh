import { afterEach, describe, expect, test, vi } from 'vitest'

function installDesktopBridge(overrides?: {
  request?: ReturnType<typeof vi.fn>
  cancel?: ReturnType<typeof vi.fn>
}) {
  const request = overrides?.request ?? vi.fn(async () => ({ ok: true, status: 200, data: { instruments: [] } }))
  const cancel = overrides?.cancel ?? vi.fn(async () => ({ ok: true }))
  vi.stubGlobal('window', {
    location: { origin: 'app://optionmesh' },
    optionmesh: {
      api: { request, cancel },
      engine: { status: vi.fn(), retry: vi.fn() },
      ws: { open: vi.fn(), send: vi.fn(), close: vi.fn(), onEvent: vi.fn(() => () => undefined) },
    },
  })
  return { request, cancel }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

describe('adaptive API transport', () => {
  test('decodes JSON text after the desktop crossing without changing values', async () => {
    const payload = { records: [{ iv: null, volume: 0, label: 'échéance' }], generation: 'g1' }
    const { request } = installDesktopBridge({ request: vi.fn(async () => ({ ok: true, status: 200, jsonBody: JSON.stringify(payload) })) })
    const { api } = await import('./api')
    await expect(api.chain('BTC', 'RAW', 'session-1')).resolves.toEqual(payload)
    expect(request).toHaveBeenCalledWith(expect.objectContaining({ responseFormat: 'json-text' }))
  })

  test('preserves JSON error details and rejects corrupt JSON text', async () => {
    const { request } = installDesktopBridge({ request: vi.fn(async () => ({ ok: false, status: 503, jsonBody: '{"detail":"Retained market unavailable"}' })) })
    const { api } = await import('./api')
    await expect(api.catalog('session-1')).rejects.toThrow('Retained market unavailable')
    request.mockResolvedValueOnce({ ok: true, status: 200, jsonBody: '{broken' })
    await expect(api.catalog('session-1')).rejects.toBeInstanceOf(SyntaxError)
  })

  test('uses browser fetch when the desktop bridge is absent', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      symbol: 'BTC',
      interval: '1d',
      source: 'TEST',
      records: [],
    }), { status: 200, headers: { 'content-type': 'application/json' } })))
    const { api } = await import('./api')

    await api.candles('BTC', '1d', 10)

    expect(fetch).toHaveBeenCalledWith('/api/v1/candles?symbol=BTC&interval=1d&limit=10', expect.objectContaining({
      headers: expect.any(Headers),
    }))
  })

  test('routes desktop HTTP through the bridge without exposing desktop capability headers', async () => {
    const { request } = installDesktopBridge()
    const { api } = await import('./api')

    await api.chain('BTC', 'RAW', 'session-1', ['deribit', 'okx'])

    expect(request).toHaveBeenCalledWith(expect.objectContaining({
      method: 'GET',
      path: '/api/v1/chain',
      query: { symbol: 'BTC', mode: 'RAW', view: 'compact', include_surface_history: 'false', venues: ['deribit', 'okx'] },
      headers: { 'x-terminal-session': 'session-1' },
      timeoutMs: 120_000,
    }))
    expect(JSON.stringify(request.mock.calls[0]?.[0])).not.toContain('X-OptionMesh-Desktop-Secret')
  })

  test('maps AbortSignal to desktop request cancellation', async () => {
    const { request, cancel } = installDesktopBridge({
      request: vi.fn(() => new Promise(() => undefined)),
    })
    const { api } = await import('./api')
    const controller = new AbortController()

    const pending = api.catalog('session-2', controller.signal)
    await vi.waitFor(() => expect(request).toHaveBeenCalled())
    const requestId = request.mock.calls[0]?.[0].requestId as string
    controller.abort()

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(cancel).toHaveBeenCalledWith(requestId)
  })

  test('surfaces bridge errors as API failures', async () => {
    installDesktopBridge({
      request: vi.fn(async () => ({ ok: false, status: 503, data: { detail: 'Backend detail' }, error: 'Engine is starting' })),
    })
    const { api } = await import('./api')

    await expect(api.catalog('session-3')).rejects.toThrow('Backend detail')
  })
})
