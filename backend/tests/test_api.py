from tests.conftest import make_book


def create(client, mode="writer", chapters=3):
    response = client.post(
        "/api/projects",
        data={"mode": mode},
        files={"file": ("Моя книга.txt", make_book(chapters), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_import_splits_into_chapters_without_ai(client):
    project = create(client, "reader")
    assert project["title"] == "Моя книга"
    assert project["split_method"] == "pattern"
    assert [c["title"] for c in project["chapters"]] == ["Глава 1", "Глава 2", "Глава 3"]
    assert project["version"] is None  # versions exist only for writer projects


def test_reader_project_needs_a_file(client):
    assert client.post("/api/projects", data={"mode": "reader"}).status_code == 422


def test_writer_project_can_start_empty(client):
    project = client.post("/api/projects", data={"mode": "writer", "title": "Новая"}).json()
    assert project["chapters"] == []
    assert project["version"]["number"] == 1
    chapter = client.post(f"/api/projects/{project['id']}/chapters", json={"title": "Начало"})
    assert chapter.json()["position"] == 0


def test_reader_text_is_read_only_but_boundaries_can_be_fixed(client):
    project = create(client, "reader")
    first = project["chapters"][0]["id"]
    assert client.patch(f"/api/chapters/{first}", json={"text": "x"}).status_code == 409
    assert client.patch(f"/api/chapters/{first}", json={"title": "Пролог"}).status_code == 200
    assert client.post(f"/api/projects/{project['id']}/chapters", json={}).status_code == 409

    merged = client.post(f"/api/chapters/{first}/merge-next").json()
    assert "Глава 2" in merged["text"]
    assert len(client.get(f"/api/projects/{project['id']}").json()["chapters"]) == 2

    _, tail = client.post(
        f"/api/chapters/{first}/split", json={"paragraph": 4, "title": "Глава 2"}
    ).json()
    assert tail["text"].startswith("Глава 2")
    titles = [c["title"] for c in client.get(f"/api/projects/{project['id']}").json()["chapters"]]
    assert titles == ["Пролог", "Глава 2", "Глава 3"]


def test_commit_and_rollback(client):
    project = create(client)
    pid = project["id"]
    first, second, third = (c["id"] for c in project["chapters"])
    assert project["version"]["number"] == 1
    assert project["changes"]["dirty"] is False
    assert client.post(f"/api/projects/{pid}/versions", json={}).status_code == 409

    # Edits in several chapters, then one commit for the whole book.
    client.patch(f"/api/chapters/{first}", json={"text": "Новый текст первой главы."})
    client.patch(f"/api/chapters/{second}", json={"title": "Глава вторая"})
    client.delete(f"/api/chapters/{third}")
    changes = client.get(f"/api/projects/{pid}").json()["changes"]
    assert (changes["edited"], changes["renamed"], changes["removed"]) == (
        [first],
        [second],
        [third],
    )

    committed = client.post(f"/api/projects/{pid}/versions", json={"label": "правки"}).json()
    assert committed["version"]["number"] == 2
    assert committed["changes"]["dirty"] is False

    versions = client.get(f"/api/projects/{pid}/versions").json()
    v1 = next(v for v in versions if v["number"] == 1)

    # Uncommitted work is saved as its own version before rolling back.
    client.patch(f"/api/chapters/{first}", json={"text": "Не зафиксировано."})
    rolled = client.post(f"/api/projects/{pid}/versions/{v1['id']}/rollback").json()
    assert [c["id"] for c in rolled["chapters"]] == [first, second, third]
    assert [c["title"] for c in rolled["chapters"]] == ["Глава 1", "Глава 2", "Глава 3"]
    assert rolled["changes"]["dirty"] is False
    # Owner's notes 05.12, item 165: going to a version makes no version of its own; that
    # version becomes the current one.
    assert rolled["version"]["number"] == 1
    labels = [v["label"] for v in client.get(f"/api/projects/{pid}/versions").json()]
    assert labels == ["autosave", "правки", "import"]
    assert client.get(f"/api/chapters/{first}").json()["text"].startswith("Абзац 0 главы 1")

    # The next commit is number 4, with its comment, made from version 1.
    client.patch(f"/api/chapters/{first}", json={"text": "Снова правка."})
    again = client.post(f"/api/projects/{pid}/versions", json={"label": "заново"}).json()
    assert (again["version"]["number"], again["version"]["label"]) == (4, "заново")
    history = client.get(f"/api/projects/{pid}/versions/history").json()
    assert [(h["kind"], h["number"]) for h in history] == [
        ("commit", 4),
        ("switch", 1),
        ("commit", 3),
        ("commit", 2),
        ("commit", 1),
    ]


def test_history_of_a_book_from_before_the_history(client):
    """A book whose versions were made before the history was kept: the history is told
    from its versions, an old "rollback:N" version as a switch to N, and the current
    version is the latest one."""
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.models import Project

    project = create(client)
    pid = project["id"]
    client.patch(f"/api/chapters/{project['chapters'][0]['id']}", json={"text": "x"})
    client.post(f"/api/projects/{pid}/versions", json={"label": "rollback:1"})
    with Session(get_engine()) as session:
        stored = session.get(Project, pid)
        stored.version_history = []
        stored.current_version_id = ""
        session.commit()
    history = client.get(f"/api/projects/{pid}/versions/history").json()
    assert [(h["kind"], h["number"]) for h in history] == [
        ("switch", 1),
        ("commit", 1),
    ]
    assert client.get(f"/api/projects/{pid}").json()["version"]["number"] == 2


def test_reorder(client):
    project = create(client)
    ids = [c["id"] for c in project["chapters"]]
    moved = client.post(
        f"/api/projects/{project['id']}/reorder", json={"chapter_ids": ids[::-1]}
    ).json()
    assert [c["id"] for c in moved["chapters"]] == ids[::-1]
    assert moved["changes"]["reordered"] is True


def test_search(client):
    project = create(client, "reader")
    hits = client.get(
        f"/api/projects/{project['id']}/search", params={"q": "абзац 2 главы 3"}
    ).json()
    assert len(hits) == 1
    assert (hits[0]["chapter_title"], hits[0]["paragraph"]) == ("Глава 3", 2)


def test_api_key_is_never_returned(client):
    created = client.post(
        "/api/connections",
        json={"name": "Router", "base_url": "https://example.test/v1", "api_key": "sk-secret-1234"},
    ).json()
    assert created["api_key_hint"] == "…1234"
    assert "sk-secret" not in client.get("/api/connections").text

    client.put("/api/settings", json={"text_connection_id": created["id"], "text_model": "m"})
    assert client.delete(f"/api/connections/{created['id']}").status_code == 204
    assert client.get("/api/settings").json()["text_connection_id"] == ""


def test_connection_needs_a_url(client):
    response = client.post("/api/connections", json={"name": "x", "base_url": "example.test"})
    assert response.status_code == 422


def test_delete_project(client):
    project = create(client)
    assert client.delete(f"/api/projects/{project['id']}").status_code == 204
    assert client.get(f"/api/projects/{project['id']}").status_code == 404


def test_damaged_upload_is_a_clean_error(client):
    response = client.post(
        "/api/projects",
        data={"mode": "reader"},
        files={"file": ("book.epub", b"PK\x03\x04 broken", "application/epub+zip")},
    )
    assert response.status_code == 422
    assert response.json()["detail"].startswith("unsupported_book")


def test_title_longer_than_the_column_is_rejected(client):
    project = create(client)
    chapter = project["chapters"][0]["id"]
    response = client.patch(f"/api/chapters/{chapter}", json={"title": "я" * 301})
    assert (response.status_code, response.json()["detail"]) == (422, "title_too_long")


def test_project_list_reports_sizes(client):
    project = create(client, chapters=2)
    listed = next(p for p in client.get("/api/projects").json() if p["id"] == project["id"])
    assert listed["chapters"] == 2
    assert listed["chars"] == sum(c["chars"] for c in project["chapters"])


def test_title_line_before_the_first_chapter_names_the_book(client):
    text = "Хранитель маяка\n\n" + make_book(2).decode()
    project = client.post(
        "/api/projects",
        data={"mode": "reader"},
        files={"file": ("book.txt", text.encode(), "text/plain")},
    ).json()
    assert project["title"] == "Хранитель маяка"
    assert [c["title"] for c in project["chapters"]] == ["Глава 1", "Глава 2"]


def test_upload_file_name_cannot_escape_the_project_folder(client):
    for name in ("../../evil.txt", "..", "..\\..\\evil.txt"):
        response = client.post(
            "/api/projects",
            data={"mode": "reader"},
            files={"file": (name, make_book(2), "text/plain")},
        )
        assert response.status_code == 200, (name, response.text)
        stored = response.json()["source_filename"]
        assert "/" not in stored and stored not in ("", ".", "..")


def test_a_task_uses_its_own_model_or_falls_back_to_the_main_one(client):
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.llm.calls import TextModel

    conn = client.post(
        "/api/connections",
        json={"name": "R", "base_url": "https://example.test/v1", "api_key": "k"},
    ).json()["id"]
    client.put(
        "/api/settings",
        json={
            "text_connection_id": conn,
            "text_model": "main",
            "text_chat_connection_id": conn,
            "text_chat_model": "talker",
        },
    )
    with Session(get_engine()) as session:
        assert TextModel(session, None, "chat").model_name == "talker"
        assert TextModel(session, None, "analysis").model_name == "main"
        assert TextModel(session, None).model_name == "main"
    # Deleting the connection clears the task choice too.
    client.delete(f"/api/connections/{conn}")
    settings = client.get("/api/settings").json()
    assert (settings["text_chat_connection_id"], settings["text_chat_model"]) == ("", "")


def test_show_prompt_setting_is_kept(client):
    # Owner's notes 28.11, item 46: shown by default, "off" draws at once.
    assert client.get("/api/settings").json()["image_show_prompt"] == ""
    client.put("/api/settings", json={"image_show_prompt": "off"})
    assert client.get("/api/settings").json()["image_show_prompt"] == "off"


def test_a_service_that_refuses_the_server_gets_its_own_error(client, monkeypatch):
    """403 from a service that turns away the server's address (owner's notes 03.12, item 132)."""
    import httpx

    from app.llm import registry

    conn = client.post(
        "/api/connections",
        json={"name": "Router", "base_url": "https://example.test/v1", "api_key": "sk-x-0403"},
    ).json()["id"]
    request = httpx.Request("GET", "https://example.test/v1/models")

    def refuse(_connection):
        response = httpx.Response(403, request=request, text="Access denied by security policy")
        raise httpx.HTTPStatusError("403", request=request, response=response)

    monkeypatch.setattr(registry, "list_models", refuse)
    response = client.get(f"/api/connections/{conn}/models")
    assert response.status_code == 502
    assert response.json()["detail"].startswith("provider_refused")

    class Denied(Exception):
        status_code = 403

    class Model:
        def invoke(self, _messages):
            raise Denied("Access denied by security policy")

    monkeypatch.setattr(registry, "chat_model", lambda _c, _m: Model())
    response = client.post(f"/api/connections/{conn}/test", json={"model": "m"})
    assert response.status_code == 502
    assert response.json()["detail"].startswith("provider_refused")
    Denied.status_code = 500
    response = client.post(f"/api/connections/{conn}/test", json={"model": "m"})
    assert response.json()["detail"] == "connection_failed"
    client.delete(f"/api/connections/{conn}")


def test_connection_check_lands_in_the_usage_journal(client, monkeypatch):
    """The check in Settings is a real call: its tokens are counted like any other (LOR-61)."""
    from langchain_core.messages import AIMessage
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.llm import registry
    from app.models import UsageEvent

    conn = client.post(
        "/api/connections",
        json={"name": "Checked", "base_url": "https://example.test/v1", "api_key": "k"},
    ).json()["id"]

    class Model:
        def invoke(self, _messages):
            usage = {"input_tokens": 7, "output_tokens": 1, "total_tokens": 8}
            return AIMessage("ready", usage_metadata=usage)

    monkeypatch.setattr(registry, "chat_model", lambda _c, _m: Model())
    response = client.post(f"/api/connections/{conn}/test", json={"model": "m"})
    assert response.json() == {"reply": "ready", "input_tokens": 7, "output_tokens": 1}
    with Session(get_engine()) as session:
        event = session.scalars(
            select(UsageEvent).where(UsageEvent.connection_name == "Checked")
        ).one()
    assert (event.operation, event.model, event.input_tokens) == ("connection_test", "m", 7)
    client.delete(f"/api/connections/{conn}")
