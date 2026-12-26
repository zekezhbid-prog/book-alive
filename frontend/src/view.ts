import { useSyncExternalStore } from 'react'
import type { Project } from './api'

export type View = 'writer' | 'illustrator'
export type Side = 'chat' | 'review' | 'versions'

const listeners = new Set<() => void>()
const changed = () => listeners.forEach((fn) => fn())
const subscribe = (fn: () => void) => {
  listeners.add(fn)
  return () => void listeners.delete(fn)
}
const read = (key: string) => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
const write = (key: string, value: string) => {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* private mode: the choice lasts until the page is reloaded only */
  }
  changed()
}

/** The chosen way of working on a writer's book. A book that was only uploaded is always
 * worked on as an illustrator. */
export function currentView(project: Pick<Project, 'id' | 'mode'>): View {
  if (project.mode !== 'writer') return 'illustrator'
  return read(`view:${project.id}`) === 'illustrator' ? 'illustrator' : 'writer'
}
export const saveView = (projectId: string, view: View) => write(`view:${projectId}`, view)

/** Reactive version of `currentView`, for components that must follow the switch. */
export function useView(project: Pick<Project, 'id' | 'mode'>): View {
  return useSyncExternalStore(subscribe, () => currentView(project))
}

/** A phone or a tablet held upright: there the panel covers the whole chapter (castle.css). */
const covering = () => window.matchMedia('(max-width: 900px)').matches

// The panel of each book, by its key. A computer starts from the one kept in the browser; where
// it covers the chapter the page opens with the text in sight (LOR-91).
const sides = new Map<string, string | null>()
const readSide = (key: string) => {
  if (!sides.has(key)) sides.set(key, covering() ? null : read(key))
  return sides.get(key) ?? null
}
const writeSide = (key: string, side: Side) => {
  sides.set(key, side)
  write(key, side)
}

/** Leaving the book with a covering panel open closes it, so the next visit shows the text. */
export function leaveSide(projectId: string) {
  const book = `/projects/${projectId}`
  // Still on the book's pages: only the chapter changed (or React's repeated mount in development).
  if (location.pathname === book || location.pathname.startsWith(`${book}/chapters/`)) return
  if (covering()) writeSide(`side:${projectId}`, 'chat')
}

/** What the right-hand panel of the book page shows; the top bar buttons set it. */
export function useSide(projectId: string): [Side, (side: Side) => void] {
  const key = `side:${projectId}`
  // The chat is one choice for all books, this panel is each book's own: a book left with its
  // panel open must not squeeze the text beside a chat opened in another one (LOR-38).
  const value = useSyncExternalStore(subscribe, () => (read('chat:open') === '1' ? 'chat' : readSide(key)))
  const side: Side = value === 'review' || value === 'versions' ? value : 'chat'
  return [
    side,
    (next) => {
      // One panel on the right at a time: the checklist or versions fold the chat away.
      if (next !== 'chat') write('chat:open', '0')
      writeSide(key, next)
    },
  ]
}

/** Whether the book chat is unfolded on the right. One choice for every page of every book:
 * the reader who keeps it open keeps it open while moving between sections. */
export function useChatOpen(): [boolean, (open: boolean) => void] {
  const open = useSyncExternalStore(subscribe, () => read('chat:open') === '1')
  return [open, (next) => write('chat:open', next ? '1' : '0')]
}
