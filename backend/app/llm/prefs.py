"""Which connection and model a person uses: their own choice, else the shared default.

The shared default is what the administrator set (and what the Hubris key creates at
startup); a person's own choice is stored per account under `u:<user id>:<name>`."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting, Project

# Text work falls into a few tasks that may each use their own model; an empty choice for a
# task means the main text model.
# "analysis_strong": the stronger model of the deep search (main characters, who is who).
TEXT_TASKS = ("analysis", "analysis_strong", "chat", "prompts")

NAMES = (
    "text_connection_id",
    "text_model",
    *(f"text_{task}_{part}" for task in TEXT_TASKS for part in ("connection_id", "model")),
    "image_connection_id",
    "image_model",
    "video_connection_id",
    "video_model",
    # "off": pictures are drawn at once, without stopping at the prompt (owner's notes 28.11,
    # item 46); empty means the prompt is shown first.
    "image_show_prompt",
)


def personal_key(user_id: str, name: str) -> str:
    return f"u:{user_id}:{name}"


def value(session: Session, user_id: str | None, name: str) -> str | None:
    """The setting for this account, or the shared one; None when neither exists."""
    if user_id:
        own = session.get(AppSetting, personal_key(user_id, name))
        if own is not None:
            return own.value
    shared = session.get(AppSetting, name)
    return shared.value if shared is not None else None


def values(session: Session, user_id: str | None) -> dict[str, str]:
    """Every setting for this account at once, "" where nothing is chosen. One query:
    each screen asks for them (LOR-37)."""
    keys = [*NAMES, *(personal_key(user_id, name) for name in NAMES if user_id)]
    rows = session.execute(select(AppSetting.key, AppSetting.value).where(AppSetting.key.in_(keys)))
    stored = {key: chosen for key, chosen in rows}
    return {
        name: stored.get(personal_key(user_id or "", name), stored.get(name, "")) or ""
        for name in NAMES
    }


def for_project(session: Session, project_id: str | None, name: str) -> str | None:
    """The setting of whoever owns the project (the shared one for an unowned book)."""
    project = session.get(Project, project_id) if project_id else None
    return value(session, project.owner_id if project else None, name)
