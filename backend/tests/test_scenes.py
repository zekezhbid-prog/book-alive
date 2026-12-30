import io
import threading
import time
import zipfile

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_engine
from app.images.styles import style_key
from app.models import (
    Chapter,
    Entity,
    EntityFact,
    Episode,
    Image,
    Project,
    Scene,
    SceneSplit,
    new_id,
    text_hash,
)
from app.scenes import archive, episodes, references, service, splitting, texts, video
from tests.test_images import PNG

PARAGRAPHS = [
    "Ростан подошёл к мельнице на рассвете.",
    "Колесо скрипело, вода шумела под мостками.",
    "Внутри его ждала Лана в красном платке.",
    "Она молча протянула ему серебряный ключ.",
    "К вечеру они вышли на дорогу к замку.",
]
MILL = "\n\n".join(PARAGRAPHS)


class FakeModel:
    request_overhead = 0

    def __init__(self, scenes=None):
        self.scenes = scenes or []
        self.context = ""
        self.system = ""
        self.video = {
            "references": [2],
            "prompt": " The figure from reference 2 hands over a key. ",
        }

    def invoke_json(self, operation, messages, schema):
        if schema is service.EnrichAnswer:
            self.system, self.context = messages[0].content, messages[1].content
            return schema.model_validate(
                {
                    "text": "Лана ждёт у жернова. Мука пылит в луче света.",
                    "added": ["Мука пылит в луче света.", "Этого нет в тексте."],
                    "why": "Мельница в работе.",
                }
            )
        if schema is video.VideoAnswer:
            self.system, self.context = messages[0].content, messages[1].content
            return schema.model_validate(self.video)
        return schema.model_validate({"scenes": self.scenes})

    def invoke(self, operation, messages):
        self.system, self.context = messages[0].content, messages[1].content
        return " A woman hands over a silver key. "


def split(session, model, chapter):
    """Every proposal of a new split picked: the cards the old one-step split made."""
    proposals = splitting.propose_scenes(session, model, chapter).proposals
    return [splitting.scene_from_proposal(session, chapter, p) for p in proposals]


@pytest.fixture
def session(client):
    with Session(get_engine(), expire_on_commit=False) as db:
        yield db


@pytest.fixture
def book(session, tmp_path):
    project = Project(title="Тест", mode="reader", style_id="cinematic")
    early = Chapter(position=0, title="Пролог", text="Пролог.", content_hash=text_hash("Пролог."))
    mill = Chapter(position=1, title="Мельница", text=MILL, content_hash=text_hash(MILL))
    project.chapters += [early, mill]
    session.add(project)
    session.flush()
    lana = Entity(project_id=project.id, kind="character", name="Лана", aliases=[])
    rostan = Entity(project_id=project.id, kind="character", name="Ростан", aliases=["Дед"])
    place = Entity(project_id=project.id, kind="location", name="Мельница", aliases=[])
    lana.facts = [
        EntityFact(chapter_id=early.id, chapter_hash="", category="permanent", text="рыжие волосы"),
        EntityFact(chapter_id=early.id, chapter_hash="", category="state", text="серый плащ"),
        EntityFact(chapter_id=mill.id, chapter_hash="", category="state", text="красный платок"),
    ]
    rostan.facts = [
        EntityFact(chapter_id=early.id, chapter_hash="", category="state", text="посох"),
    ]
    session.add_all([lana, rostan, place])
    session.flush()

    def picture(entity, **fields):
        fields.setdefault("style_key", "cinematic")
        image = Image(
            project_id=project.id,
            entity_id=entity.id,
            origin="upload",
            path=f"{project.id}/images/{new_id()}.png",
            mime="image/png",
            **fields,
        )
        session.add(image)
        return image

    for image in (
        picture(lana, is_main=True),
        picture(lana, look_label="в платке", chapter_from_id=mill.id, chapter_to_id=mill.id),
        picture(lana, look_label="в плаще", chapter_from_id=early.id, chapter_to_id=early.id),
        picture(rostan, is_main=True, style_key="anime"),  # another style: not offered
    ):
        target = settings.files_dir / image.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(PNG)
    session.commit()
    project.mill, project.early = mill, early
    return project


def test_model_boundaries_are_forced_to_tile_the_chapter(session, book):
    # The model overlaps, leaves a gap and stops early; the result must still cover 0..4.
    model = FakeModel(
        [
            {"from": 0, "to": 2, "title": "У мельницы", "vivid": False, "characters": ["Ростан"]},
            {
                "from": 2,
                "to": 3,
                "title": "Ключ",
                "vivid": True,
                "characters": ["Лана"],
                "location": "Мельница",
            },
        ]
    )
    scenes = split(session, model, book.mill)
    assert [(s.paragraph_from, s.paragraph_to, s.vivid) for s in scenes] == [
        (0, 2, False),
        (3, 4, True),
    ]
    names = lambda scene: {session.get(Entity, i).name for i in scene.entity_ids}
    # "Лана" is in the first scene by the text itself, though the model did not list her.
    assert names(scenes[0]) == {"Ростан", "Лана", "Мельница"}
    assert names(scenes[1]) == {"Лана", "Мельница"}

    # A new split only proposes: the cards made before and the ones marked by hand stay.
    manual = splitting.mark_scene(session, book.mill, 3, 3, "")
    assert manual.title == "Она молча протянула ему серебряный ключ."
    splitting.propose_scenes(
        session, FakeModel([{"from": 0, "to": 4, "title": "Вся глава"}]), book.mill
    )
    kept = session.query(Scene).filter_by(chapter_id=book.mill.id).all()
    assert len(kept) == 3
    assert session.get(SceneSplit, book.mill.id).proposals[0]["title"] == "Вся глава"


def test_names_in_a_title_line_are_not_the_scene_cast(session, book):
    # Owner's notes 25.11: a name came into a scene from the book title at the chapter's top.
    text = "ЛАНА И МЕЛЬНИЦА\n\nРостан шёл по дороге один."
    chapter = Chapter(project_id=book.id, position=2, title="", text=text, content_hash="x")
    session.add(chapter)
    session.commit()
    model = FakeModel([{"from": 0, "to": 1, "title": "Дорога", "characters": ["Лана", "Ростан"]}])
    [scene] = split(session, model, chapter)
    assert {session.get(Entity, i).name for i in scene.entity_ids} == {"Ростан"}
    assert texts.is_heading("Пилигримы Цирона", "Пилигримы Цирона MAIN", "")
    assert not texts.is_heading("Цирон!", "Пилигримы Цирона MAIN", "")
    assert not texts.is_heading("Адбыўся цуд.", "Пилигримы Цирона MAIN", "")
    manual = splitting.mark_scene(session, chapter, 0, 1, "")
    assert {session.get(Entity, i).name for i in manual.entity_ids} == {"Ростан"}


def test_a_one_line_lead_in_is_not_a_scene_of_its_own(session, book):
    # Owner's notes 26.11: a tiny prologue came out as two cards about the same miracle.
    text = (
        "ПИЛИГРИМЫ ЦИРОНА\n\nАдбыўся цуд. Ніхто не бачыў.\n\n"
        "Ноччу на пустым скрыжаванні сярод цёмных сцежак з неба сарвалася зорка і "
        "ўпала на зямлю, і там, дзе была толькі цемра, заззяў цуд."
    )
    chapter = Chapter(project_id=book.id, position=2, title="", text=text, content_hash="y")
    session.add(chapter)
    session.commit()
    model = FakeModel(
        [
            {"from": 0, "to": 1, "title": "Цуд без сведкаў", "summary": "Уступ."},
            {"from": 2, "to": 2, "title": "Зорка на скрыжаванні", "summary": "Зорка падае."},
        ]
    )
    [scene] = split(session, model, chapter)
    assert (scene.paragraph_from, scene.paragraph_to) == (0, 2)
    assert scene.title == "Зорка на скрыжаванні"
    assert "Do not make a scene of a passage that only announces" in splitting.SPLIT_SYSTEM


def test_short_dialogue_lines_join_one_at_a_time_not_in_a_chain(session, book):
    # Review: a run of short lines must not melt into one scene; each lead-in joins once.
    long = "Ноччу на пустым скрыжаванні з неба сарвалася зорка і ўпала на зямлю ля млына."
    text = f"— Хто там?\n\n— Я.\n\n{long}\n\n— Ну?\n\n— Ды так.\n\n{long}\n\n— Бывай."
    chapter = Chapter(project_id=book.id, position=2, title="", text=text, content_hash="z")
    session.add(chapter)
    session.commit()
    model = FakeModel([{"from": i, "to": i, "title": f"S{i}"} for i in range(7)])
    scenes = split(session, model, chapter)
    assert [(s.paragraph_from, s.paragraph_to) for s in scenes] == [(0, 1), (2, 2), (3, 4), (5, 6)]


def test_enrich_suggests_and_marks_only_what_is_in_the_text(session, book):
    scene = splitting.mark_scene(session, book.mill, 2, 3, "Ключ")
    model = FakeModel()
    answer = service.enrich_scene(session, model, book, scene, book.mill)
    assert answer.added == ["Мука пылит в луче света."]
    # The paragraphs around the scene are given to the model; nothing is saved yet.
    assert "Колесо скрипело" in model.context and "К вечеру" in model.context
    assert session.get(Scene, scene.id).summary == ""
    assert "Author's wishes" not in model.context
    # Owner's notes 26.11: the author may say what to add; empty wishes change nothing.
    service.enrich_scene(session, model, book, scene, book.mill, "  больше про звуки  ")
    assert "Author's wishes: больше про звуки" in model.context
    assert "wishes" in model.system


def test_references_follow_the_chapter_and_the_current_style(session, book):
    scene = splitting.mark_scene(session, book.mill, 2, 3, "Ключ")
    refs = references.references(session, book, scene, book.mill)
    # Лана: main picture and the look for this chapter. Ростан's picture is in another style.
    assert [(r.number, r.entity.name, r.role, r.image.look_label) for r in refs] == [
        (1, "Лана", "main", ""),
        (2, "Лана", "look", "в платке"),
    ]


def test_video_prompt_gets_the_state_as_of_the_chapter(session, book):
    scene = splitting.mark_scene(session, book.mill, 0, 3, "Ключ")
    model = FakeModel()
    prompt, chosen = video.video_prompt(session, model, book, scene, "камера снизу")
    # Every base view and the look for this chapter are offered; the look of the prologue is not.
    assert "Character: Лана - reference 1 (base), reference 2 (look: в платке)" in model.context
    # The model took only the look: it becomes reference 1, in the prompt as well.
    assert prompt == "The figure from reference 1 hands over a key."
    look = session.query(Image).filter_by(project_id=book.id, look_label="в платке").one()
    assert chosen == [look.id]
    scene.reference_ids = chosen
    refs = references.references(session, book, scene, book.mill)
    assert [(r.number, r.role, r.image.look_label) for r in refs] == [(1, "look", "в платке")]
    assert "at this point: красный платок" in model.context
    assert "серый плащ" not in model.context  # an earlier chapter, replaced by this one
    # Ростан has no state facts in this chapter: the latest earlier ones are used.
    assert "Character: Ростан - no reference picture" in model.context
    assert "at this point: посох" in model.context
    assert "Author's note: камера снизу" in model.context
    assert "cinematic realism" in model.system


def test_video_prompt_names_every_picture_that_goes_with_it(session, book):
    """Owner's notes 05.12, item 151: the model chose no picture, yet the scene's pictures
    go with the video; the prompt must refer to each of them."""
    scene = splitting.mark_scene(session, book.mill, 0, 3, "Ключ")
    model = FakeModel()
    model.video = {"references": [], "prompt": "A woman hands over a key."}
    prompt, chosen = video.video_prompt(session, model, book, scene, "")
    attached = [r.image.id for r in references.references(session, book, scene, book.mill)]
    assert chosen == attached and chosen
    for n in range(1, len(chosen) + 1):
        assert f"reference {n}" in prompt
    assert prompt.startswith("A woman hands over a key.")
    assert "Лана" not in prompt  # no names: video models do not know the book


def test_a_breakdown_names_who_the_chapter_makes_clear(session, book):
    """Owner's notes 05.12, item 152: the scene may say only "she"; the model is told who is
    named in the chapter, and the people it puts on screen join the scene's cards."""
    scene = splitting.mark_scene(session, book.mill, 3, 3, "Ключ")
    assert scene.entity_ids == []  # "Она молча протянула ему серебряный ключ."
    model = BreakdownModel({"subscenes": [{**BREAKDOWN["subscenes"][1], "from": 3, "to": 3}]})
    splitting.break_down(session, model, book, scene, book.mill)
    assert "Лана" in model.context and "Ростан" in model.context
    lana = session.query(Entity).filter_by(project_id=book.id, name="Лана").one()
    assert lana.id in scene.entity_ids
    assert "common word" in model.system


def test_video_prompt_follows_the_scene_text_not_the_book(session, book):
    # Owner's notes 28.11, item 51: the prompt (and the first frame made from it) comes
    # from the scene's own text; the book's text stays only for the spoken lines.
    scene = splitting.mark_scene(session, book.mill, 0, 3, "Ключ")
    model = FakeModel()
    video.video_prompt(session, model, book, scene, "")
    assert model.context.startswith("Scene text:\n")  # no scene text yet: the book's text
    scene.summary = "Девушка у мельницы молча отдаёт ключ."
    video.video_prompt(session, model, book, scene, "")
    first, _, rest = model.context.partition("\n\n")
    assert first.startswith("Scene text (film this") and scene.summary in first
    assert rest.startswith("The book's text of the scene")


def test_a_change_in_the_dialogue_may_take_a_picture_in_or_leave_one_out(session, book):
    # Owner's notes 27.11, scene dialogue: "we need ..." / "no reference for ..." in words.
    scene = splitting.mark_scene(session, book.mill, 0, 3, "Ключ")
    model = FakeModel()
    scene.prompt, scene.reference_ids = video.video_prompt(session, model, book, scene, "")
    look = session.query(Image).filter_by(project_id=book.id, look_label="в платке").one()
    assert (scene.prompt, scene.reference_ids) == (
        "The figure from reference 1 hands over a key.",
        [look.id],
    )
    # The model sees the pool's numbers: the look is 2 there, the base view 1.
    model.video = {"references": [1], "prompt": "The figure from reference 1 smiles."}
    prompt, chosen = video.refine_prompt(session, model, book, scene, "возьми общий вид Ланы")
    assert "Pictures the prompt uses now: 2" in model.context
    assert "Prompt:\nThe figure from reference 2 hands over a key." in model.context
    assert "Change wanted:\nвозьми общий вид Ланы" in model.context
    base = next(r for r in references.candidates(session, book, scene, book.mill) if r.number == 1)
    assert (prompt, chosen) == ("The figure from reference 1 smiles.", [base.image.id])
    assert "drop one" in model.system


def test_the_scene_dialogue_keeps_its_lines(client, session, book):
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    picture = session.query(Image).filter_by(project_id=book.id).first()
    lines = [
        {"role": "user", "text": "  Собрать промпт  "},
        {"role": "assistant", "kind": "prompt", "prompt": "A key."},
        {"role": "assistant", "kind": "frame", "image_id": picture.id},
        {"role": "assistant", "kind": "frame", "image_id": "gone"},
        {"role": "assistant", "kind": "enrich", "text": "Полнее.", "added": ["Полнее."]},
        # The first frame's prompt shown before drawing (owner's notes 28.11, item 46).
        {"role": "assistant", "kind": "frame_prompt", "prompt": "A still of a key."},
    ]
    scene = client.post(f"/api/scenes/{made['id']}/chat", json=lines).json()
    assert scene["chat"][5]["prompt"] == "A still of a key."
    assert [(m["kind"], m["text"]) for m in scene["chat"]][:2] == [
        ("text", "Собрать промпт"),
        ("prompt", ""),
    ]
    assert scene["chat"][2]["image_url"] == f"/api/images/{picture.id}/file"
    assert scene["chat"][3]["image_url"] == ""  # the picture was deleted: the line stays
    assert client.get(f"/api/scenes/{made['id']}").json()["chat"][4]["added"] == ["Полнее."]
    bad = client.post(f"/api/scenes/{made['id']}/frame", json={"size": "7:5"})
    assert bad.status_code == 422


def test_scene_api_prompt_edit_and_archive(client, session, book):
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    listed = client.get(f"/api/projects/{book.id}/scenes").json()
    assert [(s["title"], s["chapter_title"], s["stale"]) for s in listed] == [
        ("Ключ", "Мельница", False)
    ]
    assert client.get(f"/api/scenes/{made['id']}/archive").status_code == 409  # no prompt yet

    saved = client.put(
        f"/api/scenes/{made['id']}/prompt", json={"prompt": " A key changes hands. "}
    ).json()
    assert saved["prompt"] == "A key changes hands."
    assert saved["text"].startswith("Внутри его ждала Лана")
    assert [r["role"] for r in saved["references"]] == ["main", "look"]
    # The card's every picture can be paged through, not only those sent to the video.
    assert len(saved["participants"][0]["images"]) >= len(saved["references"])

    response = client.get(f"/api/scenes/{made['id']}/archive")
    assert response.headers["content-disposition"] == 'attachment; filename="test_klyuch.zip"'
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        assert sorted(bundle.namelist()) == [
            "README.txt",
            "prompt.txt",
            "ref01_lana_main.png",
            "ref02_lana_v_platke.png",
        ]
        assert bundle.read("prompt.txt").decode() == "A key changes hands."
        assert (
            "ref02_lana_v_platke.png: reference 2 - Лана, look (в платке)"
            in bundle.read("README.txt").decode()
        )

    # The chapter text changes: the scene's paragraph numbers can no longer be trusted.
    book.mill.text += "\n\nНовый абзац."
    book.mill.content_hash = text_hash(book.mill.text)
    session.commit()
    assert client.get(f"/api/scenes/{made['id']}").json()["stale"] is True


def test_uploaded_frame_needs_no_prompt_and_goes_into_the_archive(client, book):
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    url = f"/api/scenes/{made['id']}/frame/upload"
    assert client.post(url, files={"file": ("x.txt", b"text")}).status_code == 422
    scene = client.post(url, files={"file": ("mine.png", PNG)}).json()
    assert [f["origin"] for f in scene["frames"]] == ["upload"]
    assert scene["frame_prompt"] == ""

    scene = client.put(
        f"/api/scenes/{made['id']}/prompt", json={"prompt": "A key changes hands."}
    ).json()
    assert scene["frame_prompt"].endswith(": A key changes hands.")
    response = client.get(f"/api/scenes/{made['id']}/archive")
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        assert "frame.png" in bundle.namelist()


def test_bad_range_and_missing_model(client, book):
    url = f"/api/chapters/{book.mill.id}/scenes"
    assert client.post(url, json={"paragraph_from": 3, "paragraph_to": 9}).status_code == 422
    estimate = client.get(f"{url}/estimate").json()
    assert estimate["input_tokens"] > 0 and estimate["existing"] == 0


def test_slug_transliterates_cyrillic_and_belarusian():
    assert archive.slug("Зинка ў лесе") == "zinka_u_lese"
    assert archive.slug("!!!") == "x"


def test_writer_can_describe_a_card_and_a_scene_in_words(client, book):
    lana = client.get(f"/api/projects/{book.id}/entities", params={"kind": "character"}).json()
    lana_id = next(c["id"] for c in lana if c["name"] == "Лана")
    assert client.get(f"/api/entities/{lana_id}").json()["description"] == ""
    saved = client.put(
        f"/api/entities/{lana_id}/description", json={"text": "  Рыжая и упрямая.  "}
    )
    assert saved.status_code == 200
    assert saved.json()["description"] == "Рыжая и упрямая."
    assert client.get(f"/api/entities/{lana_id}").json()["description"] == "Рыжая и упрямая."
    assert client.put("/api/entities/nope/description", json={"text": "x"}).status_code == 404

    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 0, "paragraph_to": 0, "title": "Ключ"},
    ).json()
    scene = client.put(f"/api/scenes/{made['id']}/summary", json={"text": " Лана отдаёт ключ. "})
    assert scene.status_code == 200
    assert scene.json()["summary"] == "Лана отдаёт ключ."
    assert client.get(f"/api/scenes/{made['id']}").json()["summary"] == "Лана отдаёт ключ."


def test_a_scene_names_the_references_it_still_lacks(client, session, book):
    # Owner's notes 26.11: Лана's main picture has no view, Ростан's is in another style, the
    # mill has none: each lack is named, so the user can draw it from the scene.
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 0, "paragraph_to": 3, "title": "Мельница"},
    ).json()
    made = client.get(f"/api/scenes/{made['id']}").json()
    names = {p["name"] for p in made["participants"]}
    lacks = {(m["name"], m["need"]) for m in made["missing"]}
    if "Мельница" in names:
        assert ("Мельница", "base") in lacks
    assert {("Лана", "face"), ("Лана", "figure")} <= lacks
    lana = next(p for p in made["participants"] if p["name"] == "Лана")
    main = next(i for i in lana["images"] if i["is_main"])
    client.patch(f"/api/images/{main['id']}", json={"angle": "face_front"})
    again = client.get(f"/api/scenes/{made['id']}").json()
    lacks = {(m["name"], m["need"]) for m in again["missing"]}
    assert ("Лана", "face") not in lacks and ("Лана", "figure") in lacks


def test_the_user_picks_the_scene_references_by_hand(client, book):
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    made = client.get(f"/api/scenes/{made['id']}").json()
    _main, look = [r["image_id"] for r in made["references"]]
    # The look of the prologue does not cover this chapter: the scene may not use it.
    prologue = next(
        i["id"] for p in made["participants"] for i in p["images"] if i["look_label"] == "в плаще"
    )
    url = f"/api/scenes/{made['id']}/references"
    chosen = client.put(url, json={"image_ids": [look, prologue]}).json()
    assert [r["image_id"] for r in chosen["references"]] == [look]
    # Owner's notes 30.11, item 127: every picture of a card unticked is a card without a
    # reference: none goes to the video and the scene names it as missing.
    none = client.put(url, json={"image_ids": []}).json()
    assert none["references"] == []
    assert ("Лана", "none") in {(m["name"], m["need"]) for m in none["missing"]}


def test_a_chapter_is_split_once_and_a_card_is_made_from_the_scene_picked(
    client, session, book, monkeypatch
):
    # Owner's notes 27.11 (14, 25): the split is kept and shown again without the model; a
    # card is made only for the proposal the user picks; a new split needs `again`.
    model = FakeModel(
        [{"from": 0, "to": 1, "title": "Мельница"}, {"from": 2, "to": 4, "title": "Ключ"}]
    )
    calls = []
    monkeypatch.setattr("app.api.scenes._text_model", lambda *a: calls.append(1) or model)
    url = f"/api/chapters/{book.mill.id}/scenes"
    assert client.get(f"{url}/proposals").json() == {
        "chapter_id": book.mill.id,
        "exists": False,
        "stale": False,
        "items": [],
    }
    assert client.get(f"{url}/estimate").json()["existing"] == 0

    made = client.post(f"{url}/split").json()
    assert made["exists"] and not made["stale"]
    assert [(p["title"], p["scene_id"]) for p in made["items"]] == [("Мельница", ""), ("Ключ", "")]
    assert client.get(f"/api/projects/{book.id}/scenes").json() == []  # no card yet
    assert client.get(f"{url}/estimate").json()["existing"] == 2

    card = client.post(f"{url}/proposals/1").json()
    assert (card["title"], card["paragraph_from"], card["paragraph_to"]) == ("Ключ", 2, 4)
    assert client.post(f"{url}/proposals/1").json()["id"] == card["id"]  # not made twice
    assert client.post(f"{url}/proposals/5").status_code == 404

    shown = client.post(f"{url}/split").json()
    assert len(calls) == 1  # the kept split, no second call
    assert [p["scene_id"] for p in shown["items"]] == ["", card["id"]]

    model.scenes = [{"from": 0, "to": 4, "title": "Вся глава"}]
    remade = client.post(f"{url}/split", params={"again": True}).json()
    assert len(calls) == 2 and [p["title"] for p in remade["items"]] == ["Вся глава"]
    listed = client.get(f"/api/projects/{book.id}/scenes").json()
    assert [s["id"] for s in listed] == [card["id"]]  # the card made before stays

    # The text changed since: the kept split is stale and no card is made from it.
    session.get(Chapter, book.mill.id).content_hash = "changed"
    session.commit()
    assert client.get(f"{url}/proposals").json()["stale"]
    assert client.post(f"{url}/proposals/0").json()["detail"] == "proposals_stale"


def test_first_frame_prompt_is_changed_in_words(client, book, monkeypatch):
    # Owner's notes 28.11, item 47: words typed under the shown frame prompt change it.
    from app.api import scenes as scenes_api

    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    seen = []
    monkeypatch.setattr(scenes_api, "_text_model", lambda *a: "model")
    monkeypatch.setattr(
        scenes_api,
        "refine_image_prompt",
        lambda model, prompt, change: seen.append((model, prompt, change)) or "A still, at dusk.",
    )
    answer = client.post(
        f"/api/scenes/{made['id']}/frame-prompt/refine",
        json={"prompt": "A still.", "change": "вечером"},
    )
    assert answer.json() == {"text": "A still, at dusk."}
    assert seen == [("model", "A still.", "вечером")]


# ---------- sub-scenes (owner's notes 28.11, items 67, 68) ----------

BREAKDOWN = {
    "subscenes": [
        {
            "from": 0,
            "to": 1,
            "heading": "У мельницы — рассвет",
            "past": False,
            "cast": ["Ростан"],
            "action": "Ростан подходит к мельнице. Колесо скрипит.",
            "lines": [],
            "goal": "Дойти до мельницы.",
        },
        {
            "from": 2,
            "to": 9,  # past the scene: clamped
            "heading": "Внутри мельницы",
            "past": False,
            "cast": ["Лана"],
            "action": "Лана молча протягивает ключ.",
            "lines": [
                {"who": "Лана", "how": "тихо", "text": "серебряный ключ", "voice": False},
                {"who": "Лана", "how": "", "text": "Этого нет в книге", "voice": False},
                {"who": "Лана", "how": "", "text": "ждала Лана … красном платке", "voice": True},
            ],
            "goal": "",
        },
    ]
}


class BreakdownModel(FakeModel):
    def __init__(self, answer=BREAKDOWN):
        super().__init__()
        self.answer = answer

    def invoke_json(self, operation, messages, schema):
        if schema is splitting.Breakdown:
            self.system, self.context = messages[0].content, messages[1].content
            return schema.model_validate(self.answer)
        return super().invoke_json(operation, messages, schema)


def _scene(session, book, start=0, end=3):
    return splitting.mark_scene(session, book.mill, start, end, "Ключ")


def test_breakdown_makes_sub_scenes_with_the_book_s_own_lines(session, book):
    scene = _scene(session, book)
    model = BreakdownModel()
    splitting.break_down(session, model, book, scene, book.mill)
    subs = scene.subscenes
    assert [(s["from"], s["to"]) for s in subs] == [(0, 1), (2, 3)]
    # Only lines whose words stand in the scene text are kept; "…" joins two pieces of it.
    assert [line["text"] for line in subs[1]["lines"]] == [
        "серебряный ключ",
        "ждала Лана … красном платке",
    ]
    assert subs[0]["entity_ids"] and subs[0]["entity_ids"] != subs[1]["entity_ids"]
    # The scene's text is made of the blocks: the video prompt and the export read it.
    assert "1. У мельницы — рассвет" in scene.summary
    assert "Лана молча протягивает ключ." in scene.summary
    assert "Этого нет в книге" not in scene.summary
    # The model sees the numbered paragraphs of the scene and what is around it.
    assert "[3] Она молча протянула ему серебряный ключ." in model.context
    assert "К вечеру" in model.context  # the paragraph after, for context


def test_a_breakdown_with_nothing_usable_keeps_the_scene_whole(session, book):
    scene = _scene(session, book)
    splitting.break_down(session, BreakdownModel({"subscenes": []}), book, scene, book.mill)
    assert len(scene.subscenes) == 1
    assert (scene.subscenes[0]["from"], scene.subscenes[0]["to"]) == (0, 3)


@pytest.mark.parametrize(
    "route,body",
    [
        ("prompt", {}),
        ("prompt/refine", {"change": "shorter"}),
        ("frame", {}),
        ("frame-prompt/refine", {"change": "shorter", "prompt": "A house"}),
    ],
)
def test_private_scene(client, session, book, route, body):
    scene = _scene(session, book)
    scene.prompt = "A house"
    book.mill.private = True
    session.commit()
    response = client.post(f"/api/scenes/{scene.id}/{route}", json=body)
    assert (response.status_code, response.json()["detail"]) == (403, "chapter_private")


def test_prompt_job_rechecks_chapter(session, book):
    from app.jobs import Failed
    from app.scenes import prompt_job

    scene = _scene(session, book)
    book.mill.private = True
    session.commit()
    with pytest.raises(Failed, match="chapter_private"):
        prompt_job.write(session, scene.id, "", False, "", "", "")


def test_a_private_chapter_is_not_broken_down(client, session, book):
    book.mill.private = True
    session.commit()
    scene = _scene(session, book)
    assert client.post(f"/api/scenes/{scene.id}/rebuild").status_code == 403


def test_rebuild_and_edit_a_sub_scene(client, session, book, monkeypatch):
    monkeypatch.setattr("app.api.scenes.TextModel", lambda *a: BreakdownModel())
    scene = _scene(session, book)
    out = client.post(f"/api/scenes/{scene.id}/rebuild").json()
    # Each block is a scene of the episode now (owner's decision 29.11): this one keeps the
    # first, the second is a new scene after it.
    assert [s["heading"] for s in out["subscenes"]] == ["У мельницы — рассвет"]
    assert out["episode_size"] == 2 and out["episode_title"] == "Ключ"
    scenes = client.get(f"/api/projects/{book.id}/scenes").json()
    second = next(s for s in scenes if s["episode_id"] == out["episode_id"] and s["position"] == 1)
    second = client.get(f"/api/scenes/{second['id']}").json()
    assert second["subscenes"][0]["cast"] == ["Лана"]
    edited = client.put(
        f"/api/scenes/{second['id']}/subscenes/0", json={"action": "Лана кладёт ключ на стол."}
    ).json()
    assert edited["subscenes"][0]["action"] == "Лана кладёт ключ на стол."
    assert "Лана кладёт ключ на стол." in edited["summary"]
    assert (
        client.put(f"/api/scenes/{scene.id}/subscenes/5", json={"action": "x"}).status_code == 404
    )


def test_a_scene_picked_from_the_proposals_is_broken_down_at_once(
    client, session, book, monkeypatch
):
    monkeypatch.setattr("app.scenes.splitting.TextModel", lambda *a: BreakdownModel())
    session.add(
        SceneSplit(
            chapter_id=book.mill.id,
            project_id=book.id,
            chapter_hash=book.mill.content_hash,
            proposals=[
                {
                    "from": 0,
                    "to": 3,
                    "title": "Ключ",
                    "summary": "Кратко.",
                    "vivid": False,
                    "entity_ids": [],
                }
            ],
        )
    )
    session.commit()
    brief = client.post(f"/api/chapters/{book.mill.id}/scenes/proposals/0").json()
    scene = client.get(f"/api/scenes/{brief['id']}").json()
    assert len(scene["subscenes"]) == 1 and scene["episode_size"] == 2
    # Picked again: the same card, not broken down anew over the author's changes.
    client.put(f"/api/scenes/{brief['id']}/subscenes/0", json={"action": "Своё."})
    client.post(f"/api/chapters/{book.mill.id}/scenes/proposals/0")
    assert client.get(f"/api/scenes/{brief['id']}").json()["subscenes"][0]["action"] == "Своё."


def test_enrich_of_one_sub_scene_reads_only_its_paragraphs(session, book):
    scene = _scene(session, book)
    splitting.break_down(session, BreakdownModel(), book, scene, book.mill)
    model = FakeModel()
    service.enrich_scene(session, model, book, scene, book.mill, "", sub=0)
    assert "Ростан подходит к мельнице." in model.context
    scene_part = model.context.split("Scene text:")[1].split("Before the scene:")[0]
    assert "серебряный ключ" not in scene_part


# ---------- episodes (owner's notes 29.11, items 69 to 73) ----------


def test_a_new_scene_is_an_episode_of_one_scene(client, session, book):
    scene = _scene(session, book)
    brief = client.get(f"/api/projects/{book.id}/scenes").json()[0]
    assert brief["episode_id"] == scene.episode_id and brief["episode_size"] == 1
    assert brief["episode_title"] == "Ключ"


def test_a_rebuilt_scene_spreads_its_blocks_in_place(session, book):
    """Blocks of a scene in the middle of an episode go right after it; later ones move."""
    first = _scene(session, book)
    later = splitting.mark_scene(session, book.mill, 4, 5, "Потом")
    later.episode = first.episode
    later.position = 1
    session.commit()
    splitting.break_down(session, BreakdownModel(), book, first, book.mill)
    made = episodes.spread(session, first)
    assert [s.position for s in made] == [0, 1] and later.position == 2
    session.expire_all()
    assert [s.title for s in first.episode.scenes] == [
        "У мельницы — рассвет",
        "Внутри мельницы",
        "Потом",
    ]
    assert (made[1].paragraph_from, made[1].paragraph_to) == (2, 3)
    # A single block is not numbered.
    assert made[1].summary.startswith("Внутри мельницы\nЛана молча")


def test_scenes_of_an_episode_never_share_a_title(session, book):
    """Owner's notes 05.12, item 150: blocks in one place get the same heading; the titles of
    an episode's scenes are told apart by what happens in each."""
    first = _scene(session, book)
    same = {
        "subscenes": [
            {**BREAKDOWN["subscenes"][0], "heading": "У мельницы"},
            {**BREAKDOWN["subscenes"][1], "heading": "У мельницы"},
        ]
    }
    splitting.break_down(session, BreakdownModel(same), book, first, book.mill)
    made = episodes.spread(session, first)
    titles = [s.title for s in made]
    assert len(set(titles)) == 2
    assert titles == [
        "У мельницы: Ростан подходит к мельнице",
        "У мельницы: Лана молча протягивает ключ",
    ]


def test_distinct_titles_number_what_the_words_cannot_tell_apart():
    class Item:
        def __init__(self, title):
            self.title = title

    items = [Item("Ночь"), Item("Ночь"), Item("Утро")]
    texts.distinct_titles([(items[0], "Шторм"), (items[1], "Шторм"), (items[2], "Шторм")])
    assert [i.title for i in items] == ["Ночь: Шторм (1)", "Ночь: Шторм (2)", "Утро"]


def test_episode_references_go_with_every_scene(client, session, book):
    scene = _scene(session, book)
    key = style_key(book)
    other = Image(
        project_id=book.id, origin="upload", style_key=key, path="x.png", mime="image/png"
    )
    session.add(other)
    session.commit()
    url = f"/api/episodes/{scene.episode_id}"
    chosen = client.put(f"{url}/references", json={"image_ids": [other.id, "nope"]}).json()
    assert [r["image_id"] for r in chosen["references"]] == [other.id]
    assert chosen["scene_ids"] == [scene.id]
    shown = client.get(f"/api/scenes/{scene.id}").json()["episode_references"]
    assert [r["image_id"] for r in shown] == [other.id]
    assert client.get("/api/episodes/nope").status_code == 404


def test_deleting_the_last_scene_deletes_its_episode(client, session, book):
    scene = _scene(session, book)
    episode_id = scene.episode_id
    assert client.delete(f"/api/scenes/{scene.id}").status_code == 204
    session.expire_all()
    assert session.get(Episode, episode_id) is None


def _episode_of_three(session, book):
    """Three scenes of one episode, as "Rebuild" leaves them."""
    scenes = [
        splitting.mark_scene(session, book.mill, a, b, title)
        for a, b, title in [(0, 1, "Раз"), (2, 2, "Два"), (3, 3, "Три")]
    ]
    first = scenes[0]
    for n, scene in enumerate(scenes):
        if n:
            old = scene.episode
            scene.episode = first.episode
            session.delete(old)
        scene.position = n
        scene.summary = f"Текст {n + 1}."
    first.prompt = "Prompt one."
    session.commit()
    return scenes


def test_neighbouring_scenes_merge_into_the_first(client, session, book):
    """Item 83: the text is joined, the references put together, the dialogue is the first
    one's; no model is asked."""
    one, two, three = _episode_of_three(session, book)
    one.reference_ids, two.reference_ids = ["a"], ["a", "b"]
    one.chat = [{"role": "user", "text": "первая"}]
    session.commit()
    two_id, three_id = two.id, three.id
    url = f"/api/episodes/{one.episode_id}/merge"
    assert client.post(url, json={"scene_ids": [one.id, three.id]}).status_code == 422
    assert client.post(url, json={"scene_ids": [two.id]}).status_code == 422
    merged = client.post(url, json={"scene_ids": [two.id, one.id]}).json()
    assert merged["id"] == one.id and merged["episode_size"] == 2
    assert (merged["paragraph_from"], merged["paragraph_to"]) == (0, 2)
    assert merged["summary"] == "Текст 1.\n\nТекст 2."
    session.expire_all()
    kept = session.get(Scene, one.id)
    assert kept.reference_ids == ["a", "b"] and kept.chat == [{"role": "user", "text": "первая"}]
    assert session.get(Scene, two_id) is None
    assert session.get(Scene, three_id).position == 1


def test_an_episode_exports_a_folder_per_scene_and_its_own_references(client, session, book):
    """Item 84: one folder per scene in order with its prompt and pictures, and the
    episode's references in a folder of their own."""
    one, _, _ = _episode_of_three(session, book)
    shared = Image(
        project_id=book.id,
        origin="upload",
        style_key=style_key(book),
        path="s.png",
        mime="image/png",
    )
    session.add(shared)
    session.commit()
    (settings.files_dir / "s.png").write_bytes(b"png")
    one.episode.reference_ids = [shared.id]
    session.commit()
    response = client.get(f"/api/episodes/{one.episode_id}/archive")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
    assert "scene_01_raz/prompt.txt" in names and "scene_03_tri/prompt.txt" in names
    assert "episode_references/ref01.png" in names and "README.txt" in names
    prompt = zipfile.ZipFile(io.BytesIO(response.content)).read("scene_01_raz/prompt.txt")
    assert prompt.decode() == "Prompt one."
    assert client.get("/api/episodes/nope/archive").status_code == 404


def test_merging_and_deleting_cards_clean_the_scenes(client, session, book):
    # Owner's notes 30.11, item 125: a scene never keeps a card that was merged or deleted.
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 0, "paragraph_to": 3, "title": "Мельница"},
    ).json()
    miller = Entity(project_id=book.id, kind="character", name="Мельник", aliases=[])
    session.add(miller)
    session.flush()
    miller_id = miller.id
    scene = session.get(Scene, made["id"])
    scene.entity_ids = [*scene.entity_ids, miller_id]
    scene.subscenes = [{"from": 0, "to": 3, "entity_ids": [miller_id]}]
    session.commit()
    ids = {e.name: e.id for e in session.query(Entity).filter_by(project_id=book.id)}

    client.post(f"/api/entities/{ids['Ростан']}/merge", json={"other_id": miller_id})
    session.expire_all()
    scene = session.get(Scene, made["id"])
    assert miller_id not in scene.entity_ids
    assert scene.entity_ids.count(ids["Ростан"]) == 1
    assert scene.subscenes[0]["entity_ids"] == [ids["Ростан"]]

    assert client.delete(f"/api/entities/{ids['Лана']}").status_code == 204
    session.expire_all()
    scene = session.get(Scene, made["id"])
    assert ids["Лана"] not in scene.entity_ids


def test_refreshing_references_follows_the_cards_without_a_model(client, session, book):
    # Owner's notes 30.11, item 125: "Refresh" finds the scene's cards again by the names in
    # its text, drops cards and pictures that are gone and keeps the user's own choice.
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    made = client.get(f"/api/scenes/{made['id']}").json()
    _main, look = [r["image_id"] for r in made["references"]]
    client.put(f"/api/scenes/{made['id']}/references", json={"image_ids": [look]})
    scene = session.get(Scene, made["id"])
    session.refresh(scene)
    # A card that no longer exists, a mentioned one forgotten, a picture that is gone.
    scene.entity_ids = ["gone-card"]
    scene.reference_ids = [look, "gone-picture"]
    session.commit()

    fresh = client.post(f"/api/scenes/{made['id']}/references/refresh").json()
    assert [p["name"] for p in fresh["participants"]] == ["Лана"]
    assert [r["image_id"] for r in fresh["references"]] == [look]


def _single(session, book, start, end, title):
    scene = Scene(
        project_id=book.id,
        chapter_id=book.mill.id,
        chapter_hash=book.mill.content_hash,
        paragraph_from=start,
        paragraph_to=end,
        title=title,
        origin="manual",
    )
    episodes.own_episode(scene)
    session.add(scene)
    session.commit()
    return scene


def test_a_scene_is_starred_by_the_user(client, session, book):
    """Owner's notes 30.11, item 118: the owner's own star, not the model's "vivid" mark."""
    scene = _single(session, book, 0, 1, "У мельницы")
    scene.vivid = True
    session.commit()
    url = f"/api/scenes/{scene.id}/star"
    assert client.put(url, json={"on": True}).json()["starred"] is True
    listed = client.get(f"/api/projects/{book.id}/scenes").json()
    assert [s["starred"] for s in listed] == [True]
    assert client.put(url, json={"on": False}).json()["starred"] is False
    session.expire_all()
    assert session.get(Scene, scene.id).vivid is True  # the old mark is kept, not shown


def test_ticked_scenes_of_a_chapter_become_one_episode(client, session, book):
    """Owner's notes 30.11, items 122, 124: "Merge with other scenes" puts the ticked scenes
    of the chapter into one episode, in the chapter's order, no model; their old episodes of
    one scene go."""
    first = _single(session, book, 0, 1, "У мельницы")
    second = _single(session, book, 2, 3, "Ключ")
    third = _single(session, book, 4, 4, "Дорога")
    old_episode = second.episode_id
    url = f"/api/scenes/{third.id}/group"
    assert client.post(url, json={"scene_ids": []}).status_code == 422
    grouped = client.post(url, json={"scene_ids": [first.id, second.id]}).json()
    assert grouped["id"] == third.id and grouped["episode_size"] == 3
    session.expire_all()
    scenes = [session.get(Scene, s.id) for s in (first, second, third)]
    assert len({s.episode_id for s in scenes}) == 1
    assert [s.position for s in scenes] == [0, 1, 2]
    assert session.get(Episode, old_episode) is None or old_episode == scenes[0].episode_id
    # Item 121: the episode's own original text is the whole stretch of its scenes.
    episode = client.get(f"/api/episodes/{scenes[0].episode_id}").json()
    assert episode["text"] == MILL


def test_the_split_groups_related_scenes_into_episodes(client, session, book, monkeypatch):
    """Owner's notes 30.11, item 103: the model says which scenes make one episode; the
    cards picked from one episode land in it, a scene on its own stays an episode of one."""
    assert "episode" in splitting.SPLIT_SYSTEM and "vivid" not in splitting.SPLIT_SYSTEM
    monkeypatch.setattr(splitting, "LEAD_IN_CHARS", 0)  # the test's paragraphs are short
    model = FakeModel(
        [
            {"from": 0, "to": 1, "title": "Дорога", "episode": 1, "episode_title": "Мельница"},
            {"from": 2, "to": 3, "title": "Ключ", "episode": 1},
            {"from": 4, "to": 4, "title": "Вечер", "episode": 2},
        ]
    )
    split = splitting.propose_scenes(session, model, book.mill)
    assert [p["episode"] for p in split.proposals] == [1, 1, 2]

    def no_model(*args):
        raise RuntimeError("no model")

    monkeypatch.setattr("app.scenes.splitting.TextModel", no_model)
    url = f"/api/chapters/{book.mill.id}/scenes/proposals"
    first = client.post(f"{url}/1").json()
    second = client.post(f"{url}/0").json()
    alone = client.post(f"{url}/2").json()
    assert first["episode_id"] == second["episode_id"] != alone["episode_id"]
    scenes = {s["id"]: s for s in client.get(f"/api/projects/{book.id}/scenes").json()}
    assert scenes[second["id"]]["position"] == 0 and scenes[first["id"]]["position"] == 1
    assert scenes[first["id"]]["episode_title"] == "Мельница"
    assert scenes[alone["id"]]["episode_size"] == 1


def test_a_long_stretch_marked_by_hand_becomes_an_episode(client, session, book, monkeypatch):
    """Owner's notes 30.11, item 103: a stretch too long for one scene is broken into scenes
    of one episode; a short one stays a scene and no model is asked."""
    calls = []

    def model(*args):
        calls.append(1)
        return BreakdownModel()

    monkeypatch.setattr("app.scenes.splitting.TextModel", model)
    url = f"/api/chapters/{book.mill.id}/scenes"
    short = client.post(url, json={"paragraph_from": 0, "paragraph_to": 3, "title": "Ключ"})
    assert short.json()["episode_size"] == 1 and calls == []
    monkeypatch.setattr(splitting, "MARK_SPLIT_CHARS", 20)
    long = client.post(url, json={"paragraph_from": 0, "paragraph_to": 3, "title": "Ключ 2"})
    assert long.json()["episode_size"] == 2 and calls == [1]


def test_a_title_from_the_text_is_never_cut_inside_a_word():
    """LOR-28: a scene marked by hand is named by its first words, whole ones."""
    short = splitting.title_from_text("Колесо скрипело.\n\nЛана ждала.")
    assert short == "Колесо скрипело. Лана ждала."
    # The limit falls inside the last word, and the comma before it goes too.
    text = "а" * 29 + " " + "б" * 20 + ", " + "в" * 20
    assert splitting.title_from_text(text) == "а" * 29 + " " + "б" * 20 + "…"
    # A word ending exactly at the limit is kept whole.
    exact = "а" * 29 + " " + "б" * 30
    assert splitting.title_from_text(exact + " хвост") == exact + "…"
    assert splitting.title_from_text("в" * 80) == "в" * 60 + "…"
    assert splitting.title_from_text("") == ""


def test_the_video_prompt_names_the_episode_references(session, book):
    """Owner's notes 30.11, item 104: the shared pictures of the episode go into the prompt's
    text too - who or what they show and that their look is kept - once, also after a change."""
    one, _, _ = _episode_of_three(session, book)
    lana = session.query(Entity).filter_by(project_id=book.id, name="Лана").one()
    main = next(i for i in lana.images if i.is_main)
    one.episode.reference_ids = [main.id]
    session.commit()
    prompt, _ = video.video_prompt(session, FakeModel(), book, one, "")
    assert prompt.count("Episode references") == 1
    assert "episode reference 1 - Лана" in prompt and "same" in prompt
    one.prompt = prompt
    refined, _ = video.refine_prompt(session, FakeModel(), book, one, "короче")
    assert refined.count("Episode references") == 1


def test_a_picture_on_the_paperclip_goes_into_the_first_frame(client, session, book, monkeypatch):
    """Owner's notes 30.11, item 106: a picture attached in the scene's dialogue is a sample
    for the first frame (look, style, pose), as in the Images dialogue."""
    from types import SimpleNamespace

    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 2, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    scene = session.get(Scene, made["id"])
    scene.prompt = "A key."
    session.commit()
    sample = Image(
        project_id=book.id, origin="upload", path="sample.png", mime="image/png", style_key=""
    )
    session.add(sample)
    session.commit()
    (settings.files_dir / "sample.png").write_bytes(PNG)
    seen = []

    class Drawer:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, paths, size):
            seen.extend(paths)
            return SimpleNamespace(data=PNG, mime="image/png")

    monkeypatch.setattr("app.api.scenes.ImageModel", Drawer)
    url = f"/api/scenes/{made['id']}/frame"
    assert client.post(url, json={"extra_image_ids": [sample.id]}).status_code == 200
    assert settings.files_dir / "sample.png" in seen


def test_an_episode_names_the_cards_its_scenes_share(client, session, book):
    """Owner's notes 03.12, item 143: a card in more than one scene of the episode is shared;
    one with a picture in the current style shows it, one without is offered to be made."""
    one, two, three = _episode_of_three(session, book)
    cards = {
        e.name: e.id for e in session.scalars(select(Entity).where(Entity.project_id == book.id))
    }
    one.entity_ids = [cards["Лана"], cards["Ростан"], cards["Мельница"]]
    two.entity_ids = [cards["Ростан"], cards["Лана"]]
    three.entity_ids = [cards["Лана"]]
    session.commit()
    shared = client.get(f"/api/episodes/{one.episode_id}").json()["shared"]
    assert [(c["name"], c["missing"]) for c in shared] == [("Лана", False), ("Ростан", True)]
    assert shared[0]["image_url"].startswith("/api/images/") and shared[1]["image_url"] == ""
    assert shared[0]["entity_id"] == cards["Лана"] and shared[0]["kind"] == "character"


def test_an_episode_shows_every_picture_of_its_scenes_once(client, session, book):
    """Owner's notes 05.12, item 153: the episode card shows all the pictures its scenes
    take, each once, and who in its scenes still has none."""
    one, two, three = _episode_of_three(session, book)
    cards = {
        e.name: e.id for e in session.scalars(select(Entity).where(Entity.project_id == book.id))
    }
    one.entity_ids = [cards["Лана"], cards["Мельница"]]
    two.entity_ids = [cards["Лана"]]
    three.entity_ids = [cards["Ростан"]]
    session.commit()
    out = client.get(f"/api/episodes/{one.episode_id}").json()
    pictures = out["scene_pictures"]
    ids = [p["image_id"] for p in pictures]
    assert len(ids) == len(set(ids)) and ids
    assert {p["title"] for p in pictures} == {"Лана"}
    # Лана's picture has no view yet: her face and full-length view are still wanted.
    assert [m["name"] for m in out["scene_missing"]] == ["Лана", "Мельница", "Ростан"]


def test_a_scene_and_its_prompt_have_an_estimated_length():
    """Owner's notes 05.12, item 154: how long the scene will run, from its text (spoken words
    at about 2.5 a second, a couple of seconds per action), and how long a prompt runs."""
    text = "Ростан подошёл к мельнице.\n\n— Где ключ? — спросил он.\n\nЛана молча протянула ключ."
    assert 5 <= video.estimate_seconds(text) <= 10
    long = " ".join(["Он шёл дальше."] * 20)
    assert video.estimate_seconds(long) > video.estimate_seconds(text)
    assert video.estimate_seconds("") == 0
    shots = "Shot 1 (0-4s): a mill. Shot 2 (4-11s): a key changes hands."
    assert video.prompt_seconds(shots) == 11
    assert 5 <= video.prompt_seconds('A woman says quietly: "Вот ключ." Wind.') <= 15


def test_the_scene_api_gives_the_lengths(client, session, book):
    scene = _scene(session, book)
    scene.chat = [
        {"role": "assistant", "kind": "prompt", "text": "", "prompt": "Shot 1 (0-6s): x."}
    ]
    session.commit()
    out = client.get(f"/api/scenes/{scene.id}").json()
    assert out["seconds"] > 0
    assert out["chat"][0]["seconds"] == 6


def test_the_cost_of_a_video_prompt_is_told_before_it_is_asked(client, session, book):
    """LOR-39: counted from what would be sent, with no model connected."""
    scene = _scene(session, book)
    session.commit()
    url = f"/api/scenes/{scene.id}/prompt/estimate"
    first = client.get(url).json()
    assert first["requests"] == 1
    assert first["input_tokens"] > len(MILL) / 4 and first["output_tokens"] > 0
    scene.prompt = "A woman hands over a silver key. " * 40
    session.commit()
    assert client.get(url).json()["input_tokens"] > first["input_tokens"]


def test_a_video_prompt_is_written_and_kept_without_the_page(client, session, book, monkeypatch):
    """LOR-19: the prompt and the lines of the dialogue are saved by the server, whether or
    not the page that asked is still open; a failure is told with its reason."""
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes", json={"paragraph_from": 2, "paragraph_to": 3}
    ).json()
    url = f"/api/scenes/{made['id']}"
    monkeypatch.setattr("app.api.scenes.TextModel", lambda *a: object())
    monkeypatch.setattr("app.scenes.prompt_job.TextModel", lambda *a: object())

    def finished():
        deadline = time.monotonic() + 30
        while (job := client.get(f"{url}/job").json())["running"] and time.monotonic() < deadline:
            time.sleep(0.02)
        return job

    def written(own, model, project, scene, words):
        # Another line said while the model was writing stays in the dialogue.
        other = session.get(Scene, scene.id)
        session.refresh(other)
        service.add_chat(other, [{"role": "user", "kind": "text", "text": "ОК"}])
        session.commit()
        return f"A key. {words}", []

    monkeypatch.setattr(video, "video_prompt", written)
    assert client.get(f"{url}/job").json() is None
    body = {"note": "Дождь", "said": "Дождь", "reply": "Готово"}
    started = client.post(f"{url}/prompt", json=body).json()
    assert (started["kind"], started["detail"]) == ("prompt", "Дождь")
    assert finished()["error"] == ""
    scene = client.get(url).json()
    assert scene["prompt"] == "A key. Дождь"
    assert [(m["role"], m["kind"], m["text"]) for m in scene["chat"]] == [
        ("user", "text", "ОК"),
        ("user", "text", "Дождь"),
        ("assistant", "prompt", "Готово"),
    ]
    assert scene["chat"][-1]["prompt"] == "A key. Дождь"

    def broken(*args):
        raise RuntimeError("rate limit")

    monkeypatch.setattr(video, "refine_prompt", broken)
    client.post(f"{url}/prompt/refine", json={"change": "Снег", "said": "Снег", "reply": "x"})
    assert finished()["error"] == "provider_error: rate limit"
    assert client.get(url).json()["prompt"] == "A key. Дождь"


def test_pictures_chosen_while_the_prompt_is_written_are_kept(client, session, book, monkeypatch):
    """LOR-19: the author's choice is not overwritten by the model's, and the dialogue says
    that the prompt no longer fits it."""
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes", json={"paragraph_from": 2, "paragraph_to": 3}
    ).json()
    url = f"/api/scenes/{made['id']}"
    monkeypatch.setattr("app.api.scenes.TextModel", lambda *a: object())
    monkeypatch.setattr("app.scenes.prompt_job.TextModel", lambda *a: object())
    asked, gate = threading.Event(), threading.Event()

    def written(*args):
        asked.set()
        gate.wait(30)
        return "A key.", ["by-model"]

    monkeypatch.setattr(video, "video_prompt", written)

    def write(meanwhile=lambda: None):
        asked.clear()
        gate.clear()
        body = {"reply": "Готово", "refs_changed": "Соберите заново"}
        assert client.post(f"{url}/prompt", json=body).status_code == 200
        assert asked.wait(30)
        meanwhile()
        gate.set()
        deadline = time.monotonic() + 30
        while (job := client.get(f"{url}/job").json())["running"] and time.monotonic() < deadline:
            time.sleep(0.02)
        assert (job["running"], job["error"]) == (False, "")
        session.expire_all()
        scene = session.get(Scene, made["id"])
        return scene.prompt, scene.reference_ids, [m["text"] for m in scene.chat]

    assert write() == ("A key.", ["by-model"], ["Готово"])
    picture = client.get(url).json()["references"][0]["image_id"]

    def choose():
        answer = client.put(f"{url}/references", json={"image_ids": [picture]})
        assert answer.status_code == 200

    assert write(choose) == ("A key.", [picture], ["Готово", "Готово", "Соберите заново"])


def test_writer_critique_and_tension(client, session, book, monkeypatch):
    """Только выбранный фрагмент. Оценка, список и повторное открытие ничего не тратят."""
    calls = []

    class Editor:
        def __init__(self, db, project_id, task):
            assert (project_id, task) == (book.id, "analysis")

        def invoke_json(self, operation, messages, schema):
            calls.append((operation, messages[1].content))
            return schema(
                viewpoint="Рассказчик",
                goal="Неясна",
                conflict="Нет",
                change="Первое впечатление",
                hook="Кто внутри?",
                tension=2,
                has_action=False,
            )

    monkeypatch.setattr("app.api.scenes.TextModel", Editor)
    scene = splitting.mark_scene(session, book.mill, 1, 1, "Колесо")
    path = f"/api/scenes/{scene.id}"
    review = path + "/critique"
    listing = f"/api/projects/{book.id}/scenes"
    assert client.post(review).status_code == 409
    book.mode = "writer"
    session.commit()
    assert client.get(review + "/estimate").json()["requests"] == 1
    assert client.get(listing).json()[0]["score"] is None
    assert calls == []
    result = client.post(review).json()
    assert result["critique"]["hook"] == "Кто внутри?"
    assert client.get(path).json()["critique"] == result["critique"]
    assert client.get(listing).json()[0]["score"] == {"tension": 2, "has_action": False}

    book.mill.private = True
    session.commit()
    assert client.post(review).status_code == 403
    assert client.get(review + "/estimate").status_code == 403
    assert client.get(listing).json()[0]["score"] is None
    book.mill.private = False
    book.mill.content_hash = text_hash("правка")
    session.commit()
    assert client.get(path).json()["critique"] is None
    assert client.post(review).status_code == 409
    book.mill.content_hash = scene.chapter_hash
    session.commit()
    assert client.get(listing).json()[0]["score"]["tension"] == 2
    scene.paragraph_to = 2
    session.commit()
    assert client.get(listing).json()[0]["score"] is None
    assert calls == [("scene_critique", PARAGRAPHS[1])]


def test_critique_rejects_bad_scores():
    """Пустые поля и произвольная шкала исказили бы обзор книги."""
    from pydantic import ValidationError

    from app.scenes.critique import SceneCritique

    answer = dict.fromkeys(("goal", "viewpoint", "conflict", "change", "hook"), "Неясно")
    for bad in ({"goal": " "}, {"tension": 6}, {"tension": True}, {"has_action": "нет"}):
        with pytest.raises(ValidationError):
            SceneCritique.model_validate({**answer, "tension": 3, "has_action": True, **bad})
