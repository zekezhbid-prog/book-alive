import { useEffect, useState } from 'react'
import { api, type ModelInfo } from '../api'
import { useI18n } from '../i18n'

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

async function drawingModels(): Promise<{ current: string; models: ModelInfo[] }> {
  try {
    const settings = await api.settings()
    if (!settings.image_connection_id) return { current: settings.image_model, models: [] }
    return { current: settings.image_model, models: await connectionModels(settings.image_connection_id) }
  } catch {
    return { current: '', models: [] }
  }
}

/**
 * The drawing model of one dialogue (owner's notes 30.11, item 114), on the left of its input
 * row: it starts on the model from Settings and a choice here holds for this dialogue only.
 * `value` empty means the model from Settings.
 */
export function DrawModelSelect({ value, onChange, disabled }: { value: string; onChange: (id: string) => void; disabled?: boolean }) {
  const { t } = useI18n()
  const [list, setList] = useState<{ current: string; models: ModelInfo[] } | null>(null)
  useEffect(() => {
    let live = true
    void drawingModels().then((found) => live && setList(found))
    return () => {
      live = false
    }
  }, [])
  if (!list || list.models.length < 2) return null
  const shown = value || list.current
  return (
    <select
      className="composer-size composer-model"
      value={shown}
      disabled={disabled}
      title={t('draw.model')}
      aria-label={t('draw.model')}
      onChange={(e) => onChange(e.target.value === list.current ? '' : e.target.value)}
    >
      {!list.models.some((m) => m.id === list.current) && list.current && <option value={list.current}>{list.current}</option>}
      {list.models.map((m) => (
        <option key={m.id} value={m.id}>
          {m.name || m.id}
        </option>
      ))}
    </select>
  )
}
