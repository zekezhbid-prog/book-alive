import { useEffect, useRef, type FormEvent, type ReactNode } from 'react'
import { useI18n } from '../i18n'
import { CloseIcon } from './icons'

// Open windows, the newest last: Esc closes only the one on top.
const open: symbol[] = []

interface Props {
  title?: ReactNode
  onClose: () => void
  /** A form: Enter sends it. */
  onSubmit?: (event: FormEvent) => void
  /** False while it is working: Esc, the cross and a click outside do nothing. */
  closable?: boolean
  className?: string
  children: ReactNode
}

/**
 * The one window of forms and questions (design review 29.11, item 93): a title with the
 * cross, Esc and a click outside close it. Its buttons go in <ModalActions>.
 */
export default function Modal({ title, onClose, onSubmit, closable = true, className = '', children }: Props) {
  const { t } = useI18n()
  const me = useRef(Symbol('modal'))
  const close = useRef(onClose)
  const can = useRef(closable)
  useEffect(() => {
    close.current = onClose
    can.current = closable
  }, [onClose, closable])
  useEffect(() => {
    const id = me.current
    open.push(id)
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && open[open.length - 1] === id && can.current) close.current()
    }
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('keydown', key)
      open.splice(open.indexOf(id), 1)
    }
  }, [])
  const body = (
    <>
      <div className="row modal-head">
        {title ? <h2 className="grow">{title}</h2> : <span className="grow" />}
        <button
          type="button"
          className="btn ghost icon modal-close"
          title={t('app.close')}
          aria-label={t('app.close')}
          disabled={!closable}
          onClick={onClose}
        >
          <CloseIcon />
        </button>
      </div>
      {children}
    </>
  )
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && closable && onClose()}>
      {onSubmit ? (
        <form className={`dialog stack ${className}`} role="dialog" aria-modal="true" onSubmit={onSubmit}>
          {body}
        </form>
      ) : (
        <div className={`dialog stack ${className}`} role="dialog" aria-modal="true">
          {body}
        </div>
      )}
    </div>
  )
}

/** The window's buttons: its own ones on the left, then "Cancel", the main one on the right;
 *  a deletion's main button is red, not gold. */
export function ModalActions({
  onCancel,
  cancelLabel,
  children,
  main,
}: {
  onCancel: () => void
  cancelLabel?: string
  children?: ReactNode
  main: ReactNode
}) {
  const { t } = useI18n()
  return (
    <div className="row modal-actions">
      {children}
      <span className="spacer" />
      <button type="button" className="btn" onClick={onCancel}>
        {cancelLabel || t('app.cancel')}
      </button>
      {main}
    </div>
  )
}
