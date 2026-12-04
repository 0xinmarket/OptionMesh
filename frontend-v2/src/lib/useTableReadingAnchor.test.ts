// @vitest-environment jsdom
import { expect, test, vi } from 'vitest'
import { captureTableAnchor, restoreTableAnchor, scrollViewport } from './useTableReadingAnchor'

test('uses page scrolling when table ancestors are not independently scrollable', () => {
  const wrapper = document.createElement('div'), table = document.createElement('div')
  wrapper.style.overflowY = 'auto'
  wrapper.append(table); document.body.append(wrapper)
  try {
    expect(scrollViewport(table)).toBe(document.scrollingElement ?? document.documentElement)
    Object.defineProperties(wrapper, { scrollHeight: { value: 1000 }, clientHeight: { value: 300 } })
    expect(scrollViewport(table)).toBe(wrapper)
  } finally { wrapper.remove() }
})

test('holds the exact row offset after inserts and bounds position if that row disappears', () => {
  const viewport = document.createElement('div'), table = document.createElement('div')
  table.innerHTML = '<table><thead><tr><th>CONTRACT</th></tr></thead><tbody><tr data-ui-row-key="real-contract"><td>real</td></tr></tbody></table>'
  const row = table.querySelector('tbody tr') as HTMLElement
  Object.defineProperties(viewport, { scrollHeight: { value: 1200, configurable: true }, clientHeight: { value: 400 } })
  vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({ top: 100 } as DOMRect)
  vi.spyOn(table.querySelector('thead')!, 'getBoundingClientRect').mockReturnValue({ height: 30 } as DOMRect)
  const rect = vi.spyOn(row, 'getBoundingClientRect').mockReturnValue({ top: 120, bottom: 150 } as DOMRect)
  viewport.scrollTop = 300; viewport.scrollLeft = 45
  const anchor = captureTableAnchor(table, viewport)!
  rect.mockReturnValue({ top: 186, bottom: 216 } as DOMRect)
  restoreTableAnchor(table, viewport, anchor)
  expect(viewport.scrollTop).toBe(366); expect(viewport.scrollLeft).toBe(45)
  row.remove(); Object.defineProperty(viewport, 'scrollHeight', { value: 500 })
  restoreTableAnchor(table, viewport, anchor)
  expect(viewport.scrollTop).toBe(100)
  viewport.scrollTop = 0
  expect(captureTableAnchor(table, viewport)).toBeNull()
})
