"""What the next picture of a card is drawn from: the view, the chapters of a look and the
reference pictures sent to the image model. Used by the drawing routes in `api/images.py`;
nothing here calls a model."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.images import angles
from app.images.prompts import chapters_between
from app.images.styles import style_key
from app.models import KIND_CHARACTER, Chapter, Entity, Image, Project


class DrawingRefused(ValueError):
    """The request names a view, look or picture the card does not have; `code` for the UI."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Drawing:
    project: Project
    chapters: list[Chapter] | None  # None: a main picture
    angle: str
    references: list[Image]
    # The outward look a base picture is drawn for; None: the card has one look.
    variant: dict | None = None


def view_keys(entity: Entity | None) -> list[str]:
    """The views a place or object keeps; a character's views are the fixed `angles`."""
    if entity is None or entity.kind == KIND_CHARACTER:
        return []
    return [v["key"] for v in entity.views or []]


def framing(entity: Entity, angle: str) -> str:
    """The camera line put in front of the prompt of one picture of a set."""
    if angle in angles.ANGLES:
        return angles.ANGLES[angle]
    return next((v["framing"] for v in entity.views or [] if v.get("key") == angle), "")


def plan(
    session: Session,
    project: Project,
    entity: Entity,
    *,
    angle: str = "",
    look_label: str = "",
    chapter_from_id: str = "",
    chapter_to_id: str = "",
    variant_key: str = "",
    reference_ids: list[str] | None = None,
    skip_ids: list[str] | None = None,
) -> Drawing:
    """Empty label and chapters: a main picture in `angle` (empty: one still missing).
    Otherwise a look for part of the story. Raises `DrawingRefused`."""
    key = style_key(project)
    is_look = bool(look_label or chapter_from_id or chapter_to_id)
    chapters = chapters_between(project, chapter_from_id, chapter_to_id) if is_look else None
    variant = None
    if variant_key and not is_look:
        variant = next((v for v in entity.variants or [] if v.get("key") == variant_key), None)
        if variant is None:
            raise DrawingRefused("variant_not_found")
    # Each look is a set of its own: views and references come from its pictures only.
    own = [i for i in entity.images if (i.variant or "") == (variant_key if not is_look else "")]
    chosen = ""
    if not is_look and entity.kind == KIND_CHARACTER:
        if angle and angle not in angles.ANGLES:
            raise DrawingRefused("bad_angle")
        chosen = angle or angles.next_angle(own if variant else entity.images, key)
    elif not is_look and angle:
        # A place or object: one of the views the user kept (owner's notes 26.11).
        if angle not in view_keys(entity):
            raise DrawingRefused("bad_angle")
        chosen = angle
    # Every new picture is drawn from the main ones, so the face stays the same;
    # the very first main picture starts from nothing. The user's samples go first.
    samples = [session.get(Image, image_id) for image_id in dict.fromkeys(reference_ids or [])]
    if any(image is None or image.project_id != project.id for image in samples):
        raise DrawingRefused("image_not_found")
    references = [image for image in samples if image is not None]
    if variant is None:
        drawn_from = angles.for_drawing(entity.images, key)
    else:
        # A new look starts from the face of a look already there (owner's notes 25.11), so
        # it stays the same person; a thing-like shape is not drawn from a human face.
        drawn_from = angles.for_drawing(own, key)
        if not drawn_from and variant.get("shape", "human") == "human":
            human = {v["key"] for v in entity.variants if v.get("shape", "human") == "human"}
            others = [i for i in entity.images if i.variant in human and i.angle == "face_front"]
            drawn_from = angles.for_drawing(others, key)[:1]
    skipped = set(skip_ids or [])
    references += [i for i in drawn_from if i not in references and i.id not in skipped]
    return Drawing(project, chapters, chosen, references[: angles.DRAWING_LIMIT], variant)
