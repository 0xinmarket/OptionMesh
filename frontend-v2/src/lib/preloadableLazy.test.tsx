import { createElement, isValidElement } from 'react'
import { describe, expect, test } from 'vitest'
import { preloadableLazy } from './preloadableLazy'

function Loaded({ label }: { label: string }) {
  return createElement('span', null, label)
}

function deferred<T>() {
  let resolve: (value: T) => void = () => undefined
  let reject: (reason: unknown) => void = () => undefined
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

describe('preloadable lazy module', () => {
  test('renders synchronously after preload resolves', async () => {
    const module = preloadableLazy(async () => ({ default: Loaded }))

    await module.preload()
    const element = module.Component({ label: 'Charting' })

    expect(isValidElement(element)).toBe(true)
    expect(element.type).toBe(Loaded)
    expect(element.props).toEqual({ label: 'Charting' })
  })

  test('suspends with the shared preload promise before the module resolves', async () => {
    const gate = deferred<{ default: typeof Loaded }>()
    const module = preloadableLazy(() => gate.promise)
    const preload = module.preload()

    let thrown: unknown = null
    try {
      module.Component({ label: 'Volatility' })
    } catch (reason) {
      thrown = reason
    }

    expect(thrown).toBe(preload)

    gate.resolve({ default: Loaded })
    await preload
    expect(module.Component({ label: 'Volatility' }).type).toBe(Loaded)
  })

  test('throws a resolved preload failure synchronously on later renders', async () => {
    const failure = new Error('chunk failed')
    const module = preloadableLazy(async () => { throw failure })

    await expect(module.preload()).rejects.toBe(failure)
    expect(() => module.Component({ label: 'GEX' })).toThrow(failure)
  })
})
