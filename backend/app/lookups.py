"""Lookups shared by the route modules."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Chapter, Project


def project_or_404(session: Session, project_id: str) -> Project:
    """The project, or 404 `project_not_found`. Whose project it is was checked by auth before
    the route ran."""
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "project_not_found")
    return project


def chapter_or_404(session: Session, chapter_id: str) -> Chapter:
    """The chapter, or 404 `chapter_not_found`; its project's owner was checked by auth."""
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(404, "chapter_not_found")
    return chapter
