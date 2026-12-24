// Parts of the references dialogue (ReferenceChat): the finished views above it, the prompt
// waiting for "Draw", the answers the window offers at each step and the bar of a picture
// being changed. They only show what ReferenceChat holds and call back on a press.
import type { ImageInfo, Variant } from '../api'
import { useI18n, type MessageKey } from '../i18n'
import type { useTwoLang } from '../twoLang'
import { PromptFold, LangSwitch } from './DrawDialog'
import { CheckIcon, CopyIcon, RefreshIcon } from './icons'
import IconButton from './IconButton'
import { zoomLink } from './Lightbox'

/** What the window is waiting for; '' is nothing. */
export type RefBusy = '' | 'prompt' | 'image' | 'upload' | 'variants' | 'views'

const BUSY_TEXT: Record<Exclude<RefBusy, ''>, MessageKey> = {
  prompt: 'generate.prompt.busy',
  image: 'generate.image.busy',
  upload: 'gallery.uploading',
  variants: 'variants.finding',
  views: 'views.finding',
}

type ViewLabel = (view: string) => string

/** The grey line at the end of the dialogue while the model works (item 37). */
export function RefBusyLine({ busy }: { busy: Exclude<RefBusy, ''> }) {
  const { t } = useI18n()
  return <p className="chat-progress">{t(BUSY_TEXT[busy])}</p>
}

/** The finished views of this look, small, above the dialogue; a press zooms them. */
export function RefDoneViews({
  views,
  viewLabel,
  onEdit,
  onDelete,
}: {
  views: ImageInfo[]
  viewLabel: ViewLabel
  onEdit: (image: ImageInfo) => void
  onDelete: (image: ImageInfo) => void
}) {
  const { t } = useI18n()
  if (!views.length) return null
  return (
    <div className="ref-done">
      {views.map((made, n) => (
        <a
          key={made.id}
          title={viewLabel(made.angle)}
          {...zoomLink(
            views.map((d) => d.url),
            n,
            {
              captions: views.map((d) => viewLabel(d.angle)),
              actions: [
                { label: t('ref.edit'), onClick: (at) => onEdit(views[at]) },
                { label: t('app.delete'), onClick: (at) => onDelete(views[at]) },
              ],
            },
          )}
        >
          <img src={made.url} alt={viewLabel(made.angle)} loading="lazy" />
        </a>
      ))}
    </div>
  )
}

/**
 * The prompt waiting for "Draw": plain text across the line, the language switch, "build
 * again" and "copy" on the right of its title (owner's notes 27.11, items 37, 39, 44).
 */
export function RefCurrentPrompt({
  title,
  prompt,
  twoLang,
  half,
  onHalf,
  off,
  onAgain,
}: {
  title: string
  prompt: string
  twoLang: ReturnType<typeof useTwoLang>
  half: 'english' | 'local'
  onHalf: (half: 'english' | 'local') => void
  off: boolean
  onAgain: () => void
}) {
  const { t } = useI18n()
  const showLocal = twoLang.both && half === 'local' && twoLang.local.trim() !== ''
  return (
    <PromptFold
      title={title}
      startOpen
      tools={
        <>
          <LangSwitch local={half === 'local'} onLocal={(on) => onHalf(on ? 'local' : 'english')} />
          <IconButton label={t('ref.collect.again')} small disabled={off} onClick={onAgain}>
            <RefreshIcon />
          </IconButton>
          <IconButton label={t('generate.copy')} small onClick={() => navigator.clipboard.writeText(prompt)}>
            <CopyIcon />
          </IconButton>
        </>
      }
      // The language marked in the switch from the first moment (item 64): while the
      // local half is being made, a "translating" line instead of the English text.
      body={
        twoLang.both && half === 'local' && !showLocal && twoLang.waiting ? (
          <p className="chat-progress">{t('generate.prompt.translating')}</p>
        ) : (
          <p className="prompt-full">{showLocal ? twoLang.local : prompt}</p>
        )
      }
    />
  )
}

/** Looks the model found, waiting for "Save" or "Cancel"; the cross drops one of them. */
export function RefLooksOffer({
  found,
  onChange,
  onKeep,
}: {
  found: Variant[]
  /** `null` is "Cancel". */
  onChange: (found: Variant[] | null) => void
  onKeep: () => void
}) {
  const { t } = useI18n()
  return (
    <div className="stack variant-offer">
      <p>{t('variants.found', { n: found.length })}</p>
      {found.map((v) => (
        <div key={v.key} className="row">
          <span className="grow small">
            <b>{v.label}</b> · {t(`variants.shape.${v.shape}`)} — {v.description}
          </span>
          <IconButton label={t('app.delete')} small onClick={() => onChange(found.filter((x) => x.key !== v.key))}>
            ✕
          </IconButton>
        </div>
      ))}
      <div className="row wrap">
        <button className="btn primary small" onClick={onKeep}>
          <CheckIcon />
          {t('generate.face.apply')}
        </button>
        <button className="btn ghost small" onClick={() => onChange(null)}>
          {t('app.cancel')}
        </button>
      </div>
    </div>
  )
}

/** A put in picture: which view it is, or only a sample (`null`). */
export function RefUploadPick({
  views,
  viewLabel,
  onPick,
}: {
  views: string[]
  viewLabel: ViewLabel
  onPick: (view: string | null) => void
}) {
  const { t } = useI18n()
  return (
    <>
      <p>{t('ref.upload.ask')}</p>
      <div className="quick-replies">
        {views.map((view) => (
          <button key={view || 'free'} className="quick-reply" onClick={() => onPick(view)}>
            {viewLabel(view)}
          </button>
        ))}
        <button className="quick-reply dim" onClick={() => onPick(null)}>
          {t('ref.upload.sample')}
        </button>
      </div>
    </>
  )
}

/**
 * The answers under a picture just drawn: OK keeps it, Cancel takes it away (owner's notes
 * 28.11, item 47); the next views beside them draw at once. A remark on this picture is
 * typed in the field (item 38).
 */
export function RefPendingChoices({
  fixing,
  views,
  nextLook,
  canDraw,
  viewLabel,
  onAccept,
  onDrop,
  onGoOn,
}: {
  fixing: boolean
  /** The open views after this picture. */
  views: string[]
  /** Another look to go on with, when this one has no open views. */
  nextLook: Variant | null
  canDraw: boolean
  viewLabel: ViewLabel
  onAccept: () => void
  onDrop: () => void
  onGoOn: (view?: string) => void
}) {
  const { t } = useI18n()
  return (
    <>
      {fixing && <p>{t('ref.fix.ask')}</p>}
      <div className="quick-replies">
        <button className="quick-reply" onClick={onAccept}>
          {t('scene.chat.ok')}
        </button>
        <button className="quick-reply dim" onClick={onDrop}>
          {t('app.cancel')}
        </button>
        {views.length > 0 ? (
          views.slice(0, 6).map((view) => (
            <button key={view} className="quick-reply" disabled={!canDraw} onClick={() => onGoOn(view)}>
              {viewLabel(view)}
            </button>
          ))
        ) : (
          <button className="quick-reply" onClick={() => onGoOn()}>
            {nextLook ? t('generate.step.next_look', { look: nextLook.label }) : t('generate.step.done')}
          </button>
        )}
      </div>
    </>
  )
}

/**
 * The window's offer of the next picture: a finished look's face to start from, and about
 * six views (or a place's first pictures) as links; a press collects the prompt (item 37).
 */
export function RefOffer({
  text,
  refLooks,
  refLook,
  onRefLook,
  choices,
  samples,
}: {
  text: string
  refLooks: Variant[]
  refLook: string
  onRefLook: (key: string) => void
  choices: { key: string; label: string; onPick: () => void }[]
  samples: number
}) {
  const { t } = useI18n()
  return (
    <>
      <p>{text}</p>
      {refLooks.length > 0 && (
        <div className="row wrap" title={t('variants.ref.hint')}>
          <span className="small muted">{t('variants.ref')}</span>
          {refLooks.map((v) => (
            <button
              key={v.key}
              className={`chip ${refLook === v.key ? 'active' : ''}`}
              onClick={() => onRefLook(refLook === v.key ? '' : v.key)}
            >
              {v.label}
            </button>
          ))}
        </div>
      )}
      <div className="quick-replies">
        {choices.map((c) => (
          <button key={c.key} className="quick-reply" onClick={c.onPick}>
            {c.label}
          </button>
        ))}
        {samples > 0 && <span className="faint small">{t('ref.samples', { n: samples })}</span>}
      </div>
    </>
  )
}

/** A finished picture being changed: attached, the model edits it; the cross detaches it. */
export function RefEditBar({
  image,
  attached,
  viewLabel,
  off,
  onDetach,
  onStop,
}: {
  image: ImageInfo
  attached: boolean
  viewLabel: ViewLabel
  off: boolean
  onDetach: () => void
  onStop: () => void
}) {
  const { t } = useI18n()
  return (
    <div className="ref-attach">
      {attached ? (
        <>
          <img src={image.url} alt="" />
          <span className="grow small">{t('ref.edit.attached', { view: viewLabel(image.angle) })}</span>
          <IconButton label={t('ref.edit.detach')} small disabled={off} onClick={onDetach}>
            ✕
          </IconButton>
        </>
      ) : (
        <span className="grow small muted">{t('ref.edit.detached', { view: viewLabel(image.angle) })}</span>
      )}
      <button className="quick-reply" disabled={off} onClick={onStop}>
        {t('ref.edit.stop')}
      </button>
    </div>
  )
}
