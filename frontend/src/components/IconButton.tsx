// One icon button for every action drawn as a bare icon (owner's notes 30.11, item 117):
// a gold frame and a shining gold icon under the mouse; a dangerous action turns the whole
// button gold instead of red. The warning about danger lives in the confirmation window.
import type { AnchorHTMLAttributes, ButtonHTMLAttributes, ReactNode } from 'react'

type Common = {
  /** The tooltip and the accessible name: icons have no captions. */
  label: string
  /** Deleting and the like: the whole button shines gold under the mouse. */
  danger?: boolean
  /** The smaller size used inside cards and dialogues. */
  small?: boolean
  /** A pressed toggle (a lock that is shut, a reference that goes into the video). */
  on?: boolean
  /** The tooltip, when it should say more than the name. */
  title?: string
  className?: string
  children: ReactNode
}

type AsButton = Common & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'title' | 'className' | 'children'> & { href?: undefined }
type AsLink = Common & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'title' | 'className' | 'children'> & { href: string }

export function iconButtonClass({ danger, small, on, className }: Pick<Common, 'danger' | 'small' | 'on' | 'className'>) {
  return ['btn', 'ghost', 'icon', 'icon-btn', small && 'small', danger && 'danger', on && 'on', className]
    .filter(Boolean)
    .join(' ')
}

export default function IconButton(props: AsButton | AsLink) {
  const { label, danger, small, on, title, className, children, ...rest } = props
  const cls = iconButtonClass({ danger, small, on, className })
  if (rest.href !== undefined) {
    const link = rest as AnchorHTMLAttributes<HTMLAnchorElement>
    return (
      <a {...link} className={cls} title={title ?? label} aria-label={label}>
        {children}
      </a>
    )
  }
  const button = rest as ButtonHTMLAttributes<HTMLButtonElement>
  return (
    <button type="button" {...button} className={cls} title={title ?? label} aria-label={label}>
      {children}
    </button>
  )
}
