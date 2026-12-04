import { useEffect, useId, useRef, useState } from 'react'
import './terminal-select.css'

export function TerminalSelect<T extends string | number>({ label, ariaLabel = label, value, options, onChange, disabled = false, className = '' }: {
  label: string; ariaLabel?: string; value: T; options: Array<{ value: T; label: string }>; onChange: (value: T) => void; disabled?: boolean; className?: string
}) {
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)
  const root = useRef<HTMLDivElement>(null), trigger = useRef<HTMLButtonElement>(null)
  const buttons = useRef<Array<HTMLButtonElement | null>>([])
  const menuId = useId()
  const currentIndex = Math.max(0, options.findIndex((entry) => entry.value === value))
  const expanded = open && !disabled
  const close = (restoreFocus = false) => { setOpen(false); if (restoreFocus) trigger.current?.focus() }
  useEffect(() => {
    if (!expanded) return
    const frame = window.requestAnimationFrame(() => buttons.current[activeIndex]?.focus())
    const outside = (event: PointerEvent) => { if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false) }
    window.addEventListener('pointerdown', outside)
    return () => { window.cancelAnimationFrame(frame); window.removeEventListener('pointerdown', outside) }
  }, [activeIndex, expanded])
  return <div ref={root} className={`terminal-select ${className} ${expanded ? 'is-open' : ''}`} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) close() }} onKeyDown={(event) => {
    if (disabled || !options.length) return
    const index = expanded ? activeIndex : currentIndex
    const next = event.key === 'ArrowDown' ? (index + 1) % options.length : event.key === 'ArrowUp' ? (index + options.length - 1) % options.length : event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : null
    if (next != null) { event.preventDefault(); setActiveIndex(next); setOpen(true) }
    else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true) }
  }}>
    <span>{label}</span>
    <button ref={trigger} type="button" className="terminal-select-trigger" disabled={disabled || !options.length} aria-label={ariaLabel} aria-haspopup="listbox" aria-expanded={expanded} aria-controls={menuId} onClick={() => { setActiveIndex(currentIndex); setOpen(!expanded) }}>{options[currentIndex]?.label}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg></button>
    {expanded && <div id={menuId} role="listbox" aria-label={`${ariaLabel} options`} className="terminal-select-menu">{options.map((entry, index) => <button ref={(element) => { buttons.current[index] = element }} type="button" role="option" tabIndex={-1} aria-label={entry.label} aria-selected={index === currentIndex} className={index === currentIndex ? 'is-selected' : ''} key={entry.value} onPointerMove={() => setActiveIndex(index)} onFocus={() => setActiveIndex(index)} onClick={() => { onChange(entry.value); close(true) }}>{entry.label}</button>)}</div>}
  </div>
}
