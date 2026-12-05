"""Whole-book versions: commit the working chapters, list changes, go to a version."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BookVersion, Chapter, ChapterRevision, Project, VersionChapter


@dataclass
class Changes:
    added: list[str]
    removed: list[str]
    edited: list[str]  # text changed
    renamed: list[str]
    reordered: bool

    @property
    def dirty(self) -> bool:
        return bool(self.added or self.removed or self.edited or self.renamed or self.reordered)


def latest_version(session: Session, project_id: str) -> BookVersion | None:
    return session.scalars(
        select(BookVersion)
        .where(BookVersion.project_id == project_id)
        .order_by(BookVersion.number.desc())
        .limit(1)
    ).first()


def current_version(session: Session, project: Project) -> BookVersion | None:
    """The version the working copy is based on: the one last gone to or committed,
    the latest one for a book from before that was remembered."""
    if project.current_version_id:
        version = session.get(BookVersion, project.current_version_id)
        if version is not None and version.project_id == project.id:
            return version
    return latest_version(session, project.id)


_OLD_SWITCH = re.compile(r"rollback:(\d+)")


def history(project: Project) -> list[dict]:
    """What was done with versions, oldest first. A book from before the history was kept
    gets it told from its versions: an old "rollback:N" version stands for going to N."""
    if project.version_history:
        return list(project.version_history)
    told = []
    for version in sorted(project.versions, key=lambda v: v.number):
        old = _OLD_SWITCH.fullmatch(version.label)
        told.append(
            {
                "kind": "switch" if old else "commit",
                "number": int(old.group(1)) if old else version.number,
                "label": "" if old else version.label,
                "at": version.created_at.isoformat(),
            }
        )
    return told


def _record(project: Project, kind: str, version: BookVersion) -> None:
    project.version_history = [
        *history(project),
        {
            "kind": kind,
            "number": version.number,
            "label": version.label if kind == "commit" else "",
            "at": datetime.now(UTC).isoformat(),
        },
    ]
    project.current_version_id = version.id


def changes_since(project: Project, version: BookVersion | None) -> Changes:
    """Working copy compared with a version. Chapter ids in the lists."""
    saved = {e.chapter_id: e for e in version.entries} if version else {}
    working = {c.id: c for c in sorted(project.chapters, key=lambda c: c.position)}
    common = [cid for cid in working if cid in saved]
    return Changes(
        added=[cid for cid in working if cid not in saved],
        removed=[cid for cid in saved if cid not in working],
        edited=[
            cid for cid in common if working[cid].content_hash != saved[cid].revision.content_hash
        ],
        renamed=[cid for cid in common if working[cid].title != saved[cid].title],
        reordered=common != [cid for cid in saved if cid in working],
    )


def _revision(session: Session, chapter: Chapter) -> ChapterRevision:
    revision = session.scalars(
        select(ChapterRevision).where(
            ChapterRevision.project_id == chapter.project_id,
            ChapterRevision.content_hash == chapter.content_hash,
        )
    ).first()
    if revision is None:
        revision = ChapterRevision(
            project_id=chapter.project_id, content_hash=chapter.content_hash, text=chapter.text
        )
        session.add(revision)
    return revision


def commit(session: Session, project: Project, label: str = "") -> BookVersion:
    previous = latest_version(session, project.id)
    # The history of an older book is told from its versions before this one joins them.
    told = history(project)
    version = BookVersion(
        project_id=project.id, number=(previous.number + 1 if previous else 1), label=label
    )
    for chapter in project.chapters:
        version.entries.append(
            VersionChapter(
                chapter_id=chapter.id,
                position=chapter.position,
                title=chapter.title,
                revision=_revision(session, chapter),
            )
        )
    session.add(version)
    session.flush()
    project.version_history = told
    _record(project, "commit", version)
    return version


def rollback(session: Session, project: Project, version: BookVersion, autosave_label: str) -> None:
    """Make the working copy equal to `version` and make it the current one. Uncommitted
    work is committed first, so going to a version never loses text; the switch itself
    makes no version (owner's notes 05.12, item 165)."""
    if changes_since(project, current_version(session, project)).dirty:
        commit(session, project, autosave_label)
    working = {c.id: c for c in project.chapters}
    kept = set()
    for entry in version.entries:
        # Same id as before, so analysis results that reference it still line up.
        chapter = working.get(entry.chapter_id) or Chapter(id=entry.chapter_id)
        chapter.position = entry.position
        chapter.title = entry.title
        chapter.text = entry.revision.text
        chapter.content_hash = entry.revision.content_hash
        if chapter.id not in working:
            project.chapters.append(chapter)
        kept.add(chapter.id)
    for chapter in list(project.chapters):
        if chapter.id not in kept:
            project.chapters.remove(chapter)
    _record(project, "switch", version)
    session.flush()
