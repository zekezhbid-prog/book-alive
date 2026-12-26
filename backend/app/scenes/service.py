"""Scenes: a stretch of a chapter, who is in it, and the prompt that brings it to life.
The split into scenes and sub-scenes is in splitting.py, the archives in archive.py."""

import re
from dataclasses import dataclass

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
from app.names import mentions, norm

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


def paragraphs_of(chapter: Chapter) -> list[str]:
    return chapter.text.split("\n\n") if chapter.text else []


def _folded(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text).casefold().split())


def _clue(hint: str, words: int = 5) -> str:
    """The first words of a scene's first sentence: what tells it apart from a namesake."""
    sentence = re.split(r"[.!?…\n]", hint.strip(), maxsplit=1)[0]
    return " ".join(sentence.split()[:words]).strip(" ,;:—-")


def distinct_titles(pairs: list) -> None:
    """Scenes of one episode never share a title (owner's notes 05.12, item 150): a repeated
    title gets the first words of what happens in the scene (`hint`: its action or summary),
    and titles the words cannot tell apart get a number. `pairs`: (scene, hint), in order."""
    counts: dict[str, int] = {}
    for scene, _ in pairs:
        counts[_folded(scene.title)] = counts.get(_folded(scene.title), 0) + 1
    for scene, hint in pairs:
        clue = _clue(hint)
        if counts[_folded(scene.title)] > 1 and clue and _folded(clue) not in _folded(scene.title):
            scene.title = f"{scene.title}: {clue}"[:300]
    totals: dict[str, int] = {}
    for scene, _ in pairs:
        totals[_folded(scene.title)] = totals.get(_folded(scene.title), 0) + 1
    seen: dict[str, int] = {}
    for scene, _ in pairs:
        key = _folded(scene.title)
        if totals[key] > 1:
            seen[key] = seen.get(key, 0) + 1
            scene.title = f"{scene.title[:290]} ({seen[key]})"


def is_heading(paragraph: str, project_title: str, chapter_title: str) -> bool:
    """A title line inside the chapter text ("THE BOOK TITLE"): the book's or the chapter's
    name, or a short line in capitals without a sentence end. Names in it are not the
    scene's cast (owner's notes 25.11: a name was taken from the book title)."""
    line = paragraph.strip()
    if not line or "\n" in line or len(line.split()) > 10:
        return False
    folded = _folded(line)
    if not folded:
        return True
    if folded == _folded(chapter_title) or folded == _folded(project_title):
        return True
    # The book's title with a working mark ("… MAIN"): two words or more of it, in order.
    if len(folded.split()) >= 2 and f" {folded} " in f" {_folded(project_title)} ":
        return True
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 3 and line.upper() == line and line[-1] not in ".!?…"


def story_text(paragraphs: list[str], project_title: str, chapter_title: str) -> str:
    """The paragraphs without title lines: what the cast of a scene is looked for in."""
    return "\n\n".join(p for p in paragraphs if not is_heading(p, project_title, chapter_title))


def project_title(session: Session, chapter: Chapter) -> str:
    project = session.get(Project, chapter.project_id)
    return project.title if project else ""


def scene_text(scene: Scene, chapter: Chapter) -> str:
    return "\n\n".join(paragraphs_of(chapter)[scene.paragraph_from : scene.paragraph_to + 1])


def episode_text(session: Session, episode: Episode) -> str:
    """The book's text from the first paragraph of the episode's scenes to the last one
    (owner's notes 30.11, item 121)."""
    chapter = session.get(Chapter, episode.chapter_id)
    if chapter is None or not episode.scenes:
        return ""
    start = min(s.paragraph_from for s in episode.scenes)
    end = max(s.paragraph_to for s in episode.scenes)
    return "\n\n".join(paragraphs_of(chapter)[start : end + 1])


def entities_in(session: Session, project_id: str, text: str, named: list[str]) -> list[str]:
    """Cards that belong to a stretch of text: named by the model, or found by name."""
    wanted = {norm(n) for n in named if n.strip()}
    found = []
    for entity in session.scalars(select(Entity).where(Entity.project_id == project_id)):
        names = [entity.name, *entity.aliases]
        by_model = any(norm(n) in wanted for n in names)
        by_text = any(mentions(text, n) for n in names)
        if by_model or by_text:
            found.append(entity.id)
    return found


# ---------- the scene text made of its blocks ----------


def render_subscenes(subscenes: list[dict]) -> str:
    """The scene's text made of its blocks: what the video prompt and the export read."""
    blocks = []
    for n, sub in enumerate(subscenes, 1):
        if len(subscenes) == 1:  # a scene of one block (an episode's scene) has no number
            rows = [sub["heading"]] if sub["heading"] else []
        else:
            rows = [f"{n}. {sub['heading']}".rstrip(". ") if sub["heading"] else f"{n}."]
        if sub["action"]:
            rows.append(sub["action"])
        for line in sub["lines"]:
            who = ", ".join(p for p in (line["who"], line["how"]) if p)
            rows.append(f'{who}: "{line["text"]}"' if who else f'"{line["text"]}"')
        if sub["goal"]:
            rows.append(sub["goal"])
        blocks.append("\n".join(rows))
    return "\n\n".join(blocks)


def set_subscenes(scene: Scene, subscenes: list[dict]) -> None:
    # A JSON list is saved only when a new list is assigned.
    scene.subscenes = [dict(s) for s in subscenes]
    scene.summary = render_subscenes(scene.subscenes)


# ---------- episodes (owner's notes 29.11, items 69 to 73) ----------


def own_episode(scene: Scene) -> Episode:
    """A new scene is an episode of one scene until scenes are added to it."""
    scene.episode = Episode(
        project_id=scene.project_id,
        chapter_id=scene.chapter_id,
        title=scene.title,
        summary=scene.summary,
    )
    scene.position = 0
    return scene.episode


def spread(session: Session, scene: Scene) -> list[Scene]:
    """The blocks of a broken-down scene become scenes of its episode, in order (item 67 as
    decided on 29.11.2026). The scene keeps the first block and its prompt, dialogue and
    references; the others are new scenes after it. Returns the scenes made of the blocks."""
    episode = scene.episode or own_episode(scene)
    blocks = [dict(b) for b in scene.subscenes or []]
    if len(blocks) < 2:
        return [scene]
    if len(episode.scenes) <= 1:
        # The scene was the whole episode: its text before the split is the episode's.
        episode.title = scene.title
        episode.summary = render_subscenes(blocks)
    for later in episode.scenes:
        if later is not scene and later.position > scene.position:
            later.position += len(blocks) - 1
    made = [scene]
    for n, block in enumerate(blocks):
        target = scene
        if n:
            target = Scene(
                project_id=scene.project_id,
                chapter_id=scene.chapter_id,
                chapter_hash=scene.chapter_hash,
                origin=scene.origin,
                vivid=False,
                episode=episode,
                position=scene.position + n,
            )
            session.add(target)
            made.append(target)
        target.paragraph_from, target.paragraph_to = block["from"], block["to"]
        target.title = (block["heading"] or f"{episode.title} {n + 1}")[:300]
        target.entity_ids = list(block.get("entity_ids") or scene.entity_ids)
        set_subscenes(target, [block])
    distinct_titles(
        [(s, s.summary) for s in episode.scenes if s not in made]
        + [(target, block.get("action", "")) for target, block in zip(made, blocks)]
    )
    session.commit()
    return made


def episode_references(session: Session, project: Project, episode: Episode | None) -> list[Image]:
    """The pictures chosen once for every scene of the episode (item 72), those still there
    and in the project's current style."""
    if episode is None:
        return []
    key = style_key(project)
    pictures = [session.get(Image, i) for i in episode.reference_ids or []]
    return [p for p in pictures if p is not None and p.style_key == key]


def choose_episode_references(
    session: Session, project: Project, episode: Episode, image_ids: list[str]
) -> None:
    """The user's choice: pictures of this project in its current style, in the given order."""
    key = style_key(project)
    allowed = set(
        session.scalars(
            select(Image.id).where(
                Image.project_id == project.id,
                Image.id.in_(image_ids),
                Image.style_key == key,
            )
        ).all()
    )
    episode.reference_ids = [i for i in dict.fromkeys(image_ids) if i in allowed]


class BadMerge(ValueError):
    """Fewer than two scenes, a scene of another episode, or scenes not side by side."""


def merge_scenes(session: Session, episode: Episode, scene_ids: list[str]) -> Scene:
    """Neighbouring scenes of an episode made one (owner's notes 29.11, item 83), no model:
    their texts joined in order, their references put together; the dialogue, the prompt and
    the title stay the first one's, the others' first frames move to it."""
    wanted = set(scene_ids)
    picked = [s for s in episode.scenes if s.id in wanted]
    if len(picked) < 2 or len(picked) != len(wanted):
        raise BadMerge("bad_merge")
    positions = [s.position for s in picked]
    if positions != list(range(positions[0], positions[0] + len(picked))):
        raise BadMerge("scenes_not_side_by_side")
    first, rest = picked[0], picked[1:]
    first.paragraph_from = min(s.paragraph_from for s in picked)
    first.paragraph_to = max(s.paragraph_to for s in picked)
    first.summary = "\n\n".join(s.summary.strip() for s in picked if s.summary.strip())
    first.subscenes = [dict(b) for s in picked for b in s.subscenes or []]
    first.entity_ids = list(dict.fromkeys(i for s in picked for i in s.entity_ids))
    first.reference_ids = list(dict.fromkeys(i for s in picked for i in s.reference_ids))
    first.vivid = any(s.vivid for s in picked)
    gone = {s.id for s in rest}
    for frame in session.scalars(select(Image).where(Image.scene_id.in_(gone))):
        frame.scene_id = first.id
    for scene in rest:
        session.delete(scene)
    for n, scene in enumerate(s for s in episode.scenes if s.id not in gone):
        scene.position = n
    session.commit()
    session.expire(episode, ["scenes"])  # the list still holds the deleted ones
    return first


def group_scenes(session: Session, scene: Scene, scene_ids: list[str]) -> Episode:
    """The scene and the ticked scenes of its chapter made one episode (owner's notes 30.11,
    items 122, 124), no model: each stays a scene of its own, in the chapter's order. The
    episode of several scenes one of them already had is kept, otherwise a new one is made;
    episodes left empty go, the others close their gaps."""
    wanted = {scene.id, *scene_ids}
    picked = sorted(
        session.scalars(
            select(Scene).where(
                Scene.project_id == scene.project_id,
                Scene.chapter_id == scene.chapter_id,
                Scene.id.in_(wanted),
            )
        ).all(),
        key=lambda s: (s.paragraph_from, s.position),
    )
    if len(picked) < 2 or len(picked) != len(wanted):
        raise BadMerge("bad_merge")
    shared = [s.episode for s in picked if s.episode and len(s.episode.scenes) > 1]
    target = shared[0] if shared else None
    if target is None:
        target = Episode(
            project_id=scene.project_id, chapter_id=scene.chapter_id, title=picked[0].title
        )
        session.add(target)
    left = {s.episode for s in picked if s.episode and s.episode is not target}
    for item in picked:
        item.episode = target
    session.flush()
    for episode in left:
        session.expire(episode, ["scenes"])
        if not episode.scenes:
            session.delete(episode)
        for n, other in enumerate(episode.scenes):
            other.position = n
    session.expire(target, ["scenes"])
    members = sorted(target.scenes, key=lambda s: (s.paragraph_from, s.position))
    for n, member in enumerate(members):
        member.position = n
    session.commit()
    return target


def drop_from_episode(session: Session, scene: Scene) -> None:
    """Before a scene is deleted: an episode left without scenes goes too, the others
    close the gap."""
    episode = scene.episode
    if episode is None:
        return
    rest = [s for s in episode.scenes if s is not scene]
    for n, other in enumerate(rest):
        other.position = n
    if not rest:
        session.delete(episode)


# ---------- references ----------


@dataclass
class Reference:
    number: int
    image: Image
    entity: Entity
    role: str  # main | look


def pick_images(project: Project, entity: Entity, chapter: Chapter) -> list[tuple[Image, str]]:
    """The best main pictures (a face and a full-length view), and the look whose chapter
    range covers this chapter. Only pictures in the project's current style count."""
    key = style_key(project)
    positions = {c.id: c.position for c in project.chapters}
    current = [i for i in entity.images if i.style_key == key]
    picked = [(i, "main") for i in angles.for_scene(current, key)]

    def span(image: Image) -> tuple[int, int]:
        return (
            positions.get(image.chapter_from_id, 0),
            positions.get(image.chapter_to_id, len(positions)),
        )

    looks = [
        i
        for i in current
        if not i.is_main
        and (i.look_label or i.chapter_from_id or i.chapter_to_id)
        and span(i)[0] <= chapter.position <= span(i)[1]
    ]
    if looks:
        # The narrowest range is the most specific statement about this chapter.
        picked.append((min(looks, key=lambda i: span(i)[1] - span(i)[0]), "look"))
    return picked


def scene_cast(session: Session, scene: Scene) -> list[Entity]:
    """The scene's cards, characters first."""
    entities = [session.get(Entity, entity_id) for entity_id in scene.entity_ids]
    # Characters first: they matter most for consistency, and models take few pictures.
    return sorted((e for e in entities if e), key=lambda e: (e.kind != KIND_CHARACTER, e.name))


def _covers(project: Project, image: Image, chapter: Chapter) -> bool:
    positions = {c.id: c.position for c in project.chapters}
    start = positions.get(image.chapter_from_id, 0)
    end = positions.get(image.chapter_to_id, len(positions))
    return start <= chapter.position <= end


def candidates(
    session: Session, project: Project, scene: Scene, chapter: Chapter
) -> list[Reference]:
    """Everything the model may choose from: every base view in the current style and every
    look whose chapters cover this one."""
    key = style_key(project)
    result: list[Reference] = []
    for entity in scene_cast(session, scene):
        for image in angles.mains(entity.images, key):
            result.append(Reference(len(result) + 1, image, entity, "main"))
        for image in entity.images:
            if (
                image.style_key == key
                and not image.is_main
                and (image.look_label or image.chapter_from_id or image.chapter_to_id)
                and _covers(project, image, chapter)
            ):
                result.append(Reference(len(result) + 1, image, entity, "look"))
    return result


def references(
    session: Session, project: Project, scene: Scene, chapter: Chapter
) -> list[Reference]:
    """The pictures that go with the video prompt: those the model chose when it wrote it,
    or, before that (or when they are gone or out of style), a choice by fixed rules."""
    by_id = {r.image.id: r for r in candidates(session, project, scene, chapter)}
    chosen = [by_id[i] for i in scene.reference_ids if i in by_id]
    # Ticked by hand, the choice holds even when it is empty (owner's notes 30.11, item 127).
    if not chosen and not scene.references_chosen:
        chosen = [
            Reference(0, image, entity, role)
            for entity in scene_cast(session, scene)
            for image, role in pick_images(project, entity, chapter)
        ]
    return [Reference(n, r.image, r.entity, r.role) for n, r in enumerate(chosen, 1)]


def shared_cards(
    session: Session, project: Project, episode: Episode
) -> list[tuple[Entity, Image | None]]:
    """Cards met in more than one scene of the episode (owner's notes 03.12, item 143), in the
    order of `scene_cast`, each with its main picture in the project's current style, if any."""
    seen: dict[str, int] = {}
    for scene in episode.scenes:
        for entity_id in dict.fromkeys(scene.entity_ids):
            seen[entity_id] = seen.get(entity_id, 0) + 1
    entities = [session.get(Entity, i) for i, n in seen.items() if n > 1]
    key = style_key(project)
    ordered = sorted((e for e in entities if e), key=lambda e: (e.kind != KIND_CHARACTER, e.name))
    return [(e, next(iter(angles.mains(e.images, key)), None)) for e in ordered]


def episode_pictures(
    session: Session, project: Project, episode: Episode
) -> tuple[list[Reference], list[dict]]:
    """Every picture the episode's scenes take, each once, and every card of its scenes that
    still lacks one, each once (owner's notes 05.12, item 153), in the scenes' order."""
    pictures: dict[str, Reference] = {}
    missing: dict[str, dict] = {}
    for scene in sorted(episode.scenes, key=lambda s: s.position):
        chapter = session.get(Chapter, scene.chapter_id)
        if chapter is None:
            continue
        for ref in references(session, project, scene, chapter):
            pictures.setdefault(ref.image.id, ref)
        for need in missing_references(session, project, scene):
            missing.setdefault(need["entity_id"], need)
    return list(pictures.values()), list(missing.values())


def missing_references(session: Session, project: Project, scene: Scene) -> list[dict]:
    """The pictures a scene would want and its cards do not have yet, by fixed rules and
    no model (owner's notes 26.11): a character's face and full-length view, one base
    picture of a place or object. Only pictures in the project's current style count."""
    key = style_key(project)
    missing = []
    chosen = set(scene.reference_ids)
    for entity in scene_cast(session, scene):
        # Owner's notes 30.11, item 127: a card whose pictures were all unticked by hand has
        # no reference in the video; the user is asked to tick or add one.
        usable = [i for i in entity.images if i.style_key == key]
        if scene.references_chosen and usable and not chosen & {i.id for i in usable}:
            missing.append(
                {"entity_id": entity.id, "name": entity.name, "kind": entity.kind, "need": "none"}
            )
            continue
        taken = {i.angle for i in angles.mains(entity.images, key)}
        has_main = bool(angles.mains(entity.images, key))
        if entity.kind == KIND_CHARACTER:
            needs = [
                need
                for need, views in (("face", angles.FACES), ("figure", angles.FIGURES))
                if not taken & set(views)
            ]
            # An animal or a bird has no face portraits, only views of its whole body.
            looks = entity.variants or []
            if looks and all(v.get("shape") == "creature" for v in looks):
                needs = [need for need in needs if need != "face"]
        else:
            needs = [] if has_main else ["base"]
        missing += [
            {"entity_id": entity.id, "name": entity.name, "kind": entity.kind, "need": need}
            for need in needs
        ]
    return missing


def choose_references(
    session: Session, project: Project, scene: Scene, chapter: Chapter, image_ids: list[str]
) -> None:
    """The user's own choice of the pictures that go with the scene (owner's notes 26.11),
    in the given order. Only pictures the scene may use count."""
    allowed = {r.image.id for r in candidates(session, project, scene, chapter)}
    scene.reference_ids = [i for i in dict.fromkeys(image_ids) if i in allowed]
    scene.references_chosen = True


def refresh_references(session: Session, project: Project, scene: Scene, chapter: Chapter) -> None:
    """ "Refresh" beside the scene's references (owner's notes 30.11, item 125), no model:
    the scene's cards found again by the names in its text, cards that are gone dropped
    (merged ones are already replaced, see `cards`), pictures that are gone or out of style
    dropped from the choice. The pictures the user ticked by hand stay."""
    alive = set(session.scalars(select(Entity.id).where(Entity.project_id == project.id)).all())
    text = scene_text(scene, chapter)
    found = entities_in(session, project.id, text, [])
    scene.entity_ids = list(dict.fromkeys([*(i for i in scene.entity_ids if i in alive), *found]))
    if scene.subscenes:
        scene.subscenes = [
            {**sub, "entity_ids": [i for i in sub.get("entity_ids") or [] if i in alive]}
            for sub in scene.subscenes
        ]
    allowed = {r.image.id for r in candidates(session, project, scene, chapter)}
    scene.reference_ids = [i for i in scene.reference_ids if i in allowed]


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
