export type Mode = 'reader' | 'writer'

export type ReviewKind = 'grammar' | 'editorial' | 'contradictions'

export interface RemarkPlace {
  chapter_id: string
  chapter_title: string
  paragraph: number | null
  quote: string
}

export interface Remark {
  category: string
  problem: string
  suggestion: string
  places: RemarkPlace[]
  /** A typesetting remark: "Fix all" corrects it without a model. */
  fixable: boolean
}

/** One tick of a check dialog. `code` items run without a model and cost nothing. */
export interface ReviewCheck {
  id: string
  kind: ReviewKind
  engine: 'ai' | 'code'
  default: boolean
  /** Contradictions that first read every chapter for notes (one request per chapter). */
  reads_text: boolean
}

/** A beta reader's review of one chapter, kept with it. */
/** Numbers by chapter, counted from the text without a model. */
export interface WordCount {
  word: string
  count: number
}

export interface ChapterNumbers {
  chapter_id: string
  title: string
  chars: number
  words: number
  sentences: number
  paragraphs: number
  /** Words per sentence. */
  avg_sentence: number
  /** Share of the words spoken by characters, 0..1. */
  dialogue: number
  longest: { paragraph: number; quote: string; words: number }[]
  top_words: WordCount[]
}

export interface BookNumbers {
  language: string
  chapters: ChapterNumbers[]
  words: number
  chars: number
  avg_sentence: number
  dialogue: number
  top_words: WordCount[]
}

export interface BetaReview {
  id: string
  /** Empty for one review of several chapters (the whole book). */
  chapter_id: string
  /** The chapters of such a review. */
  chapter_ids: string[]
  reader: string
  tone: string
  asks: string[]
  text: string
  created_at: string
  /** The chapter text changed after the review was written. */
  outdated: boolean
}

/** A finished check kept on the server: what was checked and, when opened, what was found. */
export interface ReviewRunBrief {
  id: string
  kind: ReviewKind
  /** Empty for contradictions: they look at the whole book. */
  chapter_ids: string[]
  checks: string[]
  count: number
  created_at: string
}
export interface ReviewRun extends ReviewRunBrief {
  remarks: Remark[]
}

/** The book's language as found from its text, and the ticks offered for it. */
export interface ReviewChecks {
  language: 'ru' | 'be' | 'en' | 'other'
  checks: ReviewCheck[]
}

/** A scene the model proposed for a chapter; a card is made only when the user picks it. */
export interface SceneProposal {
  number: number
  paragraph_from: number
  paragraph_to: number
  title: string
  summary: string
  vivid: boolean
  /** The card made from it before, or empty. */
  scene_id: string
}

export interface SceneProposals {
  chapter_id: string
  /** False until the chapter is split once. */
  exists: boolean
  /** The chapter text changed since the split: split again before making a card. */
  stale: boolean
  items: SceneProposal[]
}

export interface ChapterBrief {
  id: string
  position: number
  title: string
  chars: number
  content_hash: string
  /** Closed to AI: the author's personal data, never sent to a model. */
  private?: boolean
}

export interface Chapter extends ChapterBrief {
  text: string
}

export interface Version {
  id: string
  number: number
  label: string
  created_at: string
  chapters: number
}

/** One thing done with versions (owner's notes 05.12, item 165). */
export interface VersionAction {
  kind: 'commit' | 'switch'
  number: number
  label: string
  at: string
}

export interface Changes {
  added: string[]
  removed: string[]
  edited: string[]
  renamed: string[]
  reordered: boolean
  dirty: boolean
}

export interface ProjectBrief {
  id: string
  title: string
  author: string
  mode: Mode
  created_at: string
  chapters: number
  chars: number
}

export interface Project {
  id: string
  title: string
  author: string
  mode: Mode
  source_filename: string
  split_method: 'headings' | 'pattern' | 'titles' | 'sections' | 'manual'
  style_id: string
  style_text: string
  /** Pictures that show one's own style (owner's notes 30.11, item 116). */
  style_sample_ids?: string[]
  created_at: string
  chapters: ChapterBrief[]
  version: Version | null
  changes: Changes | null
}

export interface SearchHit {
  chapter_id: string
  chapter_title: string
  paragraph: number
  snippet: string
}

export type ConnectionKind = 'openai'

export interface Connection {
  id: string
  name: string
  kind: ConnectionKind
  base_url: string
  manual: boolean
  api_key_hint: string
}

export interface ModelInfo {
  id: string
  name: string
  free: boolean | null
  image: boolean
  /** What the model produces; the pickers offer only the fitting ones. */
  kind: 'text' | 'image' | 'video' | 'other' | 'unknown'
  /** Takes pictures in (owner's notes 30.11, item 129). */
  vision?: boolean
}

export interface ModelSettings {
  text_connection_id: string
  text_model: string
  /** Per task; empty means the main text model. */
  text_analysis_connection_id: string
  text_analysis_model: string
  /** The strong model of the deep search: who is who and the main characters. */
  text_analysis_strong_connection_id: string
  text_analysis_strong_model: string
  text_chat_connection_id: string
  text_chat_model: string
  text_prompts_connection_id: string
  text_prompts_model: string
  image_connection_id: string
  image_model: string
  video_connection_id: string
  video_model: string
  /** "off": pictures are drawn at once, the prompt is not shown first (item 46). */
  image_show_prompt: string
}

export interface TestResult {
  reply: string
  input_tokens: number
  output_tokens: number
}

export type EntityKind = 'character' | 'location' | 'item'
export type EntitySection = 'characters' | 'locations' | 'items'
/** The part of the site where cards of a kind live: /characters, /locations, /items. */
export const sectionOf = (kind: EntityKind): EntitySection => `${kind}s`

export interface Estimate {
  chapters: number
  cached: number
  requests: number
  input_tokens: number
  output_tokens: number
}

/** What one picture usually takes, by the last ones of the model; `pictures` 0: not known. */
export interface PictureEstimate {
  pictures: number
  input_tokens: number
  output_tokens: number
}

/** Long work of the server (a check, a review, a video prompt): it goes on without the page. */
export interface JobState {
  id: string
  kind: string
  /** What is being done now: chapter | notes | compare | writing. */
  step: string
  /** What on: a chapter's title; for a video prompt, the user's words. */
  detail: string
  done: number
  total: number
  running: boolean
  seconds: number
  /** Id of what was saved. */
  result: string
  error: string
  /** A model is asked; false for a check done by code alone. */
  ai: boolean
}

export interface Run {
  id: string
  kind: EntityKind
  status: 'running' | 'done' | 'failed' | 'cancelled'
  total: number
  done: number
  error: string
  created_at: string
  /** What the reconciliation did: [name, merged into] and [unnamed card, joined to]. */
  merged: [string, string][]
  adopted: [string, string][]
  /** How long the run took, or has been going. */
  seconds: number
  stage: string
  stage_done: number
  stage_total: number
  /** A run over one card ("rebuild"): which card and what is written anew. */
  entity_id: string | null
  entity_name: string
  parts: RebuildPart[]
  /** Asked to stop; the answer the model is writing still comes first. */
  stopping: boolean
}

export type RebuildPart = 'facts' | 'summary' | 'appearance'

export interface ImproveRequest {
  wishes: string
  merge_with: string[]
  /** Read the chapters anew and replace the facts instead of adding. */
  scratch: boolean
  /** Only the merge, no model. */
  merge_only: boolean
}

export interface EntityBrief {
  id: string
  name: string
  aliases: string[]
  chapters: number
  facts: number
  stale: boolean
  /** Found without a proper name or as a group: listed apart, "in question". */
  uncertain?: boolean
  /** For the card's tile: a few words, where it first appears, its best picture. */
  blurb?: string
  first_chapter?: string
  cover?: string
}

export interface Fact {
  text: string
  quote: string
  chapter_id: string
  paragraph: number | null
  stale: boolean
}

export interface ChapterFacts {
  chapter_id: string
  chapter_title: string
  position: number
  stale: boolean
  facts: Fact[]
}

export interface Entity {
  id: string
  kind: EntityKind
  name: string
  aliases: string[]
  /** In question: the search was not sure it is a real card. */
  uncertain?: boolean
  description: string
  summary: string
  /** How it looks, written by the AI; the user's own version wins when set. */
  appearance: string
  appearance_own: string
  /** A character's nature as it shows (behaviour, speech, movement, mood), written by the AI. */
  temper: string
  /** What the author said in "Improve" and the book does not say. */
  author_notes: string[]
  profile: Fact[]
  permanent: Fact[]
  timeline: ChapterFacts[]
}

export interface UsageRow {
  created_at: string
  operation: string
  connection_name: string
  model: string
  calls: number
  input_tokens: number
  output_tokens: number
  /** Rubles at the provider's current prices; null when it publishes none. */
  cost_rub: number | null
}

/** One line per user action (a search, a chat question, a picture), newest first. */
export interface Usage {
  rows: UsageRow[]
  total_rows: number
  input_tokens: number
  output_tokens: number
  cost_rub: number | null
  balance_rub: number | null
  /** RUB for Hubris, USD for OpenRouter (owner's notes 30.11, item 129). */
  balance_currency?: 'RUB' | 'USD'
  balance_connection: string
  balance_problem: string
}

/** A span of time for the usage page, as UTC moments; missing ends are open. */
export interface Period {
  since?: string
  until?: string
}

export interface Citation {
  n: number
  chapter_id: string
  chapter_title: string
  paragraph: number
  quote: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  created_at: string
}

/** One conversation about the book, with its own history and scope. */
export interface ChatThread {
  id: string
  title: string
  /** Chapters it searches and reads; empty means the whole book. */
  chapter_ids: string[]
  created_at: string
  updated_at: string
  /** A question still being answered (the page may have been left meanwhile). */
  pending_question: string
  status: ChatStatus | null
  /** Since that question was asked, by the server's clock. */
  seconds: number
}

/** A step the chat agent has started: shown while the user waits for the answer. */
export interface ChatStatus {
  code: 'index' | 'card' | 'search' | 'read' | 'think'
  detail: string
}

/** The question and the answer as stored, and names asked about that have no card yet. */
export interface ChatAnswer {
  messages: ChatMessage[]
  missingCards: string[]
}

type ChatStreamLine =
  | ({ type: 'status' } & ChatStatus)
  | { type: 'done'; messages: ChatMessage[]; missing_cards: string[] }
  | { type: 'error'; detail: string }

/** Asks a question and reports the agent's steps as they come; resolves with the
 * question and the answer as stored. */
async function askStream(
  projectId: string,
  threadId: string,
  question: string,
  chapterId: string,
  onStatus: (status: ChatStatus) => void,
): Promise<ChatAnswer> {
  const response = await fetch(`/api/projects/${projectId}/chats/${threadId}/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, chapter_id: chapterId }),
  })
  if (response.status === 401) window.dispatchEvent(new Event('login-required'))
  if (!response.ok || !response.body) {
    const payload = await response.json().catch(() => null)
    throw new ApiError(response.status, typeof payload?.detail === 'string' ? payload.detail : '')
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''
    for (const text of lines) {
      if (!text.trim()) continue
      const line = JSON.parse(text) as ChatStreamLine
      if (line.type === 'status') onStatus({ code: line.code, detail: line.detail })
      else if (line.type === 'done')
        return { messages: line.messages, missingCards: line.missing_cards ?? [] }
      else throw new ApiError(502, line.detail)
    }
  }
  throw new ApiError(502, 'provider_error: the answer was cut off')
}

export interface StylePreset {
  id: string
  prompt: string
}

export interface ImageInfo {
  id: string
  entity_id: string | null
  origin: 'upload' | 'generated'
  style_key: string
  current_style: boolean
  is_main: boolean
  /** The view a main picture shows (`Angle` for a character, a `PlaceView.key` for a place
   * or object); empty when not set. */
  angle: string
  /** The card's outward look (`Variant.key`) a base picture belongs to; empty: the only one. */
  variant: string
  look_label: string
  chapter_from_id: string
  chapter_to_id: string
  prompt: string
  /** A generated picture: ids of the pictures it was drawn from (some may be deleted since). */
  reference_ids: string[]
  url: string
  created_at: string
}

/** Views of a character's main pictures, most useful first (as on the server). */
export const ANGLES = [
  'face_front',
  'full_front',
  'face_profile',
  'face_three_quarter',
  'full_three_quarter',
  'full_side',
  'full_back',
] as const
export type Angle = (typeof ANGLES)[number]
export const isAngle = (view: string): view is Angle => (ANGLES as readonly string[]).includes(view)

/** Picture shapes the server knows (`SIZES` there); empty leaves it to the model. */
export const IMAGE_SIZES = ['1:1', '2:3', '3:2', '9:16', '16:9'] as const
export type ImageSize = (typeof IMAGE_SIZES)[number]

/** Empty label and chapters: a main picture in `angle` (empty: the server picks one). */
/** A line of the references window's dialogue (owner's notes 27.11, item 19). */
export interface RefLineIn {
  role: 'user' | 'assistant'
  kind?: 'text' | 'offer' | 'prompt' | 'image' | 'upload'
  text?: string
  prompt?: string
  image_id?: string
  view?: string
}
export interface RefLine extends Required<RefLineIn> {
  /** Empty once the picture was deleted. */
  image_url: string
}

export interface LookRequest {
  /** `Angle` for a character, a `PlaceView.key` for a place or object. */
  angle: string
  look_label: string
  chapter_from_id: string
  chapter_to_id: string
  /** The outward look a base picture is drawn for. */
  variant?: string
  /** The user's own samples, sent to the image model first. */
  reference_ids?: string[]
  /** Pictures removed from the dialogue's references: not sent even if they would go in. */
  skip_ids?: string[]
}

/** A message of an illustration's dialogue: the user's words, the model's answer or plan,
 *  or a drawn picture. */
export interface IllustrationMessage {
  role: 'user' | 'assistant'
  text: string
  prompt: string
  cast: string[]
  chapter_id: string
  reference_urls: string[]
  reference_ids: string[]
  image_url: string
  image_id: string
  /** Cards of a plan with no picture to draw them from, as they are now. */
  missing: { entity_id: string; name: string; kind: string }[]
  /** The waiting plan's cards and the pictures it takes from each (owner's notes 03.12, item 137). */
  card_refs: { entity_id: string; name: string; kind: EntityKind; image_ids: string[] }[]
}

/** Where text put in by "Pick from the book" comes from (owner's notes 03.12, item 136). */
export interface BookSource {
  chapter_id: string
  paragraph_from: number
  paragraph_to: number
}

export interface IllustrationBrief {
  id: string
  title: string
  cover: string
  created_at: string
}

export interface Illustration extends IllustrationBrief {
  messages: IllustrationMessage[]
}

/** One outward look of a character, drawn as its own set: "human" six views, "object" two. */
export interface Variant {
  key: string
  label: string
  description: string
  shape: 'human' | 'object' | 'creature'
}

/** A view of a place or object (from above, from the front): one base picture of it. */
export interface PlaceView {
  key: string
  /** Button caption in the language of the book. */
  label: string
  /** The English camera line put in front of the prompt. */
  framing: string
}

export interface SceneScore {
  tension: number
  has_action: boolean
}

export interface SceneCritique extends SceneScore {
  viewpoint: string
  goal: string
  conflict: string
  change: string
  hook: string
}

export interface SceneBrief {
  score: SceneScore | null
  id: string
  chapter_id: string
  chapter_title: string
  chapter_position: number
  paragraph_from: number
  paragraph_to: number
  title: string
  summary: string
  vivid: boolean
  /** The owner's own star (owner's notes 30.11, item 118). */
  starred: boolean
  origin: 'auto' | 'manual'
  stale: boolean
  has_prompt: boolean
  /** The latest first frame, for the scene's tile. */
  cover?: string
  /** Its episode (owner's notes 29.11, items 69 to 73); one of one scene is not shown. */
  episode_id: string
  episode_title: string
  episode_summary: string
  episode_size: number
  /** Its place in the episode, from 0. */
  position: number
}

/** A picture chosen for every scene of an episode (item 72). */
export interface EpisodeRef {
  image_id: string
  url: string
  /** Whose picture, when it is a card's. */
  title: string
}

export interface Episode {
  id: string
  chapter_id: string
  title: string
  summary: string
  scene_ids: string[]
  archive_partial: boolean
  references: EpisodeRef[]
  /** The book's text of the whole episode (owner's notes 30.11, item 121). */
  text: string
  /** Cards in more than one scene of the episode (owner's notes 03.12, item 143). */
  shared: SharedCard[]
  /** Every picture its scenes take, each once, and who in them has none yet (05.12, item 153). */
  scene_pictures: EpisodeRef[]
  scene_missing: { entity_id: string; name: string; kind: EntityKind; need: string }[]
}

export interface SharedCard {
  entity_id: string
  kind: EntityKind
  name: string
  /** Its main picture in the current style; empty when it has none and `missing`. */
  image_url: string
  missing: boolean
}

/** Asked before a scene export; everything else comes from the cards. */
export interface SceneExportOptions {
  aspect: '16:9' | '9:16' | '1:1'
  duration: number
  dialogue: boolean
  narration: boolean
}

export interface Scene extends SceneBrief {
  critique: SceneCritique | null
  text: string
  prompt: string
  /** About how long the scene runs, from the book's text (item 154). */
  seconds: number
  frame_prompt: string
  participants: { id: string; kind: EntityKind; name: string; images: ImageInfo[] }[]
  references: {
    number: number
    image_id: string
    entity_id: string
    entity_name: string
    role: 'main' | 'look'
    angle: string
    look_label: string
    url: string
  }[]
  frames: ImageInfo[]
  /** Pictures the scene would want and its cards do not have yet (no model, fixed rules). */
  missing: { entity_id: string; name: string; kind: EntityKind; need: 'face' | 'figure' | 'base' | 'none' }[]
  /** The dialogue that leads to the video prompt. */
  chat: Required<SceneLine>[]
  /** The scene block by block, like a screenplay; empty for older scenes. */
  subscenes: Subscene[]
  /** The episode's own pictures; they go with this scene too (item 72). */
  episode_references: EpisodeRef[]
}

/** One place, one time, one action; a remembered event is a block of its own. */
export interface Subscene {
  paragraph_from: number
  paragraph_to: number
  heading: string
  past: boolean
  cast: string[]
  entity_ids: string[]
  action: string
  /** The book's own words; `voice` is told over the picture. */
  lines: { who: string; how: string; text: string; voice: boolean }[]
  goal: string
}

/** A line of the scene's dialogue: words, a version of the video prompt, a first frame, or
 * a fuller description offered (`added` marks what is new). */
export interface SceneLine {
  role: 'user' | 'assistant'
  kind: 'text' | 'prompt' | 'frame' | 'enrich' | 'frame_prompt'
  text?: string
  prompt?: string
  image_id?: string
  added?: string[]
  /** The sub-scene an `enrich` offer is for; -1 is the whole scene. */
  sub?: number
  /** Set by the server; empty once the picture was deleted. */
  image_url?: string
  /** A video prompt's line: about how long the video runs (owner's notes 05.12, item 154). */
  seconds?: number
}

/** `code` is the machine-readable part of the server's error, e.g. `reader_mode_readonly`. */
export class ApiError extends Error {
  code: string
  detail: string

  constructor(status: number, detail: string) {
    super(detail || `HTTP ${status}`)
    const [code, ...rest] = (detail || `http_${status}`).split(': ')
    this.code = code
    this.detail = rest.join(': ')
  }
}

// The last answer to each GET. A page opened again (a tab of the top bar) shows it at once
// and refreshes it in the background, instead of a blank "Loading…" that makes the screen
// blink. Forgotten when the user signs in or out.
const lastAnswers = new Map<string, unknown>()
const cached = <T,>(path: string) => lastAnswers.get(path) as T | undefined

/** What the server said the last time, or undefined: for the first frame of a page only. */
export const peek = {
  project: (id: string) => cached<Project>(`/projects/${id}`),
  entities: (projectId: string, kind: EntityKind) =>
    cached<EntityBrief[]>(`/projects/${projectId}/entities?kind=${kind}`),
  scenes: (projectId: string) => cached<SceneBrief[]>(`/projects/${projectId}/scenes`),
  chats: (projectId: string) => cached<ChatThread[]>(`/projects/${projectId}/chats`),
  chapter: (id: string) => cached<Chapter>(`/chapters/${id}`),
  entity: (id: string) => cached<Entity>(`/entities/${id}`),
  scene: (id: string) => cached<Scene>(`/scenes/${id}`),
  chatMessages: (projectId: string, threadId: string) =>
    cached<ChatMessage[]>(`/projects/${projectId}/chats/${threadId}/messages`),
}

// Pages and the left menu often ask for the same list at the same moment; while one such
// GET is on its way the others wait for it instead of taking more database connections.
const inFlight = new Map<string, Promise<unknown>>()

function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (method !== 'GET') {
    // A GET sent before this change may answer with the old state: later ones start afresh.
    inFlight.clear()
    return send<T>(method, path, body)
  }
  const pending = inFlight.get(path)
  if (pending) return pending as Promise<T>
  const started = send<T>(method, path)
    .then((answer) => {
      lastAnswers.set(path, answer)
      return answer
    })
    .finally(() => {
      if (inFlight.get(path) === started) inFlight.delete(path)
    })
  inFlight.set(path, started)
  return started
}

/** Скачивает полученный архив сцены или эпизода и освобождает память после старта. */
export function saveArchive(blob: Blob, filename: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetchResponse(method, path, body)
  return response.status === 204 ? (undefined as T) : response.json()
}

/** Одинаково обрабатывает ошибки при получении данных и скачивании архива. */
async function fetchResponse(method: string, path: string, body?: unknown): Promise<Response> {
  const init: RequestInit = { method }
  if (body instanceof FormData) {
    init.body = body
  } else if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { 'Content-Type': 'application/json' }
  }
  if (['/login', '/logout', '/register', '/password/reset'].includes(path)) lastAnswers.clear()
  const response = await fetch(`/api${path}`, init)
  if (response.status === 401 && path !== '/login') {
    lastAnswers.clear()
    // The session ended (or never started): the app shows the login screen.
    window.dispatchEvent(new Event('login-required'))
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const detail = typeof payload?.detail === 'string' ? payload.detail : ''
    throw new ApiError(response.status, detail)
  }
  return response
}

export interface SessionInfo {
  accounts: boolean // false: no login at all (the owner's own machine)
  authenticated: boolean
  email: string
  is_admin: boolean
}

/** How the user's own pictures of a character are used before its set is drawn. */
export interface ReferenceSort {
  same_person: boolean
  /** Indexes (from 0) of the pictures showing someone else. */
  others: number[]
  reason: string
  /** Pictures that go into empty slots as they are; the rest guide the drawing. */
  placed: { index: number; angle: Angle }[]
  views: (Angle | '')[]
}

export const api = {
  session: () => request<SessionInfo>('GET', '/session'),
  login: (email: string, password: string) =>
    request<SessionInfo>('POST', '/login', { email, password }),
  register: (email: string) => request<{ ok: boolean }>('POST', '/register', { email }),
  forgotPassword: (email: string) => request<{ ok: boolean }>('POST', '/password/forgot', { email }),
  resetPassword: (token: string, password: string) =>
    request<SessionInfo>('POST', '/password/reset', { token, password }),
  changePassword: (current_password: string, new_password: string) =>
    request<SessionInfo>('POST', '/password/change', { current_password, new_password }),
  logout: () => request<SessionInfo>('POST', '/logout'),
  projects: () => request<ProjectBrief[]>('GET', '/projects'),
  createProject: (mode: Mode, title: string, file: File | null) => {
    const form = new FormData()
    form.set('mode', mode)
    form.set('title', title)
    if (file) form.set('file', file)
    return request<Project>('POST', '/projects', form)
  },
  project: (id: string) => request<Project>('GET', `/projects/${id}`),
  updateProject: (id: string, patch: { title?: string; author?: string }) =>
    request<Project>('PATCH', `/projects/${id}`, patch),
  deleteProject: (id: string) => request<void>('DELETE', `/projects/${id}`),
  search: (id: string, q: string) =>
    request<SearchHit[]>('GET', `/projects/${id}/search?q=${encodeURIComponent(q)}`),

  chapter: (id: string) => request<Chapter>('GET', `/chapters/${id}`),
  updateChapter: (id: string, patch: { title?: string; text?: string; private?: boolean }) =>
    request<Chapter>('PATCH', `/chapters/${id}`, patch),
  createChapter: (projectId: string, title: string, afterId?: string) =>
    request<Chapter>('POST', `/projects/${projectId}/chapters`, { title, after_id: afterId }),
  deleteChapter: (id: string) => request<void>('DELETE', `/chapters/${id}`),
  mergeNext: (id: string) => request<Chapter>('POST', `/chapters/${id}/merge-next`),
  split: (id: string, paragraph: number, title: string, dropHeading: boolean) =>
    request<Chapter[]>('POST', `/chapters/${id}/split`, {
      paragraph,
      title,
      drop_heading: dropHeading,
    }),
  reorder: (projectId: string, chapterIds: string[]) =>
    request<Project>('POST', `/projects/${projectId}/reorder`, { chapter_ids: chapterIds }),

  versions: (projectId: string) => request<Version[]>('GET', `/projects/${projectId}/versions`),
  versionHistory: (projectId: string) =>
    request<VersionAction[]>('GET', `/projects/${projectId}/versions/history`),
  commit: (projectId: string, label: string) =>
    request<Project>('POST', `/projects/${projectId}/versions`, { label }),
  rollback: (projectId: string, versionId: string) =>
    request<Project>('POST', `/projects/${projectId}/versions/${versionId}/rollback`),

  reviewChecks: (projectId: string) => request<ReviewChecks>('GET', `/projects/${projectId}/review/checks`),
  /** Starts a check; it goes on by itself, `reviewJob` tells how far it is. */
  startReview: (projectId: string, kind: ReviewKind, chapterIds: string[], checks: string[]) =>
    request<JobState>('POST', `/projects/${projectId}/review`, { kind, chapter_ids: chapterIds, checks }),
  reviewJob: (projectId: string) => request<JobState | null>('GET', `/projects/${projectId}/review/job`),
  reviewRuns: (projectId: string, kind: ReviewKind) =>
    request<ReviewRunBrief[]>('GET', `/projects/${projectId}/review/runs?kind=${kind}`),
  reviewRun: (projectId: string, id: string) => request<ReviewRun>('GET', `/projects/${projectId}/review/runs/${id}`),
  updateReviewRun: (projectId: string, id: string, remarks: Remark[]) =>
    request<ReviewRun>('PUT', `/projects/${projectId}/review/runs/${id}`, { remarks }),
  deleteReviewRun: (projectId: string, id: string) =>
    request<void>('DELETE', `/projects/${projectId}/review/runs/${id}`),
  reviewStats: (projectId: string) => request<BookNumbers>('GET', `/projects/${projectId}/review/stats`),
  /** What a check or a review would cost: counted by the server, no model is asked. */
  reviewEstimate: (projectId: string, kind: ReviewKind, chapterIds: string[], checks: string[]) =>
    request<Estimate>('POST', `/projects/${projectId}/review/estimate`, { kind, chapter_ids: chapterIds, checks }),
  betaEstimate: (projectId: string, chapterIds: string[], choice: { asks: string[]; reader: string; tone: string }) =>
    request<Estimate>('POST', `/projects/${projectId}/beta/estimate`, { chapter_ids: chapterIds, ...choice }),
  betaReviews: (projectId: string) => request<BetaReview[]>('GET', `/projects/${projectId}/beta`),
  /** Starts one review of the chosen chapters, as `startReview`. */
  startBeta: (projectId: string, chapterIds: string[], choice: { asks: string[]; reader: string; tone: string }) =>
    request<JobState>('POST', `/projects/${projectId}/beta`, { chapter_ids: chapterIds, ...choice }),
  betaJob: (projectId: string) => request<JobState | null>('GET', `/projects/${projectId}/beta/job`),
  deleteBetaReview: (projectId: string, id: string) => request<void>('DELETE', `/projects/${projectId}/beta/${id}`),
  /** Typesetting fixed in the chosen chapters; unsaved work is saved as a version first. */
  fixTypography: (projectId: string, chapterIds: string[]) =>
    request<{ changed: string[]; version: number | null }>('POST', `/projects/${projectId}/review/fix`, {
      chapter_ids: chapterIds,
    }),

  /** `fresh`: read the chapters again even when they were read before with the same text. */
  estimate: (projectId: string, kind: EntityKind, chapterIds: string[], fresh = false) =>
    request<Estimate>('POST', `/projects/${projectId}/analysis/estimate`, {
      kind,
      chapter_ids: chapterIds,
      fresh,
    }),
  /** Characters with no cards yet, or from scratch, get the deep search over the whole book
   *  (the server decides). */
  startRun: (projectId: string, kind: EntityKind, chapterIds: string[], fresh = false) =>
    request<Run>('POST', `/projects/${projectId}/analysis`, {
      kind,
      chapter_ids: chapterIds,
      fresh,
    }),
  /** Which chapters were already read (free to run again) and which changed since. */
  chapterStatus: (projectId: string, kind: EntityKind) =>
    request<{ read: string[]; changed: string[] }>(
      'GET',
      `/projects/${projectId}/analysis/chapters?kind=${kind}`,
    ),
  latestRun: (projectId: string, kind: EntityKind) =>
    request<Run | null>('GET', `/projects/${projectId}/analysis?kind=${kind}`),
  rebuildEntity: (entityId: string, parts: RebuildPart[]) =>
    request<Run>('POST', `/entities/${entityId}/rebuild`, { parts }),
  /** Improve one card; `entity_id` is the card that stays after a merge. */
  improveEntity: (entityId: string, body: ImproveRequest) =>
    request<{ run: Run | null; entity_id: string }>('POST', `/entities/${entityId}/improve`, body),
  saveEntityNotes: (entityId: string, notes: string[]) =>
    request<Entity>('PUT', `/entities/${entityId}/notes`, { notes }),
  /** Speech to text on our own server. */
  transcribe: (audio: Blob) => {
    const form = new FormData()
    form.set('file', audio, 'voice.webm')
    return request<{ text: string }>('POST', '/transcribe', form)
  },
  cancelRun: (runId: string) => request<Run>('POST', `/analysis/${runId}/cancel`),
  stale: (projectId: string, kind: EntityKind) =>
    request<{ chapter_ids: string[]; orphaned_facts: number }>(
      'GET',
      `/projects/${projectId}/stale?kind=${kind}`,
    ),
  entities: (projectId: string, kind: EntityKind) =>
    request<EntityBrief[]>('GET', `/projects/${projectId}/entities?kind=${kind}`),
  entity: (id: string) => request<Entity>('GET', `/entities/${id}`),
  mergeEntities: (id: string, otherId: string) =>
    request<Entity>('POST', `/entities/${id}/merge`, { other_id: otherId }),
  splitEntity: (id: string, name: string) =>
    request<Entity>('POST', `/entities/${id}/split`, { name }),
  chats: (projectId: string) => request<ChatThread[]>('GET', `/projects/${projectId}/chats`),
  chatThread: (projectId: string, threadId: string) =>
    request<ChatThread>('GET', `/projects/${projectId}/chats/${threadId}`),
  newChat: (projectId: string) => request<ChatThread>('POST', `/projects/${projectId}/chats`, {}),
  updateChat: (
    projectId: string,
    threadId: string,
    fields: { title?: string; chapter_ids?: string[] },
  ) => request<ChatThread>('PATCH', `/projects/${projectId}/chats/${threadId}`, fields),
  deleteChat: (projectId: string, threadId: string) =>
    request<void>('DELETE', `/projects/${projectId}/chats/${threadId}`),
  chatMessages: (projectId: string, threadId: string) =>
    request<ChatMessage[]>('GET', `/projects/${projectId}/chats/${threadId}/messages`),
  ask: (
    projectId: string,
    threadId: string,
    question: string,
    chapterId: string | undefined,
    onStatus: (status: ChatStatus) => void,
  ) => askStream(projectId, threadId, question, chapterId ?? '', onStatus),
  suggest: (projectId: string, threadId: string, label: string, chapterId?: string) =>
    request<ChatMessage[]>('POST', `/projects/${projectId}/chats/${threadId}/suggest`, {
      question: label,
      chapter_id: chapterId ?? '',
    }),
  styles: () => request<StylePreset[]>('GET', '/styles'),
  setStyle: (projectId: string, styleId: string, styleText: string) =>
    request<{ style_id: string; style_text: string }>('PUT', `/projects/${projectId}/style`, {
      style_id: styleId,
      style_text: styleText,
    }),
  images: (projectId: string, entityId?: string) =>
    request<ImageInfo[]>('GET', `/projects/${projectId}/images?entity_id=${entityId ?? ''}`),
  uploadImages: (projectId: string, files: File[], entityId?: string) => {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    form.set('entity_id', entityId ?? '')
    return request<ImageInfo[]>('POST', `/projects/${projectId}/images`, form)
  },
  updateImage: (
    id: string,
    patch: Partial<
      Pick<ImageInfo, 'is_main' | 'angle' | 'variant' | 'look_label' | 'chapter_from_id' | 'chapter_to_id'>
    >,
  ) => request<ImageInfo>('PATCH', `/images/${id}`, patch),
  deleteImage: (id: string) => request<void>('DELETE', `/images/${id}`),
  illustrations: (projectId: string) =>
    request<IllustrationBrief[]>('GET', `/projects/${projectId}/illustrations`),
  createIllustration: (projectId: string) =>
    request<Illustration>('POST', `/projects/${projectId}/illustrations`),
  illustration: (id: string) => request<Illustration>('GET', `/illustrations/${id}`),
  deleteIllustration: (id: string) => request<void>('DELETE', `/illustrations/${id}`),
  /** An empty title gives the automatic one (from the request of the last picture) back. */
  renameIllustration: (id: string, title: string) =>
    request<Illustration>('PATCH', `/illustrations/${id}`, { title }),
  /** The user's words: the model answers with a question or a plan; nothing is drawn yet. */
  askIllustration: (id: string, text: string, source?: BookSource) =>
    request<Illustration>('POST', `/illustrations/${id}/ask`, { text, source: source ?? null }),
  /** The pictures one card of the waiting plan is drawn from (item 137); the prompt follows. */
  chooseIllustrationRefs: (id: string, entity_id: string, image_ids: string[]) =>
    request<Illustration>('PUT', `/illustrations/${id}/references`, { entity_id, image_ids }),
  /** `previous_id`: the picture before, attached; `skip_ids`: references removed (item 58). */
  /** `reference_ids`: pictures attached with the paperclip (item 82). */
  drawIllustration: (id: string, size: ImageSize | '' = '', previous_id = '', skip_ids: string[] = [], reference_ids: string[] = [], image_model = '') =>
    request<Illustration>('POST', `/illustrations/${id}/draw`, { size, previous_id, skip_ids, reference_ids, image_model }),
  /** "Pick from the book": moments of a chapter worth a picture (3 to 20). */
  /** `checked`: the looks were searched for once, the first drawing does not search again. */
  variants: (entityId: string) =>
    request<{ variants: Variant[]; checked: boolean }>('GET', `/entities/${entityId}/variants`),
  /** The model's list of the card's outward looks; nothing is saved until `saveVariants`. */
  findVariants: (entityId: string) => request<Variant[]>('POST', `/entities/${entityId}/variants/find`),
  saveVariants: (entityId: string, variants: Variant[]) =>
    request<Variant[]>('PUT', `/entities/${entityId}/variants`, variants),
  /** The references window is a dialogue: its lines are kept with the card. */
  refChat: (entityId: string) => request<RefLine[]>('GET', `/entities/${entityId}/ref-chat`),
  addRefChat: (entityId: string, lines: RefLineIn[]) =>
    request<RefLine[]>('POST', `/entities/${entityId}/ref-chat`, lines),
  views: (entityId: string) => request<PlaceView[]>('GET', `/entities/${entityId}/views`),
  /** The model's views for a place or object; nothing is saved until `saveViews`. */
  findViews: (entityId: string) => request<PlaceView[]>('POST', `/entities/${entityId}/views/find`),
  saveViews: (entityId: string, views: PlaceView[]) =>
    request<PlaceView[]>('PUT', `/entities/${entityId}/views`, views),
  /** The prompt in another language (`ru`, `by` or `en`): the other half of the two-language field. */
  /** Any prompt of the book in another language, on a press of the switch (item 75). */
  translatePrompt: (projectId: string, text: string, language: string) =>
    request<{ text: string }>('POST', `/projects/${projectId}/prompt/translate`, { text, language }),
  translateImagePrompt: (entityId: string, text: string, language: string) =>
    request<{ text: string }>('POST', `/entities/${entityId}/image-prompt/translate`, { text, language }),
  /** The English prompt with the author's remark worked in. */
  refineImagePrompt: (entityId: string, prompt: string, change: string) =>
    request<{ text: string }>('POST', `/entities/${entityId}/image-prompt/refine`, { prompt, change }),
  imagePrompt: (entityId: string, look: LookRequest & { view_free?: boolean; note?: string }) =>
    request<{ prompt: string; angle: Angle | '' }>(
      'POST',
      `/entities/${entityId}/image-prompt`,
      look,
    ),
  checkStyle: (projectId: string, file: File) => {
    const form = new FormData()
    form.set('file', file)
    return request<{ matches: boolean; reason: string }>('POST', `/projects/${projectId}/style-check`, form)
  },
  sortReferences: (entityId: string, files: File[]) => {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    return request<ReferenceSort>('POST', `/entities/${entityId}/references/sort`, form)
  },
  /** The pictures the next drawing would be sent (owner's notes 28.11, item 58). */
  drawingReferences: (entityId: string, look: LookRequest) =>
    request<ImageInfo[]>('POST', `/entities/${entityId}/drawing-references`, look),
  generateImage: (
    entityId: string,
    body: LookRequest & { prompt: string; size: ImageSize | ''; add_view?: boolean; image_model?: string },
  ) =>
    request<ImageInfo>('POST', `/entities/${entityId}/images/generate`, body),
  /** A finished picture drawn again: an edited prompt draws it anew, a remark improves it. */
  redoImage: (imageId: string, body: { prompt?: string; remark?: string; size: ImageSize; reference_ids?: string[]; image_model?: string }) =>
    request<ImageInfo>('POST', `/images/${imageId}/redo`, body),
  createEntity: (projectId: string, kind: EntityKind, name: string) =>
    request<{ id: string }>('POST', `/projects/${projectId}/entities`, { kind, name }),
  /** A card saved by the export (a zip), with its texts and pictures. */
  importEntity: (projectId: string, kind: EntityKind, file: File) => {
    const form = new FormData()
    form.set('file', file)
    form.set('kind', kind)
    return request<{ id: string }>('POST', `/projects/${projectId}/entities/import`, form)
  },
  exportEntityUrl: (entityId: string) => `/api/entities/${entityId}/export`,
  scenes: (projectId: string) => request<SceneBrief[]>('GET', `/projects/${projectId}/scenes`),
  scene: (id: string) => request<Scene>('GET', `/scenes/${id}`),
  critiqueEstimate: (id: string) => request<Estimate>('GET', `/scenes/${id}/critique/estimate`),
  critiqueScene: (id: string) => request<Scene>('POST', `/scenes/${id}/critique`),
  deleteScene: (id: string) => request<void>('DELETE', `/scenes/${id}`),
  splitEstimate: (chapterId: string) =>
    request<{ input_tokens: number; output_tokens: number; existing: number }>(
      'GET',
      `/chapters/${chapterId}/scenes/estimate`,
    ),
  sceneProposals: (chapterId: string) =>
    request<SceneProposals>('GET', `/chapters/${chapterId}/scenes/proposals`),
  /** A kept split comes back as it is; `again` asks the model anew (the user confirmed it). */
  splitScenes: (chapterId: string, again = false) =>
    request<SceneProposals>('POST', `/chapters/${chapterId}/scenes/split${again ? '?again=true' : ''}`),
  /** One proposed scene becomes a card (or the card made from it before). */
  pickProposal: (chapterId: string, number: number) =>
    request<SceneBrief>('POST', `/chapters/${chapterId}/scenes/proposals/${number}`),
  markScene: (chapterId: string, from: number, to: number) =>
    request<SceneBrief>('POST', `/chapters/${chapterId}/scenes`, {
      paragraph_from: from,
      paragraph_to: to,
    }),
  /** Start writing (changing) the video prompt; `said` and `reply` are the lines kept with it,
   *  `refsChanged` is added if the pictures are changed by hand meanwhile. */
  buildScenePrompt: (id: string, note: string, said: string, reply: string, refsChanged: string) =>
    request<JobState>('POST', `/scenes/${id}/prompt`, { note, said, reply, refs_changed: refsChanged }),
  scenePromptJob: (id: string) => request<JobState | null>('GET', `/scenes/${id}/job`),
  scenePromptEstimate: (id: string) => request<Estimate>('GET', `/scenes/${id}/prompt/estimate`),
  drawEstimate: (projectId: string, model: string) =>
    request<PictureEstimate>('GET', `/projects/${projectId}/images/estimate?model=${encodeURIComponent(model)}`),
  refineFramePrompt: (id: string, prompt: string, change: string) =>
    request<{ text: string }>('POST', `/scenes/${id}/frame-prompt/refine`, { prompt, change }),
  refineScenePrompt: (id: string, change: string, said: string, reply: string, refsChanged: string) =>
    request<JobState>('POST', `/scenes/${id}/prompt/refine`, { change, said, reply, refs_changed: refsChanged }),
  saveScenePrompt: (id: string, prompt: string) =>
    request<Scene>('PUT', `/scenes/${id}/prompt`, { prompt }),
  /** The user's own choice of the pictures that go with the scene; empty: back to the rules. */
  episode: (id: string) => request<Episode>('GET', `/episodes/${id}`),
  episodeArchiveEstimate: (id: string) => request<Estimate>('GET', `/episodes/${id}/archive/estimate`),
  prepareEpisodeArchive: (id: string, requests?: number) =>
    request<JobState>('POST', `/episodes/${id}/archive${requests === undefined ? '' : `?max_requests=${requests}`}`),
  episodeArchiveJob: (id: string) => request<JobState | null>('GET', `/episodes/${id}/archive/job`),
  episodeArchive: async (id: string) => {
    const response = await fetchResponse('GET', `/episodes/${id}/archive`)
    const filename = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
    return { blob: await response.blob(), filename: filename || 'episode.zip' }
  },
  /** Neighbouring scenes of the episode made one, no model (item 83); the first stays. */
  mergeScenes: (episodeId: string, sceneIds: string[]) =>
    request<Scene>('POST', `/episodes/${episodeId}/merge`, { scene_ids: sceneIds }),
  /** The pictures that go with every scene of the episode (item 72). */
  chooseEpisodeReferences: (id: string, imageIds: string[]) =>
    request<Episode>('PUT', `/episodes/${id}/references`, { image_ids: imageIds }),
  chooseSceneReferences: (id: string, imageIds: string[]) =>
    request<Scene>('PUT', `/scenes/${id}/references`, { image_ids: imageIds }),
  /** The scene's cards and pictures brought up to date, no model (owner's notes 30.11, item 125). */
  refreshSceneReferences: (id: string) => request<Scene>('POST', `/scenes/${id}/references/refresh`),
  /** The owner's own star on a scene (owner's notes 30.11, item 118). */
  starScene: (id: string, on: boolean) => request<Scene>('PUT', `/scenes/${id}/star`, { on }),
  /** The scene and the ticked scenes of its chapter made one episode (items 122, 124). */
  groupScenes: (id: string, sceneIds: string[]) => request<Scene>('POST', `/scenes/${id}/group`, { scene_ids: sceneIds }),
  /** `extraImageIds`: pictures on the dialogue's paperclip, samples for the frame (item 106). */
  generateSceneFrame: (id: string, prompt: string, size: ImageSize = '1:1', extraImageIds: string[] = [], imageModel = '') =>
    request<Scene>('POST', `/scenes/${id}/frame`, { prompt, size, extra_image_ids: extraImageIds, image_model: imageModel }),
  /** Lines said in the scene's dialogue, appended to it. */
  addSceneChat: (id: string, lines: SceneLine[]) => request<Scene>('POST', `/scenes/${id}/chat`, lines),
  uploadSceneFrame: (id: string, file: File) => {
    const form = new FormData()
    form.set('file', file)
    return request<Scene>('POST', `/scenes/${id}/frame/upload`, form)
  },
  sceneArchiveUrl: (id: string) => `/api/scenes/${id}/archive`,
  /** The scene for video in one archive; the text model writes the shot plan first. */
  exportScene: async (id: string, options: SceneExportOptions): Promise<Blob> => {
    const response = await fetchResponse('POST', `/scenes/${id}/export`, options)
    return response.blob()
  },
  usage: (projectId: string, offset = 0, period: Period = {}) => {
    const query = new URLSearchParams({ offset: String(offset) })
    if (period.since) query.set('since', period.since)
    if (period.until) query.set('until', period.until)
    return request<Usage>('GET', `/projects/${projectId}/usage?${query}`)
  },

  connections: () => request<Connection[]>('GET', '/connections'),
  createConnection: (body: {
    name: string
    kind: ConnectionKind
    base_url: string
    api_key: string
  }) => request<Connection>('POST', '/connections', body),
  deleteConnection: (id: string) => request<void>('DELETE', `/connections/${id}`),
  models: (connectionId: string) =>
    request<ModelInfo[]>('GET', `/connections/${connectionId}/models`),
  testModel: (connectionId: string, model: string) =>
    request<TestResult>('POST', `/connections/${connectionId}/test`, { model }),
  settings: () => request<ModelSettings>('GET', '/settings'),
  /** Samples of one's own style, on the paperclip of its field (item 116). */
  setStyleSamples: (projectId: string, imageIds: string[]) =>
    request<{ image_ids: string[] }>('PUT', `/projects/${projectId}/style-samples`, { image_ids: imageIds }),
  saveEntityDescription: (entityId: string, text: string) =>
    request<Entity>('PUT', `/entities/${entityId}/description`, { text }),
  deleteEntity: (entityId: string) => request<void>('DELETE', `/entities/${entityId}`),
  /** To another kind; a card of that kind with the same name takes it in (its id comes back). */
  moveEntity: (entityId: string, kind: EntityKind) =>
    request<Entity>('POST', `/entities/${entityId}/move`, { kind }),
  saveEntityAppearance: (entityId: string, text: string) =>
    request<Entity>('PUT', `/entities/${entityId}/appearance`, { text }),
  setEntityUncertain: (entityId: string, uncertain: boolean) =>
    request<Entity>('PUT', `/entities/${entityId}/uncertain`, { uncertain }),
  saveSceneSummary: (sceneId: string, text: string) =>
    request<Scene>('PUT', `/scenes/${sceneId}/summary`, { text }),
  /** Suggested additions to the scene's description; nothing is saved until applied. */
  enrichScene: (sceneId: string, wishes = '', sub = -1) =>
    request<{ text: string; added: string[]; why: string }>('POST', `/scenes/${sceneId}/enrich`, {
      wishes,
      sub: sub >= 0 ? sub : null,
    }),
  rebuildScene: (sceneId: string) => request<Scene>('POST', `/scenes/${sceneId}/rebuild`),
  saveSubscene: (sceneId: string, number: number, action: string) =>
    request<Scene>('PUT', `/scenes/${sceneId}/subscenes/${number}`, { action }),
  saveSettings: (body: ModelSettings) => request<ModelSettings>('PUT', '/settings', body),
}
