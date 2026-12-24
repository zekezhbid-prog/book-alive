"""Lookups shared by the route modules."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Project


def project_or_404(session: Session, project_id: str) -> Project:
    """The project, or 404 `project_not_found`. Whose project it is was checked by auth before
    the route ran."""
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "project_not_found")
    return project
