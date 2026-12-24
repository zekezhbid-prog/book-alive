import { useState } from 'react'
import { useI18n } from '../i18n'
import { QuestionIcon } from './icons'
import IconButton from './IconButton'
import Overlay from './Overlay'

interface Props {
  title: string
  /** Each paragraph of the help; empty ones are skipped. */
  paragraphs: string[]
}

/**
 * The "?" beside a window's cross: every explanation of the window opens in a small window of
 * its own, so the working window keeps only what is needed to work (owner's notes 27.11).
 */
export function HelpButton({ title, paragraphs }: Props) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  return (
    <>
      <IconButton
        label={t('help.open')} small
        onClick={() => setOpen(true)}
      >
        <QuestionIcon />
      </IconButton>
      {open && (
        <Overlay onClose={() => setOpen(false)} className="help-dialog" overlayClassName="help-overlay" label={title}>
            <div className="row">
              <h3 className="grow">{title}</h3>
              <IconButton
                label={t('app.close')} small
                onClick={() => setOpen(false)}
              >
                ✕
              </IconButton>
            </div>
            <div className="stack help-body">
              {paragraphs.filter(Boolean).map((text) => (
                <p key={text}>{text}</p>
              ))}
            </div>
          </Overlay>
      )}
    </>
  )
}
