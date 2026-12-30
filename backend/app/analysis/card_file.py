"""Cards made by hand: an empty card, and a card carried from one project to another as a zip
(card.json with its texts and facts, its pictures beside it)."""

import io
import json
import zipfile
from pathlib import PurePath

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.entities import merge_by_hand, norm
from app.config import settings
from app.images import angles, store
from app.models import (
    FACT_PERMANENT,
    FACT_PROFILE,
    KIND_CHARACTER,
    KIND_ITEM,
    KIND_LOCATION,
    Entity,
    Project,
)

CARD_FORMAT = "lorebook-card"
MAX_CARD_IMAGES = 100
MAX_CARD_BYTES = 5 * 1024 * 1024
DESCRIPTION_LIMIT = 6000
KINDS = (KIND_CHARACTER, KIND_LOCATION, KIND_ITEM)


class CardFileError(ValueError):
    """The request can't make a card; `code` is the error code the frontend translates."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _same_name(session: Session, project: Project, kind: str, name: str, *, besides: str = ""):
    """The card of this kind here that already carries the name, if any."""
    for existing in session.scalars(
        select(Entity).where(
            Entity.project_id == project.id, Entity.kind == kind, Entity.id != besides
        )
    ):
        if norm(name) in {norm(existing.name), *map(norm, existing.aliases)}:
            return existing
    return None


def create_empty(session: Session, project: Project, kind: str, name: str) -> Entity:
    """An empty card for someone the search has not reached yet, so references can be
    attached now. A later search adds facts to it by name. A card of that name is reused."""
    if kind not in KINDS:
        raise CardFileError("bad_kind")
    name = name.strip()
    existing = _same_name(session, project, kind, name)
    if existing is not None:
        return existing
    entity = Entity(project_id=project.id, kind=kind, name=name, aliases=[], standalone=True)
    session.add(entity)
    session.flush()
    return entity


def export_card(project: Project, entity: Entity) -> bytes:
    """Chapters are named by title, since their ids mean nothing in another project."""
    titles = {c.id: c.title for c in project.chapters}
    positions = {c.id: c.position for c in project.chapters}
    facts = sorted(entity.facts, key=lambda f: positions.get(f.chapter_id, len(positions)))
    buffer = io.BytesIO()
    pictures = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for n, image in enumerate(entity.images, 1):
            source = settings.files_dir / image.path
            if not source.is_file():
                continue
            name = f"images/{n}{store.EXTENSIONS.get(image.mime, '')}"
            archive.writestr(name, source.read_bytes())
            pictures.append(
                {
                    "file": name,
                    "origin": image.origin,
                    "style_key": image.style_key,
                    "is_main": image.is_main,
                    "angle": image.angle,
                    "look_label": image.look_label,
                    "prompt": image.prompt,
                }
            )
        card = {
            "format": CARD_FORMAT,
            "version": 1,
            "kind": entity.kind,
            "name": entity.name,
            "aliases": entity.aliases,
            "description": entity.description,
            "summary": entity.summary,
            "appearance": entity.appearance,
            "appearance_own": entity.appearance_own,
            "temper": entity.temper,
            "facts": [
                {
                    "category": f.category,
                    "text": f.text,
                    "quote": f.quote,
                    "chapter": titles.get(f.chapter_id, ""),
                }
                for f in facts
                if f.text.strip()
            ],
            "images": pictures,
        }
        archive.writestr("card.json", json.dumps(card, ensure_ascii=False, indent=2))
    return buffer.getvalue()


def _text(card: dict, key: str) -> str:
    value = card.get(key, "")
    return value.strip() if isinstance(value, str) else ""


def import_card(session: Session, project: Project, data: bytes, kind: str = "") -> Entity:
    """A card from a file made by `export_card`. Facts were read from another book's chapters,
    so the lasting ones go into the author's description, which later searches keep. A card
    of the same name here takes the new one in. Nothing is committed."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        info = archive.getinfo("card.json")
        if info.file_size > MAX_CARD_BYTES:
            raise CardFileError("not_a_card_file")
        with archive.open(info) as source:
            card = json.loads(source.read(MAX_CARD_BYTES + 1))
    except (zipfile.BadZipFile, KeyError, ValueError, RuntimeError, RecursionError) as exc:
        raise CardFileError("not_a_card_file") from exc
    if not isinstance(card, dict) or card.get("format") != CARD_FORMAT:
        raise CardFileError("not_a_card_file")
    kind = kind or str(card.get("kind", ""))
    if kind not in KINDS:
        raise CardFileError("bad_kind")
    name = _text(card, "name")[:200]
    if not name:
        raise CardFileError("not_a_card_file")
    aliases = list(
        dict.fromkeys(
            a.strip()[:200]
            for a in card.get("aliases") or []
            if isinstance(a, str) and a.strip() and norm(a) != norm(name)
        )
    )

    description = _text(card, "description") or _text(card, "summary")
    lasting: list[str] = []
    for fact in card.get("facts") or []:
        if not isinstance(fact, dict) or fact.get("category") not in (FACT_PROFILE, FACT_PERMANENT):
            continue
        text = _text(fact, "text")
        if text and text not in lasting and text not in description:
            lasting.append(text)
    if lasting:
        listed = "\n".join(f"— {t}" for t in lasting)
        description = f"{description}\n\n{listed}" if description else listed
    entity = Entity(
        project_id=project.id,
        kind=kind,
        name=name,
        aliases=aliases,
        pinned_names=aliases,
        standalone=True,
        description=description[:DESCRIPTION_LIMIT],
        summary=_text(card, "summary"),
        appearance=_text(card, "appearance"),
        appearance_own=_text(card, "appearance_own"),
        temper=_text(card, "temper"),
    )
    session.add(entity)
    session.flush()

    for picture in (card.get("images") or [])[:MAX_CARD_IMAGES]:
        if not isinstance(picture, dict) or not isinstance(picture.get("file"), str):
            continue
        try:
            info = archive.getinfo(picture["file"])
        except KeyError:
            continue
        if info.file_size > store.MAX_IMAGE_BYTES:
            continue
        content = archive.read(info)
        mime = store.sniff(content)
        if mime is None:
            continue
        angle = _text(picture, "angle")
        store.add(
            session,
            project,
            content,
            mime,
            entity_id=entity.id,
            origin="generated" if picture.get("origin") == "generated" else "upload",
            style_key=_text(picture, "style_key")[:40],
            is_main=bool(picture.get("is_main")),
            angle=angle if angle in angles.ANGLES else "",
            look_label=_text(picture, "look_label")[:200],
            prompt=_text(picture, "prompt"),
            filename=PurePath(info.filename).name[:300],
        )
    session.flush()

    existing = _same_name(session, project, kind, name, besides=entity.id)
    if existing is None:
        return entity
    fill = {
        key: getattr(entity, key)
        for key in ("description", "summary", "appearance", "appearance_own", "temper")
        if not getattr(existing, key).strip()
    }
    merge_by_hand(session, existing, entity)
    for key, value in fill.items():
        setattr(existing, key, value)
    return existing
