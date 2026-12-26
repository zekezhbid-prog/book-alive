// Подсказка в окнах рисования ведёт к недостающим настройкам.
// Пока настройки загружаются, модель ещё не считается выбранной.
import { Link, useParams } from 'react-router-dom'
import { useI18n } from '../i18n'
import { EstimateFailed } from './EstimateNotice'
import { useDrawing, type Drawing } from './useDrawing'

// В списке картинок нет выбора модели. В открытом диалоге за подсказку отвечает сам диалог.
export function DefaultDrawNotice({ hasStyle }: { hasStyle: boolean }) {
  const drawing = useDrawing(hasStyle)
  return drawing.configured ? null : <DrawNotice drawing={drawing} />
}

// Сколько обычно тратит один рисунок выбранной модели, до нажатия кнопки (LOR-39).
function DrawCost({ cost }: { cost: Drawing['cost'] }) {
  const { t } = useI18n()
  const { estimate, counting, error } = cost
  if (error) return <EstimateFailed cost={cost} />
  return (
    <p className="faint small draw-cost">
      {counting || !estimate
        ? `${t('run.estimate')}: ${t('run.estimate.loading')}`
        : estimate.pictures
          ? t('draw.cost', {
              n: estimate.pictures,
              input: estimate.input_tokens.toLocaleString(),
              output: estimate.output_tokens.toLocaleString(),
            })
          : t('draw.cost.unknown')}
    </p>
  )
}

// Показывает причину, по которой сейчас нельзя рисовать, а когда всё настроено - расход на рисунок.
export default function DrawNotice({ drawing }: { drawing: Drawing }) {
  const { t } = useI18n()
  const { projectId } = useParams()
  const { hasStyle, missing, loading, failed } = drawing
  if (drawing.configured) return <DrawCost cost={drawing.cost} />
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
