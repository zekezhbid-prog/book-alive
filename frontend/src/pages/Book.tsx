import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, ApiError, peek, type Chapter, type EntityBrief, type EntityKind, type Project } from '../api'
import ChapterEditor, { type EditorControl } from '../components/ChapterEditor'
import ChapterReader, { type NamedEntity } from '../components/ChapterReader'
import Loading from '../components/Loading'
import ProjectHeader from '../components/ProjectHeader'
import ReviewPanel from '../components/ReviewPanel'
import ProjectNav from '../components/ProjectNav'
import { CloseIcon, ImageIcon, PenIcon } from '../components/icons'
import VersionsPanel from '../components/VersionsPanel'
import { askDelete } from '../dialogs'
import { errorText, useI18n } from '../i18n'
import { savesSettled } from '../saveQueue'
import { leaveSide, saveView, useSide, useView, type View } from '../view'
import IconButton from '../components/IconButton'

export default function Book() {
  const { t } = useI18n()
  const { projectId = '', chapterId } = useParams()
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  // Shown at once when the book was open before; the server's answer replaces it.
  const [chapter, setChapter] = useState<Chapter | null>(() => {
    const id = chapterId ?? peek.project(projectId)?.chapters[0]?.id
    return (id && peek.chapter(id)) || null
  })
  // Bumped whenever chapter text may have changed on the server behind the editor's back
  // (rollback, merge, split): the open chapter is refetched and its component remounted.
  const [epoch, setEpoch] = useState(0)
  const [names, setNames] = useState<NamedEntity[]>([])
  const [error, setError] = useState('')
  const [project, setProject] = useState<Project | null>(() => peek.project(projectId) ?? null)
  const view = useView({ id: projectId, mode: project?.mode ?? 'writer' })
  const [side, setSide] = useSide(projectId)
  // Крестик и переход к тексту закрывают панель, не раскрывая чат.
  const closeSide = () => setSide('chat')
  useEffect(() => () => leaveSide(projectId), [projectId])
  const editor = useRef<EditorControl | null>(null)

  const fail = useCallback((e: unknown) => setError(errorText(t, e)), [t])
  const reloadProject = useCallback(
    () => api.project(projectId).then(setProject).catch(fail),
    [projectId, fail],
  )
  useEffect(() => {
    reloadProject()
    const named = (kind: EntityKind) => (list: EntityBrief[]) =>
      list.map(({ id, name, aliases, blurb, cover }) => ({ id, kind, names: [name, ...aliases], blurb, cover }))
    Promise.all([
      api.entities(projectId, 'character').then(named('character')),
      api.entities(projectId, 'location').then(named('location')),
      api.entities(projectId, 'item').then(named('item')),
    ]).then((lists) => setNames(lists.flat()), fail)
  }, [reloadProject, projectId, fail])

  // The URL may name a chapter that no longer exists (deleted, merged, rolled back).
  const activeId = project?.chapters.some((c) => c.id === chapterId)
    ? chapterId
    : project?.chapters[0]?.id
  useEffect(() => {
    if (!project) return
    if (!activeId) return setChapter(null)
    let stale = false
    api.chapter(activeId).then(
      (loaded) => !stale && setChapter(loaded),
      (e) => {
        if (stale) return
        if (e instanceof ApiError && e.code === 'chapter_not_found') reloadProject()
        else fail(e)
      },
    )
    return () => {
      stale = true
    }
    // `project` itself is left out on purpose: autosave refreshes it on every pause in typing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, epoch, project === null, fail, reloadProject])

  if (error && !project) return <main className="page error">{error}</main>
  if (!project) return <Loading />

  // A link to a paragraph (a quote on a card, a citation in the chat, a search hit) is
  // shown in the reading view even in a writer project: the editor cannot highlight.
  const highlighted = searchParams.has('p') ? Number(searchParams.get('p')) : undefined
  const writerView = project.mode === 'writer' && view === 'writer'
  const writing = writerView && highlighted === undefined
  const shown = chapter?.id === activeId ? chapter : null
  // The panels follow the header buttons, which show for the saved writer view: they open
  // beside the highlighted paragraph too.
  const sidePanel = writerView && (side === 'versions' || side === 'review')
  const open = (id: string) => navigate(`/projects/${projectId}/chapters/${id}`)
  const setView = async (next: View) => {
    // The other view is drawn from what the server has, so the draft must be there first.
    await savesSettled()
    saveView(projectId, next)
    // Choosing a view by hand leaves the paragraph link behind.
    if (highlighted !== undefined && activeId) open(activeId)
  }
  const afterStructureChange = async (goTo?: string) => {
    setError('')
    await reloadProject()
    if (goTo) open(goTo)
    else if (activeId) {
      // The editor takes its text once, when it mounts: it must remount with the new text,
      // not with the copy this page held before the change.
      try {
        setChapter(await api.chapter(activeId))
      } catch {
        /* the effect below fetches it again and reports the error */
      }
    }
    setEpoch((n) => n + 1)
  }
  // Up, down and the bin beside each chapter in the list; the open chapter stays open.
  const moveChapter = async (id: string, delta: number) => {
    const ids = project.chapters.map((c) => c.id)
    const index = ids.indexOf(id)
    if (index < 0 || index + delta < 0 || index + delta >= ids.length) return
    ids.splice(index, 1)
    ids.splice(index + delta, 0, id)
    try {
      await editor.current?.flush()
      await api.reorder(project.id, ids)
      await afterStructureChange(activeId)
    } catch (e) {
      fail(e)
    }
  }
  const deleteChapter = async (id: string) => {
    const name = project.chapters.find((c) => c.id === id)?.title || t('book.untitled')
    if (!(await askDelete(t('chapter.delete.confirm', { title: name })))) return
    try {
      if (id === activeId) await editor.current?.discard()
      else await editor.current?.flush()
      await api.deleteChapter(id)
      await afterStructureChange(id === activeId ? undefined : activeId)
    } catch (e) {
      fail(e)
    }
  }
  const addChapter = async () => {
    try {
      const created = await api.createChapter(projectId, '', activeId)
      await afterStructureChange(created.id)
    } catch (e) {
      fail(e)
    }
  }

  return (
    <>
      <ProjectHeader project={project} chat={{ chapterId: activeId, canSuggest: writing }}>
        {project.mode === 'writer' && (
          <div className="segmented icons" role="group">
            {(['writer', 'illustrator'] as const).map((option) => (
              <button
                key={option}
                className={(writing ? 'writer' : 'illustrator') === option ? 'active' : ''}
                title={t(`book.view.${option}`)}
                aria-label={t(`book.view.${option}`)}
                aria-pressed={(writing ? 'writer' : 'illustrator') === option}
                onClick={() => setView(option)}
              >
                {option === 'writer' ? <PenIcon /> : <ImageIcon />}
                {/* The mode decides which tabs there are, so it is named (LOR-32). */}
                <span className="view-label">{t(`book.view.${option}`)}</span>
              </button>
            ))}
          </div>
        )}
      </ProjectHeader>
      {/* The writer's checks and versions open beside the text; the chat floats over all pages. */}
      {/* On a phone the reading view is a page of its own: a chapter named in the address
          hides the list, the cross goes back to the list alone (owner's notes 27.11). */}
      <div
        className={`workspace ${sidePanel ? 'with-side' : ''} ${
          writing ? '' : chapterId ? 'reading-open' : 'reading-closed'
        }`}
      >
        <ProjectNav
          project={project}
          activeChapter={activeId}
          onAddChapter={writing ? addChapter : undefined}
          onMoveChapter={writing ? moveChapter : undefined}
          onDeleteChapter={writing ? deleteChapter : undefined}
        />

        <section className="reading">
          {error && <p className="error">{error}</p>}
          {project.split_method === 'sections' && !writing && (
            <p className="notice">{t('book.split.sections')}</p>
          )}
          {!activeId && <p className="muted">{t(writing ? 'book.empty.writer' : 'book.empty.reader')}</p>}
          {shown && writing && (
            <ChapterEditor
              key={`${shown.id}:${epoch}`}
              chapter={shown}
              control={editor}
              single={project.chapters.length <= 1}
              // Keeps this page's copy current, so a later remount starts from the saved text.
              onSaved={(saved) => {
                setChapter(saved)
                reloadProject()
              }}
              onError={fail}
            />
          )}
          {shown && !writing && (
            <ChapterReader
              key={`${shown.id}:${epoch}`}
              project={project}
              chapter={shown}
              names={names}
              highlighted={highlighted}
              found={searchParams.get('q') ?? undefined}
              onError={fail}
              onChanged={(changed) => {
                setChapter(changed)
                reloadProject()
              }}
            />
          )}
        </section>

        {sidePanel && (
          <aside className="side">
            <IconButton
              label={t('app.close')} small className="side-close"
              onClick={closeSide}
            >
              <CloseIcon />
            </IconButton>
            {side === 'versions' ? (
              <VersionsPanel project={project} onChanged={() => afterStructureChange()} onError={fail} />
            ) : (
              <ReviewPanel
                project={project}
                chapterId={activeId}
                onClose={closeSide}
                onChanged={() => afterStructureChange()}
              />
            )}
          </aside>
        )}
      </div>
    </>
  )
}
