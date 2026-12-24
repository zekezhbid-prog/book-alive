// The dimmed backdrop and the window on it, shared by every window of the app (Modal and the
// larger dialogues). Esc and a click outside close the window on top, Tab stays inside it,
// and the focus goes back to the button that opened it (usability review 23.12, LOR-18).
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ask } from '../dialogs'
import { useI18n } from '../i18n'

// Open windows, the newest last: Esc and Tab belong only to the one on top.
const open: symbol[] = []

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
const TEXT_FIELDS = 'textarea:not([readonly]), input:not([type]):not([readonly]), input[type="text"]:not([readonly]), input[type="search"]:not([readonly]), input[type="email"]:not([readonly])'

interface Props {
  onClose: () => void
  /** False while it is working: Esc and a click outside do nothing. */
  closable?: boolean
  /** Classes of the window itself, besides `dialog`. */
  className?: string
  /** The window's name for screen readers, when it has no visible title. */
  label?: string
  /** A form: Enter sends it. */
  onSubmit?: (event: FormEvent) => void
  overlayClassName?: string
  children: ReactNode
}

/** A window over the page; the caller draws its title and buttons. */
export default function Overlay({ onClose, closable = true, className = '', label, onSubmit, overlayClassName = '', children }: Props) {
  const { t } = useI18n()
  const me = useRef(Symbol('window'))
  const box = useRef<HTMLDivElement & HTMLFormElement>(null)
  // Taken at the first render: an autoFocus field takes the focus only when it is inserted.
  const [opener] = useState(() => (document.activeElement instanceof HTMLElement ? document.activeElement : null))
  const typed = useRef(false)
  const asking = useRef(false)
  const close = useRef(onClose)
  const can = useRef(closable)
  const discard = useRef(t('app.discard.ask'))
  const stay = useRef(t('app.discard.stay'))
  const leave = useRef(t('app.close'))
  useEffect(() => {
    close.current = onClose
    can.current = closable
    discard.current = t('app.discard.ask')
    stay.current = t('app.discard.stay')
    leave.current = t('app.close')
  }, [onClose, closable, t])

  // Esc or a click outside: text the user typed is not dropped without a question.
  const request = useRef(async () => {
    if (!can.current || asking.current) return
    const fields = [...(box.current?.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(TEXT_FIELDS) ?? [])]
    if (typed.current && fields.some((f) => f.value.trim() !== '')) {
      asking.current = true
      const sure = await ask(discard.current, { yes: leave.current, no: stay.current, focusNo: true })
      asking.current = false
      if (!sure) return
    }
    close.current()
  })

  useEffect(() => {
    const id = me.current
    open.push(id)
    // A field with autoFocus has already taken the focus; otherwise the window itself takes it.
    if (box.current && !box.current.contains(document.activeElement)) box.current.focus({ preventScroll: true })
    const key = (event: KeyboardEvent) => {
      if (open[open.length - 1] !== id || !box.current) return
      if (event.key === 'Escape') return void request.current()
      if (event.key !== 'Tab') return
      const active = document.activeElement
      // Focus in a picture viewer or a list opened over the window is left alone.
      if (active && active !== document.body && !box.current.contains(active)) return
      const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null)
      if (!items.length) return event.preventDefault()
      const first = items[0]
      const last = items[items.length - 1]
      if (event.shiftKey && (active === first || active === box.current)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && active === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('keydown', key)
      open.splice(open.indexOf(id), 1)
      if (opener?.isConnected) opener.focus({ preventScroll: true })
    }
  }, [opener])

  const props = {
    ref: box,
    className: `dialog ${className}`,
    role: 'dialog',
    'aria-modal': true,
    'aria-label': label,
    tabIndex: -1,
    onInput: () => (typed.current = true),
  } as const
  return (
    <div className={`overlay ${overlayClassName}`} onMouseDown={(e) => e.target === e.currentTarget && void request.current()}>
      {onSubmit ? (
        <form {...props} onSubmit={onSubmit}>
          {children}
        </form>
      ) : (
        <div {...props}>{children}</div>
      )}
    </div>
  )
}
