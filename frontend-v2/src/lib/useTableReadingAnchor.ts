import { useLayoutEffect, useRef, type RefObject } from 'react'

type Anchor = { key: string; offset: number; top: number; left: number }

export function scrollViewport(element: HTMLElement) {
  let current: HTMLElement | null = element
  while (current) {
    if (/(auto|scroll)/.test(getComputedStyle(current).overflowY) && current.scrollHeight > current.clientHeight) return current
    current = current.parentElement
  }
  return (document.scrollingElement as HTMLElement | null) ?? document.documentElement
}

const viewportTop = (viewport: HTMLElement) => viewport === document.scrollingElement ? 0 : viewport.getBoundingClientRect().top

export function captureTableAnchor(element: HTMLElement, viewport: HTMLElement): Anchor | null {
  if (viewport.scrollTop <= 0) return null
  const top = viewportTop(viewport)
  const row = Array.from(element.querySelectorAll<HTMLElement>('tbody tr[data-ui-row-key]')).find((item) => item.getBoundingClientRect().bottom > top + (element.querySelector('thead')?.getBoundingClientRect().height ?? 0))
  return row ? { key: row.dataset.uiRowKey!, offset: row.getBoundingClientRect().top - top, top: viewport.scrollTop, left: viewport.scrollLeft } : null
}

export function restoreTableAnchor(element: HTMLElement, viewport: HTMLElement, anchor: Anchor) {
  const row = Array.from(element.querySelectorAll<HTMLElement>('tbody tr[data-ui-row-key]')).find((item) => item.dataset.uiRowKey === anchor.key)
  const delta = row ? row.getBoundingClientRect().top - viewportTop(viewport) - anchor.offset : 0
  viewport.scrollTop = Math.max(0, Math.min(viewport.scrollHeight - viewport.clientHeight, row ? viewport.scrollTop + delta : anchor.top))
  viewport.scrollLeft = anchor.left
}

export function useTableReadingAnchor(ref: RefObject<HTMLElement | null>, revision: unknown, selection: string) {
  const anchor = useRef<Anchor | null>(null), previousSelection = useRef(selection)
  useLayoutEffect(() => {
    const element = ref.current
    if (!element) return
    const viewport = scrollViewport(element)
    if (previousSelection.current !== selection) { anchor.current = null; previousSelection.current = selection }
    else if (anchor.current && element.querySelector('tbody tr[data-ui-row-key]')) restoreTableAnchor(element, viewport, anchor.current)
    const capture = () => { anchor.current = captureTableAnchor(element, viewport) }
    if (element.querySelector('tbody tr[data-ui-row-key]')) capture()
    const target = viewport === document.scrollingElement ? window : viewport
    target.addEventListener('scroll', capture, { passive: true })
    return () => target.removeEventListener('scroll', capture)
  }, [ref, revision, selection])
}
