import { useEffect, useState } from 'react'
import { api, type EntityKind, type ImageInfo } from '../api'
import { useI18n } from '../i18n'
import { RefThumbs } from './DrawDialog'
import IconButton from './IconButton'
import { PlusIcon } from './icons'

export interface CardRef {
  entity_id: string
  name: string
  kind: EntityKind
  image_ids: string[]
}

/**
 * The waiting plan's references, card by card (owner's notes 03.12, item 137): the pictures
 * taken from each card with a cross on each, and a "+" tile that opens the card's pictures to
 * pick one or several. A card left with none offers the "+" and a link to the card, to make
 * a reference there.
 */
export function CardRefRows({
  projectId,
  cards,
  disabled,
  onChoose,
  onOpenCard,
}: {
  projectId: string
  cards: CardRef[]
  disabled?: boolean
  onChoose: (entityId: string, imageIds: string[]) => void
  onOpenCard: (card: CardRef) => void
}) {
  const { t } = useI18n()
  const [picking, setPicking] = useState<CardRef | null>(null)
  if (!cards.length) return null
  return (
    <div className="stack card-refs">
      {cards.map((card) => (
        <div key={card.entity_id} className="card-refs-row">
          <span className="small muted card-refs-name">{card.name}</span>
          <div className="row card-refs-pics">
            {card.image_ids.length > 0 && (
              <RefThumbs
                items={card.image_ids.map((id) => ({ id, url: `/api/images/${id}/file`, title: card.name }))}
                disabled={disabled}
                onRemove={(id) => onChoose(card.entity_id, card.image_ids.filter((i) => i !== id))}
              />
            )}
            <IconButton label={t('refs.pick.title', { name: card.name })} small className="card-refs-add" disabled={disabled} onClick={() => setPicking(card)}>
              <PlusIcon />
            </IconButton>
            {card.image_ids.length === 0 && (
              <button type="button" className="link-button small" title={t('scene.missing.hint')} onClick={() => onOpenCard(card)}>
                {t('refs.pick.to_card', { name: card.name })}
              </button>
            )}
          </div>
        </div>
      ))}
      {picking && (
        <CardPicturePicker
          projectId={projectId}
          card={picking}
          onDone={(ids) => {
            setPicking(null)
            onChoose(picking.entity_id, ids)
          }}
          onOpenCard={() => {
            setPicking(null)
            onOpenCard(picking)
          }}
          onClose={() => setPicking(null)}
        />
      )}
    </div>
  )
}

/** The card's pictures in the current style, ticked to take into the picture. */
function CardPicturePicker({
  projectId,
  card,
  onDone,
  onOpenCard,
  onClose,
}: {
  projectId: string
  card: CardRef
  onDone: (ids: string[]) => void
  onOpenCard: () => void
  onClose: () => void
}) {
  const { t } = useI18n()
  const [images, setImages] = useState<ImageInfo[] | null>(null)
  const [ticked, setTicked] = useState<string[]>(card.image_ids)
  useEffect(() => {
    let live = true
    api.images(projectId, card.entity_id).then(
      (all) => live && setImages(all.filter((i) => i.current_style)),
      () => live && setImages([]),
    )
    return () => {
      live = false
    }
  }, [projectId, card.entity_id])
  const toggle = (id: string) => setTicked((now) => (now.includes(id) ? now.filter((i) => i !== id) : [...now, id]))
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog stack scroll card-picker">
        <div className="row">
          <h3 className="grow">{t('refs.pick.title', { name: card.name })}</h3>
          <IconButton label={t('app.close')} small onClick={onClose}>
            ✕
          </IconButton>
        </div>
        {images === null && <p className="muted">{t('app.loading')}</p>}
        {images?.length === 0 && <p className="faint">{t('refs.pick.empty')}</p>}
        {!!images?.length && (
          <div className="card-picker-grid">
            {images.map((image) => {
              const on = ticked.includes(image.id)
              return (
                <button key={image.id} type="button" className={`card-picker-item${on ? ' on' : ''}`} aria-pressed={on} onClick={() => toggle(image.id)}>
                  <img src={image.url} alt="" loading="lazy" />
                  <span className="ref-check-box" aria-hidden />
                </button>
              )
            })}
          </div>
        )}
        <div className="row">
          <button type="button" className="link-button small" onClick={onOpenCard}>
            {t('refs.pick.to_card', { name: card.name })}
          </button>
          <span className="spacer" />
          <button className="btn ghost" onClick={onClose}>
            {t('app.cancel')}
          </button>
          <button className="btn primary" disabled={images === null} onClick={() => onDone(ticked)}>
            {t('refs.pick.done')}
          </button>
        </div>
      </div>
    </div>
  )
}
