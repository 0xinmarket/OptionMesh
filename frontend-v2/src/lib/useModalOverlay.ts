import { useEffect, useRef, type RefObject } from 'react'

type OverlayOptions = {
  active: boolean
  rootRef: RefObject<HTMLElement | null>
  initialFocusRef?: RefObject<HTMLElement | null>
  onDismiss?: () => void
  restoreFocusTo?: HTMLElement | null
}

type HiddenSnapshot = {
  ariaHidden: string | null
  inert: boolean
}

const focusableSelector = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

const overlayStack: HTMLElement[] = []
const hiddenSnapshots = new Map<HTMLElement, HiddenSnapshot>()
let scrollLockCount = 0
let previousHtmlOverflow = ''
let previousBodyOverflow = ''
let previousBodyOverscroll = ''

function focusableElements(root: HTMLElement) {
  return Array.from(root.querySelectorAll<HTMLElement>(focusableSelector))
    .filter((element) => !element.hasAttribute('disabled') && element.getAttribute('aria-hidden') !== 'true' && element.getClientRects().length > 0)
}

function hideElement(element: HTMLElement) {
  if (!hiddenSnapshots.has(element)) {
    hiddenSnapshots.set(element, {
      ariaHidden: element.getAttribute('aria-hidden'),
      inert: element.inert,
    })
  }
  element.setAttribute('aria-hidden', 'true')
  element.inert = true
}

function restoreHiddenElements() {
  hiddenSnapshots.forEach((snapshot, element) => {
    if (snapshot.ariaHidden == null) element.removeAttribute('aria-hidden')
    else element.setAttribute('aria-hidden', snapshot.ariaHidden)
    element.inert = snapshot.inert
  })
  hiddenSnapshots.clear()
}

function applyBackgroundInert(topLayer: HTMLElement | undefined) {
  restoreHiddenElements()
  if (!topLayer) return
  let current: HTMLElement = topLayer
  let parent = current.parentElement
  while (parent) {
    Array.from(parent.children).forEach((child) => {
      if (child instanceof HTMLElement && child !== current && !child.contains(topLayer)) hideElement(child)
    })
    if (parent === document.body) break
    current = parent
    parent = parent.parentElement
  }
}

function lockScroll() {
  if (scrollLockCount === 0) {
    previousHtmlOverflow = document.documentElement.style.overflow
    previousBodyOverflow = document.body.style.overflow
    previousBodyOverscroll = document.body.style.overscrollBehavior
    document.documentElement.style.overflow = 'hidden'
    document.body.style.overflow = 'hidden'
    document.body.style.overscrollBehavior = 'none'
  }
  scrollLockCount += 1
}

function unlockScroll() {
  scrollLockCount = Math.max(0, scrollLockCount - 1)
  if (scrollLockCount > 0) return
  document.documentElement.style.overflow = previousHtmlOverflow
  document.body.style.overflow = previousBodyOverflow
  document.body.style.overscrollBehavior = previousBodyOverscroll
}

export function useModalOverlay({ active, rootRef, initialFocusRef, onDismiss, restoreFocusTo }: OverlayOptions) {
  const onDismissRef = useRef(onDismiss)
  const restoreFocusToRef = useRef(restoreFocusTo)
  onDismissRef.current = onDismiss
  restoreFocusToRef.current = restoreFocusTo

  useEffect(() => {
    if (!active) return undefined
    const root = rootRef.current
    if (!root) return undefined
    const previousActive = restoreFocusToRef.current ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)

    overlayStack.push(root)
    applyBackgroundInert(overlayStack.at(-1))
    lockScroll()
    window.setTimeout(() => {
      const target = initialFocusRef?.current ?? focusableElements(root)[0] ?? root
      if (!target.hasAttribute('tabindex') && target === root) target.tabIndex = -1
      target.focus()
    }, 0)

    const onKeyDown = (event: KeyboardEvent) => {
      if (overlayStack.at(-1) !== root) return
      if (event.key === 'Escape') {
        event.preventDefault()
        onDismissRef.current?.()
        return
      }
      if (event.key !== 'Tab') return
      const focusable = focusableElements(root)
      if (!focusable.length) {
        event.preventDefault()
        root.focus()
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      const activeElement = document.activeElement
      if (event.shiftKey && activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('keydown', onKeyDown, true)
      const index = overlayStack.lastIndexOf(root)
      if (index >= 0) overlayStack.splice(index, 1)
      applyBackgroundInert(overlayStack.at(-1))
      unlockScroll()
      if (previousActive?.isConnected) window.setTimeout(() => previousActive.focus(), 0)
    }
  }, [active, initialFocusRef, rootRef])
}
