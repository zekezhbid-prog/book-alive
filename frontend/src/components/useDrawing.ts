// Общие условия рисования для карточек, картинок, галереи и сцен.
// Список моделей и разрешение рисовать берут подключение из одного ответа настроек.
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, type PictureEstimate } from '../api'
import { useEstimate } from './EstimateNotice'

export type Drawing = ReturnType<typeof useDrawing>

// Выбранная здесь модель действует только в этом окне. Пустое значение оставляет выбор из настроек.
export function useDrawing(hasStyle: boolean) {
  const { projectId = '' } = useParams()
  const [value, onChange] = useState('')
  const [settings, setSettings] = useState<{ connectionId: string; current: string } | 'error' | null>(null)
  useEffect(() => {
    if (settings !== null) return
    let active = true
    api.settings().then(
      (s) => active && setSettings({ connectionId: s.image_connection_id, current: s.image_model?.trim() || '' }),
      () => active && setSettings('error'),
    )
    return () => {
      active = false
    }
  }, [settings])
  const loaded = settings === 'error' ? null : settings
  const connectionId = loaded?.connectionId || ''
  const current = loaded?.current || ''
  const model = value.trim() || current
  const hasModel = Boolean(connectionId && model)
  const configured = hasStyle && hasModel
  // Расход на рисунок этой модели: пока он не показан, рисование закрыто (LOR-39).
  const cost = useEstimate<PictureEstimate>(configured ? `${projectId}|${model}` : '', () =>
    api.drawEstimate(projectId, model),
  )
  return {
    hasStyle, value, onChange, connectionId, current, configured, cost,
    loading: settings === null,
    failed: settings === 'error',
    retry: () => setSettings(null),
    missing: Boolean(loaded) && !hasModel,
    canDraw: configured && cost.ready,
  }
}
