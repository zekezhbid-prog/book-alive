from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.analysis import card as card_rebuild
from app.analysis import card_rules, deep, prompts, runner
from app.analysis import entities as analysis
from app.db import SessionDep
from app.image_output import file_url
from app.images import angles
from app.images.styles import style_key
from app.llm import registry
from app.llm.calls import ModelNotConfigured, TextModel
from app.llm.provision import HUBRIS_NAME
from app.models import (
    FACT_PERMANENT,
    FACT_PROFILE,
    FACT_STATE,
    KIND_CHARACTER,
    KIND_ITEM,
    KIND_LOCATION,
    ONE_RUNNING_RUN,
    RUN_RUNNING,
    AnalysisRun,
    Chapter,
    ChapterExtraction,
    Connection,
    Entity,
    Image,
    Project,
    UsageEvent,
)

router = APIRouter(prefix="/api", tags=["analysis"])


class RunRequest(BaseModel):
    kind: str
    # Empty means the whole book.
    chapter_ids: list[str] = []
    # Start from scratch: earlier answers and cards are forgotten (see start_fresh).
    fresh: bool = False


class RebuildRequest(BaseModel):
    # Any of "facts", "summary", "appearance"; empty means all three.
    parts: list[str] = []


class RunOut(BaseModel):
    id: str
    kind: str
    status: str
    total: int
    done: int
    error: str
    created_at: datetime
    # What the reconciliation did: [name, merged into] and [unnamed card, joined to].
    merged: list[list[str]] = []
    adopted: list[list[str]] = []
    # How long the run took, once it has ended.
    seconds: int | None = None
    # The final step after the chapters, while it runs: name and progress.
    stage: str = ""
    stage_done: int = 0
    stage_total: int = 0
    # A run over one card: which one.
    entity_id: str | None = None
    entity_name: str = ""
    parts: list[str] = []
    mode: str = ""
    # Asked to stop and still finishing the call in flight.
    stopping: bool = False


class EntityBrief(BaseModel):
    id: str
    name: str
    aliases: list[str]
    chapters: int
    facts: int
    stale: bool
    # No proper name or a group: shown apart, "in question".
    uncertain: bool = False
    # For the card on the section's page: a few words, where it first appears, a picture.
    blurb: str = ""
    first_chapter: str = ""
    cover: str = ""


class FactOut(BaseModel):
    text: str
    quote: str
    chapter_id: str
    paragraph: int | None
    stale: bool


class ChapterFacts(BaseModel):
    chapter_id: str
    chapter_title: str
    position: int
    stale: bool
    facts: list[FactOut]


class EntityOut(BaseModel):
    id: str
    kind: str
    name: str
    aliases: list[str]
    description: str
    summary: str
    # How it looks: the model's text and the user's own (which wins when set).
    appearance: str = ""
    appearance_own: str = ""
    # A character's nature as it shows (behaviour, speech, movement), written by the model.
    temper: str = ""
    uncertain: bool = False
    # What the author said about the card that the book does not say.
    author_notes: list[str] = []
    profile: list[FactOut]
    permanent: list[FactOut]
    timeline: list[ChapterFacts]


class MergeRequest(BaseModel):
    other_id: str


class ImproveRequest(BaseModel):
    # What the author wants improved; also kept on the card as a note.
    wishes: str = Field("", max_length=4000)
    # Для старых клиентов по-прежнему принимаем один идентификатор.
    merge_with: list[str] | str | None = None
    # Read every chapter anew and replace the facts, instead of adding to them.
    scratch: bool = False
    # Only the merge, by the same rules: no model is called.
    merge_only: bool = False


class NotesPatch(BaseModel):
    notes: list[str] = Field(default_factory=list, max_length=50)


class DescriptionPatch(BaseModel):
    text: str = Field(max_length=6000)


class SplitRequest(BaseModel):
    name: str


class UsageRow(BaseModel):
    """One user action: a whole search, one chat question, one picture."""

    created_at: datetime
    operation: str
    connection_name: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    # Rubles at the provider's current prices; None when it publishes none for the model.
    cost_rub: float | None = None


class UsageOut(BaseModel):
    rows: list[UsageRow]  # newest first, one page
    total_rows: int
    input_tokens: int
    output_tokens: int
    cost_rub: float | None = None
    # What is left on the provider account (Hubris), None when it cannot be told.
    balance_rub: float | None = None
    # RUB for Hubris, USD for OpenRouter's credits (owner's notes 30.11, item 129); the
    # field keeps its old name.
    balance_currency: str = "RUB"
    balance_connection: str = ""
    # Why there is no balance: "no_connection", "no_limit" (the key sees no account money
    # and has no limit of its own) or "unreachable".
    balance_problem: str = ""


def _project(session: SessionDep, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "project_not_found")
    return project


def _kind(kind: str) -> str:
    if kind not in (KIND_CHARACTER, KIND_LOCATION, KIND_ITEM):
        raise HTTPException(422, "bad_kind")
    return kind


def _chapters(project: Project, chapter_ids: list[str]) -> list[Chapter]:
    ordered = [c for c in project.chapters if not c.private]  # never sent to a model
    if not chapter_ids:
        return ordered
    wanted = set(chapter_ids)
    return [c for c in ordered if c.id in wanted]


def _run_out(run: AnalysisRun) -> RunOut:
    return RunOut(
        id=run.id,
        kind=run.kind,
        status=run.status,
        total=len(run.chapter_ids),
        done=len(run.done_chapter_ids),
        error=run.error,
        created_at=run.created_at,
        merged=(run.report or {}).get("merged", []),
        adopted=(run.report or {}).get("adopted", []),
        seconds=_seconds(run),
        stage=run.stage or "",
        stage_done=run.stage_done or 0,
        stage_total=run.stage_total or 0,
        entity_id=run.entity_id,
        entity_name=(target.name if (target := _card_of(run)) else ""),
        parts=list(run.parts or []),
        mode=run.mode or "",
        stopping=bool(run.cancel_requested) and run.status == RUN_RUNNING,
    )


def _card_of(run: AnalysisRun) -> Entity | None:
    if not run.entity_id:
        return None
    session = object_session(run)
    return session.get(Entity, run.entity_id) if session else None


def _seconds(run: AnalysisRun) -> int | None:
    if run.finished_at is None:
        return None
    started, ended = run.created_at, run.finished_at
    # The database may hand back naive datetimes; both are UTC.
    started, ended = started.replace(tzinfo=None), ended.replace(tzinfo=None)
    return max(0, round((ended - started).total_seconds()))


@router.post("/projects/{project_id}/analysis/estimate")
def estimate(project_id: str, body: RunRequest, session: SessionDep) -> analysis.Estimate:
    project = _project(session, project_id)
    try:
        overhead = TextModel(session, project.id, "analysis").request_overhead
    except ModelNotConfigured:
        overhead = 0  # the estimate is still useful before a model is chosen
    return analysis.estimate(
        session, _chapters(project, body.chapter_ids), _kind(body.kind), overhead, body.fresh
    )


@router.post("/projects/{project_id}/analysis")
def start_run(project_id: str, body: RunRequest, session: SessionDep) -> RunOut:
    project = _project(session, project_id)
    chapters = _chapters(project, body.chapter_ids)
    if not chapters:
        raise HTTPException(422, "no_chapters_selected")
    # One run per project at a time: free models have tight rate limits.
    if runner.active_run(session, project.id):
        raise HTTPException(409, "analysis_already_running")
    try:
        TextModel(session, project.id, "analysis")
    except ModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    kind = _kind(body.kind)
    # Cards found from nothing (no cards yet, or from scratch) get the deep search over
    # the chosen chapters (the whole book, or a part for a trial); adding chapters to cards
    # that exist is the ordinary search.
    has_cards = session.scalars(
        select(Entity.id).where(Entity.project_id == project.id, Entity.kind == kind).limit(1)
    ).first()
    mode = deep.MODE_DEEP if body.fresh or not has_cards else ""
    if body.fresh:
        analysis.start_fresh(session, project.id, chapters, kind)
    run = AnalysisRun(
        project_id=project.id, kind=kind, chapter_ids=[c.id for c in chapters], mode=mode
    )
    _start(session, run)
    return _run_out(run)


def _start(session: Session, run: AnalysisRun) -> None:
    """Write the run with whatever was prepared for it and start it. A run that has
    started meanwhile (a double click) wins: this one and its preparation are undone."""
    session.add(run)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if ONE_RUNNING_RUN not in str(exc.orig):
            raise
        raise HTTPException(409, "analysis_already_running") from exc
    runner.start(run.id)


class ImproveOut(BaseModel):
    run: RunOut | None = None
    # The card that stays: after a merge it may be the other one.
    entity_id: str


@router.post("/entities/{entity_id}/improve")
def improve_entity(entity_id: str, body: ImproveRequest, session: SessionDep) -> ImproveOut:
    """One card made better: the author's wishes, a merge, then the book read again
    for what the card lacks (or anew, from scratch)."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    selection = body.merge_with or []
    ids = [selection] if isinstance(selection, str) else selection
    cards = card_rules.merge_candidates(session, entity, ids)
    if cards is None or (body.merge_only and not ids):
        raise HTTPException(422, "bad_merge")
    if not body.merge_only:
        if runner.active_run(session, entity.project_id):
            raise HTTPException(409, "analysis_already_running")
        try:
            TextModel(session, entity.project_id, "analysis")
        except ModelNotConfigured as exc:
            raise HTTPException(409, str(exc)) from exc
    if ids:
        entity = card_rules.merge_cards(session, cards)
    if body.merge_only:
        session.commit()
        return ImproveOut(entity_id=entity.id)
    run = AnalysisRun(
        project_id=entity.project_id,
        kind=entity.kind,
        chapter_ids=[],
        entity_id=entity.id,
        parts=list(card_rebuild.PARTS),
        mode="" if body.scratch else card_rebuild.MODE_IMPROVE,
        wishes=body.wishes.strip(),
    )
    _start(session, run)
    return ImproveOut(run=_run_out(run), entity_id=entity.id)


@router.post("/entities/{entity_id}/rebuild")
def rebuild_entity(entity_id: str, body: RebuildRequest, session: SessionDep) -> RunOut:
    """Read the book again for this one card and write what was asked anew."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    parts = [p for p in dict.fromkeys(body.parts) if p in card_rebuild.PARTS] or list(
        card_rebuild.PARTS
    )
    if runner.active_run(session, entity.project_id):
        raise HTTPException(409, "analysis_already_running")
    try:
        TextModel(session, entity.project_id, "analysis")
    except ModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    run = AnalysisRun(
        project_id=entity.project_id,
        kind=entity.kind,
        chapter_ids=[],
        entity_id=entity.id,
        parts=parts,
    )
    _start(session, run)
    return _run_out(run)


@router.get("/projects/{project_id}/analysis")
def latest_run(project_id: str, kind: str, session: SessionDep) -> RunOut | None:
    run = session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.project_id == project_id, AnalysisRun.kind == _kind(kind))
        .order_by(AnalysisRun.created_at.desc())
        .limit(1)
    ).first()
    return _run_out(run) if run else None


@router.post("/analysis/{run_id}/cancel")
def cancel_run(run_id: str, session: SessionDep) -> RunOut:
    run = session.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(404, "run_not_found")
    # The worker stops after the chapter it is reading.
    run.cancel_requested = True
    session.commit()
    return _run_out(run)


BLURB_CHARS = 160


def _blurb(text: str) -> str:
    """The start of a description, cut at a word: the card shows two or three lines."""
    text = " ".join(text.split())
    if len(text) <= BLURB_CHARS:
        return text
    return text[:BLURB_CHARS].rsplit(" ", 1)[0].rstrip(",.;:—-") + "…"


def _cover(images: list[Image], current_style: str) -> str:
    """The card's picture: a main one in the project's style, best view first; else any."""
    if not images:
        return ""
    best = min(
        images,
        key=lambda i: (i.style_key != current_style, not i.is_main, *angles.rank(i)),
    )
    return file_url(best)


@router.get("/projects/{project_id}/entities")
def list_entities(project_id: str, kind: str, session: SessionDep) -> list[EntityBrief]:
    project = _project(session, project_id)
    hashes = {c.id: c.content_hash for c in project.chapters}
    rows = session.scalars(
        select(Entity).where(Entity.project_id == project_id, Entity.kind == _kind(kind))
    ).all()
    chapters = {c.id: c for c in project.chapters}
    current_style = style_key(project)

    def first_chapter(e: Entity) -> str:
        seen = [chapters[f.chapter_id] for f in e.facts if f.chapter_id in chapters]
        return min(seen, key=lambda c: c.position).title if seen else ""

    briefs = [
        EntityBrief(
            id=e.id,
            name=e.name,
            aliases=e.aliases,
            chapters=len({f.chapter_id for f in e.facts}),
            facts=sum(f.category != analysis.FACT_MENTION for f in e.facts),
            stale=any(hashes.get(f.chapter_id) != f.chapter_hash for f in e.facts),
            uncertain=e.uncertain,
            blurb=_blurb(
                e.description.strip()
                or analysis.without_echoed_name(e.summary, [e.name, *e.aliases])
            ),
            first_chapter=first_chapter(e),
            cover=_cover(e.images, current_style),
        )
        for e in rows
    ]
    # Main characters first: they appear in the most chapters.
    return sorted(briefs, key=lambda b: (-b.chapters, b.name))


class ChapterStatus(BaseModel):
    # Read with the same text and prompt: running them again costs nothing.
    read: list[str]
    # Read before, but their text has changed since: worth reading again.
    changed: list[str]


@router.get("/projects/{project_id}/analysis/chapters")
def chapter_status(project_id: str, kind: str, session: SessionDep) -> ChapterStatus:
    project = _project(session, project_id)
    stored = {
        row.chapter_id: row
        for row in session.scalars(
            select(ChapterExtraction).where(
                ChapterExtraction.project_id == project.id,
                ChapterExtraction.kind == _kind(kind),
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
    return ChapterStatus(read=read, changed=changed)


class StaleOut(BaseModel):
    # Chapters read before their text changed: reading them again refreshes the cards.
    chapter_ids: list[str]
    # Facts left from chapters that were deleted; the next run drops them.
    orphaned_facts: int


@router.get("/projects/{project_id}/stale")
def stale(project_id: str, kind: str, session: SessionDep) -> StaleOut:
    project = _project(session, project_id)
    hashes = {c.id: c.content_hash for c in project.chapters}
    changed: set[str] = set()
    orphaned = 0
    for entity in session.scalars(
        select(Entity).where(Entity.project_id == project_id, Entity.kind == _kind(kind))
    ):
        for fact in entity.facts:
            if fact.chapter_id not in hashes:
                orphaned += 1
            elif hashes[fact.chapter_id] != fact.chapter_hash:
                changed.add(fact.chapter_id)
    ordered = sorted(
        changed, key=lambda cid: next(c.position for c in project.chapters if c.id == cid)
    )
    return StaleOut(chapter_ids=ordered, orphaned_facts=orphaned)


@router.get("/entities/{entity_id}")
def get_entity(entity_id: str, session: SessionDep) -> EntityOut:
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    chapters = {c.id: c for c in _project(session, entity.project_id).chapters}

    def stale(fact) -> bool:
        chapter = chapters.get(fact.chapter_id)
        return chapter is None or chapter.content_hash != fact.chapter_hash

    def out(fact) -> FactOut:
        return FactOut(
            text=fact.text,
            quote=fact.quote,
            chapter_id=fact.chapter_id,
            paragraph=fact.paragraph,
            stale=stale(fact),
        )

    def position(fact) -> int:
        chapter = chapters.get(fact.chapter_id)
        return chapter.position if chapter else len(chapters)

    facts = sorted(entity.facts, key=position)
    timeline: dict[str, ChapterFacts] = {}
    for fact in facts:
        chapter = chapters.get(fact.chapter_id)
        entry = timeline.setdefault(
            fact.chapter_id,
            ChapterFacts(
                chapter_id=fact.chapter_id,
                chapter_title=chapter.title if chapter else "",
                position=position(fact),
                stale=stale(fact),
                facts=[],
            ),
        )
        if fact.category == FACT_STATE:
            entry.facts.append(out(fact))
    return EntityOut(
        id=entity.id,
        kind=entity.kind,
        name=entity.name,
        aliases=entity.aliases,
        description=entity.description,
        # Older descriptions may still say the name twice at the start (item 99).
        summary=analysis.without_echoed_name(entity.summary, [entity.name, *entity.aliases]),
        appearance=entity.appearance,
        appearance_own=entity.appearance_own,
        temper=entity.temper,
        uncertain=entity.uncertain,
        author_notes=entity.author_notes or [],
        profile=[out(f) for f in facts if f.category == FACT_PROFILE],
        permanent=[out(f) for f in facts if f.category == FACT_PERMANENT],
        timeline=list(timeline.values()),
    )


@router.put("/entities/{entity_id}/description")
def save_description(entity_id: str, body: DescriptionPatch, session: SessionDep) -> EntityOut:
    """The author's own description of a card; searches never touch it."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    entity.description = body.text.strip()
    session.commit()
    return get_entity(entity_id, session)


@router.put("/entities/{entity_id}/notes")
def save_notes(entity_id: str, body: NotesPatch, session: SessionDep) -> EntityOut:
    """The author edits or removes notes left by "Improve"."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    entity.author_notes = [n.strip()[:4000] for n in body.notes if n.strip()]
    session.commit()
    return get_entity(entity_id, session)


@router.put("/entities/{entity_id}/appearance")
def save_appearance(entity_id: str, body: DescriptionPatch, session: SessionDep) -> EntityOut:
    """The user's own appearance of a card: pictures are drawn from it, searches keep it.
    An empty text brings the model's version back."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    entity.appearance_own = body.text.strip()
    session.commit()
    return get_entity(entity_id, session)


class UncertainPatch(BaseModel):
    uncertain: bool


@router.put("/entities/{entity_id}/uncertain")
def save_uncertain(entity_id: str, body: UncertainPatch, session: SessionDep) -> EntityOut:
    """The user confirms a card in question, or sends a confirmed one back. Later runs keep
    that call."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    entity.uncertain = entity.uncertain_own = body.uncertain
    session.commit()
    return get_entity(entity_id, session)


@router.delete("/entities/{entity_id}", status_code=204)
def delete_entity(entity_id: str, session: SessionDep) -> None:
    """A card that is not needed (a passer-by, a mistake of the search). Its pictures stay in
    the project, without a card. Its names are not remembered: a later search may find it again."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    session.delete(entity)
    session.commit()


@router.post("/entities/{entity_id}/merge")
def merge_entities(entity_id: str, body: MergeRequest, session: SessionDep) -> EntityOut:
    """Cards are read-only, but who is who is the user's call: models get names wrong."""
    main = session.get(Entity, entity_id)
    other = session.get(Entity, body.other_id)
    if main is None or other is None:
        raise HTTPException(404, "entity_not_found")
    if main.id == other.id or (main.project_id, main.kind) != (other.project_id, other.kind):
        raise HTTPException(422, "bad_merge")
    analysis.merge_by_hand(session, main, other)
    session.commit()
    return get_entity(main.id, session)


class MoveRequest(BaseModel):
    kind: str


@router.post("/entities/{entity_id}/move")
def move_entity(entity_id: str, body: MoveRequest, session: SessionDep) -> EntityOut:
    """The user says a card is of another kind (a sword found among the places). It keeps
    its facts and pictures; a card of that kind with the same name takes it in instead."""
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    kind = _kind(body.kind)
    if kind == entity.kind:
        return get_entity(entity.id, session)
    names = {analysis.norm(n) for n in (entity.name, *entity.aliases)}
    namesake = next(
        (
            e
            for e in session.scalars(
                select(Entity).where(Entity.project_id == entity.project_id, Entity.kind == kind)
            )
            if names & {analysis.norm(n) for n in (e.name, *e.aliases)}
        ),
        None,
    )
    if namesake is not None:
        analysis.merge_by_hand(session, namesake, entity)
        session.commit()
        return get_entity(namesake.id, session)
    entity.kind = kind
    session.commit()
    return get_entity(entity.id, session)


@router.post("/entities/{entity_id}/split")
def split_entity(entity_id: str, body: SplitRequest, session: SessionDep) -> EntityOut:
    entity = session.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "entity_not_found")
    if analysis.norm(body.name) not in map(analysis.norm, entity.aliases):
        raise HTTPException(422, "bad_split")
    separate = analysis.split_by_hand(session, entity, body.name)
    session.commit()
    return get_entity(separate.id, session)


USAGE_PAGE = 20


@router.get("/projects/{project_id}/usage")
def usage(
    project_id: str,
    session: SessionDep,
    offset: int = 0,
    limit: int = USAGE_PAGE,
    since: datetime | None = None,
    until: datetime | None = None,
) -> UsageOut:
    """`since` and `until` (UTC) bound the period: the page asks for the user's own day."""
    query = select(UsageEvent).where(UsageEvent.project_id == project_id)
    if since is not None:
        query = query.where(UsageEvent.created_at >= _utc_naive(since))
    if until is not None:
        query = query.where(UsageEvent.created_at < _utc_naive(until))
    events = session.scalars(query.order_by(UsageEvent.created_at)).all()
    names = {e.connection_name for e in events}
    connections = {
        c.name: c for c in session.scalars(select(Connection).where(Connection.name.in_(names)))
    }
    prices = {name: registry.model_prices(c) for name, c in connections.items()}

    def cost(event: UsageEvent) -> float | None:
        price = prices.get(event.connection_name, {}).get(event.model)
        if price is None:
            return None
        return (event.input_tokens * price[0] + event.output_tokens * price[1]) / 1_000_000

    # Calls of one action share its id; older calls, made before ids, stand alone.
    actions: dict[str, list[UsageEvent]] = {}
    for event in events:
        actions.setdefault(event.action_id or event.id, []).append(event)
    rows = [_usage_row(calls, cost) for calls in actions.values()]
    rows.sort(key=lambda r: r.created_at, reverse=True)
    costs = [r.cost_rub for r in rows]
    balance, where, problem, currency = None, "", "no_connection", "RUB"
    for candidate in _balance_connections(session, names):
        found, unit = registry.balance(candidate)
        if isinstance(found, float | int):
            balance, where, problem, currency = float(found), candidate.name, "", unit
            break
        problem = found or registry.BALANCE_UNREACHABLE
    return UsageOut(
        rows=rows[max(0, offset) : max(0, offset) + max(1, min(limit, 200))],
        total_rows=len(rows),
        input_tokens=sum(r.input_tokens for r in rows),
        output_tokens=sum(r.output_tokens for r in rows),
        cost_rub=sum(c for c in costs if c is not None)
        if any(c is not None for c in costs)
        else None,
        balance_rub=balance,
        balance_currency=currency,
        balance_connection=where if balance is not None else "",
        balance_problem=problem,
    )


def _utc_naive(moment: datetime) -> datetime:
    """Usage times are stored as naive UTC."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(UTC).replace(tzinfo=None)


def _balance_connections(session: SessionDep, used: set[str]) -> list[Connection]:
    """The Hubris connection first, then any other Hubris one (by its address), including
    those this project's calls went through."""
    rows = session.scalars(select(Connection)).all()
    hubris = [c for c in rows if c.name == HUBRIS_NAME or "hubris" in (c.base_url or "").casefold()]
    return sorted(hubris, key=lambda c: (c.name != HUBRIS_NAME, c.name not in used))


ANALYSIS_STEPS = ("find_", "merge_", "summarize_", "check_", "looks_", "adopt_")


def _usage_row(calls: list[UsageEvent], cost) -> UsageRow:
    operations = [c.operation for c in calls]
    operation = operations[0]
    # A search is many kinds of calls; it is named after what the user started.
    for step in ANALYSIS_STEPS:
        found = next((o for o in operations if o.startswith(step)), None)
        if found:
            operation = "find_" + found.removeprefix(step)
            break
    costs = [cost(c) for c in calls]
    return UsageRow(
        created_at=calls[0].created_at,
        operation=operation,
        connection_name=calls[0].connection_name,
        model=", ".join(dict.fromkeys(c.model for c in calls)),
        calls=len(calls),
        input_tokens=sum(c.input_tokens for c in calls),
        output_tokens=sum(c.output_tokens for c in calls),
        cost_rub=None if all(c is None for c in costs) else sum(c or 0 for c in costs),
    )
