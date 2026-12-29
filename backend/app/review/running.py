"""The writer's checks and the beta reader as background jobs: chapter by chapter, with the
result saved here, so it does not depend on the page that asked (LOR-19). Started by
`api/review.py` through `app.jobs`."""

from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.jobs import Failed, Job
from app.llm.calls import TextModel
from app.models import Chapter, Project, ReviewRun
from app.review import beta, checks, continuity, service, typography
from app.review.checks import Check
from app.review.remarks import Remark


def book_language(project: Project) -> str:
    return checks.detect_language("\n\n".join(c.text for c in project.chapters[:20]))


def needs_model(items: list[Check]) -> bool:
    return any(c.engine == checks.AI for c in items)


def _project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise Failed("project_not_found")
    return project


def _chapters(
    session: Session, job: Job, step: str, ids: list[str], total: int
) -> Iterator[Chapter]:
    """The chapters one by one, each as it is now: the author goes on writing during a long
    check. One deleted or closed for AI meanwhile is left out."""
    for n, chapter_id in enumerate(ids):
        session.expire_all()
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.private:
            continue
        job.show(step, n, total, chapter.title)
        yield chapter


def run_check(
    session: Session, job: Job, project_id: str, kind: str, chapter_ids: list[str], ticks: list[str]
) -> str:
    """One check of the manuscript, kept as a `ReviewRun`. Contradictions look at the whole
    book: the items that need it first take notes from every chapter."""
    project = _project(session, project_id)
    language = book_language(project)
    items = checks.chosen(kind, language, ticks)
    model = TextModel(session, project.id, "chat") if needs_model(items) else None
    remarks: list[Remark] = []
    checked: list[str] = []
    if kind == service.KIND_CONTRADICTIONS:
        reads = any(c.reads_text for c in items)
        ids = [c.id for c in project.chapters if not c.private] if reads else []
        for chapter in _chapters(session, job, "notes", ids, len(ids) + 1):
            continuity.read_notes(session, model, project, chapter)
        job.show("compare", len(ids), len(ids) + 1)
        session.expire_all()
        project = _project(session, project_id)
        remarks = service.check_contradictions(session, model, project, items, language)
    else:
        yo: dict[str, str] = {}
        if any(c.id == "yo_ru" for c in items):
            yo = typography.yo_words([c.text for c in project.chapters])
        for chapter in _chapters(session, job, "chapter", chapter_ids, len(chapter_ids)):
            remarks += service.check_text(model, chapter, kind, items, language, yo)
            checked.append(chapter.id)
        if not checked:
            raise Failed("chapter_not_found")
    run = ReviewRun(
        project_id=project_id,
        kind=kind,
        chapter_ids=checked,
        checks=[c.id for c in items],
        remarks=[r.model_dump() for r in remarks],
    )
    session.add(run)
    session.commit()
    return run.id


def run_beta(
    session: Session,
    job: Job,
    project_id: str,
    chapter_ids: list[str],
    reader: str,
    tone: str,
    asks: list[str],
) -> str:
    """A beta reader's review: of one chapter at once; of several, notes on each and then
    one review from the notes."""
    project = _project(session, project_id)
    model = TextModel(session, project.id, "chat")
    if len(chapter_ids) == 1:
        for chapter in _chapters(session, job, "chapter", chapter_ids, 1):
            return beta.review_chapter(session, model, project, chapter, reader, tone, asks).id
        raise Failed("chapter_not_found")
    total = len(chapter_ids) + 1
    notes: dict[str, str] = {}
    hashes: dict[str, str] = {}  # of the texts read: the author may change them meanwhile
    for chapter in _chapters(session, job, "chapter", chapter_ids, total):
        hashes[chapter.id] = chapter.content_hash
        notes[chapter.id] = beta.chapter_notes(session, model, project, chapter, reader)
    job.show("writing", len(chapter_ids), total)
    session.expire_all()
    project = _project(session, project_id)
    chapters = [c for c in project.chapters if c.id in notes and not c.private]
    if not chapters:
        raise Failed("chapter_not_found")
    return beta.review_book(
        session,
        model,
        project,
        chapters,
        [notes[c.id] for c in chapters],
        [hashes[c.id] for c in chapters],
        reader,
        tone,
        asks,
    ).id
