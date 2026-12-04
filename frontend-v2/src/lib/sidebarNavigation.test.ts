import { expect, test } from 'vitest'
import appSource from '../App.tsx?raw'
import apiSource from './api.ts?raw'
import marketResourcesSource from './marketResources.ts?raw'
import { api } from './api'
import * as marketResources from './marketResources'

test('sidebar activates on the first primary pointer release and keeps keyboard clicks', () => {
  expect(appSource).toContain('onPointerUp={(event) => { if (event.isPrimary && event.button === 0) activate() }}')
  expect(appSource).toContain('onClick={(event) => { if (event.detail === 0) activate() }}')
  expect(appSource).not.toContain("onClick={() => { setSidebarTooltip(null); if (enabledPages.has(id)) openPage(id as Page) }}")
})

test('removed module has no import, render, transport, resource or source files', () => {
  for (const source of [appSource, apiSource, marketResourcesSource]) expect(source).not.toMatch(/vpin/i)
  expect(api).not.toHaveProperty('vpinRadar')
  expect(api).not.toHaveProperty('retryVpinBackfill')
  expect(marketResources).not.toHaveProperty('vpinRadarResource')
  const moduleFiles = Object.keys(import.meta.glob('../modules/*.{tsx,css}'))
  expect(moduleFiles).not.toContain('../modules/VpinRadarModule.tsx')
  expect(moduleFiles).not.toContain('../modules/vpin-radar.css')
})
