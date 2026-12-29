"""Long work started by a button (a check of the book, a beta reader's review, a video prompt),
done in a thread of its own: the page may be closed or reloaded, the work is still finished
and its result saved. A page opened again asks what is going on by the job's key (LOR-19).
The chat has its own `rag.jobs`: its steps go to the page as a stream.

One process serves the app (see the Dockerfile), so a dictionary is enough. A restart
stops the work; the page then finds no job and says so.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_engine
from app.llm.calls import BadModelOutput, ModelNotConfigured
from app.models import new_id

log = logging.getLogger(__name__)

# A finished job is remembered this long, so a page opened later still learns why it failed.
KEEP_SECONDS = 3600


class Busy(RuntimeError):
    """The same work is already going on."""


class Failed(RuntimeError):
    """The work cannot go on; the text is an error code the page translates."""


class JobState(BaseModel):
    """A job as the page sees it."""

    id: str
    kind: str
    # What is being done now and on what (a chapter's title); the page has the words for it.
    step: str
    detail: str
    done: int
    total: int
    running: bool
    seconds: int  # since the start, by the server's clock
    result: str  # id of what was saved
    error: str
    ai: bool  # a model is asked, so the page warns of a long wait


@dataclass
class Job:
    kind: str
    detail: str = ""
    step: str = ""
    done: int = 0
    total: int = 1
    running: bool = True
    result: str = ""
    error: str = ""
    ai: bool = True
    id: str = field(default_factory=new_id)
    started: float = field(default_factory=time.monotonic)
    ended: float = 0.0

    def show(self, step: str, done: int, total: int, detail: str = "") -> None:
        self.step, self.done, self.total, self.detail = step, done, total, detail

    def state(self) -> JobState:
        running = self.running  # read first: once it is False the rest no longer changes
        until = time.monotonic() if running else self.ended
        return JobState(
            id=self.id,
            kind=self.kind,
            step=self.step,
            detail=self.detail,
            done=self.done,
            total=self.total,
            running=running,
            seconds=int(until - self.started),
            result=self.result,
            error=self.error,
            ai=self.ai,
        )


# Does the work with a session of its own; returns the id of what it saved.
Work = Callable[[Session, Job], str]

_jobs: dict[str, Job] = {}
_lock = threading.Lock()


def state(key: str) -> JobState | None:
    """The job of this key: going on, or finished not long ago."""
    job = _jobs.get(key)
    return job.state() if job else None


def start(key: str, job: Job, work: Work) -> JobState:
    """Starts `work`; one job per key at a time."""
    with _lock:
        if (had := _jobs.get(key)) and had.running:
            raise Busy(key)
        now = time.monotonic()
        for old in [k for k, j in _jobs.items() if not j.running and now - j.ended > KEEP_SECONDS]:
            del _jobs[old]
        _jobs[key] = job
    threading.Thread(target=_run, args=(key, job, work), daemon=True, name=f"job-{key}").start()
    return job.state()


def _run(key: str, job: Job, work: Work) -> None:
    try:
        with Session(get_engine(), expire_on_commit=False) as session:
            job.result = work(session, job)
    except (Failed, ModelNotConfigured) as exc:
        job.error = str(exc)
    except BadModelOutput as exc:
        job.error = f"bad_model_output: {exc}"
    except Exception as exc:
        log.exception("job %s failed", key)
        job.error = f"provider_error: {str(exc)[:300]}"
    finally:
        job.ended = time.monotonic()
        job.running = False  # last: a page that sees the end finds the result there
