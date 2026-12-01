import { useEffect, useRef, useState } from 'react'
import { Navigate, useParams } from 'react-router-dom'
import { api, peek, type Project, type StylePreset } from '../api'
import { errorText, useI18n, type MessageKey } from '../i18n'
import { ask } from '../dialogs'
import IconButton from '../components/IconButton'
import { RefThumbs } from '../components/DrawDialog'
import { PaperclipIcon } from '../components/icons'

/** The old address of the style tab: the style now lives in Settings (owner's notes 28.11, item 57). */
export default function Style() {
  const { projectId = '' } = useParams()
  return <Navigate replace to={`/settings?project=${projectId}&tab=images`} />
}

/**
 * One look for every picture in the project, chosen once: a section of Settings (owner's
 * notes 28.11, item 57). The project's "general references" are no longer shown here: no
 * generation reads them, and pictures of the "Pictures" section landed among them (item 58).
 */
export function StyleSettings({ projectId }: { projectId: string }) {
  const { t } = useI18n()
  const [project, setProject] = useState<Project | null>(() => peek.project(projectId) ?? null)
  const [presets, setPresets] = useState<StylePreset[]>([])
  const [custom, setCustom] = useState(() => peek.project(projectId)?.style_text ?? '')
  const [error, setError] = useState('')
  // Samples of one's own style on the paperclip (owner's notes 30.11, item 116).
  const [samples, setSamples] = useState<string[]>(() => peek.project(projectId)?.style_sample_ids ?? [])
  const clip = useRef<HTMLInputElement>(null)
  const saveSamples = async (ids: string[]) => {
    try {
      setSamples((await api.setStyleSamples(projectId, ids)).image_ids)
      setError('')
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  const attach = async (file: File | undefined) => {
    if (clip.current) clip.current.value = ''
    if (!file) return
    try {
      const [made] = await api.uploadImages(projectId, [file])
      await saveSamples([...samples, made.id].slice(-2))
    } catch (e) {
      setError(errorText(t, e))
    }
  }

  useEffect(() => {
    const fail = (e: unknown) => setError(errorText(t, e))
    api.project(projectId).then((loaded) => {
      setProject(loaded)
      setCustom(loaded.style_text)
      setSamples(loaded.style_sample_ids ?? [])
    }, fail)
    api.styles().then(setPresets, fail)
  }, [projectId, t])

  if (!project) return <p className="muted">{error || t('app.loading')}</p>

  const choose = async (styleId: string, text = '') => {
    // Pictures made so far carry the old style's label and stop being offered as references.
    if (project.style_id && !(await ask(t('style.change.confirm')))) return
    try {
      const saved = await api.setStyle(projectId, styleId, text)
      setProject({ ...project, ...saved })
      setError('')
    } catch (e) {
      setError(errorText(t, e))
    }
  }

  return (
    <section className="panel pad stack">
      <div>
        <h2>{t('style.title')}</h2>
        <p className="muted">{t('style.hint')}</p>
      </div>
      {error && <p className="error">{error}</p>}
      <div className="style-grid">
        {presets.map((preset) => (
          <button
            key={preset.id}
            className={`mode-option ${project.style_id === preset.id ? 'active' : ''}`}
            onClick={() => project.style_id !== preset.id && choose(preset.id)}
          >
            <b>{t(`style.preset.${preset.id}` as MessageKey)}</b>
            <span className="muted small">{preset.prompt}</span>
          </button>
        ))}
      </div>
      <div className={`mode-option ${project.style_id === 'custom' ? 'active' : ''}`}>
        <b>{t('style.custom')}</b>
        <textarea
          className="input"
          rows={2}
          maxLength={1000}
          value={custom}
          placeholder={t('style.custom.placeholder')}
          onChange={(e) => setCustom(e.target.value)}
        />
        {samples.length > 0 && (
          <RefThumbs
            items={samples.map((id) => ({ id, url: `/api/images/${id}/file` }))}
            onRemove={(id) => void saveSamples(samples.filter((s) => s !== id))}
          />
        )}
        <p className="faint small">{t('style.samples.hint')}</p>
        <input ref={clip} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => void attach(e.target.files?.[0])} />
        <div className="row">
          <IconButton label={t('style.samples.attach')} small disabled={samples.length >= 2} onClick={() => clip.current?.click()}>
            <PaperclipIcon />
          </IconButton>
          <button
            className="btn small"
            disabled={!custom.trim() || (project.style_id === 'custom' && custom.trim() === project.style_text)}
            onClick={() => choose('custom', custom)}
          >
            {t('style.custom.use')}
          </button>
        </div>
      </div>
    </section>
  )
}
