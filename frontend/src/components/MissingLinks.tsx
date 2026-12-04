import { useI18n } from '../i18n'

export interface Missing {
  entity_id: string
  name: string
}

/**
 * "Missing: <names>" with every name a link to the window that makes the card's references
 * (owner's notes 03.12, items 140 and 142). One look everywhere - the scene's references and
 * dialogue, "Pictures", the episode: the gold of the chat's links, no underline. A card named
 * twice is shown once.
 */
export function MissingLinks({ label, missing, onPick, className = '' }: { label: string; missing: Missing[]; onPick: (entityId: string) => void; className?: string }) {
  const { t } = useI18n()
  const once = missing.filter((m, i) => missing.findIndex((o) => o.entity_id === m.entity_id) === i)
  if (!once.length) return null
  return (
    <p className={`small lacks ${className}`.trim()}>
      {label}{' '}
      {once.map((m, i) => (
        <span key={m.entity_id}>
          {i > 0 && ', '}
          <button type="button" className="link-button" title={t('scene.missing.hint')} onClick={() => onPick(m.entity_id)}>
            {m.name}
          </button>
        </span>
      ))}
    </p>
  )
}
