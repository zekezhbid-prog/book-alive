"""Opening a screen: the number of database queries does not grow with the book, chapter texts
stay in the database, and the built frontend is sent compressed and cached (LOR-37)."""

import re
from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app import frontend
from app.api.projects import _project_out
from app.db import get_engine
from app.llm import prefs
from app.lookups import outline_or_404
from app.models import AppSetting, Chapter, Entity, EntityFact, Episode, Image, Project, Scene
from app.services import versions


@contextmanager
def queries():
    """SQL sent to the database inside the block."""
    seen: list[str] = []

    def on_sql(_connection, _cursor, statement, *_rest):
        seen.append(statement)

    event.listen(get_engine(), "before_cursor_execute", on_sql)
    try:
        yield seen
    finally:
        event.remove(get_engine(), "before_cursor_execute", on_sql)


def make_book(size: int) -> str:
    """A committed writer's book of `size` chapters, each with a card, a picture, an episode."""
    with Session(get_engine()) as session:
        project = Project(title="Маяк", mode="writer")
        for n in range(size):
            chapter = Chapter(position=n, title=f"Глава {n + 1}")
            chapter.set_text(f"Настоятель зажёг лампу {n}.")
            project.chapters.append(chapter)
        session.add(project)
        session.flush()
        for n, chapter in enumerate(project.chapters):
            entity = Entity(project_id=project.id, kind="character", name=f"Настоятель {n}")
            entity.facts.append(
                EntityFact(
                    chapter_id=chapter.id,
                    chapter_hash=chapter.content_hash,
                    category="permanent",
                    text="Высокий.",
                )
            )
            entity.images.append(
                Image(project_id=project.id, origin="upload", path=f"{n}.png", mime="image/png")
            )
            session.add(entity)
            episode = Episode(project_id=project.id, chapter_id=chapter.id, title=f"Эпизод {n}")
            episode.scenes.append(
                Scene(
                    project_id=project.id,
                    chapter_id=chapter.id,
                    chapter_hash=chapter.content_hash,
                    paragraph_from=0,
                    paragraph_to=0,
                    origin="auto",
                )
            )
            session.add(episode)
        versions.commit(session, project, "start")
        session.commit()
        return project.id


@pytest.mark.parametrize(
    "path",
    [
        "/api/projects/{}",
        "/api/projects/{}/entities?kind=character",
        "/api/projects/{}/stale?kind=character",
        "/api/projects/{}/analysis/chapters?kind=character",
        "/api/projects/{}/scenes",
    ],
)
def test_a_longer_book_takes_no_more_queries_and_sends_no_chapter_text(client, path):
    small, large = make_book(2), make_book(9)
    with queries() as few:
        assert client.get(path.format(small)).status_code == 200
    with queries() as many:
        assert client.get(path.format(large)).status_code == 200
    assert len(many) == len(few)
    # Lengths are counted in the database; the texts themselves are not selected.
    whole = [q for q in many if re.search(r"(?<!length\()(chapters|chapter_revisions)\.text", q)]
    assert whole == []


def test_the_light_answers_say_the_same_about_the_book(client):
    pid = make_book(3)
    project = client.get(f"/api/projects/{pid}").json()
    assert [c["chars"] for c in project["chapters"]] == [len("Настоятель зажёг лампу 0.")] * 3
    assert project["changes"]["dirty"] is False
    first = project["chapters"][0]["id"]
    client.patch(f"/api/chapters/{first}", json={"text": "Лампа погасла."})

    project = client.get(f"/api/projects/{pid}").json()
    assert project["changes"]["edited"] == [first]
    assert project["chapters"][0]["chars"] == len("Лампа погасла.")
    stale = client.get(f"/api/projects/{pid}/stale?kind=character").json()
    assert stale == {"chapter_ids": [first], "orphaned_facts": 0}
    cards = client.get(f"/api/projects/{pid}/entities?kind=character").json()
    assert {c["name"]: c["stale"] for c in cards}["Настоятель 0"] is True
    assert all(c["cover"] and c["facts"] == 1 for c in cards)

    client.delete(f"/api/chapters/{first}")
    stale = client.get(f"/api/projects/{pid}/stale?kind=character").json()
    assert stale == {"chapter_ids": [], "orphaned_facts": 1}


def test_a_chapter_deleted_while_the_book_is_opening_does_not_break_it(client):
    pid = make_book(3)
    with Session(get_engine()) as opening:
        project = outline_or_404(opening, pid)
        first = project.chapters[0].id
        with Session(get_engine()) as other:
            other.delete(other.get(Chapter, first))
            other.commit()
        chapters = _project_out(opening, project).chapters
    assert len(chapters) == 2 and first not in {c.id for c in chapters}


def test_the_built_frontend_is_compressed_and_kept_by_the_browser(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc.js").write_text("console.log(1);" * 500)
    (tmp_path / "index.html").write_text("page")
    (tmp_path / "logo.webp").write_bytes(b"logo")
    app = FastAPI()
    frontend.serve(app, tmp_path)
    site = TestClient(app)

    script = site.get("/assets/index-abc.js")
    assert script.headers["content-encoding"] == "gzip"
    assert script.text == "console.log(1);" * 500
    assert "immutable" in script.headers["cache-control"]
    assert site.get("/logo.webp").headers["cache-control"] == "public, max-age=86400"
    # The page is asked for every time, so a new build is seen at once.
    assert site.get("/projects/1").headers["cache-control"] == "no-cache"
    assert site.get("/projects/1").text == "page"
    assert site.get("/api/nothing").status_code == 404


def test_settings_are_read_in_one_query_own_choice_first(client):
    with Session(get_engine()) as session:
        session.merge(AppSetting(key="video_model", value="shared"))
        session.merge(AppSetting(key="u:someone:video_model", value="own"))
        session.commit()
        with queries() as seen:
            own = prefs.values(session, "someone")
        assert len(seen) == 1
        assert own["video_model"] == "own"
        assert prefs.values(session, "another")["video_model"] == "shared"
        assert prefs.values(session, None)["video_model"] == "shared"
        for key in ("video_model", "u:someone:video_model"):
            session.delete(session.get(AppSetting, key))
        session.commit()
