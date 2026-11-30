import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  api,
  peek,
  sectionOf,
  isAngle,
  type ChapterBrief,
  type EntityKind,
  type ImageInfo,
  type Project,
  type Scene,
  type SceneBrief,
  type SceneProposal,
} from '../api'
import CardGrid, { type Tile } from '../components/CardGrid'
import EpisodeView from '../components/EpisodeView'
import { RefThumbs } from '../components/DrawDialog'
import { ReferenceChat } from '../components/ReferenceChat'
import SceneExport from '../components/SceneExport'
import { SceneDialog } from '../components/SceneDialog'
import { marked } from '../marked'
import { useCardClose } from '../spots'
import { AutoTextarea } from '../components/AutoTextarea'
import { MicButton } from '../components/MicButton'
import ProjectHeader from '../components/ProjectHeader'
import ProjectNav from '../components/ProjectNav'
import DescriptionEditor from '../components/DescriptionEditor'
import { errorText, useI18n, type Translate } from '../i18n'
import { saveView, useView } from '../view'
import { ask, askDelete } from '../dialogs'
import { ProposalList } from '../components/SceneProposals'
import AiNotice, { useTextModelReady } from '../components/AiNotice'
import { CheckIcon, DownloadIcon, GoldSparklesSymbol, GoldPlusSymbol, PencilIcon, PlusIcon, RefreshIcon, SparklesIcon, TrashIcon, UploadIcon } from '../components/icons'
import FoldHead from '../components/FoldHead'
import IconButton from '../components/IconButton'

type Participant = Scene['participants'][number]

/** Scenes of the book and, for the open one, everything needed to animate it elsewhere. */
export default function Scenes() {
  const { t } = useI18n()
  const { projectId = '', sceneId } = useParams()
  const [search] = useSearchParams()
  // An episode of several scenes open in the field (owner's notes 29.11, items 70 to 73).
  const episodeId = sceneId ? '' : (search.get('episode') ?? '')
  const navigate = useNavigate()
  // The last answers are shown at once (no blink when switching tabs), then refreshed.
  const [project, setProject] = useState<Project | null>(() => peek.project(projectId) ?? null)
  const [list, setList] = useState<SceneBrief[] | null>(() => peek.scenes(projectId) ?? null)
  const [scene, setScene] = useState<Scene | null>(() => (sceneId && peek.scene(sceneId)) || null)
  // ✕ of a scene or an episode: back to where it was opened from (owner's notes 30.11, item 113).
  const closeScene = useCardClose(
    `/projects/${projectId}/scenes/${sceneId}`,
    scene && scene.episode_size > 1 ? `/projects/${projectId}/scenes?episode=${scene.episode_id}` : `/projects/${projectId}/scenes`,
  )
  const closeEpisode = useCardClose(`/projects/${projectId}/scenes?episode=${episodeId}`, `/projects/${projectId}/scenes`)
  const [error, setError] = useState('')
  const [splitting, setSplitting] = useState(false)
  const view = useView({ id: projectId, mode: project?.mode ?? 'reader' })

  const fail = useCallback((e: unknown) => setError(errorText(t, e)), [t])
  const loadList = useCallback(() => api.scenes(projectId).then(setList, fail), [projectId, fail])
  useEffect(() => {
    api.project(projectId).then(setProject, fail)
    loadList()
  }, [projectId, loadList, fail])

  const activeId = list?.some((s) => s.id === sceneId) ? sceneId : undefined
  useEffect(() => {
    if (!activeId) return setScene(null)
    setScene((shown) => (shown?.id === activeId ? shown : (peek.scene(activeId) ?? null)))
    api.scene(activeId).then(setScene, fail)
  }, [activeId, fail])

  if (!project) return <main className="page muted">{error || t('app.loading')}</main>
  const writing = view === 'writer'

  // A scene is marked in the reading view of a chapter, by selecting its text.
  const markByHand = () => {
    if (project.mode === 'writer') saveView(projectId, 'illustrator')
    navigate(`/projects/${projectId}/chapters/${lastChapter(projectId, project.chapters)}`)
  }
  const remove = async () => {
    if (!scene || !(await askDelete(t('scene.delete.confirm')))) return
    await api.deleteScene(scene.id).then(loadList, fail)
    navigate(`/projects/${projectId}/scenes`)
  }
  return (
    <>
      <ProjectHeader project={project} />
      <div className="workspace">
        <ProjectNav project={project} scenes={list} />
        <section className="reading">
          <div className="chapter stack">
            {error && <p className="error">{error}</p>}
            {/* Nothing open: every scene as a tile, marking by hand and splitting with AI first. */}
            {list && !sceneId && !episodeId && (
              <CardGrid
                actions={[
                  {
                    icon: <GoldPlusSymbol />,
                    title: t('tiles.scene.mark'),
                    hint: t('tiles.scene.mark.hint'),
                    onClick: markByHand,
                    disabled: !project.chapters.length,
                  },
                  {
                    icon: <GoldSparklesSymbol />,
                    title: t('tiles.scene.split'),
                    hint: t('tiles.scene.split.hint'),
                    onClick: () => setSplitting(true),
                    disabled: !project.chapters.length,
                  },
                ]}
                tiles={episodeTiles(list, sceneTile, t)}
                onOpen={(id) =>
                  navigate(
                    id.startsWith('episode:')
                      ? `/projects/${projectId}/scenes?episode=${id.slice('episode:'.length)}`
                      : `/projects/${projectId}/scenes/${id}`,
                  )
                }
              />
            )}
            {list && episodeId && (
              <EpisodeView
                key={episodeId}
                projectId={projectId}
                episodeId={episodeId}
                startMerging={search.get('merge') === '1'}
                onMerged={(id) => {
                  loadList()
                  navigate(`/projects/${projectId}/scenes/${id}`)
                }}
                scenes={list.filter((s) => s.episode_id === episodeId)}
                onClose={closeEpisode}
                onOpenScene={(id) => navigate(`/projects/${projectId}/scenes/${id}`)}
              />
            )}
            {scene && sceneId && (
              <SceneView
                onClose={closeScene}
                key={scene.id}
                projectId={projectId}
                scene={scene}
                hasStyle={Boolean(project.style_id)}
                chapters={project.chapters}
                writing={writing}
                onChange={(next) => {
                  setScene(next)
                  loadList()
                }}
                onDelete={remove}
              />
            )}
          </div>
        </section>
      </div>
      {splitting && (
        <SplitDialog
          projectId={projectId}
          chapters={project.chapters}
          onClose={() => setSplitting(false)}
          onDone={(first) => {
            setSplitting(false)
            loadList()
            if (first) navigate(`/projects/${projectId}/scenes/${first}`)
          }}
        />
      )}
    </>
  )
}

/** A scene's tile in the section's grid or in its episode. */
function sceneTile(item: SceneBrief, t: Translate): Tile {
  return {
    id: item.id,
    title: item.title || t('book.untitled'),
    text: item.summary,
    meta: item.chapter_title || t('book.untitled'),
    cover: item.cover,
    mark: item.vivid ? (
      <span className="vivid" title={t('scenes.vivid')}>
        ★{' '}
      </span>
    ) : undefined,
    extra: (
      <>
        {item.stale && <span className="dot" title={t('scene.stale')} />}
        {item.has_prompt && (
          <span className="has-prompt" title={t('scenes.has_prompt')}>
            ✓
          </span>
        )}
      </>
    ),
  }
}

/** The grid's tiles: an episode of several scenes is one tile with its own title and text;
 *  an episode of one scene is that scene (owner's notes 29.11, item 70). */
function episodeTiles(
  list: SceneBrief[],
  tile: typeof sceneTile,
  t: Translate,
): Tile[] {
  const tiles: Tile[] = []
  list.forEach((item, i) => {
    if (item.episode_size <= 1) return void tiles.push(tile(item, t))
    if (item.episode_id === list[i - 1]?.episode_id) return
    const scenes = list.filter((s) => s.episode_id === item.episode_id)
    tiles.push({
      id: `episode:${item.episode_id}`,
      title: item.episode_title || t('book.untitled'),
      text: item.episode_summary || scenes.map((s) => s.title).join(' · '),
      meta: `${item.chapter_title || t('book.untitled')} · ${t('episode.scenes', { n: scenes.length })}`,
      cover: scenes.find((s) => s.cover)?.cover,
      mark: scenes.some((s) => s.vivid) ? <span className="vivid">★ </span> : undefined,
      extra: scenes.every((s) => s.has_prompt) ? <span className="has-prompt">✓</span> : undefined,
    })
  })
  return tiles
}

/** The chapter the reader was last in, or the first one. */
function lastChapter(projectId: string, chapters: ChapterBrief[]): string {
  let last: string | null = null
  try {
    last = localStorage.getItem(`lastChapter:${projectId}`)
  } catch {
    /* private mode */
  }
  return chapters.some((c) => c.id === last) && last ? last : (chapters[0]?.id ?? '')
}

interface SplitProps {
  projectId: string
  chapters: ChapterBrief[]
  onClose: () => void
  onDone: (firstSceneId: string | undefined) => void
}

/** Pick a chapter, then one of its proposed scenes becomes a card (as in the reader). The
 * chapter is split once, with the price asked first; later it shows the kept split. */
function SplitDialog({ projectId, chapters, onClose, onDone }: SplitProps) {
  const { t } = useI18n()
  const aiReady = useTextModelReady()
  const [chapterId, setChapterId] = useState(() => lastChapter(projectId, chapters))
  const [opened, setOpened] = useState(false)
  const [error, setError] = useState('')
  const pick = async (p: SceneProposal) => {
    setError('')
    if (p.scene_id) return onDone(p.scene_id)
    try {
      onDone((await api.pickProposal(chapterId, p.number)).id)
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog stack scroll">
        <h2>{t('tiles.scene.split')}</h2>
        <label className="field">
          {t('tiles.scene.split.chapter')}
          <select className="input" value={chapterId} onChange={(e) => setChapterId(e.target.value)}>
            {chapters.map((chapter, index) => (
              <option key={chapter.id} value={chapter.id}>
                {chapter.title || `${index + 1}. ${t('book.untitled')}`}
              </option>
            ))}
          </select>
        </label>
        <AiNotice ready={aiReady} />
        {error && <p className="error">{error}</p>}
        {opened && chapterId ? (
          <>
            <p className="small faint">{t('scenes.proposals.hint')}</p>
            <ProposalList chapterId={chapterId} confirm onPick={pick} />
          </>
        ) : (
          <div className="row">
            <span className="spacer" />
            <button className="btn" onClick={onClose}>
              {t('app.cancel')}
            </button>
            <button className="btn primary" disabled={!chapterId} onClick={() => setOpened(true)}>
              {t('scenes.split')}
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

interface TextsProps {
  scene: Scene
  writing: boolean
  aiReady: boolean
  onChange: (scene: Scene) => void
  /** "Add to the description" for an illustrator: the scene's dialogue makes the offer for
   *  the whole scene or for one block (`sub`, -1 is the whole scene). */
  onEnrich?: (sub: number) => void
  /** "Merge" beside "Add more" (owner's notes 29.11, item 83): only in an episode of several
   *  scenes; it opens the episode with the scenes to tick. */
  onMerge?: () => void
}

/** Two folds like a card's sections: the scene as written for the screen, and the book's
 *  own text. The scene's text is a row of blocks "Scene N" like a screenplay (owner's notes
 *  28.11, items 67, 68), each with its own "Add more"; "Rebuild" writes them anew from the
 *  book. "Add more" suggests what fits but the book does not say; it is shown marked and
 *  saved only by "Apply" (owner's notes 25.11). */
function SceneTexts({ scene, writing, aiReady, onChange, onEnrich, onMerge }: TextsProps) {
  const { t } = useI18n()
  const [open, setOpen] = useState({ scene: true, book: false })
  // The block "Add more" works on in the window; -1 is the whole scene.
  const [enriching, setEnriching] = useState<number | null>(null)
  const [rebuilding, setRebuilding] = useState(false)
  const [error, setError] = useState('')
  const subs = scene.subscenes
  const rebuild = async () => {
    if ((subs.length || scene.summary.trim()) && !(await ask(t('scene.text.rebuild.confirm')))) return
    setRebuilding(true)
    setError('')
    try {
      onChange(await api.rebuildScene(scene.id))
      setOpen((now) => ({ ...now, scene: true }))
    } catch (e) {
      setError(errorText(t, e))
    }
    setRebuilding(false)
  }
  const enrichButton = (sub: number) =>
    writing ? (
      <button
        className="btn ghost small"
        disabled={!aiReady || rebuilding}
        title={t('scene.enrich.hint')}
        onClick={() => setEnriching(sub)}
      >
        <SparklesIcon />
        {t('scene.enrich')}
      </button>
    ) : (
      onEnrich && (
        <button
          className="quick-reply"
          disabled={!aiReady || rebuilding}
          title={t('scene.enrich.hint')}
          onClick={() => onEnrich(sub)}
        >
          {t(sub >= 0 ? 'scene.enrich' : 'scene.chat.enrich')}
        </button>
      )
    )
  const mergeButton = onMerge && (
    <button className="quick-reply" title={t('scene.merge.hint')} onClick={onMerge}>
      {t('scene.merge')}
    </button>
  )
  return (
    <div className="stack scene-texts">
      {/* The book's own text first, the scene's text under it (owner's notes 28.11, item 50). */}
      <FoldHead
        title={t('scene.text')}
        open={open.book}
        onToggle={() => setOpen((now) => ({ ...now, book: !now.book }))}
      />
      {open.book && (
        <div className="stack scene-book-text">
          {scene.text.split('\n\n').map((paragraph, i) => (
            <p key={i}>{paragraph}</p>
          ))}
        </div>
      )}
      <FoldHead
        title={t('scene.description')}
        open={open.scene}
        onToggle={() => setOpen((now) => ({ ...now, scene: !now.scene }))}
      >
        {/* "Rebuild": the blocks written anew from the book (item 67), two arrows (item 39). */}
        <IconButton
          label={t('scene.text.rebuild')} small
          disabled={!aiReady || rebuilding}
          onClick={() => void rebuild()}
        >
          <RefreshIcon />
        </IconButton>
      </FoldHead>
      {enriching !== null && (
        <EnrichDialog
          scene={scene}
          sub={enriching}
          onApplied={(next) => {
            onChange(next)
            setOpen((now) => ({ ...now, scene: true }))
          }}
          onClose={() => setEnriching(null)}
        />
      )}
      {rebuilding && <p className="muted small">{t('scene.text.rebuild.busy')}</p>}
      {error && <p className="error small">{error}</p>}
      {open.scene && !rebuilding && (
        <>
          {subs.length > 0 ? (
            <div className="stack subscenes">
              {subs.map((sub, n) => (
                // Straight away, no frame and no fold of its own (owner's notes 30.11, item
                // 120); a number only when the scene is written as several blocks.
                <div key={n} className="subscene">
                  {subs.length > 1 && (
                    <p className="subscene-title">
                      <span className="subscene-number">{t('scene.subscene', { n: n + 1 })}</span>
                      {sub.heading && <span className="subscene-heading"> · {sub.heading}</span>}
                    </p>
                  )}
                  <div className="stack subscene-body">
                    {sub.cast.length > 0 && <p className="small faint">{sub.cast.join(', ')}</p>}
                    {sub.action && <p className="scene-summary">{sub.action}</p>}
                    {sub.lines.map((line, i) => (
                      <p key={i} className="subscene-line">
                        {line.who && (
                          <span className="muted">
                            {[line.who, line.how].filter(Boolean).join(', ')}
                            {line.voice && ` (${t('scene.subscene.voice')})`}:{' '}
                          </span>
                        )}
                        «{line.text}»
                      </p>
                    ))}
                    {sub.goal && <p className="small muted">{sub.goal}</p>}
                    <div className="row">
                      {enrichButton(n)}
                      {n === subs.length - 1 && mergeButton}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <>
              {writing ? (
                <DescriptionEditor
                  value={scene.summary}
                  label={t('description.title')}
                  placeholder={t('description.scene.placeholder')}
                  onSave={(text) => api.saveSceneSummary(scene.id, text).then(onChange)}
                />
              ) : scene.summary ? (
                <p className="scene-summary">{scene.summary}</p>
              ) : (
                <p className="faint small">{t('scene.description.empty')}</p>
              )}
              {/* "Add to the description" sits at the end of the open scene text, not on its
                  heading (items 34, 35, 43, 50); for an illustrator the offer comes in the dialogue. */}
              <div className="row">
                {enrichButton(-1)}
                {mergeButton}
              </div>
            </>
          )}
        </>
      )}
    </div>
  )
}

/** "Add more" in a window of its own: the author's wishes (typed or spoken, may be empty),
 *  then the progress and the result in the same place; "Apply" saves it to the scene,
 *  "Cancel" leaves the scene as it was (owner's notes 26.11). */
function EnrichDialog({
  scene,
  sub,
  onApplied,
  onClose,
}: {
  scene: Scene
  /** A block's number: only its action is enriched; -1 is the whole scene. */
  sub: number
  onApplied: (scene: Scene) => void
  onClose: () => void
}) {
  const { t } = useI18n()
  const [wishes, setWishes] = useState('')
  const [offer, setOffer] = useState<{ text: string; added: string[]; why: string } | null>(null)
  const [busy, setBusy] = useState<'' | 'enrich' | 'apply'>('')
  const [error, setError] = useState('')
  const enrich = async () => {
    setBusy('enrich')
    setError('')
    try {
      setOffer(await api.enrichScene(scene.id, wishes.trim(), sub))
    } catch (e) {
      setError(errorText(t, e))
    }
    setBusy('')
  }
  const apply = async () => {
    if (!offer) return
    setBusy('apply')
    setError('')
    try {
      onApplied(
        await (sub >= 0
          ? api.saveSubscene(scene.id, sub, offer.text)
          : api.saveSceneSummary(scene.id, offer.text)),
      )
      onClose()
    } catch (e) {
      setError(errorText(t, e))
      setBusy('')
    }
  }
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div className="dialog stack enrich-dialog">
        <div className="row">
          <h2 className="grow">{t('scene.enrich.title')}</h2>
          <IconButton label={t('app.close')} small disabled={busy !== ''} onClick={onClose}>
            ✕
          </IconButton>
        </div>
        <p className="muted small">{t('scene.enrich.hint')}</p>
        <div className="row">
          <AutoTextarea
            className="input grow"
            value={wishes}
            maxLength={2000}
            placeholder={t('scene.enrich.wishes')}
            disabled={busy !== ''}
            onChange={(e) => setWishes(e.target.value)}
          />
          <MicButton
            disabled={busy !== ''}
            onText={(spoken) => setWishes((now) => (now.trim() ? `${now.trim()} ${spoken}` : spoken))}
            onError={setError}
          />
        </div>
        <div className="row">
          <button className="btn" disabled={busy !== ''} onClick={enrich}>
            <SparklesIcon />
            {busy === 'enrich' ? t('scene.enrich.busy') : t('scene.enrich')}
          </button>
        </div>
        {offer && (
          <div className="stack enrich-offer">
            <p className="scene-summary">{marked(offer.text, offer.added)}</p>
            {offer.why && <p className="muted small">{offer.why}</p>}
            {!offer.added.length && <p className="faint small">{t('scene.enrich.none')}</p>}
          </div>
        )}
        {error && <p className="error small">{error}</p>}
        <div className="row">
          <span className="spacer" />
          <button className="btn ghost" disabled={busy !== ''} onClick={onClose}>
            {t('app.cancel')}
          </button>
          <button className="btn primary" disabled={busy !== '' || !offer} onClick={apply}>
            <CheckIcon />
            {t('generate.face.apply')}
          </button>
        </div>
      </div>
    </div>
  )
}

interface ViewProps {
  /** The ✕ in the corner: back to the tiles of the section. */
  onClose: () => void
  projectId: string
  scene: Scene
  hasStyle: boolean
  chapters: ChapterBrief[]
  /** A writer describes the scene in words; pictures and video belong to the illustrator. */
  writing: boolean
  onChange: (scene: Scene) => void
  onDelete: () => void
}

function SceneView({ onClose, projectId, scene, hasStyle, writing, onChange, onDelete }: ViewProps) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const aiReady = useTextModelReady()
  const [error, setError] = useState('')
  // The picture window over the scene, for a card in it.
  const [adding, setAdding] = useState<{ who: Participant; bases: ImageInfo[]; editId?: string } | null>(null)
  const closeAdding = useCallback(() => setAdding(null), [])
  const [exporting, setExporting] = useState(false)
  const [enrichAsk, setEnrichAsk] = useState(0)
  const [enrichSub, setEnrichSub] = useState(-1)
  const [changeAsk, setChangeAsk] = useState(0)
  // "References" and "Prompt for the video" fold like the scene's texts (item 63).
  const [fold, setFold] = useState({ refs: true, prompt: true })
  const closeExport = useCallback(() => setExporting(false), [])
  // The user changed the pictures by hand after the prompt was written: its numbers may be off.
  const [refsChanged, setRefsChanged] = useState(false)
  // `editId`: "Change" on a picture, the card's dialogue opens on changing it (item 49).
  const addFor = async (who: Participant, editId?: string) => {
    try {
      const images = await api.images(projectId, who.id)
      setAdding({ who, bases: images.filter((i) => i.is_main && i.current_style), editId })
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  // A card's new picture changes the scene's references, so the scene is fetched again.
  const reload = () => api.scene(scene.id).then(onChange, (e) => setError(errorText(t, e)))

  const download = () => {
    location.href = api.sceneArchiveUrl(scene.id)
  }
  // Not every picture the scene wants is there: the user is asked before going on with what
  // there is (owner's notes 26.11).
  const enoughRefs = async () => !scene.missing.length || (await ask(t('scene.missing.confirm')))
  const openExport = async () => {
    if (await enoughRefs()) setExporting(true)
  }
  // A picture taken into the video or left out by hand (owner's notes 26.11).
  const toggleRef = async (imageId: string) => {
    const now = scene.references.map((r) => r.image_id)
    const next = now.includes(imageId) ? now.filter((id) => id !== imageId) : [...now, imageId]
    setError('')
    try {
      onChange(await api.chooseSceneReferences(scene.id, next))
      if (scene.prompt) setRefsChanged(true)
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  // "Refresh" of the references (owner's notes 30.11, item 125).
  const [refreshing, setRefreshing] = useState(false)
  const refreshRefs = async () => {
    setRefreshing(true)
    setError('')
    try {
      onChange(await api.refreshSceneReferences(scene.id))
    } catch (e) {
      setError(errorText(t, e))
    }
    setRefreshing(false)
  }
  const section = (kind: EntityKind) => sectionOf(kind)
  // A place's own view (owner's notes 26.11) has no caption here, only a character's.
  const describe = (main: boolean, angle: string, look: string) =>
    main
      ? [t('gallery.main'), isAngle(angle) && t(`angle.${angle}`)].filter(Boolean).join(', ')
      : look || t('scene.look')

  return (
    <>
      <div className="row">
        <h1 className="entity-name grow">{scene.title || t('book.untitled')}</h1>
        {/* Saving the scene and deleting it are icons beside the ✕ (owner's notes 26.11). */}
        <IconButton
          label={t('export.button')} small
          disabled={aiReady === false}
          onClick={openExport}
        >
          <UploadIcon />
        </IconButton>
        <IconButton
          label={t('scene.delete')} small danger className="bin"
          onClick={onDelete}
        >
          <TrashIcon />
        </IconButton>
        <IconButton label={t('app.close')} className="card-close" onClick={onClose}>
          ✕
        </IconButton>
      </div>
      <div className="row wrap muted">
        <Link to={`/projects/${projectId}/chapters/${scene.chapter_id}?p=${scene.paragraph_from}`}>
          {scene.chapter_title || t('book.untitled')} ↗
        </Link>
        {scene.stale && (
          <span className="badge stale" title={t('scene.stale.hint')}>
            {t('entities.stale')}
          </span>
        )}
        {scene.participants.map((who) => (
          <Link
            key={who.id}
            className="chip plain"
            to={`/projects/${projectId}/${section(who.kind)}/${who.id}`}
          >
            {who.name}
          </Link>
        ))}
      </div>
      <SceneTexts
        scene={scene}
        writing={writing}
        aiReady={!!aiReady}
        onChange={onChange}
        onMerge={
          scene.episode_size > 1
            ? () => navigate(`/projects/${projectId}/scenes?episode=${scene.episode_id}&merge=1`)
            : undefined
        }
        onEnrich={(sub) => {
          setEnrichSub(sub)
          setEnrichAsk((n) => n + 1)
          setFold((now) => ({ ...now, prompt: true }))
        }}
      />

      {!writing && (
        <>
      <FoldHead
        title={t('scene.references')}
        open={fold.refs}
        ready={!scene.participants.length || !scene.missing.length}
        onToggle={() => setFold((now) => ({ ...now, refs: !now.refs }))}
      >
        {/* Two arrows: the scene's cards and pictures found again, no model (item 125). */}
        <IconButton label={t('scene.refs.refresh')} small disabled={refreshing} onClick={() => void refreshRefs()}>
          <RefreshIcon />
        </IconButton>
      </FoldHead>
      <div className="stack" hidden={!fold.refs}>
      {/* The episode's pictures come with the scene by themselves (item 72). */}
      {scene.episode_references.length > 0 && (
        <div className="stack">
          <span className="small muted">{t('episode.refs')}</span>
          <RefThumbs items={scene.episode_references.map((r) => ({ id: r.image_id, url: r.url, title: r.title }))} />
        </div>
      )}
      {/* What the scene still lacks, at a glance (owner's notes 28.11, item 49). */}
      {!scene.participants.length ? (
        <p className="scene-status ok small">✓ {t('scene.status.refs.none')}</p>
      ) : scene.missing.length ? (
        <p className="scene-status small">
          {t('scene.status.refs.missing', {
            names: [...new Set(scene.missing.map((m) => m.name))].join(', '),
          })}
        </p>
      ) : (
        <p className="scene-status ok small">✓ {t('scene.status.refs.ok')}</p>
      )}
      {!hasStyle && <p className="faint small">{t('scene.references.no_style')}</p>}
      <div className="refs">
        {/* Everyone in the scene gets a frame with all of the card's pictures, those that go
            to the video first and numbered, or an empty one. */}
        {scene.participants.map((who) => (
          <RefSlot
            key={who.id}
            title={<Link to={`/projects/${projectId}/${section(who.kind)}/${who.id}`}>{who.name}</Link>}
            pictures={[
              ...scene.references
                .filter((ref) => ref.entity_id === who.id)
                .map((ref) => ({
                  id: ref.image_id,
                  inVideo: true,
                  url: ref.url,
                  number: ref.number,
                  note: `${describe(ref.role === 'main', ref.angle, ref.look_label)} · ${t('scene.ref.in_video')}`,
                })),
              ...who.images
                .filter((image) => !scene.references.some((ref) => ref.url === image.url))
                .map((image) => ({
                  // Only a picture in the current style can be taken into the video.
                  id: image.current_style ? image.id : undefined,
                  url: image.url,
                  note: [
                    describe(image.is_main, image.angle, image.look_label),
                    !image.current_style && t('gallery.other_style'),
                  ]
                    .filter(Boolean)
                    .join(' · '),
                })),
            ]}
            empty={t('scene.ref.missing')}
            addTitle={t('scene.ref.add')}
            editTitle={t('scene.ref.edit')}
            onAdd={() => addFor(who)}
            onToggle={toggleRef}
            onEdit={(imageId) => void addFor(who, imageId)}
          />
        ))}
      </div>
      {refsChanged && <p className="muted small">{t('scene.refs.changed')}</p>}
      </div>
      {adding && (
        <ReferenceChat
          projectId={projectId}
          entityId={adding.who.id}
          bases={adding.bases}
          kind={adding.who.kind}
          name={adding.who.name}
          hasStyle={hasStyle}
          onChanged={reload}
          onClose={closeAdding}
          editId={adding.editId}
        />
      )}

      {/* The video prompt, the first frame and a fuller description in one dialogue
          (owner's notes 27.11). */}
      <FoldHead
        title={t('scene.prompt')}
        open={fold.prompt}
        ready={!!scene.prompt}
        onToggle={() => setFold((now) => ({ ...now, prompt: !now.prompt }))}
      />
      {/* Folded, the dialogue stays mounted: it keeps its lines and answers "Change". */}
      <div className="stack" hidden={!fold.prompt}>
      {scene.prompt ? (
        <div className="row scene-status ok small">
          <span>✓ {t('scene.status.prompt.ok')}</span>
          <button className="btn ghost small" disabled={aiReady === false} onClick={() => setChangeAsk((n) => n + 1)}>
            {t('scene.change')}
          </button>
        </div>
      ) : (
        <p className="scene-status small">{t('scene.status.prompt.none')}</p>
      )}
      <SceneDialog
        changeAsk={changeAsk}
        scene={scene}
        projectId={projectId}
        aiReady={aiReady !== false}
        onChange={onChange}
        enrichAsk={enrichAsk}
        enrichSub={enrichSub}
        onAddReference={(entityId) => {
          const who = scene.participants.find((p) => p.id === entityId)
          if (who) void addFor(who)
        }}
      />
      </div>
      {aiReady === false && <AiNotice ready={aiReady} />}
      {/* The archive is what the work here is for: one large button at the end. */}
      <div className="row scene-export-row">
        <button
          className="btn primary large grow"
          disabled={!scene.prompt}
          title={scene.prompt ? t('scene.archive.hint') : t('scene.archive.no_prompt')}
          onClick={download}
        >
          <DownloadIcon />
          {t('scene.archive.big')}
        </button>
      </div>
        </>
      )}
      {exporting && <SceneExport scene={scene} onClose={closeExport} />}
      {error && <p className="error">{error}</p>}
    </>
  )
}

interface SlotPicture {
  /** Set when the picture may go to the video: it can be taken in or left out by hand. */
  id?: string
  inVideo?: boolean
  url: string
  number?: number
  note: string
}

interface SlotProps {
  title: ReactNode
  /** Newest or most important first; arrows page through them when there are several. */
  pictures: SlotPicture[]
  empty: string
  addTitle: string
  editTitle: string
  onAdd: () => void
  onToggle?: (imageId: string) => void
  /** The card's references window, on the picture shown when it has an id. */
  onEdit: (imageId?: string) => void
}

/** One frame among the references (owner's notes 30.11, items 126, 127): its pictures one at
 *  a time; a tick in the picture's corner takes the shown picture into the video or leaves it
 *  out; beside the name "N of M" ticked and a pencil to the card, or a "+" when the card has
 *  no picture or none is ticked. The places of the tick, the count and the icon are kept, so
 *  nothing moves when a tick changes. */
function RefSlot({ title, pictures, empty, addTitle, editTitle, onAdd, onToggle, onEdit }: SlotProps) {
  const { t } = useI18n()
  const [index, setIndex] = useState(0)
  const at = Math.min(index, pictures.length - 1)
  const shown = pictures[at]
  const step = (by: number) => setIndex((at + by + pictures.length) % pictures.length)
  const usable = pictures.filter((p) => p.id)
  const ticked = usable.filter((p) => p.inVideo).length
  const lacking = !pictures.length || (usable.length > 0 && ticked === 0)
  return (
    <figure className={shown ? '' : 'empty'}>
      <div className="ref-pic">
        {shown ? (
          <button className="ref-open" title={editTitle} aria-label={editTitle} onClick={() => onEdit(shown.id)}>
            <img src={shown.url} alt="" loading="lazy" />
          </button>
        ) : (
          <div className="ref-blank" />
        )}
        {onToggle && shown?.id && (
          <label className="ref-check" title={t(shown.inVideo ? 'scene.ref.drop' : 'scene.ref.take')}>
            <input
              type="checkbox"
              checked={!!shown.inVideo}
              aria-label={t(shown.inVideo ? 'scene.ref.drop' : 'scene.ref.take')}
              onChange={() => onToggle(shown.id!)}
            />
          </label>
        )}
        {pictures.length > 1 && (
          <>
            <button className="ref-arrow prev" aria-label={t('scene.ref.prev')} onClick={() => step(-1)}>
              ‹
            </button>
            <button className="ref-arrow next" aria-label={t('scene.ref.next')} onClick={() => step(1)}>
              ›
            </button>
            <span className="ref-count">
              {at + 1}/{pictures.length}
            </span>
          </>
        )}
      </div>
      <figcaption>
        <div className="row">
          <span className="grow">
            <b className="ref-number">{shown?.number ?? ''}</b>
            {title}
          </span>
          <span className="ref-tally">{usable.length > 0 && t('scene.ref.count', { n: ticked, m: usable.length })}</span>
          {lacking ? (
            <IconButton label={addTitle} small onClick={onAdd}>
              <PlusIcon />
            </IconButton>
          ) : (
            <IconButton label={editTitle} small onClick={() => onEdit(shown?.id)}>
              <PencilIcon />
            </IconButton>
          )}
        </div>
        <div className="faint small">{shown ? shown.note : empty}</div>
      </figcaption>
    </figure>
  )
}

