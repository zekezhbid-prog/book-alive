"""The pictures of the cards that go with a scene: which there are, which are taken by the
rules or by hand, which are missing. Used by the video prompt, export and archive."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.images import angles
from app.images.styles import style_key
from app.models import (
    FACT_PERMANENT,
    FACT_STATE,
    KIND_CHARACTER,
    Chapter,
    Entity,
    Image,
    Project,
    Scene,
)
from app.scenes.texts import entities_in, scene_text


@dataclass
class Reference:
    number: int
    image: Image
    entity: Entity
    role: str  # main | look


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
