import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, sectionOf, type Chapter, type EntityKind, type Project } from '../api'
import { useI18n, type MessageKey } from '../i18n'
import { markMatches } from '../markMatches'
import SceneProposalsDialog from './SceneProposals'
import { ChevronIcon, ClapperIcon, CloseIcon, LockIcon } from './icons'
import { shownTitle } from '../chapterTitle'
import IconButton from './IconButton'

/** A point on the screen: the middle of the button's top edge. */
interface Spot {
  x: number
  y: number
}

/** Just under the selection, or above it near the bottom; null (the old place at the bottom
 * of the screen) when the selection is taller than the screen, out of sight or gone. */
function spotOf(selection: Selection | null): Spot | null {
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null
  const box = selection.getRangeAt(0).getBoundingClientRect()
  if (box.bottom < 0 || box.top > window.innerHeight) return null
  const button = 52
  const below = box.bottom + 10
  const above = box.top - 10 - button
  const y = below + button <= window.innerHeight ? below : above >= 8 ? above : null
  if (y === null) return null
  const x = Math.min(Math.max(box.left + box.width / 2, 110), window.innerWidth - 110)
  return { x, y }
}

export interface NamedEntity {
  id: string
  kind: EntityKind
  names: string[]
  blurb?: string
  cover?: string
}

interface Props {
  project: Project
  chapter: Chapter
  /** Known characters and locations: their names in the text link to the cards. */
  names: NamedEntity[]
  highlighted?: number
  /** The search that led here: its matches are marked in the text. */
  found?: string
  onError: (error: unknown) => void
  /** The chapter was closed to AI or opened again. */
  onChanged?: (chapter: Chapter) => void
}

/** The chapter as read: nothing in it can be changed here, only scenes picked from it. */
export default function ChapterReader({
  project,
  chapter,
  names,
  highlighted,
  found,
  onError,
  onChanged,
}: Props) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const [splitting, setSplitting] = useState(false)
  // Paragraphs covered by the current text selection: a scene the user can mark.
  const [picked, setPicked] = useState<[number, number] | null>(null)
  // Where "Make a scene" stands: right under the selection, not at the bottom of the screen (LOR-36).
  const [spot, setSpot] = useState<Spot | null>(null)
  const target = useRef<HTMLParagraphElement>(null)
  const paragraphs = chapter.text ? chapter.text.split('\n\n') : []
  const place = project.chapters.findIndex((c) => c.id === chapter.id)
  const previous = place > 0 ? project.chapters[place - 1] : undefined
  const next = place >= 0 ? project.chapters[place + 1] : undefined
  const linker = useMemo<Linker>(() => {
    const link = buildLinker(project.id, names)
    return (text, key) => markMatches(text, found, (part, sub) => link(part, `${key}${sub}`))
  }, [project.id, names, found])

  const article = useRef<HTMLElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  // Set by the arrows below: the bar was pinned (the text scrolled past the chapter's top).
  const { state, key } = useLocation()
  const pinned = (state as { pinned?: boolean } | null)?.pinned === true
  // При повторном «Открыть место» адрес тот же, но читатель уже мог прокрутить текст.
  const jump = highlighted === undefined ? undefined : key
  useEffect(() => {
    const still = !!article.current && getComputedStyle(article.current).position === 'fixed'
    // On a phone only the text moves: scrollIntoView would also shift the page under the
    // still window (owner's notes 27.11, item 24).
    if (target.current && still && scroller.current) {
      const box = scroller.current
      const top = target.current.getBoundingClientRect().top - box.getBoundingClientRect().top
      box.scrollTop += top - box.clientHeight / 2 + target.current.offsetHeight / 2
      return
    }
    if (target.current) return target.current.scrollIntoView({ block: 'center' })
    // A phone scrolls the text inside the chapter: a new chapter starts at its top.
    if (scroller.current) scroller.current.scrollTop = 0
    if (still) return
    // Leafed on from the pinned bar (owner's notes 27.11): while the next chapter loaded the
    // page was short and the scroll fell back to the top; the new text starts under the bar.
    if (pinned || (article.current?.getBoundingClientRect().top ?? 0) < 0)
      article.current?.scrollIntoView({ block: 'start' })
  }, [highlighted, chapter.id, jump, pinned])

  const readSelection = () => {
    const selection = window.getSelection()
    const paragraphOf = (node: Node | null) =>
      (node instanceof Element ? node : node?.parentElement)?.closest<HTMLElement>('p[data-index]')
    const first = paragraphOf(selection?.anchorNode ?? null)
    const last = paragraphOf(selection?.focusNode ?? null)
    if (!selection || selection.isCollapsed || !first || !last) return setPicked(null)
    const range = [Number(first.dataset.index), Number(last.dataset.index)].sort((a, b) => a - b)
    setPicked([range[0], range[1]])
    setSpot(spotOf(selection))
  }
  // The page or the chapter scrolls: the button follows the selection.
  const hasPick = picked !== null
  useEffect(() => {
    if (!hasPick) return
    const move = () => setSpot(spotOf(window.getSelection()))
    window.addEventListener('scroll', move, true)
    window.addEventListener('resize', move)
    return () => {
      window.removeEventListener('scroll', move, true)
      window.removeEventListener('resize', move)
    }
  }, [hasPick])
  const togglePrivate = () =>
    api.updateChapter(chapter.id, { private: !chapter.private }).then((c) => onChanged?.(c), onError)
  const markScene = async () => {
    if (!picked) return
    await api
      .markScene(chapter.id, picked[0], picked[1])
      .then((scene) => navigate(`/projects/${project.id}/scenes/${scene.id}`), onError)
  }

  const single = project.chapters.length <= 1
  const first = project.chapters[0]
  const last = project.chapters[project.chapters.length - 1]
  const go = (to: { id: string } | undefined) => {
    if (!to || to.id === chapter.id) return
    const pinnedNow = (article.current?.getBoundingClientRect().top ?? 0) < 0
    navigate(`/projects/${project.id}/chapters/${to.id}`, { state: { pinned: pinnedNow } })
  }
  const leaf = (key: MessageKey, to: { id: string } | undefined, icon: ReactNode, label?: ReactNode) => (
    <IconButton
      label={t(key)} small
      disabled={!to || to.id === chapter.id}
      onClick={() => go(to)}
    >
      {icon}
      {label}
    </IconButton>
  )
  // An icon, the name is the tooltip (owner's notes 27.11, item 24).
  const splitLabel = t('scenes.split')
  const splitButton = (
    <IconButton
      label={splitLabel} small
      disabled={!paragraphs.length || chapter.private}
      onClick={() => setSplitting(true)}
    >
      <ClapperIcon />
    </IconButton>
  )
  // No text by the lock (owner's notes 27.11, item 24): the tooltip says the state, then what
  // a press does. The same words are its name for a screen reader (LOR-88); no `aria-pressed`:
  // "Open to AI, not pressed" would say the state twice, and differently.
  const privateHint = chapter.private
    ? `${t('chapter.private.on')}. ${t('chapter.private.do_open')}`
    : `${t('chapter.private.off')}. ${t('chapter.private.do_close')}`

  return (
    <article className="chapter" ref={article} onMouseUp={readSelection}>
      {/* On a phone this row stays pinned at the top while the text scrolls (owner's notes 27.11). */}
      <div className="chapter-tools chapter-bar">
        <span className="faint small" style={{ whiteSpace: 'nowrap' }}>{t('app.chars', { n: chapter.chars.toLocaleString() })}</span>
        <span className="spacer" />
        {/* Leaf through the book from the chapter itself (owner's notes 26.11 and 27.11). */}
        {/* Arrows only, the name is the tooltip (owner's notes 27.11, item 16); none in a
            book without chapters (owner's notes 05.12, item 168). */}
        {!single && (
          <>
            {leaf('chapter.first', first, <ChevronIcon dir="left" double />)}
            {leaf('chapter.prev', previous, <ChevronIcon dir="left" />)}
            {leaf('chapter.next', next, <ChevronIcon dir="right" />)}
            {leaf('chapter.last', last, <ChevronIcon dir="right" double />)}
          </>
        )}
        <IconButton
          label={privateHint} small on={chapter.private}
          onClick={togglePrivate}
        >
          <LockIcon open={!chapter.private} />
        </IconButton>
        {splitButton}
        <IconButton
          label={t(single ? 'chapter.close.single' : 'chapter.close')} small className="phone-only"
          onClick={() => navigate(`/projects/${project.id}`)}
        >
          <CloseIcon />
        </IconButton>
      </div>
      {/* On a phone the chapter fills the screen and only this part scrolls (owner's notes 27.11, item 16). */}
      <div className="chapter-scroll" ref={scroller}>
        {/* A book without chapters may have no heading at all (owner's notes 05.12, item 168). */}
        {!(single && !chapter.title) && <h2 className="chapter-title">{shownTitle(chapter.title, t)}</h2>}
        {paragraphs.map((paragraph, index) => (
          <p
            key={index}
            data-index={index}
            ref={index === highlighted ? target : undefined}
            className={index === highlighted ? 'highlighted' : ''}
          >
            {renderInline(paragraph, linker)}
          </p>
        ))}
      </div>
      {picked && (
        // onMouseDown: a click would clear the selection before it is read.
        <button
          className="btn primary floating"
          style={spot ? { top: spot.y, bottom: 'auto', left: spot.x, right: 'auto', margin: 0, transform: 'translateX(-50%)' } : undefined}
          onMouseDown={(e) => e.preventDefault()}
          onClick={markScene}
        >
          {t('scenes.mark')}
        </button>
      )}
      {splitting && (
        <SceneProposalsDialog
          chapterId={chapter.id}
          title={chapter.title}
          onClose={() => setSplitting(false)}
          onPicked={(sceneId) => navigate(`/projects/${project.id}/scenes/${sceneId}`)}
        />
      )}
    </article>
  )
}

type Linker = (text: string, keyPrefix: string) => ReactNode[]

/** The editor's only formatting, **bold** and *italic*, plus links on known names. */
function renderInline(text: string, link: Linker): ReactNode[] {
  return text.split(/(\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*)/).flatMap((part, i): ReactNode[] => {
    if (part.startsWith('**') && part.length > 4) return [<b key={i}>{link(part.slice(2, -2), `${i}`)}</b>]
    if (part.startsWith('*') && part.length > 2) return [<i key={i}>{link(part.slice(1, -1), `${i}`)}</i>]
    return link(part, `${i}`)
  })
}

const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/**
 * Finds names without any AI. Slavic names change their endings ("Анна", "Анны", "Анну"),
 * so a final vowel is dropped and up to three letters are allowed after the stem.
 */
function buildLinker(projectId: string, entities: NamedEntity[]): Linker {
  const targets = new Map<string, NamedEntity>()
  for (const entity of entities) {
    for (const name of entity.names) {
      const stem = name.trim().toLowerCase().replace(/(?<=.{3})[аяоеыиьйуюіaeo]$/, '')
      if (stem.length >= 3 && !targets.has(stem)) targets.set(stem, entity)
    }
  }
  if (!targets.size) return (text) => [text]
  // Longest first, so "Старый Тарас" wins over "Тарас".
  const stems = [...targets.keys()].sort((a, b) => b.length - a.length)
  const pattern = new RegExp(
    `(?<![\\p{L}\\p{N}])(${stems.map(escapeRegExp).join('|')})\\p{L}{0,3}(?![\\p{L}\\p{N}])`,
    'giu',
  )
  return (text, keyPrefix) => {
    const out: ReactNode[] = []
    let last = 0
    for (const match of text.matchAll(pattern)) {
      const entity = targets.get(match[1].toLowerCase())
      if (!entity) continue
      out.push(text.slice(last, match.index))
      out.push(
        <NameLink
          key={`${keyPrefix}:${match.index}:${entity.id}`}
          entity={entity}
          projectId={projectId}
          text={match[0]}
        />,
      )
      last = match.index + match[0].length
    }
    out.push(text.slice(last))
    return out
  }
}

// Краткая карточка берёт данные из уже загруженного списка. Касание сразу открывает ссылку.
function NameLink({ projectId, entity, text }: { projectId: string; entity: NamedEntity; text: string }) {
  const hint = useId()
  const [anchor, setAnchor] = useState<DOMRect | null>(null)
  const show = (link: HTMLAnchorElement) => {
    if (entity.cover || entity.blurb || text !== entity.names[0]) setAnchor(link.getBoundingClientRect())
  }

  useEffect(() => {
    if (!anchor) return
    const hide = () => setAnchor(null)
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') hide()
    }
    window.addEventListener('keydown', escape)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      window.removeEventListener('keydown', escape)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
    }
  }, [anchor])

  // Выносим подсказку за пределы прокручиваемого текста и оставляем место у края окна.
  const above = anchor && anchor.top > window.innerHeight / 2
  return (
    <>
      <Link
        className={`name ${entity.kind}`}
        to={`/projects/${projectId}/${sectionOf(entity.kind)}/${entity.id}`}
        aria-describedby={anchor ? hint : undefined}
        onPointerEnter={(e) => e.pointerType === 'mouse' && show(e.currentTarget)}
        onPointerLeave={() => setAnchor(null)}
        onFocus={(e) => e.currentTarget.matches(':focus-visible') && show(e.currentTarget)}
        onBlur={() => setAnchor(null)}
      >
        {text}
      </Link>
      {anchor && createPortal(
        <div
          id={hint}
          role="tooltip"
          className="name-preview row"
          style={{
            left: Math.max(12, Math.min(anchor.left, document.documentElement.clientWidth - 312)),
            ...(above ? { bottom: window.innerHeight - anchor.top + 8 } : { top: anchor.bottom + 8 }),
          }}
        >
          {entity.cover && <img src={entity.cover} alt="" />}
          <div className="grow">
            <b>{entity.names[0]}</b>
            {entity.blurb && <div className="small">{entity.blurb}</div>}
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}
