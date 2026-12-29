// How long something has been going on, by the server's count (LOR-19).
import { useEffect, useState } from 'react'
import type { Translate } from './i18n'

/** "1 ч 5 мин", "12 мин 30 с", "40 с". */
export function duration(seconds: number, t: Translate): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  if (h) return t('time.hm', { h, m })
  if (m) return t('time.ms', { m, s })
  return t('time.s', { s })
}

/** Seconds that keep running between the server's answers; `seconds` is its last count. */
export function useElapsed(seconds: number): number {
  const [start, setStart] = useState(() => Date.now() - seconds * 1000)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    // The answers come a little late and rounded: only a real difference moves the clock.
    const told = Date.now() - seconds * 1000
    setStart((had) => (Math.abs(told - had) > 3000 ? told : had))
  }, [seconds])
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  return Math.max(0, Math.floor((now - start) / 1000))
}
