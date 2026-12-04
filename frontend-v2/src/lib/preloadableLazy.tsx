import { createElement, type ComponentType, type ReactElement } from 'react'

type LoadedModule<Props extends object> = { default: ComponentType<Props> }

export type PreloadableLazy<Props extends object> = Readonly<{
  Component: (props: Props) => ReactElement
  preload: () => Promise<LoadedModule<Props>>
}>

export function preloadableLazy<Props extends object>(load: () => Promise<LoadedModule<Props>>): PreloadableLazy<Props> {
  let promise: Promise<LoadedModule<Props>> | null = null
  let resolved: LoadedModule<Props> | null = null
  let rejected: unknown = null

  const preload = () => {
    if (resolved) return Promise.resolve(resolved)
    if (rejected) return Promise.reject(rejected)
    if (promise) return promise
    try {
      promise = load()
        .then((module) => {
          resolved = module
          return module
        })
        .catch((reason: unknown) => {
          rejected = reason
          promise = null
          throw reason
        })
    } catch (reason) {
      rejected = reason
      return Promise.reject(reason)
    }
    return promise
  }

  const Component = (props: Props) => {
    if (resolved) return createElement(resolved.default, props)
    if (rejected) throw rejected
    throw preload()
  }

  return { Component, preload }
}
