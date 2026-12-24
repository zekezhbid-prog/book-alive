// Подсказка в окнах рисования ведёт к недостающим настройкам.
// Пока настройки загружаются, модель ещё не считается выбранной.
import { Link, useParams } from 'react-router-dom'
import { useI18n } from '../i18n'
import { useDrawing, type Drawing } from './useDrawing'

// В списке картинок нет выбора модели. В открытом диалоге за подсказку отвечает сам диалог.
export function DefaultDrawNotice({ hasStyle }: { hasStyle: boolean }) {
  const drawing = useDrawing(hasStyle)
  return <DrawNotice drawing={drawing} />
}

// Показывает причину, по которой сейчас нельзя рисовать.
export default function DrawNotice({ drawing }: { drawing: Drawing }) {
  const { t } = useI18n()
  const { projectId } = useParams()
  const { hasStyle, missing, loading, failed } = drawing
  if (drawing.canDraw) return null
  return (
    <div className="notice row wrap draw-notice" role="status">
      <span className="grow">
        {!hasStyle && t(missing ? 'draw.missing.both' : 'draw.missing.style')}
        {hasStyle && missing && t('draw.missing.model')}
        {loading && hasStyle && t('app.loading')}
        {failed && ` ${t('draw.settings.failed')}`}
      </span>
      {!hasStyle && projectId && (
        <Link className="btn small" to={`/projects/${projectId}/style`}>
          {t('draw.missing.style.open')}
        </Link>
      )}
      {missing && (
        <Link className="btn small" to="/settings">
          {t('ai.missing.open')}
        </Link>
      )}
      {failed && (
        <button type="button" className="btn small" onClick={drawing.retry}>
          {t('draw.settings.retry')}
        </button>
      )}
    </div>
  )
}
