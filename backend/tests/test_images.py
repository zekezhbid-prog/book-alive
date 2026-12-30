import base64
import io
import json
import zipfile

import httpx
import pytest
from sqlalchemy.orm import Session

from app.db import get_engine
from app.images.generate import ImageGenerationFailed, ImageModel
from app.images.prompts import (
    build_image_prompt,
    chapters_between,
    refine_image_prompt,
    translate_prompt,
)
from app.images.reference_sort import PictureVerdict, SortVerdict, decide
from app.images.style_check import StyleVerdict
from app.models import (
    AppSetting,
    Chapter,
    Connection,
    Entity,
    EntityFact,
    Project,
    UsageEvent,
    text_hash,
)

# The smallest valid PNG: one transparent pixel.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


@pytest.fixture
def session(client):
    with Session(get_engine(), expire_on_commit=False) as db:
        yield db


@pytest.fixture
def project(session):
    book = Project(title="Тест", mode="reader")
    for position, title in enumerate(["Мельница", "Дорога", "Замок"]):
        book.chapters.append(
            Chapter(position=position, title=title, text=title, content_hash=text_hash(title))
        )
    session.add(book)
    session.flush()
    hero = Entity(project_id=book.id, kind="character", name="Лана", aliases=[])
    first, _, third = book.chapters
    hero.facts = [
        EntityFact(chapter_id=first.id, chapter_hash="", category="permanent", text="рыжие волосы"),
        EntityFact(chapter_id=first.id, chapter_hash="", category="state", text="красный платок"),
        EntityFact(chapter_id=third.id, chapter_hash="", category="state", text="кольчуга"),
    ]
    session.add(hero)
    session.commit()
    book.hero_id = hero.id
    return book


def upload(client, project, entity_id="", count=1):
    files = [("files", (f"ref{n}.png", PNG, "image/png")) for n in range(count)]
    response = client.post(
        f"/api/projects/{project.id}/images", files=files, data={"entity_id": entity_id}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_style_labels_decide_which_pictures_are_current(client, project):
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    first = upload(client, project, project.hero_id)[0]
    assert (first["style_key"], first["current_style"], first["is_main"]) == ("anime", True, True)

    # A new style: the old picture stays, but is no longer a reference for the current one.
    client.put(
        f"/api/projects/{project.id}/style",
        json={"style_id": "custom", "style_text": "grainy 16mm film"},
    )
    listed = client.get(
        f"/api/projects/{project.id}/images", params={"entity_id": project.hero_id}
    ).json()
    assert [(i["id"], i["current_style"]) for i in listed] == [(first["id"], False)]
    second = upload(client, project, project.hero_id)[0]
    assert second["style_key"].startswith("custom:")
    assert second["is_main"] is True  # the first picture in the new style leads it


def test_a_card_keeps_several_main_pictures_with_views(client, project):
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    first, second = upload(client, project, project.hero_id, count=2)
    assert (first["is_main"], second["is_main"]) == (True, False)
    changed = client.patch(
        f"/api/images/{second['id']}", json={"is_main": True, "angle": "face_profile"}
    ).json()
    assert (changed["is_main"], changed["angle"]) == (True, "face_profile")
    listed = client.get(
        f"/api/projects/{project.id}/images", params={"entity_id": project.hero_id}
    ).json()
    assert {i["id"]: i["is_main"] for i in listed} == {first["id"]: True, second["id"]: True}

    bad = client.patch(f"/api/images/{first['id']}", json={"angle": "upside_down"})
    assert (bad.status_code, bad.json()["detail"]) == (422, "bad_angle")
    unmarked = client.patch(f"/api/images/{first['id']}", json={"is_main": False}).json()
    assert unmarked["is_main"] is False


def test_project_level_references_and_file_serving(client, project):
    general = upload(client, project)[0]
    assert general["entity_id"] is None
    assert client.get(f"/api/projects/{project.id}/images").json()[0]["id"] == general["id"]
    served = client.get(general["url"])
    assert (served.status_code, served.headers["content-type"], served.content) == (
        200,
        "image/png",
        PNG,
    )
    assert client.delete(f"/api/images/{general['id']}").status_code == 204
    assert client.get(general["url"]).status_code == 404


def test_upload_must_be_a_picture(client, project):
    response = client.post(
        f"/api/projects/{project.id}/images",
        files=[("files", ("notes.png", b"just text", "image/png"))],
    )
    assert (response.status_code, response.json()["detail"]) == (422, "not_an_image")


def test_card_made_by_hand_is_reused_by_name(client, project):
    created = client.post(
        f"/api/projects/{project.id}/entities", json={"kind": "character", "name": "Ростан"}
    ).json()
    again = client.post(
        f"/api/projects/{project.id}/entities", json={"kind": "character", "name": "ростан"}
    ).json()
    assert created["id"] == again["id"]
    assert upload(client, project, created["id"])[0]["is_main"] is True


def test_look_prompt_uses_the_state_of_its_chapters(session, project):
    class Recorder:
        def invoke(self, operation, messages):
            self.system, self.facts = messages[0].content, messages[1].content
            return " A red-haired woman in chain mail. "

    hero = session.get(Entity, project.hero_id)
    project.style_id = "dark_fantasy"
    model = Recorder()
    last = project.chapters[2].id
    chapters = chapters_between(project, last, "")
    assert [c.title for c in chapters] == ["Замок"]
    prompt = build_image_prompt(model, project, hero, chapters, "в кольчуге", has_reference=True)
    assert prompt == "A red-haired woman in chain mail."
    assert "рыжие волосы" in model.facts and "кольчуга" in model.facts
    assert "красный платок" not in model.facts  # that was two chapters earlier
    assert "must match the reference" in model.system and "dark fantasy" in model.system

    # The base picture: permanent traits only.
    build_image_prompt(model, project, hero, None, "", has_reference=False)
    assert "кольчуга" not in model.facts and "рыжие волосы" in model.facts

    # A main picture in a chosen view is framed for that view.
    build_image_prompt(model, project, hero, None, "", has_reference=True, angle="full_back")
    assert "seen from behind" in model.system and "must match the references" in model.system


def image_model(session, project, handler):
    connection = Connection(name="Router", base_url="https://router.test/v1")
    session.add(connection)
    session.flush()
    session.merge(AppSetting(key="image_connection_id", value=connection.id))
    session.merge(AppSetting(key="image_model", value="painter"))
    session.commit()
    return ImageModel(session, project.id, transport=httpx.MockTransport(handler))


def test_generation_through_chat_completions_with_a_reference(session, project, tmp_path):
    reference = tmp_path / "main.png"
    reference.write_bytes(PNG)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        data_url = "data:image/png;base64," + base64.b64encode(PNG).decode()
        message = {"role": "assistant", "content": "", "images": [{"image_url": {"url": data_url}}]}
        return httpx.Response(
            200, json={"choices": [{"message": message}], "usage": {"prompt_tokens": 7}}
        )

    result = image_model(session, project, handler).generate("a woman", [reference])
    assert (result.data, result.mime) == (PNG, "image/png")
    assert seen["path"] == "/v1/chat/completions"
    content = seen["body"]["messages"][0]["content"]
    assert [part["type"] for part in content] == ["text", "image_url"]
    assert seen["body"]["modalities"] == ["image", "text"]


def test_generation_falls_back_to_the_images_endpoint(session, project):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(404, json={"error": "no such route"})
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})

    assert image_model(session, project, handler).generate("a castle").data == PNG


def test_generation_passes_the_chosen_size_to_both_endpoints(session, project):
    bodies = {}

    def handler(request: httpx.Request) -> httpx.Response:
        bodies[request.url.path.rsplit("/", 1)[-1]] = json.loads(request.content)
        if request.url.path.endswith("/completions"):
            return httpx.Response(404, json={"error": "no such route"})
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})

    image_model(session, project, handler).generate("a castle", size="16:9")
    assert bodies["completions"]["image_config"] == {"aspect_ratio": "16:9"}
    assert bodies["generations"]["size"] == "1792x1024"
    with pytest.raises(ValueError):
        image_model(session, project, handler).generate("a castle", size="7:3")


def test_generation_is_square_unless_a_size_is_chosen(session, project):
    """Owner's notes 26.11: the default shape everywhere is 1:1."""
    bodies = {}

    def handler(request: httpx.Request) -> httpx.Response:
        bodies[request.url.path.rsplit("/", 1)[-1]] = json.loads(request.content)
        if request.url.path.endswith("/completions"):
            return httpx.Response(404, json={"error": "no such route"})
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})

    image_model(session, project, handler).generate("a castle")
    assert bodies["completions"]["image_config"] == {"aspect_ratio": "1:1"}
    assert bodies["generations"]["size"] == "1024x1024"


def test_generation_reports_a_provider_error(session, project, tmp_path):
    reference = tmp_path / "main.png"
    reference.write_bytes(PNG)
    model = image_model(session, project, lambda request: httpx.Response(402, text="no credits"))
    with pytest.raises(ImageGenerationFailed, match="402"):
        model.generate("a woman", [reference])


def test_generate_endpoint_needs_style_and_model(client, session, project):
    session.query(AppSetting).filter(AppSetting.key.like("image_%")).delete()
    session.commit()
    url = f"/api/entities/{project.hero_id}/images/generate"
    assert client.post(url, json={"prompt": "x"}).json()["detail"] == "style_not_chosen"
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    assert client.post(url, json={"prompt": "x"}).json()["detail"] == "image_model_not_configured"


def test_pictures_uploaded_before_a_style_adopt_the_first_one(client, project):
    early = upload(client, project, project.hero_id)[0]
    assert (early["style_key"], early["is_main"]) == ("", True)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "cinematic"})
    listed = client.get(
        f"/api/projects/{project.id}/images", params={"entity_id": project.hero_id}
    ).json()
    assert [(i["style_key"], i["current_style"], i["is_main"]) for i in listed] == [
        ("cinematic", True, True)
    ]


def test_a_base_set_shares_one_prompt_and_adds_each_view(client, session, project, monkeypatch):
    class Recorder:
        def invoke(self, operation, messages):
            self.system = messages[0].content
            return "A red-haired woman."

    hero = session.get(Entity, project.hero_id)
    model = Recorder()
    build_image_prompt(model, project, hero, None, "", has_reference=False, view_free=True)
    assert "appearance only" in model.system and "Head-and-shoulders" not in model.system

    drawn = []

    class Painter:
        def __init__(self, session, project_id, model_name=""):
            pass

        def generate(self, prompt, references, size=""):
            drawn.append((prompt, len(references)))
            return type("Result", (), {"data": PNG, "mime": "image/png"})()

    monkeypatch.setattr("app.api.images.ImageModel", Painter)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    url = f"/api/entities/{project.hero_id}/images/generate"
    made_ids = []
    for angle in ("face_front", "face_three_quarter"):
        made = client.post(
            url, json={"prompt": "A red-haired woman.", "angle": angle, "add_view": True}
        )
        assert made.status_code == 200, made.text
        assert (made.json()["is_main"], made.json()["angle"]) == (True, angle)
        made_ids.append(made.json()["id"])
    # Each picture remembers what it was drawn from, to be shown with its prompt.
    assert made.json()["reference_ids"] == made_ids[:1]
    # Each picture gets its own view in front; the second one is drawn from the first.
    assert drawn[0][0].startswith("Head-and-shoulders portrait, face turned straight")
    assert drawn[1][0].startswith("Head-and-shoulders portrait, face turned three-quarters")
    assert drawn[0][0].endswith("A red-haired woman.")
    assert [references for _, references in drawn] == [0, 1]


def test_card_list_carries_a_blurb_the_first_chapter_and_a_picture(client, project):
    brief = lambda: client.get(f"/api/projects/{project.id}/entities?kind=character").json()[0]
    assert (brief()["first_chapter"], brief()["cover"]) == ("Мельница", "")
    client.put(
        f"/api/entities/{project.hero_id}/description", json={"text": "Дочь мельника. " * 30}
    )
    image = upload(client, project, project.hero_id)[0]
    shown = brief()
    assert shown["cover"] == image["url"]
    assert shown["blurb"].startswith("Дочь мельника.") and shown["blurb"].endswith("…")
    assert len(shown["blurb"]) <= 161


def test_pictures_are_drawn_from_the_appearance_and_the_users_own_wins(client, session, project):
    class Recorder:
        def invoke(self, operation, messages):
            self.facts = messages[1].content
            return "prompt"

    hero = session.get(Entity, project.hero_id)
    hero.appearance = "Худая девушка лет двадцати, рыжая коса, серый плащ."
    session.commit()
    model = Recorder()
    build_image_prompt(model, project, hero, None, "", has_reference=False)
    assert "Appearance: Худая девушка лет двадцати" in model.facts

    saved = client.put(f"/api/entities/{hero.id}/appearance", json={"text": "Высокая, в кольчуге."})
    assert saved.json()["appearance_own"] == "Высокая, в кольчуге."
    session.refresh(hero)
    build_image_prompt(model, project, hero, None, "", has_reference=False)
    assert "Appearance: Высокая, в кольчуге." in model.facts and "Худая" not in model.facts


def test_deleting_a_card_keeps_its_pictures(client, session, project):
    image = upload(client, project, project.hero_id)[0]
    assert client.delete(f"/api/entities/{project.hero_id}").status_code == 204
    assert client.get(f"/api/entities/{project.hero_id}").status_code == 404
    left = client.get(f"/api/projects/{project.id}/images").json()
    assert [(i["id"], i["entity_id"]) for i in left] == [(image["id"], None)]


def test_the_users_samples_go_to_the_image_model_first(client, project, monkeypatch):
    drawn = []

    class Painter:
        def __init__(self, session, project_id, model_name=""):
            pass

        def generate(self, prompt, references, size=""):
            drawn.append([path.name for path in references])
            return type("Result", (), {"data": PNG, "mime": "image/png"})()

    monkeypatch.setattr("app.api.images.ImageModel", Painter)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    base = upload(client, project, project.hero_id)[0]  # the first upload is a main picture
    sample = upload(client, project, project.hero_id)[0]
    client.patch(f"/api/images/{sample['id']}", json={"is_main": False})
    url = f"/api/entities/{project.hero_id}/images/generate"
    made = client.post(
        url, json={"prompt": "x", "angle": "face_front", "reference_ids": [sample["id"]]}
    )
    assert made.status_code == 200, made.text
    names = drawn[0]
    assert len(names) == 2 and names[0].startswith(sample["id"]) and names[1].startswith(base["id"])
    assert client.post(url, json={"prompt": "x", "reference_ids": ["nope"]}).status_code == 404


def test_a_picture_put_in_as_it_is_is_checked_against_the_style(client, project, monkeypatch):
    url = f"/api/projects/{project.id}/style-check"
    files = {"file": ("x.png", PNG, "image/png")}
    assert client.post(url, files=files).json()["matches"] is True  # no style yet
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    seen = {}

    def judge(model, style, data, mime):
        seen["style"], seen["mime"] = style, mime
        return StyleVerdict(matches=False, reason="Фото, а не аниме.")

    class Model:
        def __init__(self, session, project_id, task=None):
            pass

    monkeypatch.setattr("app.api.images.check_style", judge)
    monkeypatch.setattr("app.api.images.TextModel", Model)
    verdict = client.post(url, files=files).json()
    assert verdict == {"matches": False, "reason": "Фото, а не аниме."}
    assert seen["mime"] == "image/png" and seen["style"]


def test_references_go_into_empty_slots_only_when_clean_and_in_style():
    verdict = SortVerdict(
        pictures=[
            PictureVerdict(n=1, view="face_front", clean=True, style_ok=True),
            PictureVerdict(n=2, view="face_front", clean=True, style_ok=True),  # view taken by 1
            PictureVerdict(n=3, view="full_front", clean=True, style_ok=False),  # photo: redrawn
            PictureVerdict(n=4, view="face_profile", clean=False, style_ok=True),  # busy picture
            PictureVerdict(n=5, view="full_back", clean=True, style_ok=True),  # slot filled
            PictureVerdict(n=6, view="sideways", clean=True, style_ok=True),  # unknown view
        ]
    )
    result = decide(verdict, 6, taken={"full_back"})
    assert result.same_person
    assert [(p.index, p.angle) for p in result.placed] == [(0, "face_front")]
    assert result.views[5] == "" and result.views[2] == "full_front"


def test_references_of_different_people_are_refused():
    named = decide(SortVerdict(same_person=False, others=[2, 9], reason="№2 — другой"), 3, set())
    assert (named.same_person, named.others, named.placed) == (False, [1], [])
    unnamed = decide(SortVerdict(same_person=False), 2, set())
    assert unnamed.others == [0, 1]


def test_the_references_are_looked_at_together(client, project, monkeypatch):
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    seen = {}

    def look(model, style, pictures, character):
        seen["count"], seen["character"] = len(pictures), character
        return SortVerdict(
            pictures=[PictureVerdict(n=1, view="face_front", clean=True, style_ok=True)]
        )

    class Model:
        def __init__(self, session, project_id, task=None):
            pass

    monkeypatch.setattr("app.api.images.ask_model", look)
    monkeypatch.setattr("app.api.images.TextModel", Model)
    url = f"/api/entities/{project.hero_id}/references/sort"
    files = [("files", (f"r{n}.png", PNG, "image/png")) for n in range(2)]
    result = client.post(url, files=files)
    assert result.status_code == 200, result.text
    assert result.json()["placed"] == [{"index": 0, "angle": "face_front"}]
    assert seen == {"count": 2, "character": "Лана"}
    too_many = [("files", (f"r{n}.png", PNG, "image/png")) for n in range(7)]
    assert client.post(url, files=too_many).status_code == 422


def test_the_image_prompt_is_told_the_age(session, project):
    class Recorder:
        def invoke(self, operation, messages):
            self.system, self.facts = messages[0].content, messages[1].content
            return "x"

    hero = session.get(Entity, project.hero_id)
    hero.summary = "Мальчик четырнадцати лет, сын мельника."
    model = Recorder()
    build_image_prompt(model, project, hero, None, "", has_reference=False)
    assert "Who it is: Мальчик четырнадцати лет" in model.facts
    assert "never with a beard" in model.system


def test_the_prompt_is_translated_and_changed_by_a_remark():
    class Recorder:
        def invoke(self, operation, messages):
            self.operation = operation
            self.system, self.text = messages[0].content, messages[1].content
            return "  done \n"

    model = Recorder()
    assert translate_prompt(model, "a red cloak", "ru") == "done"
    assert (model.operation, model.text) == ("translate_prompt", "a red cloak")
    assert "into Russian" in model.system
    assert refine_image_prompt(model, "a red cloak", "сделай плащ синим") == "done"
    assert model.operation == "refine_image_prompt"
    assert "a red cloak" in model.text and "сделай плащ синим" in model.text
    assert "in English" in model.system


def test_an_unknown_language_is_refused(client, project):
    url = f"/api/entities/{project.hero_id}/image-prompt/translate"
    assert client.post(url, json={"text": "x", "language": "de"}).status_code == 422
    # A known language without a text model: the usual "choose a model" answer.
    assert client.post(url, json={"text": "x", "language": "ru"}).status_code == 409


def test_any_prompt_of_the_project_is_translated_on_a_press(client, project, monkeypatch):
    """Item 75: the language switch of a scene's or a picture's prompt asks this; nothing
    calls the model before the press."""
    seen = []

    class Model:
        def __init__(self, session, project_id, task):
            seen.append((project_id, task))

        def invoke(self, operation, messages):
            seen.append((operation, messages[1].content))
            return " Мельница на рассвете "

    monkeypatch.setattr("app.api.images.TextModel", Model)
    url = f"/api/projects/{project.id}/prompt/translate"
    answer = client.post(url, json={"text": "A mill at dawn", "language": "ru"})
    assert answer.json() == {"text": "Мельница на рассвете"}
    assert seen == [(project.id, "prompts"), ("translate_prompt", "A mill at dawn")]
    assert client.post(url, json={"text": "x", "language": "de"}).status_code == 422
    missing = "/api/projects/nope/prompt/translate"
    assert client.post(missing, json={"text": "x", "language": "ru"}).status_code == 404


# ---------- a card carried to another project ----------


def _exported(client, entity_id):
    import io
    import zipfile

    response = client.get(f"/api/entities/{entity_id}/export")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    return response.content, zipfile.ZipFile(io.BytesIO(response.content))


def test_card_export_holds_texts_facts_and_pictures(client, session, project):
    hero = session.get(Entity, project.hero_id)
    hero.aliases = ["Ланка"]
    hero.description = "Дочь кузнеца."
    hero.summary = "Рыжая девушка с мельницы."
    hero.appearance_own = "Рыжая, веснушки."
    session.commit()
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    upload(client, project, project.hero_id)

    _, archive = _exported(client, project.hero_id)
    card = json.loads(archive.read("card.json"))
    assert card["format"] == "lorebook-card"
    assert (card["kind"], card["name"], card["aliases"]) == ("character", "Лана", ["Ланка"])
    assert (card["description"], card["summary"], card["appearance_own"]) == (
        "Дочь кузнеца.",
        "Рыжая девушка с мельницы.",
        "Рыжая, веснушки.",
    )
    assert {(f["category"], f["text"], f["chapter"]) for f in card["facts"]} == {
        ("permanent", "рыжие волосы", "Мельница"),
        ("state", "красный платок", "Мельница"),
        ("state", "кольчуга", "Замок"),
    }
    [picture] = card["images"]
    assert (picture["is_main"], picture["style_key"]) == (True, "anime")
    assert archive.read(picture["file"]) == PNG


def test_card_file_makes_a_full_card_in_another_project(client, session, project):
    hero = session.get(Entity, project.hero_id)
    hero.aliases = ["Ланка"]
    hero.summary = "Рыжая девушка с мельницы."
    hero.appearance_own = "Рыжая, веснушки."
    session.commit()
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    upload(client, project, project.hero_id)
    data, _ = _exported(client, project.hero_id)

    sequel = Project(title="Продолжение", mode="writer")
    session.add(sequel)
    session.commit()
    client.put(f"/api/projects/{sequel.id}/style", json={"style_id": "anime"})
    response = client.post(
        f"/api/projects/{sequel.id}/entities/import",
        files={"file": ("Лана.zip", data, "application/zip")},
        data={"kind": "character"},
    )
    assert response.status_code == 200, response.text
    card = client.get(f"/api/entities/{response.json()['id']}").json()
    assert (card["name"], card["aliases"]) == ("Лана", ["Ланка"])
    # Facts belong to the old book's chapters; the description keeps them as text, so a
    # search in the new book (which rewrites the summary) cannot lose them.
    assert card["description"].startswith("Рыжая девушка с мельницы.")
    assert "рыжие волосы" in card["description"]
    assert card["appearance_own"] == "Рыжая, веснушки."
    [picture] = client.get(
        f"/api/projects/{sequel.id}/images", params={"entity_id": card["id"]}
    ).json()
    assert (picture["is_main"], picture["current_style"]) == (True, True)
    assert client.get(picture["url"]).content == PNG


def test_card_file_into_a_namesake_joins_it(client, session, project):
    data, _ = _exported(client, project.hero_id)
    existing = client.post(
        f"/api/projects/{project.id}/entities", json={"kind": "location", "name": "лана"}
    ).json()
    response = client.post(
        f"/api/projects/{project.id}/entities/import",
        files={"file": ("x.zip", data, "application/zip")},
        data={"kind": "location"},
    )
    assert response.json()["id"] == existing["id"]


def test_card_file_must_be_a_card(client, project):
    response = client.post(
        f"/api/projects/{project.id}/entities/import",
        files={"file": ("x.zip", b"not a zip", "application/zip")},
        data={"kind": "character"},
    )
    assert (response.status_code, response.json()["detail"]) == (422, "not_a_card_file")


def test_a_place_is_drawn_with_the_users_note_and_no_face_talk(session, project):
    class Recorder:
        def invoke(self, operation, messages):
            self.system, self.facts = messages[0].content, messages[1].content
            return "prompt"

    mill = Entity(project_id=project.id, kind="location", name="Мельница", aliases=[])
    session.add(mill)
    session.commit()
    model = Recorder()
    build_image_prompt(model, project, mill, None, "", has_reference=True, note="вид сверху")
    assert "The user asks for: вид сверху" in model.facts
    assert "face" not in model.system


def test_a_character_prompt_keeps_only_what_is_seen(session, project):
    class Recorder:
        def invoke(self, operation, messages):
            self.system = messages[0].content
            return "prompt"

    hero = session.get(Entity, project.hero_id)
    model = Recorder()
    build_image_prompt(model, project, hero, None, "", has_reference=False, view_free=True)
    # Owner's notes 25.11: the voice and a limp went into the face picture's prompt.
    assert "Leave out the voice, the way of walking" in model.system


def test_each_outward_look_is_its_own_set_drawn_from_the_first(
    client, session, project, monkeypatch
):
    # Owner's notes 25.11: a heroine in a kerchief and with loose hair are two sets; the prompt
    # of one look sees only its own description, and a new look starts from an approved face.
    looks = [
        {"key": "kerchief", "label": "в платке", "description": "красный платок", "shape": "human"},
        {
            "key": "loose",
            "label": "без платка",
            "description": "волосы на плечах",
            "shape": "human",
        },
        {"key": "seed", "label": "Зарянка", "description": "зёрнышко", "shape": "object"},
    ]
    saved = client.put(f"/api/entities/{project.hero_id}/variants", json=looks)
    assert [v["key"] for v in saved.json()] == ["kerchief", "loose", "seed"]

    class Recorder:
        def invoke(self, operation, messages):
            self.facts = messages[1].content
            return "prompt"

    hero = session.get(Entity, project.hero_id)
    session.refresh(hero)
    model = Recorder()
    build_image_prompt(model, project, hero, None, "", False, view_free=True, variant=looks[1])
    assert "волосы на плечах" in model.facts
    assert "платок" not in model.facts and "рыжие волосы" not in model.facts

    drawn = []

    class Painter:
        def __init__(self, session, project_id, model_name=""):
            pass

        def generate(self, prompt, references, size=""):
            drawn.append(len(references))
            return type("Result", (), {"data": PNG, "mime": "image/png"})()

    monkeypatch.setattr("app.api.images.ImageModel", Painter)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    url = f"/api/entities/{project.hero_id}/images/generate"
    draw = lambda variant: client.post(
        url, json={"prompt": "p", "angle": "face_front", "add_view": True, "variant": variant}
    ).json()
    first = draw("kerchief")
    second = draw("loose")
    seed = draw("seed")
    assert (first["variant"], second["variant"]) == ("kerchief", "loose")
    # The second look is drawn from the first one's face; the seed from nothing human.
    assert second["reference_ids"] == [first["id"]] and seed["reference_ids"] == []
    assert drawn == [0, 1, 0]
    missing = client.post(url, json={"prompt": "p", "variant": "nope"})
    assert missing.status_code == 404

    # Owner's notes 26.11 (2): an animal or a bird is drawn whole, in its own few views, and
    # never from a human face.
    wolf = {"key": "wolf", "label": "ваўчаня", "description": "шэрае", "shape": "creature"}
    saved = client.put(f"/api/entities/{project.hero_id}/variants", json=[*looks, wolf]).json()
    assert saved[-1]["shape"] == "creature"
    cub = client.post(
        url,
        json={"prompt": "p", "angle": "full_three_quarter", "add_view": True, "variant": "wolf"},
    ).json()
    assert (cub["angle"], cub["reference_ids"]) == ("full_three_quarter", [])


def _painter(monkeypatch, drawn):
    class Painter:
        def __init__(self, session, project_id, model_name=""):
            pass

        def generate(self, prompt, references, size=""):
            drawn.append((prompt, [p.name for p in references], size))
            return type("Result", (), {"data": PNG + b"new", "mime": "image/png"})()

    monkeypatch.setattr("app.api.images.ImageModel", Painter)


def test_redo_with_an_edited_prompt_draws_anew_from_the_first_references(
    client, project, monkeypatch
):
    """Owner's notes 26.11, p. 8: a changed prompt draws the picture again from scratch with
    the references of its first drawing; the picture keeps its place and id."""
    drawn = []
    _painter(monkeypatch, drawn)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    face = upload(client, project, project.hero_id)[0]
    url = f"/api/entities/{project.hero_id}/images/generate"
    body = {"prompt": "A woman.", "angle": "full_front", "reference_ids": [face["id"]]}
    made = client.post(url, json=body).json()

    redone = client.post(f"/api/images/{made['id']}/redo", json={"prompt": "A tall woman."})
    assert redone.status_code == 200, redone.text
    out = redone.json()
    assert (out["id"], out["angle"], out["is_main"]) == (made["id"], "full_front", True)
    assert out["prompt"] == "A tall woman."
    assert out["reference_ids"] == [face["id"]]
    assert out["url"] != made["url"]  # the browser must not show the old file from its cache
    assert drawn[-1][0] == "A tall woman."
    assert drawn[-1][1] == [face["url"].split("/")[-2] + ".png"]
    assert client.get(out["url"]).status_code == 200


def test_redo_by_prompt_may_take_other_references(client, project, monkeypatch):
    """Owner's notes 27.11, item 22: a view changed without its own picture attached is drawn
    from the card's other references; the picture itself and unknown ids are left out."""
    drawn = []
    _painter(monkeypatch, drawn)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    face, side = upload(client, project, project.hero_id, count=2)
    url = f"/api/entities/{project.hero_id}/images/generate"
    made = client.post(url, json={"prompt": "A woman.", "reference_ids": [face["id"]]}).json()

    redone = client.post(
        f"/api/images/{made['id']}/redo",
        json={"prompt": "A tall woman.", "reference_ids": [side["id"], made["id"], "nope"]},
    )
    assert redone.status_code == 200, redone.text
    assert drawn[-1][1] == [side["url"].split("/")[-2] + ".png"]
    assert redone.json()["reference_ids"] == [side["id"]]


def test_redo_with_a_remark_improves_the_picture_itself(client, project, monkeypatch):
    """A remark draws from the picture as it is; the old prompt and references do not count."""
    drawn = []
    _painter(monkeypatch, drawn)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    face = upload(client, project, project.hero_id)[0]
    url = f"/api/entities/{project.hero_id}/images/generate"
    made = client.post(url, json={"prompt": "A woman.", "reference_ids": [face["id"]]}).json()

    redone = client.post(f"/api/images/{made['id']}/redo", json={"remark": "добавь шрам"})
    assert redone.status_code == 200, redone.text
    prompt, references, _ = drawn[-1]
    assert "добавь шрам" in prompt and "A woman." not in prompt
    assert references == [made["id"] + ".png"]
    # The prompt and references of the first drawing stay for a later redo by prompt.
    assert (redone.json()["prompt"], redone.json()["reference_ids"]) == (
        made["prompt"],
        [face["id"]],
    )


def test_redo_of_an_uploaded_picture_and_its_rules(client, project, monkeypatch):
    """Owner's notes 26.11, p. 9: a picture put in from a file has no prompt; one written by
    hand draws it anew, a remark improves it. Exactly one of the two is sent."""
    drawn = []
    _painter(monkeypatch, drawn)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    picture = upload(client, project, project.hero_id)[0]
    redo = f"/api/images/{picture['id']}/redo"
    assert client.post(redo, json={}).status_code == 422
    both = client.post(redo, json={"prompt": "x", "remark": "y"})
    assert (both.status_code, both.json()["detail"]) == (422, "redo_prompt_or_remark")

    out = client.post(redo, json={"prompt": "A woman in a red scarf."}).json()
    assert drawn[-1][1] == [] and out["origin"] == "generated"
    # Подсказка в читалке должна получить новую версию обложки.
    cards = client.get(f"/api/projects/{project.id}/entities?kind=character").json()
    assert cards[0]["cover"] == out["url"] != picture["url"]
    client.post(redo, json={"remark": "brighter"})
    assert len(drawn[-1][1]) == 1  # the picture itself, as drawn a moment ago


def test_looks_are_searched_with_who_it_is_and_only_once(client, session, project, monkeypatch):
    # Owner's notes 26.11: the shapes of a shapeshifter are told among the facts about who she is,
    # and the first drawing must offer the looks itself; it asks the model only once.
    first = project.chapters[0]
    hero = session.get(Entity, project.hero_id)
    hero.facts.append(
        EntityFact(chapter_id=first.id, chapter_hash="", category="profile", text="бывает котиком")
    )
    session.commit()
    seen = []

    class Model:
        def __init__(self, session, project_id, task=None):
            pass

        def invoke_json(self, operation, messages, schema):
            seen.append(messages[1].content)
            return schema(variants=[{"label": "девочка"}, {"label": "котик"}])

    monkeypatch.setattr("app.api.images.TextModel", Model)
    url = f"/api/entities/{project.hero_id}/variants"
    assert client.get(url).json() == {"variants": [], "checked": False}
    found = client.post(f"{url}/find").json()
    assert [v["label"] for v in found] == ["девочка", "котик"]
    assert "бывает котиком" in seen[0]
    assert client.get(url).json()["checked"] is True


def test_a_place_gets_views_of_its_own_drawn_with_their_framing(
    client, session, project, monkeypatch
):
    # Owner's notes 26.11: a castle from above, from the front...; the model proposes, the
    # user keeps some, each one is drawn with its camera line in front of the prompt.
    castle = Entity(project_id=project.id, kind="location", name="Замок", aliases=[])
    session.add(castle)
    session.commit()

    class Model:
        def __init__(self, session, project_id, task=None):
            pass

        def invoke_json(self, operation, messages, schema):
            return schema(
                views=[
                    {"label": "Вид сверху", "framing": "Aerial view from high above."},
                    {"label": "Спереди", "framing": "Seen from the front, at eye level."},
                ]
            )

    monkeypatch.setattr("app.api.images.TextModel", Model)
    url = f"/api/entities/{castle.id}/views"
    found = client.post(f"{url}/find").json()
    assert [v["label"] for v in found] == ["Вид сверху", "Спереди"]
    assert client.get(url).json() == []  # nothing kept until the user saves
    assert client.put(url, json=found).json() == found
    assert client.post(f"/api/entities/{project.hero_id}/views/find").status_code == 422
    twice = [found[0], found[0]]
    assert client.put(url, json=twice).status_code == 422
    shadow = [{**found[0], "key": "face_front"}]
    assert client.put(url, json=shadow).status_code == 422

    drawn = []
    _painter(monkeypatch, drawn)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    gen = f"/api/entities/{castle.id}/images/generate"
    top = client.post(gen, json={"prompt": "a castle", "angle": found[0]["key"], "add_view": True})
    assert top.status_code == 200, top.text
    assert top.json()["angle"] == found[0]["key"]
    assert drawn[0][0] == "Aerial view from high above. a castle"
    # The next view is drawn from the first picture.
    front = client.post(
        gen, json={"prompt": "a castle", "angle": found[1]["key"], "add_view": True}
    )
    assert front.json()["reference_ids"] == [top.json()["id"]]
    assert client.post(gen, json={"prompt": "p", "angle": "face_front"}).status_code == 422

    # A dropped view leaves its picture as a plain base picture.
    client.put(url, json=found[1:])
    listed = client.get(f"/api/projects/{project.id}/images?entity_id={castle.id}").json()
    pictures = {i["id"]: i for i in listed}
    assert pictures[top.json()["id"]]["angle"] == ""


def test_a_place_prompt_is_built_around_the_chosen_view(client, session, project, monkeypatch):
    # Owner's notes 28.11, item 60: a room of a large place was asked for, the first prompt
    # described the whole place. The chosen view is the main condition of the prompt.
    castle = Entity(project_id=project.id, kind="location", name="Замок", aliases=[])
    castle.views = [
        {"key": "hall", "label": "Зал", "framing": "Inside the great hall, at eye level."}
    ]
    session.add(castle)
    session.commit()
    seen = []

    class Model:
        def __init__(self, session, project_id, task=None):
            pass

        def invoke(self, operation, messages):
            seen.append(messages[0].content)
            return "prompt"

    monkeypatch.setattr("app.api.images.TextModel", Model)
    url = f"/api/entities/{castle.id}/image-prompt"
    answer = client.post(url, json={"angle": "hall"})
    assert answer.status_code == 200, answer.text
    assert "Inside the great hall, at eye level." in seen[0]
    assert "main condition" in seen[0]
    assert "Do not mention the view" not in seen[0]
    # The first picture of a place has no view of its own yet: the way to see it, given as
    # the note, is the main condition too.
    client.post(url, json={"note": "The place seen from inside, at eye level."})
    assert "main condition" in seen[1]
    assert "The place seen from inside, at eye level." in seen[1]


def test_the_pictures_a_drawing_leans_on_are_shown_and_can_be_left_out(
    client, project, monkeypatch
):
    # Owner's notes 28.11 (58): the card's own pictures still go in by themselves, but the
    # dialogue shows them and a removed one is not sent.
    drawn = []

    class Painter:
        def __init__(self, session, project_id, model_name=""):
            pass

        def generate(self, prompt, references, size=""):
            drawn.append(len(references))
            return type("Result", (), {"data": PNG, "mime": "image/png"})()

    monkeypatch.setattr("app.api.images.ImageModel", Painter)
    client.put(f"/api/projects/{project.id}/style", json={"style_id": "anime"})
    face = upload(client, project, project.hero_id)[0]
    sample = upload(client, project)[0]
    url = f"/api/entities/{project.hero_id}/drawing-references"
    body = {"angle": "face_profile", "reference_ids": [sample["id"]]}
    shown = client.post(url, json=body)
    assert shown.status_code == 200, shown.text
    assert [i["id"] for i in shown.json()] == [sample["id"], face["id"]]
    left_out = {**body, "skip_ids": [face["id"]]}
    assert [i["id"] for i in client.post(url, json=left_out).json()] == [sample["id"]]

    generate = f"/api/entities/{project.hero_id}/images/generate"
    made = client.post(generate, json={**left_out, "prompt": "x"}).json()
    assert drawn == [1] and made["reference_ids"] == [sample["id"]]


def test_a_dialogue_may_draw_with_another_model_of_the_connection(session, project):
    """Owner's notes 30.11, item 114: the model chosen in a drawing dialogue is used for that
    drawing only; without a choice it is the one from Settings."""
    default = image_model(session, project, lambda request: httpx.Response(500))
    assert default.model_name == "painter"
    other = ImageModel(session, project.id, model_name="other/painter")
    assert other.model_name == "other/painter"


def test_samples_of_ones_own_style_go_with_every_drawing(client, session, project):
    """Owner's notes 30.11, item 116: pictures attached to one's own style are style
    references of every drawing while that style is chosen."""
    client.put(
        f"/api/projects/{project.id}/style", json={"style_id": "custom", "style_text": "ink"}
    )
    files = [("files", ("s.png", PNG, "image/png"))]
    sample = client.post(f"/api/projects/{project.id}/images", files=files).json()[0]
    url = f"/api/projects/{project.id}/style-samples"
    assert client.put(url, json={"image_ids": ["nope"]}).status_code == 404
    saved = client.put(url, json={"image_ids": [sample["id"]]}).json()
    assert saved["image_ids"] == [sample["id"]]
    assert client.get(f"/api/projects/{project.id}").json()["style_sample_ids"] == [sample["id"]]
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        data_url = "data:image/png;base64," + base64.b64encode(PNG).decode()
        message = {"role": "assistant", "content": "", "images": [{"image_url": {"url": data_url}}]}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    session.expire_all()
    image_model(session, project, handler).generate("a castle")
    content = seen["body"]["messages"][0]["content"]
    assert [part["type"] for part in content] == ["text", "image_url"]


def test_the_cost_of_a_picture_comes_from_the_last_ones_drawn(client):
    """LOR-39: the average of the model's pictures in this book; none drawn - not known."""
    with Session(get_engine()) as session:
        project = Project(title="Расход", mode="reader")
        session.add(project)
        session.flush()
        for model, operation, tokens_in, tokens_out in (
            ("painter", "image", 100, 1000),
            ("painter", "image", 300, 2000),
            ("painter", "image", 0, 0),  # the provider did not tell
            ("other", "image", 9000, 9000),
            ("painter", "chat", 9000, 9000),
        ):
            event = UsageEvent(project_id=project.id, operation=operation, model=model)
            event.connection_name, event.input_tokens = "c", tokens_in
            event.output_tokens = tokens_out
            session.add(event)
        session.commit()
        url = f"/api/projects/{project.id}/images/estimate"
    known = client.get(url, params={"model": "painter"}).json()
    assert known == {"pictures": 2, "input_tokens": 200, "output_tokens": 1500}
    assert client.get(url, params={"model": "new"}).json()["pictures"] == 0


def test_card_metadata_size(client, project):
    from app.analysis.card_file import CARD_FORMAT, MAX_CARD_BYTES

    raw = json.dumps({"format": CARD_FORMAT, "name": "Дом", "kind": "location"}).encode()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("card.json", raw.ljust(MAX_CARD_BYTES + 1))
    response = client.post(
        f"/api/projects/{project.id}/entities/import",
        files={"file": ("x.zip", data.getvalue(), "application/zip")},
        data={"kind": "location"},
    )
    assert (response.status_code, response.json()["detail"]) == (422, "not_a_card_file")


def test_image_download_redirect(session, project, monkeypatch):
    from app.llm import registry

    url = "https://images.example/file"
    model = image_model(
        session,
        project,
        lambda request: httpx.Response(
            200, json={"choices": [{"message": {"images": [{"image_url": {"url": url}}]}}]}
        ),
    )

    def redirect(request):
        assert str(request.url) == url
        assert request.headers.get("authorization") is None
        return httpx.Response(
            302, headers={"location": "https://another.example/file"}, request=request
        )

    monkeypatch.setattr(registry, "pin_address", lambda request: None)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda self, request: redirect(request)
    )
    with pytest.raises(ImageGenerationFailed):
        model.generate("a house")
