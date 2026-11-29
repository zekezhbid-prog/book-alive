import { useEffect, useState, type ReactNode } from 'react'
import { api, type Episode, type ImageInfo, type SceneBrief } from '../api'
import { errorText, useI18n } from '../i18n'
import { CardTile } from './CardGrid'
import { RefThumbs } from './DrawDialog'
import FoldHead from './FoldHead'
import { PlusIcon } from './icons'

interface Props {
  projectId: string
  episodeId: string
  /** The episode's scenes, in order. */
  scenes: SceneBrief[]
  onClose: () => void
  onOpenScene: (id: string) => void
  /** The episode's own buttons beside the title: merge, export (item 83, 84). */
  tools?: ReactNode
  /** Under the scenes: merging scenes picks them here. */
  children?: ReactNode
}

/**
 * An episode of several scenes (owner's notes 29.11, items 70 to 73): its title and text,
 * the pictures that go with every scene of it, and its scenes as cards the width of the
 * field; a card opens the scene and its own dialogue.
 */
export default function EpisodeView({ projectId, episodeId, scenes, onClose, onOpenScene, tools, children }: Props) {
  const { t } = useI18n()
  const [episode, setEpisode] = useState<Episode | null>(null)
  const [error, setError] = useState('')
  const [refsOpen, setRefsOpen] = useState(true)
  const [picking, setPicking] = useState(false)
  useEffect(() => {
    let live = true
    api.episode(episodeId).then(
      (next) => live && setEpisode(next),
      (e) => live && setError(errorText(t, e)),
    )
    return () => {
      live = false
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

  return (
    <>
      <div className="row card-head">
        <h1 className="entity-name grow">{first?.episode_title || t('book.untitled')}</h1>
        {tools}
        <button className="btn ghost card-close" title={t('app.close')} aria-label={t('app.close')} onClick={onClose}>
          ✕
        </button>
      </div>
      {first && <p className="muted small">{first.chapter_title || t('book.untitled')}</p>}
      {error && <p className="error small">{error}</p>}
      {first?.episode_summary && <p className="episode-summary">{first.episode_summary}</p>}
      <FoldHead
        title={t('episode.refs')}
        open={refsOpen}
        onToggle={() => setRefsOpen(!refsOpen)}
        note={refs.length > 0 && <span className="faint small">{refs.length}</span>}
      >
        <button
          className="btn ghost small icon"
          title={t('episode.refs.add')}
          aria-label={t('episode.refs.add')}
          disabled={!episode}
          onClick={() => setPicking(true)}
        >
          <PlusIcon />
        </button>
      </FoldHead>
      {refsOpen && (
        <div className="stack">
          <p className="faint small">{t(refs.length ? 'episode.refs.hint' : 'episode.refs.none')}</p>
          {refs.length > 0 && (
            <RefThumbs
              items={refs.map((r) => ({ id: r.image_id, url: r.url, title: r.title }))}
              onRemove={(id) => void choose(refs.map((r) => r.image_id).filter((r) => r !== id))}
            />
          )}
        </div>
      )}
      <h4 className="episode-scenes-title">{t('episode.scenes.title')}</h4>
      {/* Each scene a card the width of the field, its number and a few lines of it. */}
      <div className="card-grid episode-scenes">
        {scenes.map((scene) => (
          <CardTile
            key={scene.id}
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
            onClick={() => onOpenScene(scene.id)}
          />
        ))}
      </div>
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
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog stack scroll">
        <div className="row">
          <h3 className="grow">{t('episode.refs.pick')}</h3>
          <button className="btn ghost small icon" title={t('app.close')} aria-label={t('app.close')} onClick={onClose}>
            ✕
          </button>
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
      </div>
    </div>
  )
}
