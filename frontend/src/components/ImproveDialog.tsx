// Диалог улучшения карточки на странице персонажей, локаций и предметов.
// Оба действия отправляют весь выбор одним запросом.
import { useEffect, useId, useRef, useState } from 'react'
import type { Entity, EntityBrief, ImproveRequest } from '../api'
import { useI18n } from '../i18n'
import { MicButton } from './MicButton'

// Выбор карточек одного типа. Порядок списка определяет приоритет при равенстве.
function MergePicker({ cards, selected, onChange }: {
  cards: EntityBrief[]
  selected: string[]
  onChange: (ids: string[]) => void
}) {
  const { t } = useI18n()
  const id = useId()
  const box = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const checked = new Set(selected)
  const names = cards.filter((card) => checked.has(card.id)).map((card) => card.name).join(', ')

  // Закрываем список после клика, чтобы кнопки под ним не сдвинулись до нажатия.
  useEffect(() => {
    if (!open) return
    const away = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('click', away)
    return () => document.removeEventListener('click', away)
  }, [open])

  // Сохраняем порядок списка, в том числе после повторного выбора.
  const toggle = (key: string) => {
    const chosen = cards.filter(({ id }) => id === key ? !checked.has(id) : checked.has(id))
    onChange(chosen.map(({ id }) => id))
  }

  return (
    <div className="merge-picker">
      <div
        ref={box}
        className="model-select"
        onKeyDown={(e) => {
          if (!open) return
          if (e.key === 'Escape') {
            e.stopPropagation()
            setOpen(false)
            trigger.current?.focus()
          } else if (e.key === 'Tab') {
            requestAnimationFrame(() => {
              if (!box.current?.contains(document.activeElement)) setOpen(false)
            })
          }
        }}
      >
        <div className="row">
          <label htmlFor={id}><b>{t('improve.merge')}</b></label>
          <button
            id={id} type="button" ref={trigger}
            className="input model-select-field grow" aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {names}
          </button>
        </div>
        {open && (
          <div className="model-select-list" role="group" aria-label={t('improve.merge')}>
            {cards.map((card) => (
              <label key={card.id} className="row">
                <input type="checkbox" checked={checked.has(card.id)} onChange={() => toggle(card.id)} />
                <span className="grow">{card.name}</span>
              </label>
            ))}
          </div>
        )}
      </div>
      <span className="faint small">{t('improve.merge.hint')}</span>
    </div>
  )
}

// Собирает пожелания, выбор карточек и режим повторного чтения.
export function ImproveDialog({
  entity,
  others,
  onClose,
  onStart,
}: {
  entity: Entity
  others: EntityBrief[]
  onClose: () => void
  onStart: (body: ImproveRequest) => void
}) {
  const { t } = useI18n()
  const [wishes, setWishes] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const [scratch, setScratch] = useState(false)
  const [voiceError, setVoiceError] = useState('')
  const body = (mergeOnly: boolean): ImproveRequest => ({
    wishes: mergeOnly ? '' : wishes,
    merge_with: selected,
    scratch,
    merge_only: mergeOnly,
  })
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog stack improve-dialog">
        <h2>{t('improve.title', { name: entity.name })}</h2>
        <p className="muted">{t('improve.hint')}</p>
        <label className="stack">
          <b>{t('improve.wishes')}</b>
          <div className="row improve-wishes">
            <textarea
              className="input grow"
              rows={4}
              maxLength={4000}
              value={wishes}
              placeholder={t('improve.wishes.placeholder')}
              onChange={(e) => setWishes(e.target.value)}
            />
            <MicButton
              onText={(text) => {
                setVoiceError('')
                setWishes((now) => (now.trim() ? `${now.trim()} ${text}` : text))
              }}
              onError={setVoiceError}
            />
          </div>
          <span className="faint small">{t('improve.wishes.hint')}</span>
          {voiceError && <span className="error small">{voiceError}</span>}
        </label>
        {others.length > 0 && (
          <MergePicker cards={others} selected={selected} onChange={setSelected} />
        )}
        <label className="row">
          <input type="checkbox" checked={scratch} onChange={(e) => setScratch(e.target.checked)} />
          <span className="grow">
            {t('improve.scratch')}
            <span className="faint small"> — {t('improve.scratch.hint')}</span>
          </span>
        </label>
        <div className="row wrap improve-actions">
          <button className="btn" onClick={onClose}>
            {t('app.cancel')}
          </button>
          {selected.length > 0 && (
            <button className="btn" onClick={() => onStart(body(true))}>
              {t('improve.merge_only')}
            </button>
          )}
          <button className="btn primary" onClick={() => onStart(body(false))}>
            {t('improve.start')}
          </button>
        </div>
      </div>
    </div>
  )
}
