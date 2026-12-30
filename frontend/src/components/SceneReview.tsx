// Проверка сцены и обзор напряжения на странице сцен рукописи.
// Открытие раздела и построение графика не запускают модель.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Scene, type SceneBrief } from '../api'
import { errorText, useI18n } from '../i18n'
import AiNotice from './AiNotice'
import EstimateNotice, { EstimateLine, useEstimate } from './EstimateNotice'
import FoldHead from './FoldHead'

const aspects = ['viewpoint', 'goal', 'conflict', 'change', 'hook'] as const

interface Props {
  scene: Scene
  aiReady: boolean | null
  onChange: (scene: Scene) => void
}

// Разбор в карточке. Повторный запуск оставляет прежний ответ до получения нового.
export function SceneReview({ scene, aiReady, onChange }: Props) {
  const { t } = useI18n()
  const result = scene.critique
  const [open, setOpen] = useState(!!result)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const available = !scene.stale && aiReady === true
  const cost = useEstimate(open && available ? scene.id : '', () => api.critiqueEstimate(scene.id))

  // Только явное нажатие после оценки расхода.
  const run = async () => {
    setRunning(true)
    setError('')
    try {
      onChange(await api.critiqueScene(scene.id))
    } catch (e) {
      setError(errorText(t, e))
    } finally {
      setRunning(false)
    }
  }

  return (
    <section className="stack scene-review">
      <FoldHead title={t('critique.title')} ready={!!result} open={open} onToggle={() => setOpen(!open)} />
      {open && <>
        {result && (
          <div className="panel stack critique-result">
            <div className="row wrap">
              <strong>{t('critique.tension', { n: result.tension })}</strong>
              {!result.has_action && <span className="badge">{t('critique.quiet')}</span>}
            </div>
            <dl className="stack">
              {aspects.map((key) => (
                <div key={key}>
                  <dt>{t(`critique.${key}`)}</dt>
                  <dd>{result[key]}</dd>
                </div>
              ))}
            </dl>
          </div>
        )}
        {scene.stale ? <div className="notice">{t('error.scene_changed')}</div> : <>
          <AiNotice ready={aiReady} />
          {available && (result ? <EstimateLine cost={cost} /> : <EstimateNotice cost={cost} chosen />)}
          {error && <div role="alert" className="error">{error}</div>}
          <div>
            <button type="button" className="btn" disabled={running || !available || !cost.ready} onClick={run}>
              {running ? t('review.running') : t(result ? 'critique.repeat' : 'critique.run')}
            </button>
          </div>
        </>}
      </>}
    </section>
  )
}

// Сцены идут в порядке чтения. Непроверенные места оставляем разрывами, а не нулями.
export function TensionCurve({ scenes }: { scenes: SceneBrief[] }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(true)
  const reviewed = scenes.filter((item) => item.score)
  const quiet = reviewed.filter((item) => !item.score?.has_action)
  const name = (item: SceneBrief) => [item.chapter_title, item.title || t('book.untitled')].filter(Boolean).join(' · ')
  const y = (tension: number) => 16 + (5 - tension) * 24
  return (
    <section className="panel stack tension">
      <FoldHead title={t('critique.curve')} note={`${reviewed.length} / ${scenes.length}`}
        open={open} onToggle={() => setOpen(!open)} />
      {open && (reviewed.length ? <>
        <div className="tension-scroll">
          <div className="tension-plot" style={{ minWidth: scenes.length * 44 }}>
            <svg aria-hidden="true" viewBox={`0 0 ${scenes.length * 2} 128`} preserveAspectRatio="none">
              {scenes.map(({ id, score }, i) => {
                const prev = scenes[i - 1]?.score
                return score && prev && (
                  <line key={id} x1={2 * i - 1} x2={2 * i + 1} y1={y(prev.tension)} y2={y(score.tension)}
                    stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
                )
              })}
            </svg>
            {scenes.map((item, i) => {
              const value = item.score?.tension
              const hint = value ? t('critique.tension', { n: value }) : t('critique.gap')
              const label = `${i + 1}. ${name(item)} · ${hint}`
              return (
                <Link key={item.id} to={item.id} title={label} aria-label={label}>
                  {value && <b style={{ top: y(value) }}>{value}</b>}
                  <span>{i + 1}</span>
                </Link>
              )
            })}
          </div>
        </div>
        <div className="small muted">{t('critique.scale')}</div>
        <div>
          <strong>{t('critique.quiet')}</strong>
          {quiet.length ? (
            <ul className="tension-quiet">
              {quiet.map((item) => <li key={item.id}><Link to={item.id}>{name(item)}</Link></li>)}
            </ul>
          ) : <div className="muted">{t('critique.none')}</div>}
        </div>
      </> : <div className="muted small">{t('critique.empty')}</div>)}
    </section>
  )
}
