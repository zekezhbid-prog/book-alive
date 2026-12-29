"""Episodes: scenes of one stretch of the book that go together (owner's notes 29.11, items
69 to 73): made, joined, grouped, their order, text and shared pictures."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.images import angles
from app.images.styles import style_key
from app.models import KIND_CHARACTER, Chapter, Entity, Episode, Image, Project, Scene
from app.scenes.references import Reference, missing_references, references
from app.scenes.texts import distinct_titles, paragraphs_of, render_subscenes, set_subscenes


def episode_text(session: Session, episode: Episode) -> str:
    """The book's text from the first paragraph of the episode's scenes to the last one
    (owner's notes 30.11, item 121)."""
    chapter = session.get(Chapter, episode.chapter_id)
    if chapter is None or not episode.scenes:
        return ""
    start = min(s.paragraph_from for s in episode.scenes)
    end = max(s.paragraph_to for s in episode.scenes)
    return "\n\n".join(paragraphs_of(chapter)[start : end + 1])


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
