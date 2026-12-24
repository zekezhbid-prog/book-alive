"""Which card is a main one, and which card stays when the author merges them."""

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.analysis import deep, entities
from app.config import settings
from app.models import Entity
from app.names import norm


def chapter_count(entity: Entity) -> int:
    return len({f.chapter_id for f in entity.facts})


def is_main(session: Session, entity_id: str) -> bool:
    """A main card is written by the strong model, and improved by it too. The same rule as
    the deep search: a proper name, seen in enough chapters, among the most frequent ones."""
    entity = session.get(Entity, entity_id)
    if entity is None or entity.uncertain or chapter_count(entity) < deep.MAIN_MIN_CHAPTERS:
        return False
    ranked = sorted(
        (
            e
            for e in session.scalars(
                select(Entity).where(
                    Entity.project_id == entity.project_id, Entity.kind == entity.kind
                )
            )
            if not e.uncertain and chapter_count(e) >= deep.MAIN_MIN_CHAPTERS
        ),
        key=lambda e: -chapter_count(e),
    )
    return entity.id in {e.id for e in ranked[: settings.deep_main_limit]}


def merge_candidates(session: Session, entity: Entity, ids: list[str]) -> list[Entity] | None:
    """Проверяет всю группу до записи. Первой идёт карточка, из которой открыт диалог."""
    if not ids:
        return [entity]
    if entity.id in ids or len(ids) != len(set(ids)):
        return None
    others = session.scalars(
        select(Entity)
        .where(
            Entity.id.in_(ids),
            Entity.project_id == entity.project_id,
            Entity.kind == entity.kind,
        )
        .options(selectinload(Entity.facts), selectinload(Entity.images))
    )
    by_id = {card.id: card for card in others}
    if len(by_id) != len(ids):
        return None
    return [entity, *(by_id[key] for key in ids)]


def merge_main(cards: list[Entity]) -> Entity:
    """Выбираем главную до переноса фактов. При равенстве остаётся первая карточка."""

    # Сначала именованные, затем по числу глав и непустых фактов.
    def weight(e: Entity) -> tuple[bool, int, int]:
        return (
            not e.uncertain,
            chapter_count(e),
            sum(1 for f in e.facts if (f.text or "").strip()),
        )

    return max(cards, key=weight)


def merge_cards(session: Session, cards: list[Entity]) -> Entity:
    """Объединяет проверенную группу и сохраняет авторские заметки без повторов."""
    main = merge_main(cards)
    notes = list(main.author_notes or [])
    for other in cards:
        if other is not main:
            notes.extend(other.author_notes or [])
            entities.merge_by_hand(session, main, other)
    main.author_notes = list(dict.fromkeys(notes))
    return main


def move_to_kind(session: Session, entity: Entity, kind: str) -> Entity:
    """The user says a card is of another kind (a sword found among the places). It keeps
    its facts and pictures; a card of that kind with the same name takes it in instead.
    Returns the card that stays; the caller commits."""
    if kind == entity.kind:
        return entity
    names = {norm(n) for n in (entity.name, *entity.aliases)}
    namesake = next(
        (
            e
            for e in session.scalars(
                select(Entity).where(Entity.project_id == entity.project_id, Entity.kind == kind)
            )
            if names & {norm(n) for n in (e.name, *e.aliases)}
        ),
        None,
    )
    if namesake is not None:
        entities.merge_by_hand(session, namesake, entity)
        return namesake
    entity.kind = kind
    return entity
