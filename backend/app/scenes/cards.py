"""A scene's cards follow the cards themselves (owner's notes 30.11, item 125): a card merged
into another is replaced by it in every scene, a deleted card leaves every scene. Kept apart
from `service` so the analysis, which merges and deletes cards, can use it without a cycle."""

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import Entity, Scene


def _swap(ids: list[str], old: str, new: str | None) -> list[str]:
    swapped = [new if i == old else i for i in ids]
    return list(dict.fromkeys(i for i in swapped if i))


def replace_card(session: Session, project_id: str, old: str, new: str | None) -> None:
    """Every scene of the project that names `old` names `new` instead (or nobody)."""
    with session.no_autoflush:
        scenes = session.scalars(select(Scene).where(Scene.project_id == project_id)).all()
    for scene in scenes:
        if old in scene.entity_ids:
            # A new list, not a change in place: the JSON column must see the change.
            scene.entity_ids = _swap(scene.entity_ids, old, new)
        if any(old in (sub.get("entity_ids") or []) for sub in scene.subscenes or []):
            scene.subscenes = [
                {**sub, "entity_ids": _swap(sub.get("entity_ids") or [], old, new)}
                for sub in scene.subscenes
            ]


@event.listens_for(Session, "before_flush")
def _forget_deleted_cards(session: Session, _context, _instances) -> None:
    """Whoever deletes a card (the user, a new search run), the scenes forget it."""
    for item in list(session.deleted):
        if isinstance(item, Entity):
            replace_card(session, item.project_id, item.id, None)
