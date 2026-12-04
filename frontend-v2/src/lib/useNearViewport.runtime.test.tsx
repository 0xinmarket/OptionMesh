// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test, vi } from 'vitest'
import { useNearViewport } from './useNearViewport'

afterEach(() => vi.unstubAllGlobals())

test('a deferred chart host is observed when mounted, not assumed visible while absent', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const observe = vi.fn(), disconnect = vi.fn()
  let notify: IntersectionObserverCallback | undefined
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback: IntersectionObserverCallback) { notify = callback }
    observe = observe
    disconnect = disconnect
  })
  const root = createRoot(document.createElement('div'))
  let near = false
  function View({ loaded }: { loaded: boolean }) {
    const visibility = useNearViewport<HTMLDivElement>()
    near = visibility.near
    return loaded ? <div ref={visibility.ref} /> : null
  }
  try {
    await act(() => root.render(<View loaded={false} />))
    expect(near).toBe(false)
    expect(observe).not.toHaveBeenCalled()
    await act(() => root.render(<View loaded />))
    expect(observe).toHaveBeenCalledOnce()
    await act(() => notify!([{ isIntersecting: false } as IntersectionObserverEntry], {} as IntersectionObserver))
    expect(near).toBe(false)
    await act(() => notify!([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver))
    expect(near).toBe(true)
    expect(disconnect).not.toHaveBeenCalled()
    await act(() => root.render(<View loaded />))
    expect(observe).toHaveBeenCalledOnce()
  } finally { await act(() => root.unmount()) }
  expect(disconnect).toHaveBeenCalledOnce()
})

test('platforms without IntersectionObserver retain the immediate fallback', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('IntersectionObserver', undefined)
  const root = createRoot(document.createElement('div'))
  let near = false
  function View() { const visibility = useNearViewport<HTMLDivElement>(); near = visibility.near; return <div ref={visibility.ref} /> }
  try {
    await act(() => root.render(<View />))
    expect(near).toBe(true)
  } finally { await act(() => root.unmount()) }
})
