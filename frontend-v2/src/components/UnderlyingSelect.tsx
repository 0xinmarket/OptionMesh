import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { TickerLogo } from './TickerLogo'
import { normalizeUnderlying, underlyingsFromCatalog } from '../lib/underlyings'
import './underlying-select.css'
import './underlying-context-bar.css'

export { normalizeUnderlying, underlyingsFromCatalog }

export function UnderlyingSelect({ value, options, onChange, onPreview, label = 'UNDERLYING' }: { value: string; options: string[]; onChange: (value: string) => void; onPreview?: (value: string) => void; label?: string }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listboxId = useId()
  const searchId = useId()
  const visible = useMemo(() => {
    const normalized = normalizeUnderlying(query)
    return options.filter((item) => !normalized || item.includes(normalized))
  }, [options, query])

  const close = useCallback((restoreFocus = false) => {
    setOpen(false)
    setQuery('')
    setActiveIndex(0)
    if (restoreFocus) window.setTimeout(() => triggerRef.current?.focus(), 0)
  }, [])

  const openMenu = useCallback((nextIndex?: number) => {
    const selectedIndex = options.indexOf(value)
    setOpen(true)
    setQuery('')
    setActiveIndex(nextIndex ?? (selectedIndex >= 0 ? selectedIndex : 0))
  }, [options, value])

  const commit = useCallback((next: string) => {
    onChange(next)
    close(true)
  }, [close, onChange])

  useEffect(() => {
    if (!open) return
    window.setTimeout(() => inputRef.current?.focus(), 0)
  }, [open])

  useEffect(() => {
    setActiveIndex((index) => visible.length ? Math.min(Math.max(index, 0), visible.length - 1) : 0)
  }, [visible.length])

  useEffect(() => {
    if (!open || !visible[activeIndex]) return
    onPreview?.(visible[activeIndex])
  }, [activeIndex, onPreview, open, visible])

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', onPointerDown)
    return () => window.removeEventListener('pointerdown', onPointerDown)
  }, [close])

  const activeOptionId = open && visible[activeIndex] ? `${listboxId}-option-${visible[activeIndex]}` : undefined

  return <div ref={rootRef} className={`underlying-select ${open ? 'is-open' : ''}`}>
    <small>{label}</small>
    <button ref={triggerRef} type="button" className="underlying-select-trigger" aria-haspopup="listbox" aria-expanded={open} aria-controls={listboxId} onClick={() => { if (open) close(); else openMenu() }} onKeyDown={(event) => {
      if (event.key === 'ArrowDown') { event.preventDefault(); openMenu(Math.min((options.indexOf(value) >= 0 ? options.indexOf(value) : 0) + 1, Math.max(0, options.length - 1))); return }
      if (event.key === 'ArrowUp') { event.preventDefault(); openMenu(Math.max((options.indexOf(value) >= 0 ? options.indexOf(value) : 0) - 1, 0)); return }
      if (event.key === 'Home') { event.preventDefault(); openMenu(0); return }
      if (event.key === 'End') { event.preventDefault(); openMenu(Math.max(0, options.length - 1)); return }
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openMenu(); return }
      if (event.key === 'Escape') close()
    }}>
      <TickerLogo symbol={value} size={17} /><strong>{value}</strong><svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg>
    </button>
    {open && <div className="underlying-select-menu">
      <label><span>SEARCH</span><input id={searchId} ref={inputRef} role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={listboxId} aria-activedescendant={activeOptionId} autoComplete="off" spellCheck={false} value={query} onChange={(event) => { setQuery(event.target.value.toUpperCase()); setActiveIndex(0) }} onKeyDown={(event) => {
        if (event.key === 'ArrowDown') { event.preventDefault(); setActiveIndex((index) => visible.length ? Math.min(index + 1, visible.length - 1) : 0); return }
        if (event.key === 'ArrowUp') { event.preventDefault(); setActiveIndex((index) => visible.length ? Math.max(index - 1, 0) : 0); return }
        if (event.key === 'Home') { event.preventDefault(); setActiveIndex(0); return }
        if (event.key === 'End') { event.preventDefault(); setActiveIndex(Math.max(0, visible.length - 1)); return }
        if (event.key === 'Enter') { event.preventDefault(); if (visible[activeIndex]) commit(visible[activeIndex]); return }
        if (event.key === 'Escape') { event.preventDefault(); close(true) }
      }} /></label>
      <div id={listboxId} role="listbox" aria-label="Available underlyings">{visible.map((item, index) => <button id={`${listboxId}-option-${item}`} type="button" role="option" tabIndex={-1} aria-selected={item === value} className={`${item === value ? 'is-selected' : ''} ${activeIndex === index ? 'is-active' : ''}`.trim()} key={item} onPointerEnter={() => setActiveIndex(index)} onFocus={() => setActiveIndex(index)} onClick={() => commit(item)}><TickerLogo symbol={item} size={17} /><span className="underlying-select-symbol">{item}</span><em>{item === value ? 'ACTIVE' : 'OPEN'}</em></button>)}{!visible.length && <p>No matching underlying in the active source catalogue.</p>}</div>
      <footer>{options.length} UNDERLYINGS · SOURCE CATALOGUE</footer>
    </div>}
  </div>
}

export function UnderlyingContextBar({ value, options, onChange, onPreview, children, ariaLabel = 'Underlying context', className = '' }: { value: string; options: string[]; onChange: (value: string) => void; onPreview?: (value: string) => void; children?: ReactNode; ariaLabel?: string; className?: string }) {
  return <section className={`underlying-context-bar ${className}`.trim()} aria-label={ariaLabel}>
    <UnderlyingSelect value={value} options={options} onChange={onChange} onPreview={onPreview} label="TICKER" />
    {children}
  </section>
}
