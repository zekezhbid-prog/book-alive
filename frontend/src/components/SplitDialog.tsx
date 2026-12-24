// The scenes page's "Split a chapter" dialog: pick a chapter, see its proposed scenes, make
// one a card. Used by pages/Scenes.tsx.
import { useState } from 'react'
import { api, type ChapterBrief, type SceneProposal } from '../api'
import AiNotice, { useTextModelReady } from './AiNotice'
import { ProposalList } from './SceneProposals'
import { errorText, useI18n } from '../i18n'

interface SplitProps {
  chapters: ChapterBrief[]
  /** The chapter chosen when the dialog opens. */
  initialChapterId: string
  onClose: () => void
  onDone: (firstSceneId: string | undefined) => void
}

/** Pick a chapter, then one of its proposed scenes becomes a card (as in the reader). The
 * chapter is split once, with the price asked first; later it shows the kept split. */
export function SplitDialog({ chapters, initialChapterId, onClose, onDone }: SplitProps) {
  const { t } = useI18n()
  const aiReady = useTextModelReady()
  const [chapterId, setChapterId] = useState(initialChapterId)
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
