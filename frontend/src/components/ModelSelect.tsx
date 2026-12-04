import { useEffect, useRef, useState } from 'react'

export interface ModelOption {
  id: string
  name: string
  /** Pale notes after the name ("free", "sees pictures"), shown only in the open list. */
  tags: string[]
}

/**
 * A model list that keeps the notes apart from the name (owner's notes 03.12, item 133): in
 * the open list the name is bright and the notes pale grey, the closed field shows the name
 * alone. A native select cannot style part of an option, hence a small listbox of our own.
 */
export function ModelSelect({
  value,
  options,
  placeholder,
  disabled,
  onChange,
}: {
  value: string
  options: ModelOption[]
  placeholder: string
  disabled?: boolean
  onChange: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const chosen = options.find((o) => o.id === value)

  useEffect(() => {
    if (!open) return
    const away = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false)
    }
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', key)
    list.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' })
    return () => {
      document.removeEventListener('pointerdown', away)
      document.removeEventListener('keydown', key)
    }
  }, [open])

  const pick = (id: string) => {
    setOpen(false)
    if (id !== value) onChange(id)
  }

  return (
    <div className="model-select" ref={box}>
      <button
        type="button"
        className="input model-select-field"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className={chosen || value ? '' : 'muted'}>{chosen ? chosen.name : value || placeholder}</span>
      </button>
      {open && (
        <ul className="model-select-list" role="listbox" ref={list}>
          <li role="option" aria-selected={!value} className={!value ? 'active' : ''} onClick={() => pick('')}>
            <span className="muted">{placeholder}</span>
          </li>
          {options.map((o) => (
            <li key={o.id} role="option" aria-selected={o.id === value} className={o.id === value ? 'active' : ''} onClick={() => pick(o.id)}>
              <span className="model-select-name">{o.name}</span>
              {o.tags.length > 0 && <span className="model-select-tags">{o.tags.join(' · ')}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
