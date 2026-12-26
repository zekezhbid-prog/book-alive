"""Serves the built frontend beside the API; `main.py` calls it when `frontend/dist` exists."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

YEAR = "public, max-age=31536000, immutable"
DAY = "public, max-age=86400"


class _HashedFiles(StaticFiles):
    """Files whose names carry a content hash: a browser never has to ask for them twice."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = YEAR
        return response


def serve(app: FastAPI, dist: Path) -> None:
    """Mounts the scripts and styles, and answers every other path with a file or the page."""
    # Only these are compressed here: over the whole app it would hold back the chat's lines.
    app.mount("/assets", GZipMiddleware(_HashedFiles(directory=dist / "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404)
        static = dist / path
        if path and static.is_file() and static.resolve().is_relative_to(dist.resolve()):
            return FileResponse(static, headers={"Cache-Control": DAY})
        # The page itself must be revalidated, so a rebuilt frontend reaches the browser
        # without a hard reload.
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
