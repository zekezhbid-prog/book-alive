// Where the user was, for every step of the browser history (owner's notes 30.11, item 113):
// the page and how far it was scrolled. A card's ✕ goes back to the step it was opened from
// (a chapter's text, another card, a scene, a list, the search) and that step comes back
// scrolled as it was; the browser's Back button restores the scroll the same way.
import { useEffect } from 'react'
import { useLocation, useNavigate, useNavigationType } from 'react-router-dom'

type Spot = { path: string; scroll: Record<string, number> }

const STORE = 'lorebook:spots'
// The parts of the page that scroll: the reading column, a chapter's text on a phone, the window.
const SCROLLERS = ['.reading', '.chapter-scroll']

function load(): Record<number, Spot> {
  try {
    return JSON.parse(sessionStorage.getItem(STORE) || '{}')
  } catch {
    return {}
  }
}

const spots: Record<number, Spot> = load()
const save = () => {
  try {
    sessionStorage.setItem(STORE, JSON.stringify(spots))
  } catch {
    // A full or blocked storage only loses the memory of scroll positions.
  }
}

/** The step of the history the page is on; React Router keeps it in the history state. */
const step = (): number => window.history.state?.idx ?? 0

function measure(): Record<string, number> {
  const out: Record<string, number> = { window: window.scrollY }
  for (const selector of SCROLLERS) {
    const element = document.querySelector(selector)
    if (element) out[selector] = element.scrollTop
  }
  return out
}

/** The content comes from the server a moment later, so a few tries until it is tall enough. */
function restore(scroll: Record<string, number>) {
  let tries = 0
  const apply = () => {
    let done = true
    for (const [selector, top] of Object.entries(scroll)) {
      if (selector === 'window') {
        window.scrollTo(0, top)
        if (Math.abs(window.scrollY - top) > 2) done = false
        continue
      }
      const element = document.querySelector(selector)
      if (!element) {
        done = false
        continue
      }
      element.scrollTop = top
      if (Math.abs(element.scrollTop - top) > 2) done = false
    }
    if (!done && ++tries < 30) window.setTimeout(apply, 100)
  }
  window.requestAnimationFrame(apply)
}

/** Mounted once in the app: notes every step and its scroll, restores it on Back. */
export function useSpotMemory() {
  const location = useLocation()
  const type = useNavigationType()
  const path = location.pathname + location.search
  useEffect(() => {
    const here = step()
    const known = spots[here]?.path === path ? spots[here] : undefined
    if (type === 'POP' && known) restore(known.scroll)
    spots[here] = { path, scroll: known?.scroll ?? {} }
    save()
  }, [path, type])
  useEffect(() => {
    let queued = false
    const onScroll = () => {
      if (queued) return
      queued = true
      window.requestAnimationFrame(() => {
        queued = false
        const spot = spots[step()]
        if (spot && spot.path === window.location.pathname + window.location.search) {
          spot.scroll = measure()
          save()
        }
      })
    }
    document.addEventListener('scroll', onScroll, { capture: true, passive: true })
    return () => document.removeEventListener('scroll', onScroll, { capture: true })
  }, [])
}

/** The step a card was opened from: the nearest earlier one outside the card's own address
 *  (steps inside the card, like a tick in its address, are skipped). */
export function entryStep(history: Record<number, Spot>, here: number, cardPath: string): number | null {
  for (let i = here - 1; i >= 0; i--) {
    const spot = history[i]
    if (!spot) return null
    if (!spot.path.startsWith(cardPath)) return i
  }
  return null
}

/** The card's ✕: back to where it was opened from, or to `fallback` for a pasted link. */
export function useCardClose(cardPath: string, fallback: string) {
  const navigate = useNavigate()
  return () => {
    const here = step()
    const back = entryStep(spots, here, cardPath)
    if (back === null) navigate(fallback)
    else navigate(back - here)
  }
}

/** The ✕ of a scene or an episode (owner's notes 05.12, item 148): one level up, the
 *  scene's episode or the tiles of all scenes, whatever it was opened from. When the step
 *  before is that very page it is gone back to (with its scroll); otherwise the page is put
 *  in place of the closed one, so windows never pile up behind each other. */
export function useCardUp(target: string) {
  const navigate = useNavigate()
  return () => {
    const here = step()
    if (here > 0 && spots[here - 1]?.path === target) navigate(-1)
    else navigate(target, { replace: true })
  }
}
