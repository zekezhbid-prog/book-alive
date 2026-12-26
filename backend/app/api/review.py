from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db import SessionDep
from app.llm.calls import BadModelOutput, Estimate, ModelNotConfigured, TextModel
from app.lookups import project_or_404
from app.models import MODE_WRITER, BetaReview, Chapter, Project, ReviewRun
from app.review import beta, checks, continuity, service, stats, typography
from app.services import versions

router = APIRouter(prefix="/api", tags=["review"])

Kind = Literal["grammar", "editorial", "contradictions"]
# Label of the version saved right before "Fix all"; the frontend translates it.
FIX_LABEL = "typography"


class CheckOut(BaseModel):
    id: str
    kind: str
    engine: str
    default: bool
    # Needs every chapter read for notes first (one request per chapter, see `review`).
    reads_text: bool = False


class ChecksOut(BaseModel):
    language: str
    checks: list[CheckOut]


class ReviewRequest(BaseModel):
    kind: Kind
    # Required for grammar and editorial. For contradictions: empty compares the whole book;
    # a chapter only takes its notes for the text items (nothing is returned), so the client
    # can show progress and no single request runs for minutes.
    chapter_id: str = ""
    # The ticked items; missing means the section's defaults.
    checks: list[str] | None = None


class ReviewOut(BaseModel):
    kind: str
    remarks: list[service.Remark]


class FixRequest(BaseModel):
    chapter_ids: list[str]


class FixOut(BaseModel):
    changed: list[str]  # ids of the chapters whose text changed
    version: int | None = None  # the version saved before the fix, if one was needed


def _writer_project(session, project_id: str) -> Project:
    project = project_or_404(session, project_id)
    if project.mode != MODE_WRITER:
        raise HTTPException(409, "reader_mode_readonly")
    return project


def _language(project: Project) -> str:
    return checks.detect_language("\n\n".join(c.text for c in project.chapters[:20]))


@router.get("/projects/{project_id}/review/checks")
def list_checks(project_id: str, session: SessionDep) -> ChecksOut:
    """The ticks the check dialogs offer for this book, by the language of its text."""
    project = _writer_project(session, project_id)
    language = _language(project)
    return ChecksOut(
        language=language,
        checks=[
            CheckOut(
                id=c.id, kind=c.kind, engine=c.engine, default=c.default, reads_text=c.reads_text
            )
            for c in checks.offered(language)
        ],
    )


@router.post("/projects/{project_id}/review")
def review(project_id: str, body: ReviewRequest, session: SessionDep) -> ReviewOut:
    """Writer projects only. Reads the book and returns remarks; changes and stores nothing.
    Items computed without a model cost nothing and need no model configured."""
    project = _writer_project(session, project_id)
    language = _language(project)
    items = checks.chosen(body.kind, language, body.checks)
    chapter = None
    if body.kind != service.KIND_CONTRADICTIONS or body.chapter_id:
        chapter = next((c for c in project.chapters if c.id == body.chapter_id), None)
        if chapter is None:
            raise HTTPException(404, "chapter_not_found")
        if chapter.private:
            raise HTTPException(403, "chapter_private")
    notes_only = body.kind == service.KIND_CONTRADICTIONS and chapter is not None
    if notes_only and not any(c.reads_text for c in items):
        return ReviewOut(kind=body.kind, remarks=[])
    model = None
    if any(c.engine == checks.AI for c in items):
        try:
            model = TextModel(session, project.id, "chat")
        except ModelNotConfigured as exc:
            raise HTTPException(409, str(exc)) from exc
    yo: dict[str, str] = {}
    if any(c.id == "yo_ru" for c in items):
        yo = typography.yo_words([c.text for c in project.chapters])
    try:
        if notes_only:
            continuity.read_notes(session, model, project, chapter)
            remarks = []
        elif chapter is None:
            remarks = service.check_contradictions(session, model, project, items, language)
        else:
            remarks = service.check_text(model, chapter, body.kind, items, language, yo)
    except BadModelOutput as exc:
        raise HTTPException(502, f"bad_model_output: {exc}") from exc
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return ReviewOut(kind=body.kind, remarks=remarks)


class ReviewEstimateRequest(BaseModel):
    kind: Kind
    chapter_ids: list[str] = []
    checks: list[str] | None = None


@router.post("/projects/{project_id}/review/estimate")
def review_estimate(project_id: str, body: ReviewEstimateRequest, session: SessionDep) -> Estimate:
    """What a check would cost, shown before "Check"; no model is asked or needed."""
    project = _writer_project(session, project_id)
    items = checks.chosen(body.kind, _language(project), body.checks)
    return service.estimate(session, project, body.kind, body.chapter_ids, items)


@router.post("/projects/{project_id}/review/fix")
def fix(project_id: str, body: FixRequest, session: SessionDep) -> FixOut:
    """Apply the typesetting rules to the chosen chapters of a Russian book. Unsaved work is
    saved as a version first, so the text before the fix can always be rolled back to."""
    project = _writer_project(session, project_id)
    if _language(project) != checks.LANG_RU:
        raise HTTPException(409, "fix_language_unsupported")
    wanted = set(body.chapter_ids)
    targets = [c for c in project.chapters if c.id in wanted and not c.private]
    fixed = {c.id: typography.fix_typography(c.text) for c in targets}
    changed = [c for c in targets if fixed[c.id] != c.text]
    if not changed:
        return FixOut(changed=[])
    saved = None
    if versions.changes_since(project, versions.current_version(session, project)).dirty:
        saved = versions.commit(session, project, FIX_LABEL).number
    for chapter in changed:
        chapter.set_text(fixed[chapter.id])
    session.commit()
    return FixOut(changed=[c.id for c in changed], version=saved)


@router.get("/projects/{project_id}/review/stats")
def chapter_numbers(project_id: str, session: SessionDep) -> stats.BookStats:
    """Numbers by chapter, from the text alone: free, instant, nothing is stored."""
    project = _writer_project(session, project_id)
    return stats.book_stats([(c.id, c.title, c.text) for c in project.chapters], _language(project))


# ---------------------------------------------------------------- beta reader


class BetaRequest(BaseModel):
    chapter_id: str
    reader: str = "casual"
    tone: str = "soft"
    asks: list[str] | None = None


class BetaOut(BaseModel):
    id: str
    chapter_id: str  # empty for one review of several chapters
    chapter_ids: list[str] = []  # the chapters of such a review
    reader: str
    tone: str
    asks: list[str]
    text: str
    created_at: datetime
    # The chapter text changed after the review was written.
    outdated: bool = False


def _beta_out(review: BetaReview, chapters: dict[str, Chapter]) -> BetaOut:
    if review.chapter_id:
        chapter = chapters.get(review.chapter_id)
        outdated = chapter is not None and chapter.content_hash != review.chapter_hash
    else:
        read = [chapters[i] for i in review.chapter_ids if i in chapters]
        outdated = len(read) < len(review.chapter_ids) or (
            beta.chapters_hash(read) != review.chapter_hash
        )
    return BetaOut(
        id=review.id,
        chapter_id=review.chapter_id,
        chapter_ids=review.chapter_ids or [],
        reader=review.reader,
        tone=review.tone,
        asks=review.asks,
        text=review.text,
        created_at=review.created_at,
        outdated=outdated,
    )


def _readable_chapter(project: Project, chapter_id: str) -> Chapter:
    chapter = next((c for c in project.chapters if c.id == chapter_id), None)
    if chapter is None:
        raise HTTPException(404, "chapter_not_found")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    if not chapter.text.strip():
        raise HTTPException(409, "chapter_empty")
    return chapter


def _beta_model(session, project: Project) -> TextModel:
    try:
        return TextModel(session, project.id, "chat")
    except ModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/projects/{project_id}/beta")
def beta_review(project_id: str, body: BetaRequest, session: SessionDep) -> BetaOut:
    """A beta reader's review of one chapter, kept with the chapter."""
    project = _writer_project(session, project_id)
    chapter = _readable_chapter(project, body.chapter_id)
    model = _beta_model(session, project)
    try:
        review = beta.review_chapter(
            session, model, project, chapter, body.reader, body.tone, body.asks or beta.DEFAULT_ASKS
        )
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return _beta_out(review, {chapter.id: chapter})


class BetaEstimateRequest(BaseModel):
    chapter_ids: list[str]
    reader: str = "casual"
    tone: str = "soft"
    asks: list[str] | None = None


@router.post("/projects/{project_id}/beta/estimate")
def beta_estimate(project_id: str, body: BetaEstimateRequest, session: SessionDep) -> Estimate:
    """What a beta reader's review of these chapters would cost; no model is asked."""
    project = _writer_project(session, project_id)
    wanted = set(body.chapter_ids)
    chapters = [c for c in project.chapters if c.id in wanted and not c.private and c.text.strip()]
    return beta.estimate(chapters, body.reader, body.tone, body.asks or beta.DEFAULT_ASKS)


class NotesRequest(BaseModel):
    chapter_id: str
    reader: str = "casual"


class NotesOut(BaseModel):
    notes: str


@router.post("/projects/{project_id}/beta/notes")
def beta_notes(project_id: str, body: NotesRequest, session: SessionDep) -> NotesOut:
    """The reader's private notes on one chapter, the first step of a review of several
    chapters. Nothing is kept: the client sends them back with `beta/book`."""
    project = _writer_project(session, project_id)
    chapter = _readable_chapter(project, body.chapter_id)
    model = _beta_model(session, project)
    try:
        notes = beta.chapter_notes(session, model, project, chapter, body.reader)
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return NotesOut(notes=notes)


class BookRequest(BaseModel):
    chapter_ids: list[str] = Field(min_length=1)
    notes: list[str]
    reader: str = "casual"
    tone: str = "soft"
    asks: list[str] | None = None


@router.post("/projects/{project_id}/beta/book")
def beta_book_review(project_id: str, body: BookRequest, session: SessionDep) -> BetaOut:
    """One review of several chapters (the whole book), written from the notes on each."""
    if len(body.notes) != len(body.chapter_ids):
        raise HTTPException(422, "notes_mismatch")
    project = _writer_project(session, project_id)
    chapters = [_readable_chapter(project, i) for i in body.chapter_ids]
    model = _beta_model(session, project)
    try:
        review = beta.review_book(
            session,
            model,
            project,
            chapters,
            body.notes,
            body.reader,
            body.tone,
            body.asks or beta.DEFAULT_ASKS,
        )
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return _beta_out(review, {c.id: c for c in chapters})


@router.get("/projects/{project_id}/beta")
def beta_reviews(project_id: str, session: SessionDep) -> list[BetaOut]:
    """Every kept review of the book, newest first."""
    project = _writer_project(session, project_id)
    chapters = {c.id: c for c in project.chapters}
    rows = session.scalars(
        select(BetaReview)
        .where(BetaReview.project_id == project.id)
        .order_by(BetaReview.created_at.desc())
    ).all()
    return [
        _beta_out(r, chapters)
        for r in rows
        if r.chapter_id in chapters or any(i in chapters for i in r.chapter_ids or [])
    ]


@router.delete("/projects/{project_id}/beta/{review_id}", status_code=204)
def delete_beta_review(project_id: str, review_id: str, session: SessionDep) -> None:
    review = session.get(BetaReview, review_id)
    if review is None or review.project_id != project_id:
        raise HTTPException(404, "review_not_found")
    session.delete(review)
    session.commit()


# ---------------------------------------------------------------- kept check results


class RunIn(BaseModel):
    kind: Kind
    chapter_ids: list[str]
    checks: list[str]
    remarks: list[service.Remark]


class RunUpdate(BaseModel):
    remarks: list[service.Remark]


class RunBrief(BaseModel):
    id: str
    kind: str
    chapter_ids: list[str]
    checks: list[str]
    count: int
    created_at: datetime


class RunOut(RunBrief):
    remarks: list[service.Remark]


def _run_out(run: ReviewRun) -> RunOut:
    return RunOut(
        id=run.id,
        kind=run.kind,
        chapter_ids=run.chapter_ids,
        checks=run.checks,
        count=len(run.remarks),
        created_at=run.created_at,
        remarks=run.remarks,
    )


def _run(session, project_id: str, run_id: str) -> ReviewRun:
    run = session.get(ReviewRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(404, "review_not_found")
    return run


@router.post("/projects/{project_id}/review/runs")
def keep_run(project_id: str, body: RunIn, session: SessionDep) -> RunOut:
    """Keep a finished check as the author saw it. The client runs a check chapter by
    chapter (to show progress) and hands the gathered remarks here."""
    project = _writer_project(session, project_id)
    run = ReviewRun(
        project_id=project.id,
        kind=body.kind,
        chapter_ids=body.chapter_ids,
        checks=body.checks,
        remarks=[r.model_dump() for r in body.remarks],
    )
    session.add(run)
    session.commit()
    return _run_out(run)


@router.get("/projects/{project_id}/review/runs")
def list_runs(project_id: str, session: SessionDep, kind: Kind | None = None) -> list[RunBrief]:
    """Kept checks of the book, newest first, without their remarks."""
    project = _writer_project(session, project_id)
    query = select(ReviewRun).where(ReviewRun.project_id == project.id)
    if kind:
        query = query.where(ReviewRun.kind == kind)
    rows = session.scalars(query.order_by(ReviewRun.created_at.desc())).all()
    return [RunBrief(**_run_out(r).model_dump(exclude={"remarks"})) for r in rows]


@router.get("/projects/{project_id}/review/runs/{run_id}")
def get_run(project_id: str, run_id: str, session: SessionDep) -> RunOut:
    return _run_out(_run(session, project_id, run_id))


@router.put("/projects/{project_id}/review/runs/{run_id}")
def update_run(project_id: str, run_id: str, body: RunUpdate, session: SessionDep) -> RunOut:
    """The remarks left after "Fix all" corrected the typesetting ones."""
    run = _run(session, project_id, run_id)
    run.remarks = [r.model_dump() for r in body.remarks]
    session.commit()
    return _run_out(run)


@router.delete("/projects/{project_id}/review/runs/{run_id}", status_code=204)
def delete_run(project_id: str, run_id: str, session: SessionDep) -> None:
    run = _run(session, project_id, run_id)
    session.delete(run)
    session.commit()
