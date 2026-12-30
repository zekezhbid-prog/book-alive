// What an AI action will cost, shown before it starts: the card search, the writer's checks,
// the beta reader, the video prompt and drawing. Counted by the server, no model involved.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Estimate } from '../api'
import { errorText, useI18n } from '../i18n'

export interface Cost<T = Estimate> {
  /** The last one counted; stays on screen while the next one is counted. */
  estimate: T | null
  counting: boolean
  error: string
  /** The user agreed to start without an estimate, after it failed. */
  accepted: boolean
  /** The action may start: the estimate is for what is chosen now, or was given up. */
  ready: boolean
  retry: () => void
  accept: () => void
}

/** The last answer and what it is about; `key` is empty while the next one is counted. */
interface Counted<T> {
  key: string
  estimate: T | null
  error: string
  accepted: boolean
}

/** What the answer means for the choice on screen now. Compared while drawing, not in an effect:
 * a click right after a new choice finds the button off. */
export function costNow<T>(had: Counted<T>, key: string): Omit<Cost<T>, 'retry' | 'accept'> {
  const current = key !== '' && had.key === key
  return {
    estimate: had.estimate,
    counting: key !== '' && !current,
    error: current ? had.error : '',
    accepted: current && had.accepted,
    ready: current && (had.estimate !== null || had.accepted),
  }
}

/** Asks again when `key` changes (empty: nothing chosen, nothing asked). The old estimate
 * stays on screen while the new one is counted, so a window keeps its size under the mouse. */
export function useEstimate<T = Estimate>(key: string, load: () => Promise<T>): Cost<T> {
  const { t } = useI18n()
  const [had, setHad] = useState<Counted<T>>({ key: '', estimate: null, error: '', accepted: false })
  const [attempt, setAttempt] = useState(0)
  const latest = useRef(load)
  useEffect(() => {
    latest.current = load
  })
  useEffect(() => {
    if (!key) return
    let stale = false
    setHad((last) => ({ ...last, key: '', error: '', accepted: false }))
    const timer = setTimeout(
      () =>
        latest.current().then(
          (estimate) => !stale && setHad({ key, estimate, error: '', accepted: false }),
          (e) => !stale && setHad({ key, estimate: null, error: errorText(t, e), accepted: false }),
        ),
      300,
    )
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [key, t, attempt])
  const retry = useCallback(() => setAttempt((n) => n + 1), [])
  const accept = useCallback(() => setHad((last) => ({ ...last, accepted: true })), [])
  return { ...costNow(had, key), retry, accept }
}

/** The estimate failed: count again, or start without it. */
export function EstimateFailed({ cost }: { cost: Pick<Cost, 'error' | 'accepted' | 'retry' | 'accept'> }) {
  const { t } = useI18n()
  return (
    <div className="stack" role="status">
      <div className="error">
        {t('run.estimate.failed')} {cost.error}
      </div>
      {cost.accepted && <div>{t('run.estimate.accepted')}</div>}
      <div className="row wrap">
        <button type="button" className="btn small" onClick={cost.retry}>
          {t('run.estimate.retry')}
        </button>
        {!cost.accepted && (
          <button type="button" className="btn small" onClick={cost.accept}>
            {t('run.estimate.accept')}
          </button>
        )}
      </div>
    </div>
  )
}

/** How many requests and tokens, or why there will be none. `line`: without a heading above (LOR-108). */
function EstimateBody({ estimate, line = false }: { estimate: Estimate; line?: boolean }) {
  const { t } = useI18n()
  if (estimate.requests === 0) return t(estimate.cached ? 'run.estimate.free' : 'run.estimate.none')
  return t(line ? 'run.estimate.line' : 'run.estimate.body', {
    requests: estimate.requests,
    input: estimate.input_tokens.toLocaleString(),
    output: estimate.output_tokens.toLocaleString(),
  })
}

/** The same estimate in one line, for repeating an action whose result is on screen (LOR-107). */
export function EstimateLine({ cost }: { cost: Cost }) {
  const { t } = useI18n()
  const { estimate, counting, error } = cost
  if (error) return <EstimateFailed cost={cost} />
  return (
    <p className="faint small estimate-line">
      {counting || !estimate ? (
        `${t('run.estimate')}: ${t('run.estimate.loading')}`
      ) : (
        <EstimateBody estimate={estimate} line />
      )}
    </p>
  )
}

/** `chosen`: false while no chapter is ticked. */
export default function EstimateNotice({ cost, chosen }: { cost: Cost; chosen: boolean }) {
  const { t } = useI18n()
  const { estimate, counting, error } = cost
  return (
    <div className={`notice estimate ${counting ? 'counting' : ''}`}>
      <b>{t('run.estimate')}</b>
      {!chosen ? (
        <div>{t('error.no_chapters_selected')}</div>
      ) : error ? (
        <EstimateFailed cost={cost} />
      ) : !estimate ? (
        <div>{t('run.estimate.loading')}</div>
      ) : (
        <>
          <div><EstimateBody estimate={estimate} /></div>
          {estimate.cached > 0 && estimate.requests > 0 && (
            <div>{t('run.estimate.cached', { n: estimate.cached })}</div>
          )}
          {estimate.requests > 0 && <div className="muted small">{t('run.estimate.note')}</div>}
        </>
      )}
    </div>
  )
}
