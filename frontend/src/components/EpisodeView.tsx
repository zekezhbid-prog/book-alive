import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ApiError, saveArchive, sectionOf, type Episode, type ImageInfo, type SceneBrief } from '../api'
import { ask } from '../dialogs'
import { errorText, useI18n } from '../i18n'
import { useJob } from '../useJob'
import { CardTile } from './CardGrid'
import { CheckProgress } from './CheckWindow'
import { RefThumbs } from './DrawDialog'
import EstimateNotice, { useEstimate } from './EstimateNotice'
import FoldHead from './FoldHead'
import { DownloadIcon, PlusIcon } from './icons'
import IconButton from './IconButton'
import { MissingLinks } from './MissingLinks'
import Overlay from './Overlay'

/** После нажатия на скачивание спрашивает согласие только для недостающих планов. */
function ArchiveOffer({ id, download, prepare, cancel }: {
  id: string
  download: () => void
  prepare: (requests?: number) => void
  cancel: () => void
}) {
  const { t } = useI18n()
  const cost = useEstimate(id, () => api.episodeArchiveEstimate(id))
  const ready = cost.ready && cost.estimate?.requests === 0
  useEffect(() => {
    if (ready) download()
  }, [ready, download])
  if (ready) return null
  if (cost.counting) return <p role="status">{t('run.estimate.loading')}</p>
  return (
    <div className="stack archive-offer">
      <p>{t('episode.archive.notice')}</p>
      <EstimateNotice cost={cost} chosen />
      <div className="row wrap">
        <button className="btn primary" disabled={!cost.ready} onClick={() => prepare(cost.estimate?.requests)}>
          {t('episode.archive.prepare')}
        </button>
        <button className="btn ghost" onClick={cancel}>{t('app.cancel')}</button>
      </div>
    </div>
  )
}

interface Props {
  projectId: string
  episodeId: string
  /** The episode's scenes, in order. */
  scenes: SceneBrief[]
  onClose: () => void
  onOpenScene: (id: string) => void
  /** The episode's own buttons beside the title: merge, export (item 83, 84). */
  tools?: ReactNode
  /** Under the scenes. */
  children?: ReactNode
  /** Opened by "Merge" in a scene: the scenes to tick are shown at once. */
  startMerging?: boolean
  /** The scenes were merged into this one. */
  onMerged: (sceneId: string) => void
}

/**
 * An episode of several scenes (owner's notes 29.11, items 70 to 73; 30.11, item 121): its
 * title, the pictures that go with every scene of it, its scenes as cards the width of the
 * field (a card opens the scene and its own dialogue) and the book's text of the episode.
 */
export default function EpisodeView({ projectId, episodeId, scenes, onClose, onOpenScene, tools, children, startMerging = false, onMerged }: Props) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const [episode, setEpisode] = useState<Episode | null>(null)
  const [error, setError] = useState('')
  const [offer, setOffer] = useState(false)
  const [busy, setBusy] = useState(false)
  const [archiveError, setArchiveError] = useState('')
  const [partial, setPartial] = useState(false)
  const archiveRevision = useRef(0)
  const started = useRef('')
  // Готовые планы скачиваются без повторного запуска ИИ.
  const download = useCallback(async () => {
    setOffer(false)
    setBusy(true)
    setArchiveError('')
    try {
      const { blob, filename } = await api.episodeArchive(episodeId)
      saveArchive(blob, filename)
    } catch (e) {
      setArchiveError(errorText(t, e))
    } finally {
      setBusy(false)
    }
  }, [episodeId, t])
  const [job, follow] = useJob(episodeId, () => api.episodeArchiveJob(episodeId), (ended) => {
    const failure = ended ? ended.error : 'job_lost'
    if (failure) setArchiveError(errorText(t, new ApiError(502, failure)))
    else if (ended) {
      archiveRevision.current++
      setPartial(ended.step === 'partial')
      // Не скачиваем файл в другой вкладке, которая тоже показывает ход работы.
      if (ended.id === started.current) void download()
    }
  })
  // Запускается только после явного подтверждения расхода.
  const prepare = async (requests?: number) => {
    setOffer(false)
    setBusy(true)
    setArchiveError('')
    try {
      const next = await api.prepareEpisodeArchive(episodeId, requests)
      started.current = next.id
      follow(next)
    } catch (e) {
      setArchiveError(errorText(t, e))
    } finally {
      setBusy(false)
    }
  }
  const [refsOpen, setRefsOpen] = useState(true)
  const [textOpen, setTextOpen] = useState(false)
  const [picking, setPicking] = useState(false)
  // "Merge" (item 83): neighbouring scenes ticked, then joined without a model.
  const [merging, setMerging] = useState(startMerging)
  const [ticked, setTicked] = useState<string[]>([])
  const order = scenes.map((s) => s.id)
  const tickedSorted = order.filter((id) => ticked.includes(id))
  const sideBySide =
    tickedSorted.length >= 2 &&
    order.indexOf(tickedSorted[tickedSorted.length - 1]) - order.indexOf(tickedSorted[0]) === tickedSorted.length - 1
  const merge = async () => {
    if (!sideBySide || !(await ask(t('episode.merge.confirm', { n: tickedSorted.length })))) return
    setError('')
    try {
      const merged = await api.mergeScenes(episodeId, tickedSorted)
      setMerging(false)
      setTicked([])
      onMerged(merged.id)
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  useEffect(() => {
    let live = true
    // В другой вкладке могли подготовить архив или дополнить пропущенный план.
    const loadEpisode = async () => {
      const revision = ++archiveRevision.current
      try {
        const next = await api.episode(episodeId)
        if (!live) return
        setEpisode(next)
        // Запрос, начатый до окончания подготовки, не должен затереть её итог.
        if (revision === archiveRevision.current) setPartial(next.archive_partial)
      } catch (e) {
        if (live) setError(errorText(t, e))
      }
    }
    const onVisible = () => {
      if (!document.hidden) void loadEpisode()
    }
    void loadEpisode()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      live = false
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [episodeId, t])

  const choose = async (ids: string[]) => {
    setError('')
    try {
      setEpisode(await api.chooseEpisodeReferences(episodeId, ids))
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  const refs = episode?.references ?? []
  const first = scenes[0]
  // Cards in more than one scene (item 143): those with a picture show it, the others are
  // links to the card's references window, like "missing" in a scene (item 142).
  // Every picture of its scenes, each once, and who in them has none (owner's notes 05.12,
  // item 153), instead of only the cards several scenes share.
  const pictures = episode?.scene_pictures ?? []
  const lacking = episode?.scene_missing ?? []
  const openRefs = (entityId: string) => {
    const card = lacking.find((c) => c.entity_id === entityId)
    if (card) navigate(`/projects/${projectId}/${sectionOf(card.kind)}/${entityId}?refs=1`)
  }

  return (
    <>
      <div className="row card-head">
        <h1 className="entity-name grow">{first?.episode_title || t('book.untitled')}</h1>
        {tools}
        {/* The episode for a video service: a folder per scene and the shared pictures (item 84). */}
        <IconButton
          label={t('episode.export')}
          disabled={busy || !!job || offer}
          onClick={() => {
            setArchiveError('')
            setOffer(true)
          }}
        >
          <DownloadIcon />
        </IconButton>
        <IconButton label={t('app.close')} className="card-close" onClick={onClose}>
          ✕
        </IconButton>
      </div>
      {first && <p className="muted small">{first.chapter_title || t('book.untitled')}</p>}
      {error && <p className="error small">{error}</p>}
      {busy && <p role="status">{t('app.loading')}</p>}
      {job ? (
        <CheckProgress job={job} text={t('episode.archive.progress', { done: job.done, total: job.total, title: job.detail })} />
      ) : offer ? (
        <ArchiveOffer id={episodeId} prepare={prepare} download={download} cancel={() => setOffer(false)} />
      ) : archiveError ? (
        <div className="stack">
          <p role="alert" className="error small">{archiveError}</p>
          <button className="btn small" onClick={download}>{t('episode.archive.saved')}</button>
        </div>
      ) : partial && !busy && (
        <p role="status" className="notice">{t('episode.archive.partial')}</p>
      )}
      {/* No running text of the scenes on top: the episode's references, then its scenes, then
          its original text folded (owner's notes 30.11, item 121). */}
      <FoldHead
        title={t('episode.refs')}
        open={refsOpen}
        onToggle={() => setRefsOpen(!refsOpen)}
        note={refs.length + pictures.length > 0 && <span className="faint small">{refs.length + pictures.length}</span>}
      >
        <IconButton
          label={t('episode.refs.add')} small
          disabled={!episode}
          onClick={() => setPicking(true)}
        >
          <PlusIcon />
        </IconButton>
      </FoldHead>
      {refsOpen && (
        <div className="stack">
          {pictures.length > 0 && (
            <div className="stack">
              <span className="small muted">{t('episode.scene_pictures')}</span>
              <RefThumbs items={pictures.map((r) => ({ id: r.image_id, url: r.url, title: r.title }))} />
            </div>
          )}
          <MissingLinks label={t('scene.status.refs.lacks')} missing={lacking} onPick={openRefs} />
          <p className="faint small">{t(refs.length ? 'episode.refs.hint' : pictures.length || lacking.length ? 'episode.refs.more' : 'episode.refs.none')}</p>
          {refs.length > 0 && (
            <RefThumbs
              items={refs.map((r) => ({ id: r.image_id, url: r.url, title: r.title }))}
              onRemove={(id) => void choose(refs.map((r) => r.image_id).filter((r) => r !== id))}
            />
          )}
        </div>
      )}
      <div className="row episode-scenes-head">
        <h4 className="episode-scenes-title grow">{t('episode.scenes.title')}</h4>
        {merging ? (
          <>
            <span className="faint small">{t(sideBySide || tickedSorted.length < 2 ? 'episode.merge.pick' : 'episode.merge.side')}</span>
            <button className="btn primary small" disabled={!sideBySide} onClick={() => void merge()}>
              {t('episode.merge.do', { n: tickedSorted.length })}
            </button>
            <button
              className="btn ghost small"
              onClick={() => {
                setMerging(false)
                setTicked([])
              }}
            >
              {t('app.cancel')}
            </button>
          </>
        ) : (
          scenes.length > 1 && (
            <button className="btn ghost small" title={t('scene.merge.hint')} onClick={() => setMerging(true)}>
              {t('scene.merge')}
            </button>
          )
        )}
      </div>
      {/* Each scene a card the width of the field, its number and a few lines of it. */}
      <div className="card-grid episode-scenes">
        {scenes.map((scene) => (
          <div key={scene.id} className="tile-wrap">
            <CardTile
              picked={merging && ticked.includes(scene.id)}
              item={{
                id: scene.id,
                title: `${t('scene.number', { n: scene.position + 1 })} · ${scene.title || t('book.untitled')}`,
                text: scene.summary,
                cover: scene.cover,
                extra: (
                  <>
                    {scene.stale && <span className="dot" title={t('scene.stale')} />}
                    {scene.has_prompt && (
                      <span className="has-prompt" title={t('scenes.has_prompt')}>
                        ✓
                      </span>
                    )}
                  </>
                ),
              }}
              onClick={() =>
                merging
                  ? setTicked((had) => (had.includes(scene.id) ? had.filter((id) => id !== scene.id) : [...had, scene.id]))
                  : onOpenScene(scene.id)
              }
            />
            {merging && (
              <input
                type="checkbox"
                className="tile-check"
                checked={ticked.includes(scene.id)}
                aria-label={`${t('scene.merge')}: ${scene.title}`}
                onChange={(e) =>
                  setTicked((had) => (e.target.checked ? [...had, scene.id] : had.filter((id) => id !== scene.id)))
                }
              />
            )}
          </div>
        ))}
      </div>
      <FoldHead title={t('scene.text')} open={textOpen} onToggle={() => setTextOpen(!textOpen)} />
      {textOpen && (
        <div className="stack scene-book-text">
          {(episode?.text ?? '').split('\n\n').filter(Boolean).map((paragraph, i) => (
            <p key={i}>{paragraph}</p>
          ))}
        </div>
      )}
      {children}
      {picking && (
        <PicturePicker
          projectId={projectId}
          taken={refs.map((r) => r.image_id)}
          onPick={(id) => {
            setPicking(false)
            void choose([...refs.map((r) => r.image_id), id])
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </>
  )
}

/** The project's pictures in its current style, to take one as an episode's reference. */
function PicturePicker({ projectId, taken, onPick, onClose }: { projectId: string; taken: string[]; onPick: (id: string) => void; onClose: () => void }) {
  const { t } = useI18n()
  const [images, setImages] = useState<ImageInfo[] | null>(null)
  useEffect(() => {
    let live = true
    api.images(projectId).then(
      (all) => live && setImages(all.filter((i) => i.current_style && !taken.includes(i.id))),
      () => live && setImages([]),
    )
    return () => {
      live = false
    }
  }, [projectId, taken])
  return (
    <Overlay onClose={onClose} className="stack scroll">
        <div className="row">
          <h3 className="grow">{t('episode.refs.pick')}</h3>
          <IconButton label={t('app.close')} small onClick={onClose}>
            ✕
          </IconButton>
        </div>
        {images === null && <p className="muted">{t('app.loading')}</p>}
        {images?.length === 0 && <p className="faint">{t('episode.refs.empty')}</p>}
        <div className="picture-pick">
          {images?.map((image) => (
            <button key={image.id} className="picture-pick-item" onClick={() => onPick(image.id)}>
              <img src={image.url} alt="" loading="lazy" />
            </button>
          ))}
        </div>
      </Overlay>
  )
}
