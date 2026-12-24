import { useEffect, useRef, useState, type FormEvent } from 'react'
import { setDialogHost, type DialogRequest } from '../dialogs'
import { useI18n } from '../i18n'
import Modal, { ModalActions } from './Modal'

/** Shows the questions asked through `ask` and `askText`, one at a time. */
export default function DialogHost() {
  const [queue, setQueue] = useState<{ id: number; request: DialogRequest }[]>([])
  useEffect(() => {
    let next = 0
    setDialogHost((request) => setQueue((q) => [...q, { id: next++, request }]))
    return () => setDialogHost(null)
  }, [])
  const current = queue[0]
  if (!current) return null
  return (
    <Ask
      key={current.id}
      request={current.request}
      onClose={(answer) => {
        current.request.resolve(answer)
        setQueue((q) => q.slice(1))
      }}
    />
  )
}

function Ask({ request, onClose }: { request: DialogRequest; onClose: (answer: string | boolean | null) => void }) {
  const { t } = useI18n()
  const [value, setValue] = useState(request.text ?? '')
  const input = useRef<HTMLInputElement>(null)
  const ok = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (request.focusNo) return // the "no" button has autoFocus
    if (request.text === null) ok.current?.focus()
    else input.current?.select()
  }, [request])

  const submit = (event: FormEvent) => {
    event.preventDefault()
    onClose(request.text === null ? true : value)
  }
  return (
    <Modal className="ask" onClose={() => onClose(null)} onSubmit={submit}>
      <p className="ask-message">{request.message}</p>
      {request.text !== null && (
        <input ref={input} className="input" value={value} onChange={(e) => setValue(e.target.value)} />
      )}
      <ModalActions
        onCancel={() => onClose(null)}
        cancelLabel={request.no}
        cancelFocus={request.focusNo}
        main={
          <button ref={ok} className="btn primary">
            {request.yes || t(request.danger ? 'app.delete' : 'app.ok')}
          </button>
        }
      />
    </Modal>
  )
}
