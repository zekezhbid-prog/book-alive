import { useEffect, useState, type ReactNode } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { api, peek, type EntityBrief, type EntityKind, type EntitySection, type Project, type SceneBrief } from '../api'
import { errorText, useI18n } from '../i18n'
import { ArrowDownIcon, ArrowUpIcon, BoldPlusIcon, PlusIcon, SparklesIcon, TrashIcon } from './icons'
import { AddCardDialog } from './AddCardDialog'
import { FoldMark } from './FoldHead'
import { shownTitle } from '../chapterTitle'
import IconButton from './IconButton'

type Section = 'chapters' | EntitySection | 'scenes'
const SECTIONS: Section[] = ['chapters', 'characters', 'locations', 'items', 'scenes']
const KIND: Record<EntitySection, EntityKind> = { characters: 'character', locations: 'location', items: 'item' }
const isCards = (s: Section): s is EntitySection => s in KIND

interface Props {
  project: Project
  /** The chapter shown on the book page (it falls back to the first one). */
  activeChapter?: string
  /** A page passes the list it keeps current itself, so a running search shows up here too. */
  characters?: EntityBrief[] | null
  locations?: EntityBrief[] | null
  items?: EntityBrief[] | null
  scenes?: SceneBrief[] | null
  /** Only while writing: adds a chapter after the open one. */
  onAddChapter?: () => void
  /** Only while writing: up, down and the bin, shown when the pointer is over a chapter. */
  onMoveChapter?: (id: string, delta: number) => void
  onDeleteChapter?: (id: string) => void
}

/**
 * The list of the open part of the book (chapters, characters, locations, items or scenes) in a
 * column on the left. The parts themselves are the tabs of the top bar.
 */
export default function ProjectNav({ project, activeChapter, onAddChapter, onMoveChapter, onDeleteChapter, ...given }: Props) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  const { entityId, sceneId } = useParams()
  const base = `/projects/${project.id}`
  const inSceneWindow = !!sceneId || new URLSearchParams(search).has('episode')
  // The search dialogs start from the chapter the user was last reading.
  useEffect(() => {
    if (!activeChapter) return
    try {
      localStorage.setItem(`lastChapter:${project.id}`, activeChapter)
    } catch {
      /* private mode: the dialog falls back to the first chapter */
    }
  }, [activeChapter, project.id])
  const current: Section =
    SECTIONS.find((s) => s !== 'chapters' && pathname.startsWith(`${base}/${s}`)) ?? 'chapters'

  const [fetched, setFetched] = useState<{
    characters?: EntityBrief[]
    locations?: EntityBrief[]
    items?: EntityBrief[]
    scenes?: SceneBrief[]
  }>(() => ({
    // The last lists are shown at once (no blink when switching tabs), then refreshed.
    characters: peek.entities(project.id, 'character'),
    locations: peek.entities(project.id, 'location'),
    items: peek.entities(project.id, 'item'),
    scenes: peek.scenes(project.id),
  }))
  const [error, setError] = useState('')
  // A list the page passes in (even while it is still loading) is not fetched again here.
  const hasCharacters = given.characters !== undefined
  const hasLocations = given.locations !== undefined
  const hasItems = given.items !== undefined
  const hasScenes = given.scenes !== undefined
  useEffect(() => {
    const fail = (e: unknown) => setError(errorText(t, e))
    if (!hasCharacters)
      api.entities(project.id, 'character').then((characters) => setFetched((f) => ({ ...f, characters })), fail)
    if (!hasLocations)
      api.entities(project.id, 'location').then((locations) => setFetched((f) => ({ ...f, locations })), fail)
    if (!hasItems) api.entities(project.id, 'item').then((items) => setFetched((f) => ({ ...f, items })), fail)
    if (!hasScenes) api.scenes(project.id).then((scenes) => setFetched((f) => ({ ...f, scenes })), fail)
  }, [project.id, t, hasCharacters, hasLocations, hasItems, hasScenes])
  const characters = given.characters ?? fetched.characters
  const locations = given.locations ?? fetched.locations
  const items = given.items ?? fetched.items
  const scenes = given.scenes ?? fetched.scenes

  // Chapters whose scenes are folded away in the list; a click on the chapter title toggles.
  const [foldedChapters, setFoldedChapters] = useState<Set<string>>(new Set())
  const toggleChapter = (id: string) =>
    setFoldedChapters((folded) => {
      const next = new Set(folded)
      if (!next.delete(id)) next.add(id)
      return next
    })
  // On a phone the list is a drop-down under its heading, the page right below it (design
  // review 29.11, item 86); a pick closes it.
  const [listOpen, setListOpen] = useState(false)
  // Episodes of several scenes, folded by default (owner's notes 30.11, item 119): the one
  // with the open scene or the open episode starts open, and the arrow of an episode always
  // opens or folds just that episode, whatever is open on the page.
  const [episodeFold, setEpisodeFold] = useState<Map<string, boolean>>(new Map())
  const openEpisode = new URLSearchParams(search).get('episode') ?? ''
  const setEpisodeOpen = (id: string, open: boolean) =>
    setEpisodeFold((fold) => new Map(fold).set(id, open))

  // A card for someone the search has not reached yet, so pictures can be attached now.
  const [adding, setAdding] = useState<EntitySection | null>(null)
  const addCard = (section: EntitySection) => setAdding(section)
  const added = (section: EntitySection, created: EntityBrief) => {
    setAdding(null)
    setFetched((f) => {
      const list = f[section] ?? []
      // The server returns the existing card when the name is already taken.
      return { ...f, [section]: list.some((e) => e.id === created.id) ? list : [...list, created] }
    })
    navigate(`${base}/${section}/${created.id}`)
  }

  // One chapter is a book without chapters (a story, one text): no "chapters" in the list
  // until a second one is added (owner's notes 05.12, item 168).
  const single = project.chapters.length <= 1
  const body: Record<Section, ReactNode> = {
    chapters: (
      <>
        {project.chapters.map((item, index) => (
          <div key={item.id} className="chapter-row">
            <button
              className={`chapter-link ${current === 'chapters' && item.id === activeChapter ? 'active' : ''}`}
              onClick={() => navigate(`${base}/chapters/${item.id}`)}
            >
              {/* A title like "Глава 3" or "III" already carries its number. */}
              {!single && !/\d|^[IVXLC]+\b/.test(item.title) && <span className="chapter-num">{index + 1}</span>}
              <span className={item.title ? '' : 'faint'}>
                {single && !item.title ? t('book.whole') : shownTitle(item.title, t)}
              </span>
              {item.private && (
                <span className="faint" title={t('chapter.private.hint')}>
                  🔒
                </span>
              )}
              {project.changes?.edited.includes(item.id) || project.changes?.added.includes(item.id) ? (
                <span className="dot" title={t('versions.dirty')} />
              ) : null}
            </button>
            {onMoveChapter && onDeleteChapter && (
              <span className="chapter-row-actions">
                <IconButton label={t('chapter.up')} small className="row-action"
                  disabled={index === 0}
                  onClick={() => onMoveChapter(item.id, -1)}
                >
                  <ArrowUpIcon />
                </IconButton>
                <IconButton label={t('chapter.down')} small className="row-action"
                  disabled={index === project.chapters.length - 1}
                  onClick={() => onMoveChapter(item.id, 1)}
                >
                  <ArrowDownIcon />
                </IconButton>
                <IconButton label={t('chapter.delete')} danger small className="row-action"
                  onClick={() => onDeleteChapter(item.id)}
                >
                  <TrashIcon />
                </IconButton>
              </span>
            )}
          </div>
        ))}
        {onAddChapter && (
          <button className="nav-add" onClick={onAddChapter}>
            <PlusIcon /> {t('chapter.add')}
          </button>
        )}
      </>
    ),
    characters: cards('characters', characters),
    locations: cards('locations', locations),
    items: cards('items', items),
    scenes: (
      <>
        {scenes?.length === 0 && <p className="faint small nav-empty">{t('scenes.empty')}</p>}
        {/* A tree: chapter, then episode, then scene; an episode of one scene is not a
            level of its own, its scene sits right under the chapter (items 69, 70). */}
        {scenes?.map((item, i) => {
          const grouped = item.episode_size > 1
          const folded = foldedChapters.has(item.chapter_id)
          const episodeOpen =
            episodeFold.get(item.episode_id) ??
            (openEpisode === item.episode_id || scenes.some((s) => s.episode_id === item.episode_id && s.id === sceneId))
          return (
            <div key={item.id}>
              {item.chapter_id !== scenes[i - 1]?.chapter_id && (
                <button
                  className="nav-group"
                  aria-expanded={!folded}
                  onClick={() => toggleChapter(item.chapter_id)}
                >
                  <span className="nav-group-chevron">{folded ? '▸' : '▾'}</span>
                  <span className="grow">{item.chapter_title || t('book.untitled')}</span>
                </button>
              )}
              {grouped && item.episode_id !== scenes[i - 1]?.episode_id && (
                <div className="row nav-episode" hidden={folded}>
                  <button
                    className="nav-episode-fold"
                    aria-expanded={episodeOpen}
                    title={t(episodeOpen ? 'episode.fold' : 'episode.unfold')}
                    aria-label={t(episodeOpen ? 'episode.fold' : 'episode.unfold')}
                    onClick={() => setEpisodeOpen(item.episode_id, !episodeOpen)}
                  >
                    {episodeOpen ? '▾' : '▸'}
                  </button>
                  <button
                    className={`chapter-link entity-link grow ${openEpisode === item.episode_id && !sceneId ? 'active' : ''}`}
                    onClick={() => {
                      setEpisodeOpen(item.episode_id, true)
                      // One scene or episode open at a time (owner's notes 05.12, item 148):
                      // from another one, it takes its place in the history.
                      navigate(`${base}/scenes?episode=${item.episode_id}`, { replace: inSceneWindow })
                    }}
                  >
                    <span>{item.episode_title || t('book.untitled')}</span>
                    <span className="faint small">{item.episode_size}</span>
                  </button>
                </div>
              )}
              <button
                className={`chapter-link entity-link ${grouped ? 'nav-in-episode' : 'nav-in-chapter'} ${item.id === sceneId ? 'active' : ''}`}
                hidden={folded || (grouped && !episodeOpen)}
                onClick={() => navigate(`${base}/scenes/${item.id}`, { replace: !!sceneId })}
              >
                <span>{grouped ? t('scene.number', { n: item.position + 1 }) : item.title || t('book.untitled')}</span>
                {item.stale && <span className="dot" title={t('scene.stale')} />}
                {/* The tick and the owner's star each in a place of its own on the right, so
                    they never overlap and the titles line up (owner's notes 30.11, item 118). */}
                <span className="nav-mark has-prompt" title={item.has_prompt ? t('scenes.has_prompt') : undefined}>
                  {item.has_prompt ? '✓' : ''}
                </span>
                <span className="nav-mark starred" title={item.starred ? t('scenes.starred') : undefined}>
                  {item.starred ? '★' : ''}
                </span>
              </button>
            </div>
          )
        })}
      </>
    ),
  }

  function cards(section: EntitySection, list?: EntityBrief[] | null) {
    const link = (item: EntityBrief) => (
      <button
        key={item.id}
        className={`chapter-link entity-link ${item.uncertain ? 'uncertain' : ''} ${current === section && item.id === entityId ? 'active' : ''}`}
        title={item.uncertain ? t('entities.uncertain.hint') : undefined}
        onClick={() => navigate(`${base}/${section}/${item.id}`)}
      >
        <span>
          {item.uncertain && <span className="uncertain-mark">? </span>}
          {item.name}
        </span>
        {item.stale && <span className="dot" title={t('entities.stale.hint')} />}
        <span className="faint small">{item.chapters}</span>
      </button>
    )
    const doubtful = list?.filter((item) => item.uncertain) ?? []
    return (
      <>
        {/* 30.11, item 107: an empty section says so and how cards appear. */}
        {list?.length === 0 && (
          <div className="nav-empty">
            <p className="faint small">{t(`nav.empty.${section}`)}</p>
            <p className="faint small">{t('nav.empty.hint')}</p>
          </div>
        )}
        {list?.filter((item) => !item.uncertain).map(link)}
        {/* No proper name or a group: probably someone already known, waiting for a merge. */}
        {doubtful.length > 0 && (
          <>
            <p className="nav-subhead" title={t('entities.uncertain.hint')}>
              {t('entities.uncertain')}
            </p>
            {doubtful.map(link)}
          </>
        )}
      </>
    )
  }

  /** Beside the list's heading, where they are seen at once: add by hand or find in the book. */
  function cardActions(section: EntitySection) {
    return (
      <span className="nav-actions">
        <button
          className="btn primary nav-action"
          title={t(`nav.add.${section}`)}
          aria-label={t(`nav.add.${section}`)}
          onClick={() => addCard(section)}
        >
          <BoldPlusIcon />
        </button>
        {/* AI reads the chosen chapters and fills the list; the dialog opens on the section's page. */}
        <button
          className="btn primary nav-action"
          title={t(`nav.find.${section}`)}
          aria-label={t(`nav.find.${section}`)}
          onClick={() => navigate(`${base}/${section}?find=1`)}
        >
          <SparklesIcon />
        </button>
      </span>
    )
  }

  return (
    <aside className="project-nav">
      <div className={`nav-list${listOpen ? ' open' : ''}`}>
        {error && <p className="error small">{error}</p>}
        <div className="nav-list-head">
          <h4>{t(current === 'chapters' && single ? 'nav.book' : `nav.${current}`)}</h4>
          {isCards(current) && cardActions(current)}
          <IconButton
            label={t(listOpen ? 'nav.list.hide' : 'nav.list.show')} className="phone-only nav-list-toggle"
            aria-expanded={listOpen}
            onClick={() => setListOpen(!listOpen)}
          >
            <FoldMark open={listOpen} />
          </IconButton>
        </div>
        <nav
          onClick={(e) => {
            if ((e.target as HTMLElement).closest('.chapter-link')) setListOpen(false)
          }}
        >
          {body[current]}
        </nav>
      </div>
      {adding && (
        <AddCardDialog
          projectId={project.id}
          kind={KIND[adding]}
          onClose={() => setAdding(null)}
          onCreated={(created) => added(adding, created)}
        />
      )}
    </aside>
  )
}
