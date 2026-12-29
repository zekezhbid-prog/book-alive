// Long work of the server followed by a page (LOR-19): the checks, the beta reader, the video
// prompt. The work goes on without the page; a page opened again finds it by asking.
import { useEffect, useRef, useState } from 'react'
import type { JobState } from './api'

const POLL_MS = 2000

/** What a page does after one more answer about the job it follows. */
export function nextStep(id: string, answer: JobState | null): 'wait' | 'end' | 'lost' {
  if (!answer) return 'lost' // the server was restarted: it no longer knows of the job
  return answer.id === id && !answer.running ? 'end' : 'wait'
}

const pollPause = () => new Promise<void>((resolve) => setTimeout(resolve, POLL_MS))

/** The first answer about a job: a request that failed is repeated until one succeeds or the
 * search is stopped (then null). `late`: it took more than one try. */
export async function findJob(
  load: () => Promise<JobState | null>,
  search: { stopped: boolean },
  pause: () => Promise<void> = pollPause,
): Promise<{ job: JobState | null; late: boolean } | null> {
  for (let late = false; !search.stopped; late = true) {
    try {
      const job = await load()
      return search.stopped ? null : { job, late }
    } catch {
      await pause() // the page's own requests report a lost connection
    }
  }
  return null
}

/** The job going on now and a way to follow one just started. `key` is what it belongs to (a
 * book, a scene). `onEnd` gets the finished job, or null when the server lost it; for a page
 * opened after the end only a failure is reported, a result is in its usual place. */
export function useJob(
  key: string,
  load: () => Promise<JobState | null>,
  onEnd: (job: JobState | null) => void,
): [JobState | null, (job: JobState) => void] {
  const [job, setJob] = useState<JobState | null>(null)
  const latest = useRef({ load, onEnd })
  useEffect(() => {
    latest.current = { load, onEnd }
  })
  const searching = useRef({ stopped: false })
  useEffect(() => {
    const search = { stopped: false }
    searching.current = search
    setJob(null)
    void findJob(() => latest.current.load(), search).then((found) => {
      if (!found?.job) return
      if (found.job.running) setJob(found.job)
      // Found late, the work may have ended after the page loaded its data: show the result.
      else if (found.job.error || found.late) latest.current.onEnd(found.job)
    })
    return () => {
      search.stopped = true
    }
  }, [key])
  const follow = (started: JobState) => {
    searching.current.stopped = true // a job just started is the one to follow
    setJob(started)
  }
  const id = job?.id
  useEffect(() => {
    if (!id) return
    let stale = false
    let timer = 0
    const poll = async () => {
      try {
        const answer = await latest.current.load()
        if (stale) return
        const step = nextStep(id, answer)
        if (step !== 'wait') {
          setJob(null)
          latest.current.onEnd(step === 'end' ? answer : null)
          return
        }
        setJob(answer)
      } catch {
        /* the connection dropped for a moment: the work goes on, ask again */
      }
      if (!stale) timer = window.setTimeout(poll, POLL_MS)
    }
    timer = window.setTimeout(poll, POLL_MS)
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [id])
  return [job, follow]
}
