"""Where the cards of a kind stand against the book: chapters read, changed since, facts left
from deleted chapters. No model; used by the search panel through `api/analysis.py`."""

from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis import prompts
from app.models import ChapterExtraction, Entity, EntityFact, Project


class Reading(NamedTuple):
    read: list[str]  # read with the same text and prompt: running them again costs nothing
    changed: list[str]  # read before, but their text has changed since


class Stale(NamedTuple):
    chapter_ids: list[str]  # chapters whose text changed after facts were taken, book order
    orphaned_facts: int  # facts left from chapters that were deleted; the next run drops them


def reading(session: Session, project: Project, kind: str) -> Reading:
    """The chapters the search has read for this kind, by the stored raw answers."""
    stored = {
        row.chapter_id: row
        for row in session.scalars(
            select(ChapterExtraction).where(
                ChapterExtraction.project_id == project.id, ChapterExtraction.kind == kind
            )
        )
    }
    read, changed = [], []
    for chapter in project.chapters:
        row = stored.get(chapter.id)
        if row is None:
            continue
        if row.chapter_hash != chapter.content_hash:
            changed.append(chapter.id)
        elif row.payload.get("version") == prompts.prompt_version(kind):
            read.append(chapter.id)
    return Reading(read, changed)


def stale(session: Session, project: Project, kind: str) -> Stale:
    """The chapters whose facts on the cards of this kind no longer match the text."""
    positions = {c.id: c.position for c in project.chapters}
    hashes = {c.id: c.content_hash for c in project.chapters}
    changed: set[str] = set()
    orphaned = 0
    for chapter_id, chapter_hash, facts in session.execute(
        select(EntityFact.chapter_id, EntityFact.chapter_hash, func.count())
        .join(Entity)
        .where(Entity.project_id == project.id, Entity.kind == kind)
        .group_by(EntityFact.chapter_id, EntityFact.chapter_hash)
    ):
        if chapter_id not in hashes:
            orphaned += facts
        elif hashes[chapter_id] != chapter_hash:
            changed.add(chapter_id)
    return Stale(sorted(changed, key=positions.__getitem__), orphaned)
