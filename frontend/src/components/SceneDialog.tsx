import { useEffect, useRef, useState, type ReactNode } from 'react'
import { marked } from '../marked'
import { api, ApiError, type ImageSize, type JobState, type Scene, type SceneLine } from '../api'
import { ask } from '../dialogs'
import { errorText, useI18n } from '../i18n'
import { useJob } from '../useJob'
import { Composer } from './Composer'
import Elapsed from './Elapsed'
import { Bubble, DialogLog, DrawnPicture, PromptFold, RefFold, RefThumbs, type RefItem } from './DrawDialog'
import { PaperclipIcon, RefreshIcon } from './icons'
import { useShowPrompt } from '../showPrompt'
import IconButton from './IconButton'
import { MissingLinks } from './MissingLinks'
import DrawNotice from './DrawNotice'
import { EstimateFailed, useEstimate } from './EstimateNotice'
import { useDrawing } from './useDrawing'

type Busy = '' | 'prompt' | 'frame' | 'enrich' | 'apply' | 'upload'

interface Props {
  scene: Scene
  /** Its book: the text model that translates a prompt on the language switch (item 75). */
  projectId: string
  aiReady: boolean
  /** The project has a style: the first frame, like every picture, is drawn only in one. */
  hasStyle: boolean
  onChange: (scene: Scene) => void
  /** A missing picture's name: the card's references window over the scene. */
  onAddReference: (entityId: string) => void
  /** Goes up by one each time "Add to the description" is pressed by the scene's text. */
  enrichAsk?: number
  /** The block of the scene text "Add more" was pressed in; -1 is the whole scene. */
  enrichSub?: number
  /** Goes up by one on "Change" by the video prompt's status: the field waits for the change. */
  changeAsk?: number
}

/**
 * The scene card as one dialogue that leads to the video prompt (owner's notes 27.11): the
 * references found are already in, a missing one is a link to make it; "Build the video
 * prompt", then words change it (and may take a picture in or leave one out); the first frame
 * is drawn here with its aspect ratio and fixed by a remark; "Add to the description" offers
 * a fuller description to apply. The lines are kept with the scene.
 */
export function SceneDialog({ projectId, scene, aiReady, hasStyle, onChange, onAddReference, enrichAsk = 0, enrichSub = -1, changeAsk = 0 }: Props) {
  const { t } = useI18n()
  const [text, setText] = useState('')
  const [said, setSaid] = useState('') // the user's words on screen while the model works
  const [busy, setBusy] = useState<Busy>('')
  const [error, setError] = useState('')
  const [size, setSize] = useState<ImageSize>('16:9')
  // The frame a remark goes to after "Fix".
  const [fixing, setFixing] = useState('')
  // "Change" by the prompt's status pressed: the field says what it changes (item 49).
  const [changing, setChanging] = useState(false)
  const field = useRef<HTMLTextAreaElement>(null)
  const clip = useRef<HTMLInputElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const showPrompt = useShowPrompt()
  const lines = scene.chat
  const last = lines[lines.length - 1]

  /** One step: the user's words, the model's work, then both lines are kept. */
  const step = async (
    kind: Busy,
    words: string,
    work: () => Promise<SceneLine[]>,
  ) => {
    setBusy(kind)
    setSaid(words)
    setError('')
    try {
      const answer = await work()
      const user: SceneLine[] = words ? [{ role: 'user', kind: 'text', text: words }] : []
      onChange(await api.addSceneChat(scene.id, [...user, ...answer]))
      setText('')
      return true
    } catch (e) {
      setError(errorText(t, e))
      return false
    } finally {
      setBusy('')
      setSaid('')
    }
  }
  // The video prompt is written on the server by itself: it and its lines of the dialogue are
  // kept even if the page is closed; opened again, the page shows the work going on (LOR-19).
  const typed = useRef('')
  const [job, follow] = useJob(
    scene.id,
    () => api.scenePromptJob(scene.id),
    (ended) => {
      const failure = ended ? ended.error : 'job_lost'
      if (!failure) return void api.scene(scene.id).then(onChange, (e) => setError(errorText(t, e)))
      setError(errorText(t, new ApiError(502, failure)))
      // The words go back to the field to be sent again.
      setText((had) => had || typed.current)
    },
  )
  const write = async (words: string, start: () => Promise<JobState>) => {
    setBusy('prompt')
    setError('')
    try {
      follow(await start())
      typed.current = words
      setText('')
    } catch (e) {
      setError(errorText(t, e))
    } finally {
      setBusy('')
    }
  }
  const working: Busy = job ? 'prompt' : busy
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' })
  }, [lines.length, working])
  const say = (words: string) => step('', words, async () => [])

  // Not every picture the scene wants is there: asked before going on with what there is.
  const enoughRefs = async () => !scene.missing.length || (await ask(t('scene.missing.confirm')))
  const build = async (note: string) => {
    if (!(await enoughRefs())) return
    await write(note, () =>
      api.buildScenePrompt(scene.id, note, note || t('scene.chat.build'), t('scene.chat.built'), t('scene.refs.changed')),
    )
  }
  const refine = (change: string) =>
    write(change, () =>
      api.refineScenePrompt(scene.id, change, change, t('scene.chat.refined'), t('scene.refs.changed')),
    )
  // "Show the prompt" on: the frame's prompt first, drawn by "Draw" (owner's notes 28.11,
  // items 46, 51); off: drawn at once.
  const frame = () =>
    showPrompt
      ? step('', t('scene.chat.frame'), async () => [
          { role: 'assistant', kind: 'frame_prompt', text: t('scene.chat.frame.prompt'), prompt: scene.frame_prompt },
        ])
      : drawFrame(t('scene.chat.frame'), '')
  const drawFrame = async (words: string, prompt: string) => {
    if (!canDraw) return
    await step('frame', words, async () => {
      const next = await api.generateSceneFrame(scene.id, prompt, size, attached.map((a) => a.id), drawModel)
      setAttached([])
      return [{ role: 'assistant', kind: 'frame', image_id: next.frames[0]?.id ?? '' }]
    })
  }
  // Words under the frame's prompt change it; the new one waits for "Draw" again (item 47).
  const refineFrame = (prompt: string, change: string) =>
    step('prompt', change, async () => {
      const next = await api.refineFramePrompt(scene.id, prompt, change)
      return [{ role: 'assistant', kind: 'frame_prompt', text: t('scene.chat.frame.prompt'), prompt: next.text }]
    })
  // "Cancel" under a frame just drawn: the frame goes, the first frame can be asked for again.
  const dropFrame = (imageId: string) =>
    step('', t('app.cancel'), async () => {
      await api.deleteImage(imageId)
      return []
    })
  const fixFrame = async (remark: string) => {
    const imageId = fixing
    if (!canDraw) return
    if (
      await step('frame', remark, async () => {
        await api.redoImage(imageId, { remark, size, image_model: drawModel })
        return [{ role: 'assistant', kind: 'frame', image_id: imageId }]
      })
    )
      setFixing('')
  }
  const enrich = (wishes: string, sub: number) =>
    step('enrich', wishes || (sub >= 0 ? `${t('scene.enrich')}: ${t('scene.subscene', { n: sub + 1 })}` : t('scene.chat.enrich')), async () => {
      const offer = await api.enrichScene(scene.id, wishes, sub)
      return [{ role: 'assistant', kind: 'enrich', text: offer.text, added: offer.added, sub }]
    })
  // The link by the scene's text: the offer comes here, with "Apply" / "No need" (item 43).
  const changeAsked = useRef(changeAsk)
  useEffect(() => {
    if (changeAsk === changeAsked.current) return
    changeAsked.current = changeAsk
    setFixing('')
    setChanging(true)
    field.current?.focus()
  }, [changeAsk])
  const asked = useRef(enrichAsk)
  useEffect(() => {
    if (enrichAsk === asked.current) return
    asked.current = enrichAsk
    if (!working && aiReady) void enrich('', enrichSub)
    // Only a new press; `enrich` reads the current scene.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enrichAsk])
  const apply = (offer: Required<SceneLine>) =>
    step('apply', t('scene.chat.apply'), async () => {
      await (offer.sub >= 0
        ? api.saveSubscene(scene.id, offer.sub, offer.text)
        : api.saveSceneSummary(scene.id, offer.text))
      return [{ role: 'assistant', kind: 'text', text: t('scene.chat.applied') }]
    })
  // The paperclip, as in the Images dialogue (owner's notes 30.11, item 106): a picture of
  // one's own, kept among the project's pictures, a sample of look, style and pose for the
  // next first frame.
  const [attached, setAttached] = useState<RefItem[]>([])
  const drawing = useDrawing(hasStyle)
  const { canDraw, value: drawModel } = drawing
  const attach = async (file: File | undefined) => {
    if (clip.current) clip.current.value = ''
    if (!file) return
    setError('')
    try {
      const [made] = await api.uploadImages(projectId, [file])
      setAttached((had) => [...had, { id: made.id, url: made.url }])
    } catch (e) {
      setError(errorText(t, e))
    }
  }
  const dropRef = async (imageId: string) => {
    setError('')
    try {
      onChange(await api.chooseSceneReferences(scene.id, scene.references.map((r) => r.image_id).filter((id) => id !== imageId)))
    } catch (e) {
      setError(errorText(t, e))
    }
  }

  // Typed words: a remark on the frame after "Fix", wishes for a fuller description just
  // offered, a change of the prompt, or the note the first prompt is written with.
  const send = () => {
    const words = text.trim()
    if (!words) return
    if (fixing) return void fixFrame(words)
    setChanging(false)
    if (last?.kind === 'frame_prompt' && !changing) return void refineFrame(last.prompt, words)
    if (last?.kind === 'enrich' && !changing) return void enrich(words, last.sub)
    if (scene.prompt) return void refine(words)
    void build(words)
  }

  // What the next video prompt costs, before it is asked for (LOR-39).
  const refs = scene.references.map((r) => r.image_id).join()
  const cost = useEstimate(aiReady ? `${scene.id}|${scene.summary}|${scene.prompt}|${refs}` : '', () =>
    api.scenePromptEstimate(scene.id),
  )
  const { estimate } = cost
  // Where typed words go, as in `send`: only a build or a change of the video prompt waits for its cost.
  const asksPrompt = !fixing && (changing || (last?.kind !== 'frame_prompt' && last?.kind !== 'enrich'))

  // Every frame of the dialogue, to leaf through; a fixed frame keeps its id, so each line
  // asks for its own copy of the file.
  const frameUrl = (m: Required<SceneLine>, n: number) => (m.image_url ? `${m.image_url}?v=${n}` : '')
  const frames = lines.map(frameUrl).filter(Boolean)
  const lastPrompt = lines.map((m) => m.kind).lastIndexOf('prompt')
  const off = working !== '' || !aiReady

  const reply = (label: string, onClick: () => void, dim = false, draws = false, builds = false) => (
    <button
      key={label}
      className={`quick-reply${dim ? ' dim' : ''}`}
      disabled={off || (draws && !canDraw) || (builds && !cost.ready)}
      onClick={onClick}
    >
      {label}
    </button>
  )
  // Ready answers after the last line (owner's notes 27.11, item 21).
  const replies = (): ReactNode[] => {
    if (last?.kind === 'frame' && last.image_url) {
      return [
        reply(t('scene.chat.ok'), () => void say(t('scene.chat.ok'))),
        reply(
          t('scene.chat.fix'),
          () => {
            setFixing(last.image_id)
            field.current?.focus()
          },
          false,
          true,
        ),
        reply(t('app.cancel'), () => void dropFrame(last.image_id), true),
      ]
    }
    if (last?.kind === 'frame_prompt') {
      return [
        reply(t('scene.chat.frame.draw'), () => void drawFrame(t('scene.chat.frame.draw'), last.prompt), false, true),
        reply(t('app.cancel'), () => void say(t('app.cancel')), true),
      ]
    }
    if (last?.kind === 'enrich' && last.added.length) {
      return [
        reply(t('scene.chat.apply'), () => void apply(last)),
        reply(t('scene.chat.skip'), () => void say(t('scene.chat.skip')), true),
      ]
    }
    // "Add to the description" sits by the scene's text (items 34, 43); "Build again" is the
    // arrows by the last prompt (item 39).
    if (!scene.prompt) return [reply(t('scene.chat.build'), () => void build(''), false, false, true)]
    // With the prompt shown the frame's prompt comes first, nothing is drawn yet.
    return [reply(t('scene.chat.frame'), () => void frame(), false, !showPrompt)]
  }

  // A frame whose picture was deleted leaves no line (owner's notes 28.11, item 66).
  const line = (m: Required<SceneLine>, n: number) =>
    m.kind === 'frame' && !m.image_url ? null : (
    <Bubble key={n} role={m.role} wide={m.kind === 'prompt'}>
      {m.kind === 'enrich' ? (
        <>
          <p className="small muted">{t(m.added.length ? 'scene.chat.enrich.offer' : 'scene.enrich.none')}</p>
          {m.added.length > 0 && <p>{marked(m.text, m.added)}</p>}
        </>
      ) : (
        m.text && <p>{m.text}</p>
      )}
      {m.kind === 'frame_prompt' && <PromptFold key={`frame-${n}`} title={t('dialog.prompt')} text={m.prompt} projectId={projectId} startOpen />}
      {m.kind === 'prompt' && (
        <PromptFold
          // A newer prompt opens, the older ones fold.
          key={`prompt-${n}-${n === lastPrompt}`}
          // Its own length, for information, outside the prompt's text (item 154).
          title={m.seconds ? `${t('scene.prompt')} · ${t('scene.seconds', { n: m.seconds })}` : t('scene.prompt')}
          text={m.prompt}
          projectId={projectId}
          startOpen={n === lastPrompt}
          copy={n === lastPrompt}
          tools={
            n === lastPrompt && (
              <IconButton
                label={t('scene.chat.rebuild')} small
                disabled={off || !cost.ready}
                onClick={() => void build('')}
              >
                <RefreshIcon />
              </IconButton>
            )
          }
        />
      )}
      {/* The pictures that go with the video, inside the prompt's message (item 82); the
          last one stays, an empty choice would mean "by the rules" again. */}
      {m.kind === 'prompt' && n === lastPrompt && (
        <RefFold
          items={scene.references.map((r) => ({ id: r.image_id, url: r.url, title: r.entity_name }))}
          disabled={off || scene.references.length < 2}
          onRemove={(ref) => void dropRef(ref)}
        />
      )}
      {m.kind === 'frame' && <DrawnPicture url={frameUrl(m, n)} urls={frames} />}
    </Bubble>
  )

  return (
    <section className="stack illustration-chat scene-chat">
      <DialogLog endRef={end}>
        {/* The opening, not kept: what goes with the video and what is still missing. */}
        <Bubble role="assistant">
          <p>{t('scene.chat.hello')}</p>
          {/* How long the scene will run, from its text, before any prompt (item 154); what
              a remark may ask for (item 155). */}
          {scene.seconds > 0 && <p className="small muted">{t('scene.chat.length', { n: scene.seconds })}</p>}
          <p className="small faint">{t('scene.chat.wishes')}</p>
          {/* Who has references, with the pictures that go with the video, and who still has
              none (owner's notes 05.12, item 153); what is missing is a row of links, kept up to
              date with the scene (item 128). One link per card: several views are made inside. */}
          {scene.references.length > 0 && (
            <>
              <p className="small lacks">
                {t('scene.chat.has')} {[...new Set(scene.references.map((r) => r.entity_name).filter(Boolean))].join(', ')}
              </p>
              <RefThumbs items={scene.references.map((r) => ({ id: r.image_id, url: r.url, title: r.entity_name }))} />
            </>
          )}
          {scene.references.length === 0 && !scene.missing.length && (
            <p className="small faint">{t('scene.chat.no_refs')}</p>
          )}
          <MissingLinks label={t('scene.chat.lacks')} missing={scene.missing} onPick={onAddReference} />
        </Bubble>
        {lines.map(line)}
        {(said || job?.detail) && (
          <Bubble role="user">
            <p>{said || job?.detail}</p>
          </Bubble>
        )}
        {working && working !== 'apply' && (
          <Bubble role="assistant">
            <p className="chat-progress">
              {working === 'prompt'
                ? t('scene.build.busy')
                : working === 'enrich'
                  ? t('scene.enrich.busy')
                  : t('generate.image.busy')}
            </p>
            {job && <Elapsed key={job.id} seconds={job.seconds} />}
          </Bubble>
        )}
        {!working && <div className="quick-replies">{replies()}</div>}
      </DialogLog>
      {cost.error ? (
        <EstimateFailed cost={cost} />
      ) : (
        aiReady && (
          <p className="faint small">
            {cost.counting || !estimate
              ? `${t('run.estimate')}: ${t('run.estimate.loading')}`
              : t('scene.chat.cost', {
                  input: estimate.input_tokens.toLocaleString(),
                  output: estimate.output_tokens.toLocaleString(),
                })}
          </p>
        )
      )}
      {/* Once a frame can be drawn: the video prompt itself needs no picture. */}
      {(scene.prompt || last?.kind === 'frame' || last?.kind === 'frame_prompt') && <DrawNotice drawing={drawing} />}
      {error && <p className="error small">{error}</p>}
      <input
        ref={clip}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        hidden
        onChange={(e) => void attach(e.target.files?.[0])}
      />
      {/* The same field as in every dialogue (owner's notes 27.11, items 21 and 30). */}
      <Composer
        value={text}
        onChange={setText}
        onSend={send}
        // The field follows the step (items 47, 49).
        placeholder={t(
          fixing
            ? 'scene.chat.fix.placeholder'
            : changing
              ? 'scene.chat.placeholder.edit_prompt'
              : last?.kind === 'frame_prompt'
                ? 'scene.chat.placeholder.frame'
                : scene.prompt
                  ? 'scene.chat.placeholder.change'
                  : 'scene.chat.placeholder',
        )}
        disabled={off}
        sendDisabled={!text.trim() || (!!fixing && !canDraw) || (asksPrompt && !cost.ready)}
        maxLength={2000}
        fieldRef={field}
        onError={setError}
        size={{ value: size, onChange: setSize }}
        attachments={attached}
        drawModel={drawing}
        onDetach={(id) => setAttached((had) => had.filter((a) => a.id !== id))}
        tools={
          <IconButton
            label={t('refs.attach')} small
            disabled={off}
            onClick={() => clip.current?.click()}
          >
            <PaperclipIcon />
          </IconButton>
        }
      />
    </section>
  )
}
