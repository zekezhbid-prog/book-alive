import { useState, type ReactNode, type Ref } from 'react'
import { api } from '../api'
import { errorText, useI18n } from '../i18n'
import { FoldMark } from './FoldHead'
import { zoomLink } from './Lightbox'
import IconButton from './IconButton'
import { CopyIcon } from './icons'

/*
 * The parts every drawing dialogue is made of (owner's notes 29.11, item 76): the window of
 * a reference, the dialogue of a scene and the one of "Pictures" build their messages from
 * these, so a change to how a prompt or a picture is shown is made once, here.
 */

/** The tape of messages; `endRef` sits after the last one, to scroll to. */
export function DialogLog({ className = '', endRef, children }: { className?: string; endRef?: Ref<HTMLDivElement>; children: ReactNode }) {
  return (
    <div className={`stack illustration-log ${className}`.trim()}>
      {children}
      <div ref={endRef} />
    </div>
  )
}

/** One message: the user's on the right, the dialogue's on the left; `wide` takes the line. */
export function Bubble({ role, wide = false, children }: { role: 'user' | 'assistant' | string; wide?: boolean; children: ReactNode }) {
  return <div className={`illustration-bubble ${role}${wide ? ' wide' : ''}`}>{children}</div>
}

/** A drawn picture in the tape; a click opens it large among the dialogue's other pictures. */
export function DrawnPicture({ url, urls }: { url: string; urls: string[] }) {
  return (
    <a {...zoomLink(urls, urls.indexOf(url))}>
      <img className="illustration-picture" src={url} alt="" />
    </a>
  )
}

/** The prompt's language: English, which the image model gets, or the interface's
 *  (owner's notes 29.11, item 75: the same switch wherever a prompt is shown). Two-letter
 *  links in the gold of the "missing" links, the chosen one bright (03.12, item 138); every
 *  prompt with a language switch uses this one component. */
export function LangSwitch({ local, onLocal }: { local: boolean; onLocal: (local: boolean) => void }) {
  const { t, lang } = useI18n()
  if (lang === 'en') return null
  const option = (on: boolean, code: string, name: string) => (
    <button
      type="button"
      className={`link-button${on === local ? ' active' : ''}`}
      aria-pressed={on === local}
      title={name}
      onClick={() => on !== local && onLocal(on)}
    >
      {code}
    </button>
  )
  return (
    <span className="lang-links" role="group" aria-label={t('generate.prompt.lang')}>
      {option(true, lang.toUpperCase(), t('generate.prompt.lang.local'))}
      {option(false, 'EN', 'English')}
    </span>
  )
}

/** A read-only prompt in the interface language: translated on the press of the switch,
 *  once (the rule that a model is called only on a press, decisions.md). */
function useTranslated(projectId: string, text: string) {
  const { t, lang } = useI18n()
  const [local, setLocal] = useState(false)
  const [done, setDone] = useState<{ text: string; local: string } | null>(null)
  const [error, setError] = useState('')
  const choose = (on: boolean) => {
    setLocal(on)
    setError('')
    if (!on || done?.text === text) return
    api.translatePrompt(projectId, text, lang).then(
      (answer) => setDone({ text, local: answer.text }),
      (e) => {
        setError(errorText(t, e))
        setLocal(false)
      },
    )
  }
  const ready = done?.text === text
  return { local, choose, error, waiting: local && !ready, shown: local && ready ? done.local : text }
}

interface PromptFoldProps {
  title: ReactNode
  /** The prompt; `body` replaces it when the text needs more than a paragraph. */
  text?: string
  body?: ReactNode
  /** Open at first: the prompt waiting for "Draw". */
  startOpen?: boolean
  /** On the right of the title: build again, copy, the language switch. */
  tools?: ReactNode
  /** A copy icon after the tools: copies the text in the language shown (owner's notes 05.12,
   *  item 146). */
  copy?: boolean
  /** Under the text while open: the copy button, the references. */
  children?: ReactNode
  /** The project whose text model translates `text` when the switch asks for it. */
  projectId?: string
}

/** A prompt in a message, folded behind an arrow (owner's notes 29.11, item 82: "keep it"). */
export function PromptFold({ title, text = '', body, startOpen = false, tools, copy = false, children, projectId }: PromptFoldProps) {
  const { t } = useI18n()
  const [open, setOpen] = useState(startOpen)
  const lang = useTranslated(projectId ?? '', text)
  const translated = projectId !== undefined && !body
  return (
    <div className="stack prompt-fold">
      <div className="row bubble-head">
        <button className="fold prompt-fold-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          <FoldMark open={open} />
          <span className="small muted">{title}</span>
        </button>
        <span className="spacer" />
        {translated && open && <LangSwitch local={lang.local} onLocal={lang.choose} />}
        {tools}
        {copy && open && (
          <IconButton label={t('generate.copy')} small disabled={lang.waiting} onClick={() => void navigator.clipboard.writeText(lang.shown)}>
            <CopyIcon />
          </IconButton>
        )}
      </div>
      {open && (
        <>
          {body ??
            (lang.waiting ? (
              <p className="chat-progress">{t('generate.prompt.translating')}</p>
            ) : (
              <p className="prompt-full">{lang.shown}</p>
            ))}
          {lang.error && <p className="error small">{lang.error}</p>}
          {children}
        </>
      )}
    </div>
  )
}

export interface RefItem {
  id: string
  url: string
  /** Under the mouse: whose picture, or "the picture drawn before". */
  title?: string
}

/** The references a prompt is drawn with, inside its message behind an arrow, a cross on
 *  each (owner's notes 29.11, item 82). */
export function RefFold({ items, onRemove, disabled = false }: { items: RefItem[]; onRemove?: (id: string) => void; disabled?: boolean }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  if (!items.length) return null
  return (
    <div className="stack ref-fold">
      <button className="fold prompt-fold-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <FoldMark open={open} />
        <span className="small muted">{t('refs.fold', { n: items.length })}</span>
      </button>
      {open && <RefThumbs items={items} onRemove={onRemove} disabled={disabled} />}
    </div>
  )
}

/** Small pictures in a row, a cross in the corner of each. */
export function RefThumbs({ items, onRemove, disabled = false }: { items: RefItem[]; onRemove?: (id: string) => void; disabled?: boolean }) {
  const { t } = useI18n()
  return (
    <div className="ref-thumbs">
      {items.map((item) => (
        <span key={item.id} className="ref-strip-item" title={item.title}>
          <a {...zoomLink(items.map((i) => i.url), items.indexOf(item))}>
            <img src={item.url} alt="" />
          </a>
          {onRemove && (
            <button
              className="ref-strip-remove"
              disabled={disabled}
              title={t('refs.remove')}
              aria-label={t('refs.remove')}
              onClick={() => onRemove(item.id)}
            >
              ✕
            </button>
          )}
        </span>
      ))}
    </div>
  )
}
