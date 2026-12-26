import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  api,
  peek,
  sectionOf,
  type BookSource,
  type ChapterBrief,
  type EntityKind,
  type Illustration,
  type IllustrationBrief,
  type ImageSize,
  type Project,
} from '../api'
import Loading from '../components/Loading'
import ProjectHeader from '../components/ProjectHeader'
import { Composer } from '../components/Composer'
import { ProposalList } from '../components/SceneProposals'
import { zoomLink } from '../components/Lightbox'
import { BookIcon, PaperclipIcon, TrashIcon } from '../components/icons'
import { useShowPrompt } from '../showPrompt'
import CardGrid from '../components/CardGrid'
import { Bubble, DialogLog, DrawnPicture, PromptFold, RefFold, type RefItem } from '../components/DrawDialog'
import { HelpButton } from '../components/HelpButton'
import { MissingLinks } from '../components/MissingLinks'
import { CardRefRows } from '../components/CardRefs'
import { errorText, useI18n } from '../i18n'
import { ask, askDelete } from '../dialogs'
import IconButton from '../components/IconButton'
import DrawNotice, { DefaultDrawNotice } from '../components/DrawNotice'
import { useDrawing } from '../components/useDrawing'
import Overlay from '../components/Overlay'

/** The address of a picture not kept on the server yet: it is made with the first words, so
 * opening "Create new picture" and leaving adds no empty card (LOR-46). */
const NEW = 'new'
const BLANK: Illustration = { id: NEW, title: '', cover: '', created_at: '', messages: [] }

/**
 * The "Pictures" section: illustrations of the book as a board of cards. A card is added by
 * hand; inside it the user says what to draw, the model finds the moment of the book, who
 * and what is in it, takes their pictures as references and draws (owner's notes 25.11).
 */
export default function Illustrations() {
  const { t } = useI18n()
  const navigate = useNavigate()
  const { projectId = '', illustrationId } = useParams()
  const [project, setProject] = useState<Project | null>(() => peek.project(projectId) ?? null)
  const [items, setItems] = useState<IllustrationBrief[] | null>(null)
  const [error, setError] = useState('')
  const base = `/projects/${projectId}/images`
  // The picture whose dialogue began at /images/new: its address changes, the dialogue stays.
  const [begun, setBegun] = useState('')

  useEffect(() => {
    const fail = (e: unknown) => setError(errorText(t, e))
    api.project(projectId).then(setProject, fail)
    api.illustrations(projectId).then(setItems, fail)
  }, [projectId, t, illustrationId])

  if (!project) return error ? <main className="page error">{error}</main> : <Loading />

  const add = () => {
    setBegun('')
    navigate(`${base}/${NEW}`)
  }

  return (
    <>
      <ProjectHeader project={project} />
      <main className="page stack">
        <div className="page-head">
          <div className="grow">
            <h1>{t('images.title')}</h1>
            <p className="muted">{t('images.hint')}</p>
          </div>
          {/* No "+" inside a picture (owner's notes 03.12, item 134): a new one is made from
              the first tile of the list. */}
          <HelpButton title={t('images.title')} paragraphs={[t('images.help')]} />
        </div>
        {error && <p className="error">{error}</p>}
        {/* An open picture shows its own notice: a model chosen in its dialogue counts there. */}
        {!illustrationId && <DefaultDrawNotice hasStyle={Boolean(project.style_id)} />}
        {illustrationId ? (
          <IllustrationChat
            key={illustrationId === begun ? NEW : illustrationId}
            id={illustrationId}
            onMade={(id) => {
              setBegun(id)
              navigate(`${base}/${id}`, { replace: true })
            }}
            project={project}
            onClose={() => navigate(base)}
            onDeleted={() => navigate(base)}
            onDropped={() => api.illustrations(projectId).then(setItems, () => {})}
          />
        ) : (
          // Cards like the characters' and places': "Create new picture" first (item 45).
          items && (
            <CardGrid
              actions={[]}
              pictures
              create={{ title: t('images.create'), onClick: add }}
              tiles={items.map((item) => ({
                id: item.id,
                title: item.title || t('images.untitled'),
                cover: item.cover || undefined,
              }))}
              onOpen={(id) => navigate(`${base}/${id}`)}
            />
          )
        )}
      </main>
    </>
  )
}

interface ChatProps {
  id: string
  project: Project
  /** The new picture was made on the server and has an id now. */
  onMade: (id: string) => void
  onClose: () => void
  onDeleted: () => void
  /** An empty picture was removed on the way out; the list is read again. */
  onDropped: () => void
}

/** The dialogue of one picture: the user's words, the model's questions and plans, pictures. */
function IllustrationChat({ id, project, onMade, onClose, onDeleted, onDropped }: ChatProps) {
  const { t } = useI18n()
  const [item, setItem] = useState<Illustration | null>(id === NEW ? BLANK : null)
  const [text, setText] = useState('')
  // The place of a moment put in by "Pick from the book": sent with the words, so the book is
  // not searched for it again (owner's notes 03.12, item 136). An emptied field drops it.
  const [source, setSource] = useState<BookSource | null>(null)
  const [busy, setBusy] = useState<'' | 'think' | 'draw'>('')
  const [size, setSize] = useState<ImageSize>('1:1')
  const [error, setError] = useState('')
  const [picking, setPicking] = useState(false)
  // The words being answered came with their place in the book: nothing is looked for.
  const [picked, setPicked] = useState(false)
  // References the user removed with the cross: not sent to the next drawings (item 58).
  const [skip, setSkip] = useState<string[]>([])
  // Pictures attached with the paperclip for the next drawing (item 82).
  const [attached, setAttached] = useState<RefItem[]>([])
  const drawing = useDrawing(Boolean(project.style_id))
  const { canDraw, value: drawModel } = drawing
  const clip = useRef<HTMLInputElement>(null)
  const showPrompt = useShowPrompt()
  const end = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()

  // Set once this window has made its picture: the dialogue is here already, nothing to read.
  const madeHere = useRef(false)
  // The window may be closed while the picture is being made: then its address is not opened.
  const open = useRef(true)
  useEffect(() => {
    open.current = true
    return () => {
      open.current = false
    }
  }, [])

  useEffect(() => {
    if (id === NEW || madeHere.current) return
    api.illustration(id).then(setItem, (e) => setError(errorText(t, e)))
  }, [id, t])
  // A picture left with no dialogue and no image is not kept (owner's notes 28.11, item 62):
  // leaving it any way (the cross, another section, "+") deletes it. Only a loaded, empty
  // picture counts, so a picture still loading is never touched.
  const latest = useRef<Illustration | null>(null)
  const dropped = useRef(onDropped)
  useEffect(() => {
    latest.current = item
    dropped.current = onDropped
  })
  useEffect(
    () => () => {
      const last = latest.current
      if (last && last.id !== NEW && last.id === id && last.messages.length === 0) {
        api.deleteIllustration(id).then(() => dropped.current(), () => {})
      }
    },
    [id],
  )
  // Braces matter: new Chrome returns a Promise from scrollIntoView, and React would call it
  // as the effect's cleanup ("l is not a function", owner's notes 26.11).
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [item, busy])

  // The card with its references window open, to make what the picture lacks (item 142).
  const openCard = (who: { entity_id: string; kind: string }) =>
    navigate(`/projects/${project.id}/${sectionOf(who.kind as EntityKind)}/${who.entity_id}?refs=1`)

  /** Draws the last plan. Cards of it without a reference are named first (owner's notes
   * 27.11): "No" opens the first such card to make one, and the plan waits for "Draw". */
  const draw = async (current: Illustration) => {
    const plan = current.messages[current.messages.length - 1]
    if (!plan?.prompt || !canDraw) return
    if (plan.missing.length) {
      const names = plan.missing.map((m) => m.name).join(', ')
      const go = await ask(t('images.missing.confirm', { names }), {
        yes: t('images.missing.yes'),
        no: t('images.missing.no'),
      })
      if (!go) return openCard(plan.missing[0])
    }
    setBusy('draw')
    // The picture drawn last goes with the next one, unless the user removed it (item 58).
    const previous = [...current.messages].reverse().find((m) => m.image_id)?.image_id ?? ''
    setItem(
      await api.drawIllustration(current.id, size, skip.includes(previous) ? '' : previous, skip, attached.map((a) => a.id), drawModel),
    )
    // Attached for this drawing; the picture just drawn carries them on (item 58).
    setAttached([])
  }
  // The paperclip (owner's notes 29.11, item 82): a picture of one's own, kept among the
  // project's pictures and attached to the next drawing.
  const attach = async (file: File | undefined) => {
    if (clip.current) clip.current.value = ''
    if (!file) return
    setError('')
    try {
      const [made] = await api.uploadImages(project.id, [file])
      setAttached((had) => [...had, { id: made.id, url: made.url }])
    } catch (e) {
      setError(errorText(t, e))
    }
  }

  // "Show the prompt" off: a plan is drawn at once; on, it waits for "Draw" (owner's notes
  // 28.11, item 46).
  const send = async () => {
    const words = text.trim()
    if (!words) return
    setBusy('think')
    setError('')
    setText('')
    const from = source
    setSource(null)
    setPicked(Boolean(from))
    let target = id === NEW ? '' : id
    try {
      if (!target) {
        target = (await api.createIllustration(project.id)).id
        madeHere.current = true
        if (open.current) onMade(target)
        // The name typed before the first words. Not kept: the words still go on (LOR-84).
        if (item?.title)
          await api.renameIllustration(target, item.title).catch((e) => setError(errorText(t, e)))
      }
      const answered = await api.askIllustration(target, words, from ?? undefined)
      setItem(answered)
      setBusy('')
      if (!showPrompt) await draw(answered)
    } catch (e) {
      setError(errorText(t, e))
      // Words the server has not kept go back into the field, with their place in the book.
      const giveBack = () => {
        setText(words)
        setSource(from)
      }
      const kept = item?.messages.length ?? 0
      if (!target) giveBack()
      else
        await api.illustration(target).then((now) => {
          setItem(now)
          if (now.messages.length === kept) giveBack()
        }, giveBack)
    }
    setBusy('')
  }
  const drawAgain = async () => {
    if (!item) return
    setError('')
    try {
      await draw(item)
    } catch (e) {
      setError(errorText(t, e))
      api.illustration(id).then(setItem, () => {})
    }
    setBusy('')
  }
  // The name being typed; null while it is not being changed.
  const [name, setName] = useState<string | null>(null)
  const rename = async () => {
    if (name === null || !item) return
    if (name.trim() === item.title) return setName(null)
    if (id === NEW) {
      // Kept here until the first words make the picture.
      setItem({ ...item, title: name.trim() })
      return setName(null)
    }
    try {
      setItem(await api.renameIllustration(id, name))
    } catch (e) {
      setError(errorText(t, e))
    }
    setName(null)
  }
  const remove = async () => {
    if (id === NEW) return onDeleted()
    if (!(await askDelete(t('images.delete.confirm')))) return
    try {
      await api.deleteIllustration(id)
      onDeleted()
    } catch (e) {
      setError(errorText(t, e))
    }
  }

  // Every picture of the dialogue, to leaf through in the lightbox.
  const drawn = (item?.messages ?? []).map((m) => m.image_url).filter(Boolean)
  // The last message is a plan not drawn yet: the user said "No" to drawing without a reference.
  const waiting = item?.messages.length ? item.messages[item.messages.length - 1].prompt !== '' : false
  // Above the field: the waiting plan's card pictures and the picture drawn last (item 58).
  const previous = [...(item?.messages ?? [])].reverse().find((m) => m.image_id)?.image_id ?? ''
  const plan = waiting && item ? item.messages[item.messages.length - 1] : null
  const planned = plan?.reference_ids ?? []
  // The cards' pictures are shown card by card under the prompt (item 137); the folded strip
  // keeps the picture drawn before and any reference of an older plan without cards.
  const byCard = new Set((plan?.card_refs ?? []).flatMap((c) => c.image_ids))
  const strip = [
    ...planned.filter((ref) => !byCard.has(ref)).map((ref) => ({ id: ref, url: `/api/images/${ref}/file` })),
    ...(previous && !planned.includes(previous) ? [{ id: previous, url: `/api/images/${previous}/file`, previous: true }] : []),
  ].filter((ref) => !skip.includes(ref.id))
  // A cross or a pick in the cards' rows: the plan's prompt is written again at once.
  const chooseRefs = async (entityId: string, imageIds: string[]) => {
    setError('')
    try {
      setItem(await api.chooseIllustrationRefs(id, entityId, imageIds))
    } catch (e) {
      setError(errorText(t, e))
    }
  }

  return (
    <section className="stack illustration-chat">
      {/* The name can be changed; "Pick from the book" is an icon beside the bin (owner's notes 27.11, item 15). */}
      <div className="row illustration-head">
        <input
          className="illustration-title grow"
          value={name ?? item?.title ?? ''}
          maxLength={300}
          placeholder={t('images.untitled')}
          title={t('images.rename')}
          aria-label={t('images.rename')}
          disabled={!item}
          onChange={(e) => setName(e.target.value)}
          onBlur={rename}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.currentTarget.blur()
            if (e.key === 'Escape') {
              setName(null)
              e.currentTarget.blur()
            }
          }}
        />
        <IconButton
          label={t('images.pick')} small
          disabled={busy !== ''}
          onClick={() => setPicking(true)}
        >
          <BookIcon />
        </IconButton>
        <IconButton label={t('app.delete')} small danger onClick={remove}>
          <TrashIcon />
        </IconButton>
        <IconButton label={t('app.close')} small onClick={onClose}>
          ✕
        </IconButton>
      </div>
      <DrawNotice drawing={drawing} />
      <DialogLog endRef={end}>
        {item?.messages.length === 0 && <p className="faint">{t('images.start')}</p>}
        {item?.messages.map((m, n) => (
          <Bubble key={n} role={m.role}>
            {m.text && <p>{m.text}</p>}
            {m.cast.length > 0 && (
              <p className="small muted">
                {t('images.cast')}: {m.cast.join(', ')}
              </p>
            )}
            {m.prompt && (
              // The plan waiting for "Draw" shows its prompt open when "Show the prompt" is on;
              // its references are inside it, a cross on each (item 82).
              <PromptFold
                key={`prompt-${n}-${waiting && n === item.messages.length - 1}`}
                title={t('gallery.prompt.show')}
                text={m.prompt}
                projectId={project.id}
                startOpen={showPrompt && waiting && n === item.messages.length - 1}
              />
            )}
            {m.prompt && waiting && n === item.messages.length - 1 && (
              <>
                <CardRefRows
                  projectId={project.id}
                  cards={m.card_refs.filter((c) => !m.missing.some((x) => x.entity_id === c.entity_id))}
                  disabled={busy !== ''}
                  onChoose={(entityId, ids) => void chooseRefs(entityId, ids)}
                  onOpenCard={openCard}
                />
                <RefFold items={strip} disabled={busy !== ''} onRemove={(ref) => setSkip((had) => [...had, ref])} />
              </>
            )}
            {/* Item 80: a drawn picture does not repeat the references it was drawn from; the
                waiting plan shows them card by card above (item 137). */}
            {m.reference_urls.length > 0 && !m.image_url && !(waiting && n === item.messages.length - 1) && (
              <div className="used-refs">
                {m.reference_urls.map((url, k) => (
                  <a key={url} {...zoomLink(m.reference_urls, k)}>
                    <img src={url} alt="" loading="lazy" />
                  </a>
                ))}
              </div>
            )}
            {m.image_url && <DrawnPicture url={m.image_url} urls={drawn} />}
            {waiting && n === item.messages.length - 1 && !busy && (
              <>
                <MissingLinks
                  label={t('images.missing.title')}
                  missing={m.missing}
                  onPick={(entityId) => {
                    const who = m.missing.find((o) => o.entity_id === entityId)
                    if (who) openCard(who)
                  }}
                />
                {/* Ready answers in the gold of the chat's source numbers (owner's notes 27.11, item 21). */}
                <div className="quick-replies">
                  <button className="quick-reply" disabled={!canDraw} onClick={drawAgain}>
                    {t('images.draw')}
                  </button>
                </div>
              </>
            )}
          </Bubble>
        ))}
        {busy && (
          <Bubble role="assistant">
            {/* The book is searched only until a prompt is planned (item 81). */}
            <p className="chat-progress">
              {busy !== 'think'
                ? t('images.drawing')
                : item?.messages.some((m) => m.prompt)
                  ? t('images.reworking')
                  : picked
                    ? t('images.reading')
                    : t('images.thinking')}
            </p>
          </Bubble>
        )}
      </DialogLog>
      {error && <p className="error small">{error}</p>}
      {picking && (
        <BookPicker
          project={project}
          onPick={(words, from) => {
            setText(words)
            setSource(from)
            setPicking(false)
          }}
          onClose={() => setPicking(false)}
        />
      )}
      <input ref={clip} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => attach(e.target.files?.[0])} />
      {/* The same field as in every dialogue, with the picture's aspect ratio (owner's notes 27.11, items 21 and 30). */}
      <Composer
        value={text}
        onChange={(next) => {
          setText(next)
          if (!next.trim()) setSource(null)
        }}
        onSend={send}
        placeholder={t('images.placeholder')}
        disabled={busy !== ''}
        sendDisabled={!text.trim()}
        maxLength={2000}
        onError={setError}
        size={{ value: size, onChange: setSize }}
        attachments={attached}
        drawModel={drawing}
        onDetach={(ref) => setAttached((had) => had.filter((a) => a.id !== ref))}
        tools={
          <IconButton
            label={t('refs.attach')} small
            disabled={busy !== ''}
            onClick={() => clip.current?.click()}
          >
            <PaperclipIcon />
          </IconButton>
        }
      />
    </section>
  )
}

interface PickerProps {
  project: Project
  onPick: (words: string, source: BookSource) => void
  onClose: () => void
}

/** "Pick from the book": a chapter, then its scenes; a press puts the scene's description
 * into the request box (owner's notes 26.11). The scenes are the chapter's one kept split,
 * the same list "Split into scenes" shows (owner's notes 27.11, item 25). */
function BookPicker({ project, onPick, onClose }: PickerProps) {
  const { t } = useI18n()
  const chapters = project.chapters.filter((c) => !c.private).sort((a, b) => a.position - b.position)
  const [chapter, setChapter] = useState<ChapterBrief | null>(null)

  return (
    <Overlay onClose={onClose} className="stack scroll">
        <div className="row">
          {chapter && (
            <IconButton label={t('images.pick.back')} small onClick={() => setChapter(null)}>
              ‹
            </IconButton>
          )}
          <h3 className="grow">{chapter ? chapter.title || t('book.untitled') : t('images.pick')}</h3>
          <IconButton label={t('app.close')} small onClick={onClose}>
            ✕
          </IconButton>
        </div>
        {!chapter && (
          <div className="stack">
            {chapters.length === 0 && <p className="faint">{t('images.pick.no_chapters')}</p>}
            {chapters.map((c) => (
              <button key={c.id} className="btn ghost" style={{ justifyContent: 'flex-start' }} onClick={() => setChapter(c)}>
                {c.title || t('book.untitled')}
              </button>
            ))}
          </div>
        )}
        {chapter && (
          <ProposalList
            chapterId={chapter.id}
            confirm={false}
            onPick={(p) =>
              onPick(p.summary || p.title, { chapter_id: chapter.id, paragraph_from: p.paragraph_from, paragraph_to: p.paragraph_to })
            }
          />
        )}
      </Overlay>
  )
}
