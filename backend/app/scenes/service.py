"""Описание сцены, первый кадр, история диалога и порядок сцен.
Разбиение, подбор картинок и видеопромпты находятся в соседних модулях.
"""

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, defer, selectinload

from app.config import settings
from app.images import angles, store
from app.images.generate import ImageModel
from app.images.styles import style_key
from app.llm.calls import TextModel
from app.models import (
    Chapter,
    Entity,
    Episode,
    Image,
    Project,
    Scene,
)
from app.scenes.episodes import episode_references
from app.scenes.references import facts_at, references
from app.scenes.texts import paragraphs_of, story_text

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
