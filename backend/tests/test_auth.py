import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import auth, mail
from app.api import scenes as scenes_api
from app.config import settings
from app.db import get_engine
from app.main import app
from app.models import Episode, Scene, User

OWNER = "owner@x.test"
GUEST = "guest@x.test"
PASSWORD = "correct horse"


@pytest.fixture
def accounts(client, monkeypatch):
    monkeypatch.setattr(client, "base_url", "https://lore.test")
    monkeypatch.setattr(settings, "allowed_emails", f"{OWNER}, {GUEST.upper()}")
    monkeypatch.setattr(settings, "owner_emails", OWNER)
    monkeypatch.setattr(settings, "public_url", "https://lore.test")
    auth._failures.clear()
    auth._last_reset_mail.clear()
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mail, "configured", lambda: True)
    monkeypatch.setattr(mail, "send", lambda to, subject, body: sent.append((to, subject, body)))
    client.cookies.clear()
    yield sent
    client.cookies.clear()
    with Session(get_engine()) as db:
        db.execute(text("DELETE FROM projects WHERE title LIKE 'auth-test%'"))
        db.execute(text("DELETE FROM registrations"))
        db.execute(text("DELETE FROM revoked_sessions"))
        db.execute(text("DELETE FROM users"))
        db.commit()


def register(client, email, sent):
    """Подтверждает адрес ссылкой из тестового письма."""
    assert client.post("/api/register", json={"email": email}).json() == {"ok": True}
    to, _, body = sent.pop()
    assert to == email.strip().lower()
    token = body.split("/reset#token=")[1].split()[0]
    return client.post("/api/password/reset", json={"token": token, "password": PASSWORD})


@pytest.fixture
def owner(client, accounts):
    client.cookies.clear()
    registered = register(client, OWNER, accounts)
    assert registered.status_code == 200
    yield client
    client.cookies.clear()


@pytest.fixture
def guest(accounts):
    with TestClient(app, base_url="https://lore.test") as other:
        yield other


def make_project(who, title="auth-test book"):
    response = who.post("/api/projects", data={"mode": "writer", "title": title})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_no_allowed_emails_means_no_login(client):
    assert client.get("/api/session").json() == {
        "accounts": False,
        "authenticated": True,
        "email": "",
        "is_admin": True,
    }
    assert client.get("/api/projects").status_code == 200


def test_api_is_closed_until_login(client, accounts):
    client.cookies.clear()
    assert client.get("/api/session").json()["authenticated"] is False
    blocked = client.get("/api/projects")
    assert (blocked.status_code, blocked.json()["detail"]) == (401, "login_required")
    assert client.put("/api/settings", json={}).status_code == 401
    assert client.get("/api/openapi.json").status_code == 401
    assert client.get("/api/docs").status_code == 401


def test_only_listed_addresses_register(client, accounts):
    client.cookies.clear()
    stranger = client.post("/api/register", json={"email": "who@x.test", "password": PASSWORD})
    assert stranger.json() == {"ok": True} and not accounts
    assert client.post("/api/register", json={"email": "bad"}).status_code == 422
    address = {"email": f" {GUEST.upper()} "}
    assert client.post("/api/register", json=address).json() == stranger.json()
    assert not client.get("/api/session").json()["authenticated"]
    assert client.post("/api/login", json={"email": GUEST, "password": PASSWORD}).status_code == 401
    token = accounts.pop()[2].split("token=")[1].split()[0]
    body = {"token": token, "password": "short"}
    assert client.post("/api/password/reset", json=body).status_code == 422
    body["password"] = PASSWORD
    assert client.post("/api/password/reset", json=body).json()["email"] == GUEST
    assert client.post("/api/password/reset", json=body).status_code == 400
    auth._last_reset_mail.clear()
    assert client.post("/api/register", json=address).json() == stranger.json()
    assert not accounts


def test_mail_unavailable(owner, monkeypatch, accounts):
    monkeypatch.setattr(mail, "configured", lambda: False)
    for path in ("register", "password/forgot"):
        for email in (OWNER, GUEST, "unknown@example.test"):
            result = owner.post(f"/api/{path}", json={"email": email})
            assert (result.status_code, result.json()["detail"]) == (503, "mail_unavailable")
    assert not accounts
    assert owner.get("/api/session").json()["authenticated"]


def test_login_and_logout(owner):
    owner.cookies.clear()
    wrong = owner.post("/api/login", json={"email": OWNER, "password": "nope nope"})
    assert (wrong.status_code, wrong.json()["detail"]) == (401, "wrong_credentials")
    unknown = owner.post("/api/login", json={"email": "no@x.test", "password": PASSWORD})
    assert unknown.json()["detail"] == "wrong_credentials"  # same answer: no address leak
    assert owner.get("/api/projects").status_code == 401

    ok = owner.post("/api/login", json={"email": OWNER, "password": PASSWORD})
    assert ok.json() == {"accounts": True, "authenticated": True, "email": OWNER, "is_admin": True}
    assert owner.get("/api/projects").status_code == 200
    previous = owner.cookies[auth.COOKIE]
    owner.post("/api/logout")
    assert auth.COOKIE not in owner.cookies
    owner.cookies.set(auth.COOKIE, previous)
    assert owner.get("/api/projects").status_code == 401


def test_forged_and_expired_cookies_are_rejected(client, accounts):
    client.cookies.clear()
    client.cookies.set("lorebook_session", "someone.9999999999.deadbeef")
    assert client.get("/api/projects").status_code == 401
    client.cookies.set("lorebook_session", "someone.1.whatever")
    assert client.get("/api/projects").status_code == 401
    client.cookies.clear()


def test_guessing_is_cut_off(client, accounts):
    client.cookies.clear()
    for _ in range(auth.MAX_FAILURES):
        client.post("/api/login", json={"email": OWNER, "password": "guess guess"})
    blocked = client.post("/api/login", json={"email": OWNER, "password": "guess guess"})
    assert (blocked.status_code, blocked.json()["detail"]) == (429, "too_many_attempts")


def test_change_password_needs_the_old_one_and_ends_other_sessions(owner):
    change = "/api/password/change"
    with TestClient(app, base_url="https://lore.test") as phone:
        phone.post("/api/login", json={"email": OWNER, "password": PASSWORD})
        assert phone.get("/api/projects").status_code == 200

        wrong = owner.post(
            change, json={"current_password": "x" * 9, "new_password": "new password"}
        )
        assert (wrong.status_code, wrong.json()["detail"]) == (400, "wrong_password")
        short = owner.post(change, json={"current_password": PASSWORD, "new_password": "short"})
        assert short.status_code == 422
        good = {"current_password": PASSWORD, "new_password": "new password"}
        assert owner.post(change, json=good).status_code == 200
        assert owner.get("/api/projects").status_code == 200  # this session got a fresh cookie
        assert phone.get("/api/projects").status_code == 401  # the other one ended
        phone.cookies.clear()
        relogin = phone.post("/api/login", json={"email": OWNER, "password": "new password"})
        assert relogin.status_code == 200


def test_forgotten_password_is_reset_by_a_mailed_link(owner, accounts):
    owner.cookies.clear()
    sent = accounts
    unknown = owner.post("/api/password/forgot", json={"email": "no@x.test"})
    assert unknown.json() == {"ok": True} and sent == []  # same answer, nothing sent

    assert owner.post(
        "/api/password/forgot",
        json={"email": OWNER},
        headers={"host": "different.test", "x-forwarded-host": "different.test"},
    ).json() == {"ok": True}
    assert len(sent) == 1 and sent[0][0] == OWNER
    link = next(word for word in sent[0][2].split() if word.startswith("https://lore.test/reset"))
    token = link.split("token=")[1]

    # A second request within the cooldown sends nothing more.
    owner.post("/api/password/forgot", json={"email": OWNER})
    assert len(sent) == 1

    bad = owner.post("/api/password/reset", json={"token": "wrong", "password": "brand new one"})
    assert (bad.status_code, bad.json()["detail"]) == (400, "reset_link_invalid")
    done = owner.post("/api/password/reset", json={"token": token, "password": "brand new one"})
    assert done.status_code == 200 and done.json()["authenticated"] is True
    reused = owner.post("/api/password/reset", json={"token": token, "password": "another one!"})
    assert reused.status_code == 400  # a link works once

    owner.cookies.clear()
    old = owner.post("/api/login", json={"email": OWNER, "password": PASSWORD})
    assert old.status_code == 401
    new = owner.post("/api/login", json={"email": OWNER, "password": "brand new one"})
    assert new.status_code == 200


def test_every_user_sees_only_their_own_books(owner, guest, accounts):
    registered = register(guest, GUEST, accounts)
    assert registered.status_code == 200
    mine = make_project(owner, "auth-test mine")
    theirs = make_project(guest, "auth-test theirs")

    def titles(who):
        return {p["title"] for p in who.get("/api/projects").json()}

    assert titles(owner) == {"auth-test mine"}
    assert titles(guest) == {"auth-test theirs"}

    chapter = owner.post(f"/api/projects/{mine}/chapters", json={"title": "One"}).json()["id"]
    paths = (f"/api/projects/{mine}", f"/api/projects/{mine}/chats", f"/api/chapters/{chapter}")
    for path in paths:
        denied = guest.get(path)
        assert (denied.status_code, denied.json()["detail"]) == (404, "project_not_found"), path
        assert owner.get(path).status_code == 200, path
    assert guest.delete(f"/api/projects/{mine}").status_code == 404
    assert owner.get(f"/api/projects/{theirs}").status_code == 404
    assert guest.get(f"/api/projects/{theirs}").status_code == 200


def test_another_users_episode_is_closed(owner, guest, accounts, monkeypatch):
    register(guest, GUEST, accounts)
    mine = make_project(owner, "auth-test episode")
    chapter = owner.post(f"/api/projects/{mine}/chapters", json={"title": "One"}).json()["id"]
    with Session(get_engine()) as db:
        episode = Episode(project_id=mine, chapter_id=chapter, reference_ids=["kept"])
        episode.scenes = [
            Scene(
                project_id=mine,
                chapter_id=chapter,
                chapter_hash="h",
                paragraph_from=number,
                paragraph_to=number,
                origin="manual",
                position=number,
            )
            for number in (0, 1)
        ]
        db.add(episode)
        db.commit()
        episode_id, scene_ids = episode.id, [s.id for s in episode.scenes]
    # До проверки владельца нельзя даже поставить подготовку в очередь.
    planned = []
    monkeypatch.setattr(scenes_api.jobs, "start", lambda *args: planned.append(args))

    url = f"/api/episodes/{episode_id}"
    for method, path, body in (
        ("GET", url, None),
        ("GET", f"{url}/archive", None),
        ("GET", f"{url}/archive/estimate", None),
        ("POST", f"{url}/archive", None),
        ("GET", f"{url}/archive/job", None),
        ("POST", f"{url}/merge", {"scene_ids": scene_ids}),
        ("PUT", f"{url}/references", {"image_ids": []}),
    ):
        denied = guest.request(method, path, json=body)
        assert denied.status_code == 404, f"{method} {path}"
        assert denied.json()["detail"] == "project_not_found", f"{method} {path}"

    assert planned == []
    with Session(get_engine()) as db:
        episode = db.get(Episode, episode_id)
        assert [s.id for s in episode.scenes] == scene_ids
        assert episode.reference_ids == ["kept"]
    assert owner.get(url).status_code == 200


def test_books_from_before_accounts_go_to_the_owner(client, accounts):
    client.cookies.clear()
    with Session(get_engine()) as db:
        db.execute(
            text(
                "INSERT INTO projects (id, title, author, mode, source_filename, split_method, "
                "style_id, style_text, created_at) VALUES ('legacy1', 'auth-test legacy', '', "
                "'writer', '', 'manual', '', '', now())"
            )
        )
        db.commit()
    with TestClient(app, base_url="https://lore.test") as other:
        register(other, GUEST, accounts)
        assert other.get("/api/projects").json() == []  # nobody's book is not theirs
        assert other.get("/api/projects/legacy1").status_code == 404
    register(client, OWNER, accounts)
    assert [p["title"] for p in client.get("/api/projects").json()] == ["auth-test legacy"]
    client.cookies.clear()


def test_connections_are_for_administrators_but_everyone_picks_their_own_models(
    owner, guest, accounts, monkeypatch
):
    from app.llm import registry

    register(guest, GUEST, accounts)
    assert guest.post("/api/connections", json={"name": "x"}).status_code == 403
    made = owner.post(
        "/api/connections",
        json={"name": "Hub", "base_url": "https://api.example/v1", "api_key": "secret-1234"},
    ).json()
    # A guest sees the connection by name only: no address, no key hint.
    monkeypatch.setattr(
        registry, "list_models", lambda _connection: [registry.ModelInfo(id="model-a", name="A")]
    )
    listed = guest.get(f"/api/connections/{made['id']}/models")
    assert listed.status_code == 200
    assert [m["id"] for m in listed.json()] == ["model-a"]
    assert "secret-1234" not in listed.text
    assert guest.post(f"/api/connections/{made['id']}/test", json={}).status_code == 403
    seen = guest.get("/api/connections").json()
    assert [(c["name"], c["base_url"], c["api_key_hint"]) for c in seen] == [("Hub", "", "")]
    assert seen[0]["manual"] is False  # hiding the address does not make it a manual connection
    assert owner.get("/api/connections").json()[0]["base_url"] == "https://api.example/v1"

    mine = {"text_connection_id": made["id"], "text_model": "model-a", "video_model": "clip-1"}
    assert guest.put("/api/settings", json=mine).status_code == 200
    # Their choice is theirs: the administrator's own settings are untouched.
    assert guest.get("/api/settings").json()["text_model"] == "model-a"
    assert guest.get("/api/settings").json()["video_model"] == "clip-1"
    assert owner.get("/api/settings").json()["text_model"] == ""
    # Deleting the connection clears everyone's choice that used it.
    assert owner.delete(f"/api/connections/{made['id']}").status_code == 204
    cleared = guest.get("/api/settings").json()
    assert (cleared["text_connection_id"], cleared["text_model"]) == ("", "")


def test_route_coverage():
    paths = {
        route.path
        for route in iter_route_contexts(app.routes)
        if route.path.startswith("/api/") and "{" in route.path
    }
    assert "/api/projects/{project_id}" in paths
    for path in paths:
        if path.startswith("/api/connections/{connection_id}"):
            continue
        match = auth._PATH.match(path)
        assert match and match[2].startswith("{"), path
        assert match[1] in {*auth._OWNED, "analysis", "projects"}


@pytest.mark.parametrize(
    "url", ["", "http://example.test", "https://user@example.test", "https://example.test/path"]
)
def test_account_startup_requires_site(accounts, monkeypatch, url):
    monkeypatch.setattr(settings, "public_url", url)
    with pytest.raises(ValueError, match="PUBLIC_URL"), TestClient(app):
        pass


def test_session_and_origin(owner, guest):
    guest.post("/api/login", json={"email": OWNER, "password": PASSWORD})
    assert owner.post("/api/logout", headers={"origin": "https://other.test"}).status_code == 403
    assert owner.get("/api/session").json()["authenticated"]
    assert owner.post("/api/logout", headers={"origin": settings.public_url}).status_code == 200
    assert guest.get("/api/session").json()["authenticated"]


def test_upgrade_password(owner):
    with Session(get_engine()) as db:
        user = db.query(User).filter_by(email=OWNER).one()
        user.password_hash = "scrypt$" + user.password_hash.split("$", 1)[1]
        db.commit()
    assert owner.post("/api/login", json={"email": OWNER, "password": PASSWORD}).status_code == 200
    with Session(get_engine()) as db:
        assert db.query(User).filter_by(email=OWNER).one().password_hash.startswith("scrypt:")


@pytest.mark.parametrize(
    "path,data",
    [
        ("register", {"email": GUEST}),
        ("password/forgot", {"email": GUEST}),
        ("password/reset", {"token": "invalid", "password": PASSWORD}),
        ("password/change", {"current_password": "wrong", "new_password": PASSWORD}),
    ],
)
def test_account_limits(owner, path, data):
    auth._failures.clear()
    for i in range(auth.MAX_FAILURES):
        assert (
            owner.post("/api/" + path, json=data, headers={"x-forwarded-for": str(i)}).status_code
            != 429
        )
    assert owner.post("/api/" + path, json=data).status_code == 429


def test_browser_headers(client):
    headers = client.get("/api/health").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-content-type-options"] == "nosniff"
    assert "microphone=(self)" in headers["permissions-policy"]
    assert "strict-transport-security" in client.get("https://lore.test/api/health").headers
