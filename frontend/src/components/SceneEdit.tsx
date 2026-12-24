import { useState } from 'react'
import { api, type Scene, type SceneBrief } from '../api'
import { AutoTextarea } from './AutoTextarea'
import { ask } from '../dialogs'
import { errorText, useI18n } from '../i18n'
import AiNotice from './AiNotice'
import { MicButton } from './MicButton'
import Modal, { ModalActions } from './Modal'

interface Props {
  scene: Scene
  /** The scenes of the scene's chapter, in order: the others may join it in one episode. */
  chapterScenes: SceneBrief[]
  aiReady: boolean
  onChange: (scene: Scene) => void
  /** The scenes were put into one episode: the list on the left changes. */
  onGrouped: () => void
  onClose: () => void
}

/**
 * One window for editing a scene's text (owner's notes 30.11, items 122 to 124): rebuild it
 * from the book, add to it (with the user's own note, typed or spoken; without one, by the
 * context), put it into one episode with other scenes of the chapter. Any of the three may be
 * ticked; "Apply" does them in that order and writes the result straight into the scene, no
 * dialogue.
 */
export default function SceneEdit({ scene, chapterScenes, aiReady, onChange, onGrouped, onClose }: Props) {
  const { t } = useI18n()
  const [rebuild, setRebuild] = useState(false)
  const [enrich, setEnrich] = useState(false)
  const [note, setNote] = useState('')
  const [merge, setMerge] = useState(false)
  const [picked, setPicked] = useState<string[]>([])
  const [busy, setBusy] = useState('')
  const numbers = new Map(chapterScenes.map((s, n) => [s.id, n + 1]))
  const others = chapterScenes.filter((s) => s.id !== scene.id)
  const [error, setError] = useState('')
  const nothing = !rebuild && !enrich && !(merge && picked.length)

  const apply = async () => {
    if (nothing) return
    const hasText = scene.subscenes.length > 0 || !!scene.summary.trim()
    if (rebuild && hasText && !(await ask(t('scene.text.rebuild.confirm')))) return
    setError('')
    let now = scene
    try {
      if (rebuild) {
        setBusy(t('scene.text.rebuild.busy'))
        now = await api.rebuildScene(now.id)
      }
      if (enrich) {
        setBusy(t('scene.enrich.busy'))
        if (now.subscenes.length) {
          for (let n = 0; n < now.subscenes.length; n++) {
            const offer = await api.enrichScene(now.id, note.trim(), n)
            now = await api.saveSubscene(now.id, n, offer.text)
          }
        } else {
          const offer = await api.enrichScene(now.id, note.trim(), -1)
          now = await api.saveSceneSummary(now.id, offer.text)
        }
      }
      if (merge && picked.length) {
        setBusy(t('scene.edit.merge.busy'))
        now = await api.groupScenes(now.id, picked)
        onGrouped()
      }
      onChange(now)
      onClose()
    } catch (e) {
      // What was done before the error stays: the scene shows it.
      if (now !== scene) onChange(now)
      setError(errorText(t, e))
      setBusy('')
    }
  }

  return (
    <Modal
      title={t('scene.edit')}
      className="scene-edit"
      closable={!busy}
      onClose={onClose}
      onSubmit={(e) => {
        e.preventDefault()
        void apply()
      }}
    >
      {/* What the window does and why "Apply" waits (usability review 23.12, LOR-36). */}
      <p className="muted small">{t('scene.edit.intro')}</p>
      <AiNotice ready={aiReady} />
      <label className="row scene-edit-option">
        <input type="checkbox" checked={rebuild} disabled={!!busy || !aiReady} onChange={(e) => setRebuild(e.target.checked)} />
        <span className="grow">
          <b>{t('scene.edit.rebuild')}</b>
          <span className="faint small"> · {t('scene.edit.rebuild.hint')}</span>
        </span>
      </label>
      <label className="row scene-edit-option">
        <input type="checkbox" checked={enrich} disabled={!!busy || !aiReady} onChange={(e) => setEnrich(e.target.checked)} />
        <span className="grow">
          <b>{t('scene.enrich')}</b>
          <span className="faint small"> · {t('scene.edit.enrich.hint')}</span>
        </span>
      </label>
      {enrich && (
        <div className="row scene-edit-note">
          <AutoTextarea
            className="input grow"
            value={note}
            maxLength={2000}
            placeholder={t('scene.enrich.wishes')}
            disabled={!!busy}
            onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void apply()
              }
            }}
          />
          <MicButton
            disabled={!!busy}
            onText={(spoken) => setNote((had) => (had.trim() ? `${had.trim()} ${spoken}` : spoken))}
            onError={setError}
          />
        </div>
      )}
      <label className="row scene-edit-option">
        <input type="checkbox" checked={merge} disabled={!!busy || !others.length} onChange={(e) => setMerge(e.target.checked)} />
        <span className="grow">
          <b>{t('scene.edit.merge')}</b>
          {!others.length && <span className="faint small"> · {t('scene.edit.merge.none')}</span>}
        </span>
      </label>
      {merge && (
        <div className="stack scene-edit-list">
          {others.map((other) => (
            <label key={other.id} className="row scene-edit-scene">
              <input
                type="checkbox"
                checked={picked.includes(other.id)}
                disabled={!!busy}
                onChange={(e) =>
                  setPicked((had) => (e.target.checked ? [...had, other.id] : had.filter((id) => id !== other.id)))
                }
              />
              <span className="grow">
                <b>
                  {numbers.get(other.id)}. {other.title || t('book.untitled')}
                </b>
                {other.summary && <span className="faint small scene-edit-summary">{other.summary}</span>}
              </span>
            </label>
          ))}
        </div>
      )}
      {nothing && !busy && (
        <p className="faint small">{t(merge && !picked.length ? 'scene.edit.pick.scenes' : 'scene.edit.pick')}</p>
      )}
      {busy && <p className="muted small">{busy}</p>}
      {error && <p className="error small">{error}</p>}
      <ModalActions
        onCancel={onClose}
        main={
          <button type="submit" className="btn primary" disabled={nothing || !!busy}>
            {t('scene.edit.apply')}
          </button>
        }
      />
    </Modal>
  )
}
