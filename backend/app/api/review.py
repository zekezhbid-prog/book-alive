from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import jobs
from app.db import SessionDep
from app.jobs import JobState
from app.llm.calls import Estimate, ModelNotConfigured, TextModel
from app.lookups import project_or_404
from app.models import MODE_WRITER, BetaReview, Chapter, Project, ReviewRun
from app.review import beta, checks, running, service, stats, typography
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
    # Contradictions compare the whole book and take no chapters.
    chapter_ids: list[str] = []
    # The ticked items; missing means the section's defaults.
    checks: list[str] | None = None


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


def _need_model(session, project: Project) -> None:
    """Said at once, before the work starts, not as its failure."""
    try:
        TextModel(session, project.id, "chat")
    except ModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc


def _start(key: str, job: jobs.Job, work: jobs.Work) -> JobState:
    try:
        return jobs.start(key, job, work)
    except jobs.Busy as exc:
        raise HTTPException(409, "job_running") from exc


@router.get("/projects/{project_id}/review/checks")
def list_checks(project_id: str, session: SessionDep) -> ChecksOut:
    """The ticks the check dialogs offer for this book, by the language of its text."""
    project = _writer_project(session, project_id)
    language = running.book_language(project)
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
def review(project_id: str, body: ReviewRequest, session: SessionDep) -> JobState:
    """Writer projects only. Starts a check in the background; its remarks are kept as a run
    (`/review/runs`). Items computed without a model cost nothing and need none configured."""
    project = _writer_project(session, project_id)
    items = checks.chosen(body.kind, running.book_language(project), body.checks)
    ids: list[str] = []
    if body.kind != service.KIND_CONTRADICTIONS:
        ids = [_open_chapter(project, i).id for i in dict.fromkeys(body.chapter_ids)]
        if not ids:
            raise HTTPException(404, "chapter_not_found")
    ai = running.needs_model(items)
    if ai:
        _need_model(session, project)
    ticks = [c.id for c in items]
    return _start(
        f"review:{project_id}",
        jobs.Job(body.kind, ai=ai),
        lambda own, job: running.run_check(own, job, project_id, body.kind, ids, ticks),
    )


@router.get("/projects/{project_id}/review/job")
def review_job(project_id: str, session: SessionDep) -> JobState | None:
    """The check going on, or the one that ended not long ago."""
    project_or_404(session, project_id)
    return jobs.state(f"review:{project_id}")


class ReviewEstimateRequest(BaseModel):
    kind: Kind
    chapter_ids: list[str] = []
    checks: list[str] | None = None


@router.post("/projects/{project_id}/review/estimate")
def review_estimate(project_id: str, body: ReviewEstimateRequest, session: SessionDep) -> Estimate:
    """What a check would cost, shown before "Check"; no model is asked or needed."""
    project = _writer_project(session, project_id)
    items = checks.chosen(body.kind, running.book_language(project), body.checks)
    return service.estimate(session, project, body.kind, body.chapter_ids, items)


@router.post("/projects/{project_id}/review/fix")
def fix(project_id: str, body: FixRequest, session: SessionDep) -> FixOut:
    """Apply the typesetting rules to the chosen chapters of a Russian book. Unsaved work is
    saved as a version first, so the text before the fix can always be rolled back to."""
    project = _writer_project(session, project_id)
    if running.book_language(project) != checks.LANG_RU:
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
    return stats.book_stats(
        [(c.id, c.title, c.text) for c in project.chapters], running.book_language(project)
    )


# ---------------------------------------------------------------- beta reader


class BetaRequest(BaseModel):
    chapter_ids: list[str] = Field(min_length=1)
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
            beta.chapters_hash([c.content_hash for c in read]) != review.chapter_hash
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


def _open_chapter(project: Project, chapter_id: str) -> Chapter:
    chapter = next((c for c in project.chapters if c.id == chapter_id), None)
    if chapter is None:
        raise HTTPException(404, "chapter_not_found")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    return chapter


@router.post("/projects/{project_id}/beta")
def beta_review(project_id: str, body: BetaRequest, session: SessionDep) -> JobState:
    """Starts a beta reader's review in the background: one review of the chosen chapters,
    kept with the book (`GET /beta`)."""
    project = _writer_project(session, project_id)
    chapters = [_open_chapter(project, i) for i in dict.fromkeys(body.chapter_ids)]
    if not all(c.text.strip() for c in chapters):
        raise HTTPException(409, "chapter_empty")
    _need_model(session, project)
    ids = [c.id for c in chapters]
    asks = body.asks or beta.DEFAULT_ASKS
    return _start(
        f"beta:{project_id}",
        jobs.Job("beta"),
        lambda own, job: running.run_beta(own, job, project_id, ids, body.reader, body.tone, asks),
    )


@router.get("/projects/{project_id}/beta/job")
def beta_job(project_id: str, session: SessionDep) -> JobState | None:
    """The review being written, or the one that ended not long ago."""
    project_or_404(session, project_id)
    return jobs.state(f"beta:{project_id}")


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
