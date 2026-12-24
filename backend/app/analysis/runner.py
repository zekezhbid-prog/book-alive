"""Runs the analysis graph in a background thread and records how it ended."""

import threading
import time

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.analysis import deep
from app.analysis.card import rebuild_card
from app.analysis.entities import GRAPH
from app.db import get_engine
from app.llm.calls import TextModel
from app.models import (
    ONE_RUNNING_RUN,
    RUN_CANCELLED,
    RUN_DONE,
    RUN_FAILED,
    RUN_RUNNING,
    AnalysisRun,
    Entity,
    Project,
    now,
)

# A model now and then answers with broken JSON or the service hiccups. Instead of stopping
# the whole run the same pass is simply started again: chapters already read are served from
# the database, so only the one that failed is asked once more.
MAX_RESTARTS = 4
RESTART_PAUSE = 5  # seconds, times the number of the restart


def execute(
    session: Session, run: AnalysisRun, model: TextModel, strong: TextModel | None = None
) -> None:
    """Run to completion in the caller's thread. Chapters finished before a failure
    stay finished; starting again continues from there. `strong`: the stronger model
    of the deep search; the ordinary model when none is chosen."""
    if run.entity_id:
        rebuild(session, run, model)
        return
    if run.mode == deep.MODE_DEEP:
        execute_deep(session, run, model, strong or model)
        return
    project = session.get(Project, run.project_id)
    forget_deleted_chapters(session, project, run.kind)
    if not run.done_chapter_ids and {c.id for c in project.chapters if not c.private} <= set(
        run.chapter_ids
    ):
        # A run over the whole book rebuilds the cards from scratch, so other names
        # collected by earlier runs must not carry over. Facts are rebuilt per chapter.
        for entity in session.scalars(
            select(Entity).where(Entity.project_id == project.id, Entity.kind == run.kind)
        ):
            entity.aliases = list(entity.pinned_names)  # what the user merged by hand stays
        session.commit()
    restarts = 0
    while True:
        pending = [cid for cid in run.chapter_ids if cid not in run.done_chapter_ids]
        try:
            GRAPH.invoke(
                {"run_id": run.id, "pending": pending},
                # Two steps per chapter plus the start, the final passes and some slack.
                {
                    "configurable": {"session": session, "model": model, "run_id": run.id},
                    "recursion_limit": 2 * len(pending) + 12,
                },
            )
        except Exception as exc:  # noqa: BLE001 - the run must always end in a recorded state
            session.rollback()
            session.refresh(run)
            restarts += 1
            if run.cancel_requested or restarts > MAX_RESTARTS:
                run.status = RUN_FAILED
                run.error = str(exc)[:500]
                break
            time.sleep(RESTART_PAUSE * restarts)
            continue
        session.refresh(run)
        run.status = RUN_CANCELLED if run.cancel_requested else RUN_DONE
        break
    run.finished_at = now()
    session.commit()


def execute_deep(session: Session, run: AnalysisRun, light: TextModel, strong: TextModel) -> None:
    """The deep search; chapters already indexed are kept, so a restart is cheap."""
    restarts = 0
    while True:
        try:
            deep.execute(session, run, light, strong)
        except Exception as exc:  # noqa: BLE001 - the run must always end in a recorded state
            session.rollback()
            session.refresh(run)
            restarts += 1
            if run.cancel_requested or restarts > MAX_RESTARTS:
                run.status = RUN_FAILED
                run.error = str(exc)[:500]
                break
            time.sleep(RESTART_PAUSE * restarts)
            continue
        session.refresh(run)
        run.status = RUN_CANCELLED if run.cancel_requested else RUN_DONE
        break
    run.finished_at = now()
    session.commit()


def rebuild(session: Session, run: AnalysisRun, model: TextModel) -> None:
    """One card across the book. Cheap enough to start over by hand if it fails."""
    try:
        rebuild_card(session, model, run)
        session.refresh(run)
        run.status = RUN_CANCELLED if run.cancel_requested else RUN_DONE
    except Exception as exc:  # noqa: BLE001 - the run must always end in a recorded state
        session.rollback()
        session.refresh(run)
        run.status = RUN_FAILED
        run.error = str(exc)[:500]
    run.finished_at = now()
    session.commit()


def forget_deleted_chapters(session: Session, project: Project, kind: str) -> None:
    """Facts read from chapters that no longer exist cannot be refreshed, only dropped."""
    alive = {c.id for c in project.chapters}
    for entity in session.scalars(
        select(Entity).where(Entity.project_id == project.id, Entity.kind == kind)
    ):
        for fact in [f for f in entity.facts if f.chapter_id not in alive]:
            entity.facts.remove(fact)
        if not entity.facts and not entity.standalone and not entity.images:
            session.delete(entity)
    session.commit()


def _work(run_id: str) -> None:
    with sessionmaker(get_engine(), expire_on_commit=False)() as session:
        run = session.get(AnalysisRun, run_id)
        try:
            model = TextModel(session, run.project_id, "analysis")
        except Exception as exc:  # noqa: BLE001 - same: report it on the run
            run.status = RUN_FAILED
            run.error = str(exc)[:500]
            run.finished_at = now()
            session.commit()
            return
        # One card made better or anew always takes the usual model (owner's notes 26.11).
        strong = None
        if run.mode == deep.MODE_DEEP:
            strong = TextModel(session, run.project_id, "analysis_strong")
            strong.action_id = model.action_id  # one line on the usage page
        execute(session, run, model, strong)


def start(run_id: str) -> None:
    threading.Thread(target=_work, args=(run_id,), daemon=True, name=f"analysis-{run_id}").start()


def active_run(session: Session, project_id: str) -> AnalysisRun | None:
    return session.scalars(
        select(AnalysisRun).where(
            AnalysisRun.project_id == project_id, AnalysisRun.status == RUN_RUNNING
        )
    ).first()


class AlreadyRunning(Exception):
    """The project has a run going: one at a time, free models have tight rate limits."""


def launch(session: Session, run: AnalysisRun) -> None:
    """Write the run with whatever was prepared for it and start it. A run that has
    started meanwhile (a double click) wins: this one and its preparation are undone and
    `AlreadyRunning` is raised."""
    session.add(run)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if ONE_RUNNING_RUN not in str(exc.orig):
            raise
        raise AlreadyRunning from exc
    start(run.id)


def search_mode(session: Session, project_id: str, kind: str, fresh: bool) -> str:
    """Cards found from nothing (none of the kind yet, or from scratch) get the deep search
    over the chosen chapters; adding chapters to cards that exist is the ordinary one."""
    has_cards = session.scalars(
        select(Entity.id).where(Entity.project_id == project_id, Entity.kind == kind).limit(1)
    ).first()
    return deep.MODE_DEEP if fresh or not has_cards else ""


def latest(session: Session, project_id: str, kind: str) -> AnalysisRun | None:
    """The project's newest run of the kind, whatever its status."""
    return session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.project_id == project_id, AnalysisRun.kind == kind)
        .order_by(AnalysisRun.created_at.desc())
        .limit(1)
    ).first()


def cancel(session: Session, run: AnalysisRun) -> None:
    """Ask the run to stop: the worker ends it after the call in flight."""
    run.cancel_requested = True
    session.commit()


def mark_interrupted(session: Session) -> None:
    """Runs that were in flight when the server stopped cannot still be running."""
    session.execute(
        update(AnalysisRun)
        .where(AnalysisRun.status == RUN_RUNNING)
        .values(status=RUN_FAILED, error="interrupted")
    )
    session.commit()
