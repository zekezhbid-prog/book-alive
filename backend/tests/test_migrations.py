from sqlalchemy import inspect, text

from app.db import Base, get_engine


def test_migrations_build_the_schema_the_models_describe(client):
    """The test database is created by the migrations alone (see init_db); it must have
    every table and column the models declare."""
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert set(Base.metadata.tables) <= tables
    for name, table in Base.metadata.tables.items():
        columns = {column["name"] for column in inspector.get_columns(name)}
        assert {column.name for column in table.columns} <= columns, name
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_existing_conversation_becomes_the_first_chat_thread(client):
    """0009 moves each project's messages into one thread named after its first question."""
    from alembic import command
    from alembic.config import Config

    from app.config import BACKEND_DIR

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    engine = get_engine()
    command.downgrade(config, "0008")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO projects (id, title, author, mode, source_filename, "
                    "split_method, style_id, style_text, created_at) VALUES ('mig9', 'M', '', "
                    "'reader', '', 'manual', '', '', now())"
                )
            )
            for n, (role, content) in enumerate(
                [("user", "Кто такая Лана?"), ("assistant", "Княжна."), ("user", "А Цирон?")]
            ):
                connection.execute(
                    text(
                        "INSERT INTO chat_messages (id, project_id, role, content, citations, "
                        "created_at) VALUES (:id, 'mig9', :role, :content, '[]', "
                        "now() + make_interval(secs => :n))"
                    ),
                    {"id": f"mig9m{n}", "role": role, "content": content, "n": n},
                )
    finally:
        command.upgrade(config, "head")
    with engine.connect() as connection:
        threads = connection.execute(
            text("SELECT id, title FROM chat_threads WHERE project_id = 'mig9'")
        ).all()
        assert [title for _, title in threads] == ["Кто такая Лана?"]
        owners = connection.execute(
            text("SELECT DISTINCT thread_id FROM chat_messages WHERE project_id = 'mig9'")
        ).scalars()
        assert list(owners) == [threads[0][0]]
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM projects WHERE id = 'mig9'"))


def test_scenes_become_episodes_and_blocks_become_scenes(client):
    """0033: a scene is an episode of one scene; a scene of several blocks becomes an
    episode of one scene per block, the first keeping the prompt (owner's decision 29.11)."""
    import json

    from alembic import command
    from alembic.config import Config

    from app.config import BACKEND_DIR

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    engine = get_engine()
    block = {"heading": "", "past": False, "cast": [], "entity_ids": [], "lines": [], "goal": ""}
    blocks = [
        {**block, "from": 0, "to": 1, "heading": "Двор", "action": "Идёт."},
        {**block, "from": 2, "to": 3, "action": "Стоит."},
    ]
    command.downgrade(config, "0032")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO projects (id, title, author, mode, source_filename, "
                    "split_method, style_id, style_text, created_at) VALUES ('mig33', 'M', '', "
                    "'reader', '', 'manual', '', '', now())"
                )
            )
            for n, subs in enumerate([[], blocks]):
                connection.execute(
                    text(
                        "INSERT INTO scenes (id, project_id, chapter_id, chapter_hash, "
                        "paragraph_from, paragraph_to, title, summary, vivid, origin, "
                        "entity_ids, prompt, reference_ids, chat, subscenes, created_at) "
                        "VALUES (:id, 'mig33', 'c', 'h', 0, 3, :title, 'Всё.', false, 'auto', "
                        "'[]', 'P', '[]', '[]', CAST(:subs AS JSON), now())"
                    ),
                    {"id": f"mig33s{n}", "title": f"Сцена {n}", "subs": json.dumps(subs)},
                )
    finally:
        command.upgrade(config, "head")
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT s.id, s.title, s.prompt, s.position, s.paragraph_from, e.title "
                "FROM scenes s JOIN episodes e ON e.id = s.episode_id "
                "WHERE s.project_id = 'mig33' ORDER BY e.title, s.position"
            )
        ).all()
    assert [(r[1], r[2], r[3], r[4], r[5]) for r in rows] == [
        ("Сцена 0", "P", 0, 0, "Сцена 0"),
        ("Двор", "P", 0, 0, "Сцена 1"),
        ("Сцена 1 2", "", 1, 2, "Сцена 1"),
    ]
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM projects WHERE id = 'mig33'"))


def test_versions_of_a_book_survive_the_version_history(client):
    """0038 adds the current version and the history; a book's versions stay as they were,
    its current version is the latest one and its history is told from the versions."""
    from alembic import command
    from alembic.config import Config

    from app.config import BACKEND_DIR
    from tests.conftest import make_book

    project = client.post(
        "/api/projects",
        data={"title": "M", "mode": "writer"},
        files={"file": ("book.txt", make_book(2), "text/plain")},
    ).json()
    pid = project["id"]
    client.patch(f"/api/chapters/{project['chapters'][0]['id']}", json={"text": "x"})
    client.post(f"/api/projects/{pid}/versions", json={"label": "правки"})
    before = client.get(f"/api/projects/{pid}/versions").json()

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.downgrade(config, "0037")
    command.upgrade(config, "head")

    assert client.get(f"/api/projects/{pid}/versions").json() == before
    assert client.get(f"/api/projects/{pid}").json()["version"]["number"] == 2
    history = client.get(f"/api/projects/{pid}/versions/history").json()
    assert [(h["kind"], h["number"], h["label"]) for h in history] == [
        ("commit", 2, "правки"),
        ("commit", 1, "import"),
    ]
    client.delete(f"/api/projects/{pid}")
