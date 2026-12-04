import { useEffect, useRef, useState } from 'react'

export function useNearViewport<T extends Element>(rootMargin = '360px') {
  const ref = useRef<T | null>(null)
  const observation = useRef<{ node: T; observer: IntersectionObserver } | null>(null)
  const [near, setNear] = useState(() => typeof IntersectionObserver === 'undefined')

  useEffect(() => () => { observation.current?.observer.disconnect(); observation.current = null }, [rootMargin])
  useEffect(() => {
    const node = ref.current
    if (observation.current?.node === node) return
    observation.current?.observer.disconnect()
    observation.current = null
    if (!node || near) return undefined
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setNear(true)
    }, { rootMargin })
    observer.observe(node)
    observation.current = { node, observer }
  }) // A data-dependent host can mount after the first commit.

  return { ref, near }
}
