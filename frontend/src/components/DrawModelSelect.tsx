import { useEffect, useState } from 'react'
import { api, type ModelInfo } from '../api'
import { useI18n } from '../i18n'
import type { Drawing } from './useDrawing'

// The settings are read on every opening, so a model chosen in Settings shows at once (owner's
// notes 05.12, item 147); the list of models is fetched once per connection and page load.
const lists = new Map<string, Promise<ModelInfo[]>>()

function connectionModels(connectionId: string) {
  let list = lists.get(connectionId)
  if (!list) {
    list = api.models(connectionId).then(
      (all) => {
        const known = all.some((m) => m.kind !== 'unknown')
        return all.filter((m) => !known || m.kind === 'image')
      },
      () => {
        lists.delete(connectionId)
        return []
      },
    )
    lists.set(connectionId, list)
  }
  return list
}

// Без модели по умолчанию даже единственную модель пользователь выбирает сам.
export function DrawModelSelect({ drawing, disabled }: { drawing: Drawing; disabled?: boolean }) {
  const { t } = useI18n()
  const { connectionId, current, value, onChange } = drawing
  const [models, setModels] = useState<ModelInfo[]>([])
  useEffect(() => {
    if (!connectionId) return
    let live = true
    void connectionModels(connectionId).then((found) => live && setModels(found))
    return () => {
      live = false
    }
  }, [connectionId])
  if (!models.some((m) => m.id !== current)) return null
  return (
    <select
      className="composer-size composer-model"
      value={value || current}
      disabled={disabled}
      title={t('draw.model')}
      aria-label={t('draw.model')}
      onChange={(e) => onChange(e.target.value === current ? '' : e.target.value)}
    >
      {!current && <option value="">{t('ai.missing.open')}</option>}
      {current && !models.some((m) => m.id === current) && <option value={current}>{current}</option>}
      {models.map((m) => (
        <option key={m.id} value={m.id}>
          {m.name || m.id}
        </option>
      ))}
    </select>
  )
}
