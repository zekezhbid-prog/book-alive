import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.orm import Session

from app import auth, frontend, slowlog
from app.analysis import runner
from app.api import (
    analysis,
    chat,
    connections,
    illustrations,
    images,
    projects,
    review,
    scenes,
    usage,
    voice,
)
from app.config import settings
from app.db import get_engine, init_db
from app.llm.provision import ensure_hubris


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with Session(get_engine()) as session:
        runner.mark_interrupted(session)
        ensure_hubris(session)
    watchdog = slowlog.start_watchdog(asyncio.get_running_loop())
    yield
    watchdog.set()


app = FastAPI(
    title="Lorebook",
    lifespan=lifespan,
    # Under /api, so the login middleware covers the API description too.
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
app.middleware("http")(auth.require_login)
# Added last, so it runs first: the time it reports includes the login check.
app.middleware("http")(slowlog.log_slow_requests)
app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(connections.router)
app.include_router(analysis.router)
app.include_router(chat.router)
app.include_router(images.router)
app.include_router(scenes.router)
app.include_router(illustrations.router)
app.include_router(review.router)
app.include_router(voice.router)
app.include_router(usage.router)

# In production the API also serves the built frontend; in development Vite does.
if settings.frontend_dist.is_dir():
    frontend.serve(app, settings.frontend_dist)
