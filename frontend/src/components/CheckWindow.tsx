import { useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { JobState } from '../api'
import { useI18n } from '../i18n'
import { CloseIcon } from './icons'
import Elapsed from './Elapsed'
import { FoldMark } from './FoldHead'
import IconButton from './IconButton'
import Overlay from './Overlay'

interface Props {
  title: string
  onClose: () => void
  children: ReactNode
}

/** The window of a checklist button: the choice, the progress and the result all stay in
 * it, and it closes with its cross. Rendered into the body: the side column blurs its
 * background, which would trap a fixed overlay inside it. */
export default function CheckWindow({ title, onClose, children }: Props) {
  const { t } = useI18n()
  return createPortal(
    <Overlay onClose={onClose} className="stack scroll check-window">
        <div className="row">
          <h2 className="grow">{title}</h2>
          <IconButton label={t('app.close')} small onClick={onClose}>
            <CloseIcon />
          </IconButton>
        </div>
        {children}
      </Overlay>,
    document.body,
  )
}

/** Earlier checks (reviews) below the choice, folded at first so they do not crowd the
 * window; each opens its result, whose cross comes back here (owner's notes 05.12, items
 * 164, 167). */
export function PastList({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  if (!count) return null
  return (
    <div className="stack past-list">
      <button className="fold prompt-fold-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <FoldMark open={open} />
        <span className="small muted">
          {title} ({count})
        </span>
      </button>
      {open && children}
    </div>
  )
}

/** What is being checked now, with a bar that keeps moving on a long step. */
export function CheckProgress({ text, job }: { text: string; job: JobState }) {
  const { done, total } = job
  const percent = total > 0 ? (100 * done) / total : 0
  return (
    <div className="notice stack">
      <b className="run-progress-text">{text}</b>
      <div className="live-progress" role="progressbar" aria-valuenow={Math.round(percent)} aria-valuemax={100}>
        <div className="live-progress-fill" style={{ width: `${Math.max(4, percent)}%` }} />
      </div>
      <Elapsed key={job.id} seconds={job.seconds} ai={job.ai} />
    </div>
  )
}

/** A step with no count (one model call): the same yellow bar, a segment running across. */
export function BusyProgress({ text }: { text: string }) {
  return (
    <div className="notice stack">
      <b className="run-progress-text">{text}</b>
      <div className="live-progress indeterminate" role="progressbar" aria-busy="true">
        <div className="live-progress-fill" />
      </div>
    </div>
  )
}

/** Day and time of a kept check, in the language of the interface. */
export function useWhen() {
  const { lang } = useI18n()
  const locale = lang === 'by' ? 'be' : lang
  return (iso: string) =>
    new Date(iso).toLocaleString(locale, { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}
