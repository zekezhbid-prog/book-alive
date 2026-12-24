// The search dialog of the cards' page (characters, locations, items): which chapters to
// read, what it costs, start. Used by pages/Entities.tsx.
import { useEffect, useState } from 'react'
import { api, type EntityKind, type Estimate, type Project, type Run } from '../api'
import AiNotice from './AiNotice'
import SelectAll from './SelectAll'
import { errorText, useI18n } from '../i18n'

interface DialogProps {
  /** False when no text model is chosen: the dialog says so and "Start" stays off. */
  aiReady: boolean | null
  project: Project
  kind: EntityKind
  /** Chapters ticked at the start; empty means the whole book. */
  initial: string[]
  onClose: () => void
  onStarted: (run: Run) => void
}

/** Pick chapters, see what it will cost, then start. Nothing is spent before "Start". */
export function RunDialog({ aiReady, project, kind, initial, onClose, onStarted }: DialogProps) {
  const { t } = useI18n()
  const [selected, setSelected] = useState(() => new Set(initial))
  const [estimate, setEstimate] = useState<Estimate | null>(null)
  const [fresh, setFresh] = useState(false)
  const [error, setError] = useState('')
  // Chapters already read stay ticked when adding: their answers are reused for free and the
  // book does not change under the illustrator. Starting from scratch frees every box.
  const [status, setStatus] = useState<{ read: Set<string>; changed: Set<string> } | null>(null)
  useEffect(() => {
    api.chapterStatus(project.id, kind).then(
      (s) => {
        setStatus({ read: new Set(s.read), changed: new Set(s.changed) })
        // Nothing read yet and nothing asked for: offer the first chapter, as a start.
        if (!s.read.length && !initial.length) setSelected(new Set(project.chapters.slice(0, 1).map((c) => c.id)))
      },
      (e) => setError(errorText(t, e)),
    )
    // Once, when the dialog opens: later changes to the props must not reset the ticks.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  // Cards found from nothing (nothing read yet, or from scratch) get the deep search,
  // as the server decides: over the chosen chapters, the whole book or a part for a trial.
  const deep = fresh || status?.read.size === 0
  const locked = (id: string) => !deep && !fresh && !!status?.read.has(id)
  // A chapter closed for AI is never sent to a model, so it is not offered at all.
  const open = project.chapters.filter((c) => !c.private)
  const ids = open.filter((c) => selected.has(c.id) || locked(c.id)).map((c) => c.id)
  const idsKey = ids.join(',')

  // The old estimate stays on screen while the new one is counted (by the server, from the
  // text length, no model involved), so the dialog keeps its size under the mouse.
  const [counting, setCounting] = useState(false)
  useEffect(() => {
    if (!idsKey) return
    let stale = false
    setCounting(true)
    const timer = setTimeout(
      () =>
        api.estimate(project.id, kind, idsKey.split(','), fresh).then(
          (result) => {
            if (stale) return
            setEstimate(result)
            setCounting(false)
          },
          (e) => !stale && setError(errorText(t, e)),
        ),
      300,
    )
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [idsKey, project.id, kind, fresh, t])

  // Going from scratch keeps the read chapters ticked: they are what gets read again.
  const chooseMode = (value: boolean) => {
    if (value && status) setSelected(new Set([...selected, ...status.read]))
    setFresh(value)
  }
  const toggle = (id: string) => {
    if (locked(id)) return
    const next = new Set(selected)
    if (!next.delete(id)) next.add(id)
    setSelected(next)
  }
  const start = () =>
    api
      .startRun(project.id, kind, ids, fresh)
      .then(onStarted, (e) => setError(errorText(t, e)))
  const number = (n: number) => n.toLocaleString()

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog stack">
        <h2>{t(`entities.find.${kind}`)}</h2>
        <div className="stack">
          {[false, true].map((value) => (
            <label key={String(value)} className="row">
              <input type="radio" name="run-mode" checked={fresh === value} onChange={() => chooseMode(value)} />
              <span className="grow">
                {t(value ? 'run.fresh' : 'run.add')}
                <span className="faint small"> — {t(value ? 'run.fresh.hint' : 'run.add.hint')}</span>
              </span>
            </label>
          ))}
          {deep && (
            <p className="small">
              {t('run.deep')}
              <span className="faint"> — {t('run.deep.hint')}</span>
            </p>
          )}
        </div>
        <div className="row">
          <h4>{t('run.title')}</h4>
          <span className="spacer" />
          <SelectAll
            ids={open.filter((c) => !locked(c.id)).map((c) => c.id)}
            selected={selected}
            onChange={setSelected}
          />
        </div>
        <div className="chapter-picker">
          {open.map((chapter) => (
            <label key={chapter.id} className="row">
              <input
                type="checkbox"
                checked={selected.has(chapter.id) || locked(chapter.id)}
                disabled={locked(chapter.id)}
                onChange={() => toggle(chapter.id)}
              />
              <span className="grow">
                {chapter.title || t('book.untitled')}
                {locked(chapter.id) && <span className="faint small"> · {t('run.chapter.read')}</span>}
                {status?.changed.has(chapter.id) && (
                  <span className="warn small"> · {t('run.chapter.changed')}</span>
                )}
              </span>
              <span className="faint small">{number(chapter.chars)}</span>
            </label>
          ))}
        </div>
        <div className={`notice estimate ${counting ? 'counting' : ''}`}>
          <b>{t('run.estimate')}</b>
          {!idsKey ? (
            <div>{t('error.no_chapters_selected')}</div>
          ) : !estimate ? (
            <div>{t('run.estimate.loading')}</div>
          ) : (
            <>
              <div>
                {estimate.requests === 0
                  ? t('run.estimate.free')
                  : t('run.estimate.body', {
                      requests: estimate.requests,
                      input: number(estimate.input_tokens),
                      output: number(estimate.output_tokens),
                    })}
              </div>
              {estimate.cached > 0 && estimate.requests > 0 && (
                <div>{t('run.estimate.cached', { n: estimate.cached })}</div>
              )}
              {estimate.requests > 0 && <div className="muted small">{t('run.estimate.note')}</div>}
            </>
          )}
        </div>
        <AiNotice ready={aiReady} />
        {error && <p className="error">{error}</p>}
        <div className="row">
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            {t('app.cancel')}
          </button>
          <button className="btn primary" disabled={!idsKey || !estimate || counting || aiReady === false} onClick={start}>
            {t('run.start')}
          </button>
        </div>
      </div>
    </div>
  )
}
