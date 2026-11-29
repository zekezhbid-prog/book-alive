import { useState, type ReactNode, type Ref } from 'react'
import { FoldMark } from './FoldHead'
import { zoomLink } from './Lightbox'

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

interface PromptFoldProps {
  title: ReactNode
  /** The prompt; `body` replaces it when the text needs more than a paragraph. */
  text?: string
  body?: ReactNode
  /** Open at first: the prompt waiting for "Draw". */
  startOpen?: boolean
  /** On the right of the title: build again, copy, the language switch. */
  tools?: ReactNode
  /** Under the text while open: the copy button, the references. */
  children?: ReactNode
}

/** A prompt in a message, folded behind an arrow (owner's notes 29.11, item 82: "keep it"). */
export function PromptFold({ title, text = '', body, startOpen = false, tools, children }: PromptFoldProps) {
  const [open, setOpen] = useState(startOpen)
  return (
    <div className="stack prompt-fold">
      <div className="row bubble-head">
        <button className="fold prompt-fold-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          <FoldMark open={open} />
          <span className="small muted">{title}</span>
        </button>
        <span className="spacer" />
        {tools}
      </div>
      {open && (
        <>
          {body ?? <p className="prompt-full">{text}</p>}
          {children}
        </>
      )}
    </div>
  )
}
