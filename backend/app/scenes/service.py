"""Scenes: a stretch of a chapter, who is in it, and the prompt that brings it to life.
The split into scenes and sub-scenes is in splitting.py, the archives in archive.py."""

import re

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, defer, selectinload

from app.config import settings
from app.images import angles, store
from app.images.generate import ImageModel
from app.images.styles import style_key, style_prompt
from app.llm.calls import Estimate, TextModel, estimate_tokens
from app.models import (
    FACT_PERMANENT,
    FACT_STATE,
    KIND_CHARACTER,
    KIND_ITEM,
    Chapter,
    Entity,
    Episode,
    Image,
    Project,
    Scene,
)
from app.scenes.episodes import episode_references
from app.scenes.references import Reference, candidates, references
from app.scenes.texts import paragraphs_of, scene_text, story_text

VIDEO_SYSTEM = """You write one prompt for an AI video generator that makes video with \
sound: 5 to 15 seconds that bring a scene from a book to life.

Rules:
- English, except the spoken lines. Under 250 words, no line breaks.
- A scene may take several shots. When the action moves on (someone arrives, then they \
talk, then one leaves) or the camera has to change, write 2 to 4 shots, each beginning with \
its number and time, for example: Shot 1 (0-4s): ... Shot 2 (4-9s): ... Otherwise write one \
shot. Each shot has one clear action.
- Dialogue: when people speak in the scene text, put their lines into the shot where they \
are said, word for word in the language of the book, in quotation marks, with who says \
them and how (for example: the figure from reference 1 says quietly: "..."). Take only \
lines the text gives, the ones that fit the time, about 2.5 words a second. Also name the \
sounds of the place in a few words.
- Video models do not know the book. Never rely on names: describe who is on screen by how \
they look. When you use a reference picture for someone, call them "the figure from \
reference N" and add only what the picture cannot show (action, expression, state).
- Choose the reference pictures the shots need from those listed. For each person or place \
on screen, take the look made for this chapter when there is one; otherwise take only the \
base views the shots need (a face for a close-up, a full-length view for a wide shot). Use \
as few as serve, at most 4 in all, and mention in the prompt only the ones you chose.
- Appearance comes only from the facts given. Do not invent clothes, colours or features.
- A character's "nature" says how it moves, speaks and feels: let it shape the pace and \
manner of its movements, the tone of its lines and its expression, unless the scene shows \
otherwise.
- Say once where it happens, the time of day and the light; for each shot the camera: shot \
size and one movement.
- If the author's note below asks for something, it overrides your own choices.
- End with the style, word for word: {style}

Reply with one JSON object and nothing else:
{{"references": [1, 3], "prompt": ""}}"""

REFINE_SYSTEM = """Below are a scene of a book, who is in it with the reference pictures \
that may go with the video, a prompt for an AI video generator written for it, and a change \
the author wants. Rewrite the prompt with that change and keep everything else as it is, \
including the shots, the spoken lines (in the language of the book) and the style at the end.

- The prompt calls people and places "the figure from reference N"; N are the numbers of \
the list below. Keep the pictures the prompt uses unless the change says otherwise.
- The author may ask to add a picture ("take the full-length view of ...", "we need the \
mill") or to drop one ("no reference for ..."): change the list and the prompt to match. \
Without a picture, describe that person or place by how they look.
- At most 4 pictures in all. English apart from the spoken lines, under 250 words, no line \
breaks.

Reply with one JSON object and nothing else:
{"references": [1, 3], "prompt": ""}"""


class VideoAnswer(BaseModel):
    references: list[int] = Field(default_factory=list)
    prompt: str


# ---------- prompt ----------


def facts_at(project: Project, entity: Entity, chapter: Chapter) -> tuple[list[str], list[str]]:
    """Permanent traits, and the state as of this chapter: its own state facts, or
    those of the nearest earlier chapter that has any."""
    positions = {c.id: c.position for c in project.chapters}
    # The card's coherent appearance first (the user's own wins), then the separate traits.
    appearance = entity.appearance_own.strip() or entity.appearance.strip()
    permanent = [
        *([appearance] if appearance else []),
        *(f.text for f in entity.facts if f.category == FACT_PERMANENT),
    ]
    earlier = [
        f
        for f in entity.facts
        if f.category == FACT_STATE and positions.get(f.chapter_id, -1) <= chapter.position
    ]
    if not earlier:
        return permanent, []
    latest = max(positions.get(f.chapter_id, -1) for f in earlier)
    return permanent, [f.text for f in earlier if positions.get(f.chapter_id) == latest]


def reference_label(ref: Reference) -> str:
    """How a reference is named in prompts: its look, or base picture and angle."""
    if ref.role == "look":
        return f"look: {ref.image.look_label}" if ref.image.look_label else "look for this chapter"
    return ", ".join(filter(None, ["base", ref.image.angle]))


def scene_context(
    session: Session,
    project: Project,
    scene: Scene,
    chapter: Chapter,
    note: str,
    refs: list[Reference],
) -> str:
    # The scene's own text is what gets filmed; the book's text stays for the spoken lines
    # and small details (owner's notes 28.11, item 51). No scene text yet: the book's text.
    if scene.summary.strip():
        lines = [
            "Scene text (film this; where the book differs, follow this):",
            scene.summary.strip(),
            "",
            "The book's text of the scene (for the spoken lines and details only):",
            scene_text(scene, chapter),
            "",
        ]
    else:
        lines = ["Scene text:", scene_text(scene, chapter), ""]
    for entity_id in scene.entity_ids:
        entity = session.get(Entity, entity_id)
        if entity is None:
            continue
        permanent, state = facts_at(project, entity, chapter)
        numbers = [
            f"reference {r.number} ({reference_label(r)})" for r in refs if r.entity.id == entity.id
        ]
        kind = {KIND_CHARACTER: "Character", KIND_ITEM: "Item"}.get(entity.kind, "Location")
        lines.append(f"{kind}: {entity.name} - {', '.join(numbers) or 'no reference picture'}")
        lines += [f"  permanent: {t}" for t in permanent]
        lines += [f"  at this point: {t}" for t in state]
        # How it behaves, speaks and moves: for the acting in the video (owner's notes, item 28).
        if entity.temper.strip():
            lines.append(f"  nature: {' '.join(entity.temper.split())}")
    if note.strip():
        lines += ["", f"Author's note: {note.strip()}"]
    return "\n".join(lines)


_REFERENCE = re.compile(r"\b(references?\s+)(\d+)\b", re.IGNORECASE)


def _renumbered(prompt: str, numbers: list[int], pool: list[Reference]) -> tuple[str, list[str]]:
    """The prompt with the pool's numbers turned into 1, 2... in the order the pictures go
    into the archive, and their ids. A picture the prompt names counts as chosen even if the
    list forgot it."""
    named = {int(m.group(2)) for m in _REFERENCE.finditer(prompt)}
    chosen = [r for r in pool if r.number in {*numbers, *named}]
    new_number = {r.number: n for n, r in enumerate(chosen, 1)}
    prompt = _REFERENCE.sub(
        lambda m: m.group(1) + str(new_number.get(int(m.group(2)), m.group(2))), prompt
    )
    return prompt, [r.image.id for r in chosen]


_THING = {KIND_CHARACTER: "a character", KIND_ITEM: "an object"}


def _mention_all(prompt: str, refs: list[Reference]) -> str:
    """Every picture that goes with the video is named in its prompt (owner's notes 05.12,
    item 151): those the model left out are listed at the end by what they show, without
    names, which video models do not know. `refs` are numbered as in the archive."""
    named = {int(m.group(2)) for m in _REFERENCE.finditer(prompt)}
    missing = [r for r in refs if r.number not in named]
    if not missing:
        return prompt

    def shows(ref: Reference) -> str:
        thing = _THING.get(ref.entity.kind, "the place")
        if ref.role == "look":
            return f"{thing}, its look in this scene"
        view = ref.image.angle.replace("_", " ")
        return f"{thing}, {view} view" if view else thing

    listed = "; ".join(f"reference {r.number} - {shows(r)}" for r in missing)
    return f"{prompt.rstrip()} Reference pictures: {listed}."


def _video_request(
    session: Session,
    project: Project,
    scene: Scene,
    chapter: Chapter,
    note: str,
    pool: list[Reference],
) -> tuple[str, str]:
    system = VIDEO_SYSTEM.format(style=style_prompt(project) or "(no style chosen: omit this part)")
    return system, scene_context(session, project, scene, chapter, note, pool)


VIDEO_ANSWER_TOKENS = 600  # a video prompt with its list of references


def video_prompt_estimate(
    session: Session, project: Project, scene: Scene, chapter: Chapter
) -> Estimate:
    """What one video prompt of the scene would cost, without asking the model (LOR-39)."""
    pool = candidates(session, project, scene, chapter)
    system, context = _video_request(session, project, scene, chapter, "", pool)
    result = Estimate()
    # A change sends the prompt there is as well.
    result.add(estimate_tokens(system + context + (scene.prompt or "")), VIDEO_ANSWER_TOKENS)
    return result


def video_prompt(
    session: Session, model: TextModel, project: Project, scene: Scene, note: str
) -> tuple[str, list[str]]:
    """The prompt and the ids of the pictures it refers to, renumbered from 1 in the
    order they go into the archive."""
    chapter = session.get(Chapter, scene.chapter_id)
    pool = candidates(session, project, scene, chapter)
    system, context = _video_request(session, project, scene, chapter, note, pool)
    answer = model.invoke_json(
        "video_prompt", [SystemMessage(system), HumanMessage(context)], VideoAnswer
    )
    prompt, ids = _renumbered(answer.prompt.strip(), answer.references, pool)
    if not ids:
        # The model chose none: the pictures the scene has go with the video all the same.
        ids = [r.image.id for r in references(session, project, scene, chapter)]
    prompt = _mention_all(prompt, _numbered(ids, pool))
    return with_episode_line(session, project, scene, prompt), ids


def _numbered(ids: list[str], pool: list[Reference]) -> list[Reference]:
    by_id = {r.image.id: r for r in pool}
    return [
        Reference(n, by_id[i].image, by_id[i].entity, by_id[i].role)
        for n, i in enumerate((i for i in ids if i in by_id), 1)
    ]


def refine_prompt(
    session: Session, model: TextModel, project: Project, scene: Scene, change: str
) -> tuple[str, list[str]]:
    """The author's change to the video prompt, said in the scene's dialogue: it may also
    take a reference picture in or leave one out (owner's notes 27.11, scene dialogue)."""
    chapter = session.get(Chapter, scene.chapter_id)
    pool = candidates(session, project, scene, chapter)
    by_id = {r.image.id: r for r in pool}
    # The prompt counts its pictures from 1 in the scene's order; the model sees the pool's.
    current = [by_id[i] for i in scene.reference_ids if i in by_id]
    to_pool = {n: r.number for n, r in enumerate(current, 1)}
    prompt = _REFERENCE.sub(
        lambda m: m.group(1) + str(to_pool.get(int(m.group(2)), m.group(2))), scene.prompt
    )
    used = ", ".join(str(r.number) for r in current) or "none"
    request = "\n".join(
        [
            scene_context(session, project, scene, chapter, "", pool),
            "",
            f"Pictures the prompt uses now: {used}",
            "",
            f"Prompt:\n{prompt}",
            "",
            f"Change wanted:\n{change}",
        ]
    )
    answer = model.invoke_json(
        "refine_prompt", [SystemMessage(REFINE_SYSTEM), HumanMessage(request)], VideoAnswer
    )
    prompt, ids = _renumbered(answer.prompt.strip(), answer.references, pool)
    prompt = _mention_all(prompt, _numbered(ids, pool))
    return with_episode_line(session, project, scene, prompt), ids


# ---------- length ----------

# Spoken words a second, as the video prompt counts them; an action takes about two seconds.
WORDS_PER_SECOND = 2.5
ACTION_SECONDS = 2.0
_QUOTED = re.compile(r"«([^»]*)»|\"([^\"]*)\"|“([^”]*)”|„([^“”]*)[“”]")
_SENTENCE = re.compile(r"[^.!?…]+[.!?…]*")
_SHOT_TIME = re.compile(r"(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*s(?:ec)?\b", re.IGNORECASE)


def _spoken_and_rest(text: str) -> tuple[list[str], str]:
    """The spoken lines of a text and the rest of it. A paragraph that opens with a dash is
    a line of dialogue up to the author's words between dashes."""
    spoken: list[str] = []
    rest: list[str] = []
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if paragraph[:1] in "—–-" and paragraph[1:2] == " ":
            pieces = re.split(r"\s[—–]\s", paragraph[2:])
            spoken += pieces[0::2]
            rest += pieces[1::2]
            continue
        spoken += ["".join(m.groups(default="")) for m in _QUOTED.finditer(paragraph)]
        rest.append(_QUOTED.sub(" ", paragraph))
    return spoken, " ".join(rest)


def estimate_seconds(text: str) -> int:
    """About how long a scene runs on screen, from its text alone and with no model (owner's
    notes 05.12, item 154): the spoken words at their pace and a couple of seconds for each
    action told around them."""
    spoken, rest = _spoken_and_rest(text)
    words = sum(len(line.split()) for line in spoken)
    actions = sum(1 for s in _SENTENCE.findall(rest) if len(s.split()) >= 2)
    total = words / WORDS_PER_SECOND + actions * ACTION_SECONDS
    return max(5, round(total)) if total else 0


def prompt_seconds(prompt: str) -> int:
    """About how long a video prompt runs: the end of its last timed shot, or an estimate of
    one clip (5 to 15 seconds) from its spoken lines and actions."""
    ends = [float(m.group(2)) for m in _SHOT_TIME.finditer(prompt)]
    if ends:
        return round(max(ends))
    return min(15, max(5, estimate_seconds(prompt))) if prompt.strip() else 0


EPISODE_LINE = "Episode references"
_EPISODE_LINE = re.compile(rf"\s*{EPISODE_LINE} \(.*$", re.DOTALL)
_KINDS = {"character": "character", "location": "place", "item": "object"}


def with_episode_line(session: Session, project: Project, scene: Scene, prompt: str) -> str:
    """The prompt with one closing sentence about the episode's shared pictures (owner's
    notes 30.11, item 104): who or what each shows and that their look stays the same in
    every scene; an earlier such sentence is replaced, none is added without them."""
    prompt = _EPISODE_LINE.sub("", prompt).rstrip()
    shared = episode_references(session, project, scene.episode)
    if not shared:
        return prompt
    shown = "; ".join(
        f"episode reference {n} - "
        + (
            f"{image.entity.name} ({_KINDS.get(image.entity.kind, image.entity.kind)})"
            if image.entity
            else "a picture"
        )
        for n, image in enumerate(shared, 1)
    )
    return (
        f"{prompt} {EPISODE_LINE} (pictures shared by every scene of this episode): {shown}. "
        "Keep their look exactly the same in every shot."
    )


ENRICH_SYSTEM = """You help an author turn a scene of their book into a film scene. Below \
are the scene's current description, its text in the book, the paragraphs around it and \
who is in it.

Write the description again, keeping everything it already says, and add what the book \
does not say but what fits naturally: what the characters present do with their hands and \
bodies, small actions between the lines, details of the place, light and sound, what \
happens in the background. Every addition must agree with the book and the surrounding \
paragraphs; add no new characters, no new events that change the story and nothing about \
later chapters. Write in the language of the book, as plain prose, at most 10 sentences. \
When the author's wishes are given at the end, add above all what they ask for.

Reply with one JSON object and nothing else:
{"text": "the whole new description", "added": ["each added fragment, copied exactly as it \
stands in text"], "why": "one or two sentences: what you added and why it fits"}"""


class EnrichAnswer(BaseModel):
    text: str
    added: list[str] = Field(default_factory=list)
    why: str = ""


def enrich_scene(
    session: Session,
    model: TextModel,
    project: Project,
    scene: Scene,
    chapter: Chapter,
    wishes: str = "",
    sub: int | None = None,
) -> EnrichAnswer:
    """Suggested additions to the scene's description, or to the action of one of its
    sub-scenes (`sub`); nothing is saved here: the author sees them marked and applies them
    or not (owner's notes 25.11)."""
    paragraphs = paragraphs_of(chapter)
    book, title = project.title, chapter.title
    first, last = scene.paragraph_from, scene.paragraph_to
    current, entity_ids = scene.summary, scene.entity_ids
    if sub is not None:
        block = scene.subscenes[sub]
        first, last = block["from"], block["to"]
        current, entity_ids = block["action"], block["entity_ids"]

    def around(start: int, end: int) -> str:
        return story_text(paragraphs[max(start, 0) : max(end, 0)], book, title)

    cast = [session.get(Entity, entity_id) for entity_id in entity_ids]
    lines = [
        "Current description:",
        current.strip() or "(none yet)",
        "",
        "Scene text:",
        story_text(paragraphs[first : last + 1], book, title),
        "",
        "Before the scene:",
        around(first - 4, first) or "(start of the chapter)",
        "",
        "After the scene:",
        around(last + 1, last + 5) or "(end of the chapter)",
        "",
        "In the scene:",
    ]
    for entity in cast:
        if entity is None:
            continue
        permanent, state = facts_at(project, entity, chapter)
        lines.append(f"- {entity.name}: " + "; ".join([*permanent, *state][:6]))
    if wishes.strip():
        lines += ["", f"Author's wishes: {wishes.strip()}"]
    answer = model.invoke_json(
        "enrich_scene",
        [SystemMessage(ENRICH_SYSTEM), HumanMessage("\n".join(lines))],
        EnrichAnswer,
    )
    text = answer.text.strip()
    # Only fragments really in the text can be marked.
    added = [a.strip() for a in answer.added if a.strip() and a.strip() in text]
    return EnrichAnswer(text=text, added=added, why=answer.why.strip())


def frame_prompt(prompt: str) -> str:
    """The still that a video model animates from: the same shot, frozen at its start."""
    return (
        "A single still frame, the opening moment of the first shot, no motion blur, "
        f"no text: {prompt}"
    )


def frame_pictures(
    session: Session, project: Project, scene: Scene, chapter: Chapter | None, extra_ids: list[str]
) -> list[Image]:
    """The pictures the first frame is drawn from: those attached in the scene's dialogue
    first (owner's notes 30.11, item 106), then the scene's references, then the episode's,
    each once and no more than a drawing takes."""
    refs = [r.image for r in references(session, project, scene, chapter)] if chapter else []
    attached = [
        image
        for image in (session.get(Image, i) for i in extra_ids)
        if image is not None and image.project_id == project.id
    ]
    pictures, seen = [], set()
    for image in [*attached, *refs, *episode_references(session, project, scene.episode)]:
        if image.id not in seen:
            seen.add(image.id)
            pictures.append(image)
    return pictures[: angles.DRAWING_LIMIT]


def draw_frame(
    session: Session,
    model: ImageModel,
    project: Project,
    scene: Scene,
    chapter: Chapter | None,
    prompt: str,
    extra_ids: list[str],
    size: str,
) -> Image:
    """A first frame drawn from `frame_pictures` and kept with the scene; the caller commits.
    Raises `ImageGenerationFailed` when the provider fails."""
    pictures = frame_pictures(session, project, scene, chapter, extra_ids)
    result = model.generate(prompt, [settings.files_dir / p.path for p in pictures], size)
    return store.add(
        session,
        project,
        result.data,
        result.mime,
        scene_id=scene.id,
        origin="generated",
        style_key=style_key(project),
        prompt=prompt,
        # Kept so that a changed prompt redraws the frame from the same pictures.
        reference_ids=[p.id for p in pictures],
        filename="",
    )


def frames(session: Session, scene: Scene) -> list[Image]:
    """The scene's first frames, newest first."""
    return list(
        session.scalars(
            select(Image).where(Image.scene_id == scene.id).order_by(Image.created_at.desc())
        )
    )


SCENE_CHAT_KEPT = 200


def add_chat(scene: Scene, lines: list[dict]) -> None:
    """Lines of the scene's dialogue appended; only the latest `SCENE_CHAT_KEPT` are kept."""
    # A JSON list is saved only when a new list is assigned.
    scene.chat = [*(scene.chat or []), *lines][-SCENE_CHAT_KEPT:]


def scenes_in_order(session: Session, project_id: str) -> list[tuple[Scene, Chapter | None, str]]:
    """The project's scenes with their chapter and latest first frame's id (empty if none),
    in reading order: chapter by chapter; in a chapter, episodes by where they start; in one
    episode, by its order."""
    chapters = {
        c.id: c
        for c in session.scalars(
            select(Chapter).where(Chapter.project_id == project_id).options(defer(Chapter.text))
        )
    }
    # Episodes come with their scenes at once, not one by one (LOR-37).
    scenes = session.scalars(
        select(Scene)
        .where(Scene.project_id == project_id)
        .options(selectinload(Scene.episode).selectinload(Episode.scenes))
    ).all()
    # Oldest first, so the latest frame of each scene wins.
    covers = {
        frame.scene_id: frame.id
        for frame in session.scalars(
            select(Image)
            .where(Image.project_id == project_id, Image.scene_id.is_not(None))
            .order_by(Image.created_at)
        )
    }
    starts: dict[str, int] = {}
    for scene in scenes:
        key = scene.episode_id or scene.id
        starts[key] = min(starts.get(key, scene.paragraph_from), scene.paragraph_from)

    def order(scene: Scene) -> tuple:
        chapter = chapters.get(scene.chapter_id)
        return (
            chapter.position if chapter else -1,
            starts[scene.episode_id or scene.id],
            scene.episode_id or "",
            scene.position,
            scene.paragraph_from,
        )

    return [
        (scene, chapters.get(scene.chapter_id), covers.get(scene.id, ""))
        for scene in sorted(scenes, key=order)
    ]
