import type { FormEvent, ReactNode } from 'react'
import { useI18n } from '../i18n'
import { CloseIcon } from './icons'
import Overlay from './Overlay'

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
 * cross; Esc and a click outside close it (see Overlay). Its buttons go in <ModalActions>.
 */
export default function Modal({ title, onClose, onSubmit, closable = true, className = '', children }: Props) {
  const { t } = useI18n()
  return (
    <Overlay onClose={onClose} onSubmit={onSubmit} closable={closable} className={`stack ${className}`}>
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
    </Overlay>
  )
}

/** The window's buttons: its own ones on the left, then "Cancel", the main one on the right;
 *  a deletion's main button is red, not gold. */
export function ModalActions({
  onCancel,
  cancelLabel,
  cancelFocus,
  children,
  main,
}: {
  onCancel: () => void
  cancelLabel?: string
  /** The focus starts on "Cancel". */
  cancelFocus?: boolean
  children?: ReactNode
  main: ReactNode
}) {
  const { t } = useI18n()
  return (
    <div className="row modal-actions">
      {children}
      <span className="spacer" />
      <button type="button" className="btn" autoFocus={cancelFocus} onClick={onCancel}>
        {cancelLabel || t('app.cancel')}
      </button>
      {main}
    </div>
  )
}
