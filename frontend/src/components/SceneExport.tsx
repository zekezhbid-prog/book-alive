import { useEffect, useState } from 'react'
import { api, type Scene, type SceneExportOptions } from '../api'
import { errorText, useI18n } from '../i18n'
import { DownloadIcon } from './icons'
import IconButton from './IconButton'

const ASPECTS: SceneExportOptions['aspect'][] = ['16:9', '9:16', '1:1']
const DURATIONS = [5, 10, 15, 20, 30, 45, 60]
// What a video service takes with one clip (Seedance: up to 9 pictures).
const IMAGE_LIMIT = 9

/** The offered length nearest to the scene's own (owner's notes 05.12, items 154, 155). */
function nearest(seconds: number) {
  if (!seconds) return 15
  return DURATIONS.reduce((best, d) => (Math.abs(d - seconds) < Math.abs(best - seconds) ? d : best))
}

/**
 * The questions a video prompt needs that the cards cannot answer (format, length, sound),
 * then one archive: the shot plan, a prompt per generation, the pictures and the lines to
 * voice (owner's notes, 24.11.2026). Effects, palette and wishes are said earlier, in the
 * dialogue that builds the video prompt; the number of pictures is not asked: a clip takes
 * those it needs (owner's notes 05.12, item 155).
 */
export default function SceneExport({ scene, onClose }: { scene: Scene; onClose: () => void }) {
  const { t } = useI18n()
  // The length of the last video prompt, else the scene's own estimate.
  const lastPrompt = [...scene.chat].reverse().find((m) => m.kind === 'prompt' && m.seconds)
  const [options, setOptions] = useState<SceneExportOptions>({
    aspect: '16:9',
    duration: nearest(lastPrompt?.seconds || scene.seconds),
    dialogue: true,
    narration: false,
  })
  const pictures = new Set([...scene.references.map((r) => r.image_id), ...scene.episode_references.map((r) => r.image_id)]).size
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = <K extends keyof SceneExportOptions>(key: K, value: SceneExportOptions[K]) =>
    setOptions((had) => ({ ...had, [key]: value }))

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !busy && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [busy, onClose])

  const start = async () => {
    setBusy(true)
    setError('')
    try {
      const blob = await api.exportScene(scene.id, options)
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = `${scene.title || 'scene'} - video.zip`
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
      onClose()
    } catch (e) {
      setError(errorText(t, e))
    }
    setBusy(false)
  }

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div className="dialog scene-export stack">
        <div className="row">
          <h2 className="grow">{t('export.title')}</h2>
          <IconButton label={t('app.close')} small disabled={busy} onClick={onClose}>
            ✕
          </IconButton>
        </div>
        <p className="muted small">{t('export.hint')}</p>

        <div className="stack field">
          <span className="small muted">{t('export.aspect')}</span>
          <div className="segmented" role="radiogroup">
            {ASPECTS.map((aspect) => (
              <button
                key={aspect}
                role="radio"
                aria-checked={options.aspect === aspect}
                className={options.aspect === aspect ? 'active' : ''}
                disabled={busy}
                onClick={() => set('aspect', aspect)}
              >
                {t(`export.aspect.${aspect}`)}
              </button>
            ))}
          </div>
        </div>

        <div className="row wrap export-pair">
          <label className="stack field grow">
            <span className="small muted">{t('export.duration')}</span>
            <select
              className="input small"
              value={options.duration}
              disabled={busy}
              onChange={(e) => set('duration', Number(e.target.value))}
            >
              {DURATIONS.map((seconds) => (
                <option key={seconds} value={seconds}>
                  {t('export.seconds', { n: seconds })}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="stack field">
          <span className="small muted">{t('export.sound')}</span>
          <label className="row small">
            <input type="checkbox" checked={options.dialogue} disabled={busy} onChange={(e) => set('dialogue', e.target.checked)} />
            {t('export.dialogue')}
          </label>
          <label className="row small">
            <input type="checkbox" checked={options.narration} disabled={busy} onChange={(e) => set('narration', e.target.checked)} />
            {t('export.narration')}
          </label>
        </div>

        {pictures > IMAGE_LIMIT && <p className="warn small">{t('export.images.over', { n: pictures, limit: IMAGE_LIMIT })}</p>}
        {error && <p className="error small">{error}</p>}
        <div className="row wrap">
          <span className="spacer" />
          <button className="btn ghost" disabled={busy} onClick={onClose}>
            {t('app.cancel')}
          </button>
          <button className="btn primary" disabled={busy} onClick={start}>
            <DownloadIcon />
            {busy ? t('export.busy') : t('export.start')}
          </button>
        </div>
      </div>
    </div>
  )
}
