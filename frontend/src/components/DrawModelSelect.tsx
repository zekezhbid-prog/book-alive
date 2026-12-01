import { useEffect, useState } from 'react'
import { api, type ModelInfo } from '../api'
import { useI18n } from '../i18n'

// One fetch of the drawing models per page load: every dialogue shows the same list.
let loading: Promise<{ current: string; models: ModelInfo[] }> | null = null

function drawingModels() {
  loading ??= api
    .settings()
    .then(async (settings) => {
      if (!settings.image_connection_id) return { current: settings.image_model, models: [] }
      const all = await api.models(settings.image_connection_id)
      const known = all.some((m) => m.kind !== 'unknown')
      return { current: settings.image_model, models: all.filter((m) => !known || m.kind === 'image') }
    })
    .catch(() => {
      loading = null
      return { current: '', models: [] }
    })
  return loading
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
