import io
import json
import threading
import time
import zipfile
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session

from app.db import get_engine
from app.llm.calls import BadModelOutput, TextModel, estimate_tokens
from app.models import Connection, Scene
from app.scenes import episodes, export, splitting
from app.scenes.export import CLIP_SECONDS, ExportOptions, Line, Plan, Shot, clips_of, tidy
from tests.test_scenes import _episode_of_three, book, session  # noqa: F401  (fixtures)

PLAN = {
    "language": "ru",
    "setting": "an old water mill at dawn, mist over the river",
    "mood": "quiet, tense",
    "palette": "cold blue dawn, warm lamp light",
    "music": "low strings",
    "subjects": [
        {"name": "Лана", "look": "a young woman with red hair in a red headscarf"},
        {"name": "Мельница", "look": "a wooden water mill with a creaking wheel"},
    ],
    "shots": [
        {
            "start": 0,
            "end": 5,
            "shot_size": "wide",
            "camera": "slow push in",
            "action": "The mill in the mist.",
            "on_screen": ["Мельница"],
            "references": [],
            "sound": "water, creaking wheel",
            "script": "Мельница на рассвете.",
        },
        {
            "start": 5,
            "end": 10,
            "shot_size": "medium",
            "camera": "static",
            "action": "The woman waits inside.",
            "on_screen": ["Лана"],
            "references": [2, 1, 99],
            "lines": [{"text": "Внутри его ждала Лана", "narration": True}],
            "script": "Лана ждёт.",
        },
        {
            "start": 10,
            "end": 14,
            "shot_size": "close-up",
            "camera": "orbital shot",
            "action": "She holds out a silver key.",
            "on_screen": ["Лана"],
            "references": [1],
            "lines": [{"speaker": "Лана", "text": "Держи, это твой ключ"}],
            "script": "Ключ.",
        },
        {
            "start": 14,
            "end": 20,
            "shot_size": "wide",
            "camera": "crane shot",
            "action": "They leave the mill.",
            "on_screen": ["Лана"],
            "references": [1],
            "script": "Уходят.",
        },
    ],
}


class PlanModel:
    request_overhead = 0

    def __init__(self):
        self.system = self.context = ""

    def invoke_json(self, operation, messages, schema):
        assert operation == "scene_export"
        self.system, self.context = messages[0].content, messages[1].content
        return schema.model_validate(PLAN)


def _scene(client, session, book):  # noqa: F811 (fixtures from test_scenes)
    made = client.post(
        f"/api/chapters/{book.mill.id}/scenes",
        json={"paragraph_from": 0, "paragraph_to": 3, "title": "Ключ"},
    ).json()
    return session.get(Scene, made["id"])


def test_shots_stay_inside_the_video_and_clips_stay_short():
    shot = {"action": "x", "shot_size": "", "camera": ""}
    plan = Plan(
        shots=[
            Shot(start=8, end=30, references=[1, 7, 1], **shot),  # longer than a clip
            Shot(start=0, end=8, **shot),
            Shot(start=40, end=50, **shot),  # after the end of the video
        ]
    )
    tidied = tidy(plan, duration=24, pictures=3)
    assert [(s.start, s.end) for s in tidied.shots] == [(0, 8), (8, 23)]
    assert tidied.shots[1].references == [1]
    assert all(s.end - s.start <= CLIP_SECONDS for s in tidied.shots)
    groups = clips_of(tidied.shots)
    assert [len(g) for g in groups] == [1, 1]  # 0-8 and 8-23 do not fit in one clip


def test_a_line_counts_as_the_books_only_if_it_stands_in_the_text():
    text = "Внутри его ждала Лана в красном платке."
    assert export.verified(Line(text="внутри его ждала Лана"), text)
    assert not export.verified(Line(text="Держи, это твой ключ"), text)


def test_export_archive_holds_clips_pictures_plan_and_instructions(client, session, book):  # noqa: F811 (fixtures from test_scenes)
    scene = _scene(client, session, book)
    options = ExportOptions(duration=20, aspect="9:16", effects="falling dust", images_per_clip=1)
    model = PlanModel()
    plan, pool = export.plan_scene(session, model, book, scene, book.mill, options)
    assert "20 seconds long, format 9:16" in model.system
    assert "Visual effects wanted: falling dust" in model.context
    assert "red" not in model.system  # appearance comes from the facts in the context only
    assert "рыжие волосы" in model.context

    data = export.export_archive(session, book, scene, book.mill, plan, pool, options)
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        names = set(bundle.namelist())
        manifest = json.loads(bundle.read("scene.json"))
        first = bundle.read("clips/clip01.txt").decode()
        start_here = bundle.read("START_HERE.md").decode()
        script = bundle.read("script.md").decode()
    assert {
        "START_HERE.md",
        "scene.json",
        "script.md",
        "clips/clip01.txt",
        "clips/clip02.txt",
    } <= names
    assert manifest["size"] == [1080, 1920] and manifest["duration"] == 20
    assert [(c["start"], c["end"]) for c in manifest["clips"]] == [(0, 14), (14, 20)]
    # One picture per clip was asked for: the first wanted one, people first.
    assert [len(c["images"]) for c in manifest["clips"]] == [1, 1]
    assert manifest["clips"][0]["images"][0]["tag"] == "@Image1"
    for clip in manifest["clips"]:
        for image in clip["images"]:
            assert image["file"] in names
    # The made-up line is flagged; the narrator's line is the book's own.
    lines = [line for shot in manifest["shots"] for line in shot["lines"]]
    assert [(line["narration"], line["verified"]) for line in lines] == [
        (True, True),
        (False, False),
    ]
    assert "@Image1 - strict identity reference for Лана" in first
    assert "a young woman with red hair in a red headscarf" in first
    assert "[0:05-0:10] medium, static." in first
    assert first.rstrip().endswith("4K cinematic.")
    assert "Format: 9:16, 14 seconds" in first
    assert "Effects: falling dust" in first
    assert "1080x1920" in start_here and "Remotion" in start_here
    assert "Лана: «Держи, это твой ключ»" in script


def test_export_api_asks_for_a_model_and_a_known_format(client, session, book):  # noqa: F811 (fixtures from test_scenes)
    scene = _scene(client, session, book)
    url = f"/api/scenes/{scene.id}/export"
    assert client.post(url, json={"aspect": "4:3"}).status_code == 422
    assert client.post(url, json={"duration": 2}).status_code == 422
    assert client.post(url, json={}).status_code == 409  # no text model chosen


def _finished(client, url):
    """Дожидается результата через тот же запрос, что и открытая страница."""
    deadline = time.monotonic() + 10
    while (job := client.get(f"{url}/job").json())["running"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return job


def test_every_scene_of_an_episode_archive_has_a_shot_plan(client, session, book, monkeypatch):  # noqa: F811
    """Оценка и скачивание бесплатны, фоновая работа дополняет только недостающий план."""

    first = _scene(client, session, book)
    second = splitting.mark_scene(session, book.mill, 4, 4, "Вечер")
    episodes.group_scenes(session, first, [second.id])
    monkeypatch.setattr("app.api.scenes._text_model", lambda *a: PlanModel())
    exported = client.post(f"/api/scenes/{first.id}/export", json={"duration": 10})
    assert exported.status_code == 200
    session.expire_all()
    assert session.get(Scene, first.id).shot_plan["plan"]["shots"]

    calls = []
    started = threading.Event()
    resume = threading.Event()

    class Counting(PlanModel):
        def invoke_json(self, operation, messages, schema):
            calls.append(estimate_tokens("".join(m.content for m in messages)))
            started.set()
            assert resume.wait(10)
            return super().invoke_json(operation, messages, schema)

    monkeypatch.setattr("app.scenes.export.TextModel", lambda *a: Counting())
    episode = session.get(Scene, first.id).episode_id
    url = f"/api/episodes/{episode}/archive"
    estimate = client.get(f"{url}/estimate").json()
    assert estimate["requests"] == 1 and estimate["output_tokens"] > 0
    partial = client.get(url)
    assert partial.status_code == 200 and not calls
    with zipfile.ZipFile(io.BytesIO(partial.content)) as bundle:
        assert sum(name.endswith("shot_plan.json") for name in bundle.namelist()) == 1
    session.refresh(second)
    assert not second.shot_plan
    assert client.post(f"{url}?max_requests=0").json()["detail"] == "archive_changed"
    assert client.get(f"{url}/job").json() is None
    try:
        job = client.post(f"{url}?max_requests=1").json()
        assert job["kind"] == "archive" and started.wait(5)
        progress = client.get(f"{url}/job").json()
        assert (progress["done"], progress["total"], progress["detail"]) == (0, 1, second.title)
        assert client.post(url).json()["detail"] == "job_running"
    finally:
        resume.set()
    job = _finished(client, url)
    assert (job["done"], job["result"], job["error"]) == (1, episode, "")
    assert client.get(f"{url}/estimate").json()["requests"] == 0
    response = client.get(url)
    assert response.status_code == 200 and calls == [estimate["input_tokens"]]
    bundle = zipfile.ZipFile(io.BytesIO(response.content))
    plans = [n for n in bundle.namelist() if n.endswith("shot_plan.json")]
    assert len(plans) == 2
    assert json.loads(bundle.read(plans[0]))["shots"]


@pytest.mark.parametrize("failure", [BadModelOutput("invalid"), TimeoutError(), Plan(shots=[])])
def test_archive_skips_only_the_failed_plan(client, session, book, monkeypatch, failure):  # noqa: F811
    """Сбой в середине сохраняет обе соседние сцены, повтор нужен только для пропуска."""
    first, second, _ = _episode_of_three(session, book)
    second.prompt = "Prompt two."
    session.commit()
    episode_url = f"/api/episodes/{first.episode_id}"
    url = f"{episode_url}/archive"
    plan = Plan.model_validate(PLAN)
    model = Mock()
    model.invoke_json.side_effect = [plan, failure, plan, plan]
    monkeypatch.setattr(export, "TextModel", lambda *args: model)

    assert client.get(episode_url).json()["archive_partial"] is False
    assert client.post(url).status_code == 200
    job = _finished(client, url)
    assert (job["error"], job["step"], job["done"], job["total"]) == ("", "partial", 3, 3)
    assert client.get(episode_url).json()["archive_partial"] is True
    with zipfile.ZipFile(io.BytesIO(client.get(url).content)) as bundle:
        assert "scene_01_raz/shot_plan.json" in bundle.namelist()
        assert "scene_03_tri/shot_plan.json" in bundle.namelist()
        assert "scene_02_dva/shot_plan.json" not in bundle.namelist()
        assert bundle.read("scene_02_dva/prompt.txt") == b"Prompt two."
        assert b"scene_02_dva/: no saved shot plan" in bundle.read("README.txt")
    assert client.get(f"{url}/estimate").json()["requests"] == 1
    assert model.invoke_json.call_count == 3
    assert client.post(f"{url}?max_requests=1").status_code == 200
    retry = _finished(client, url)
    assert (retry["error"], retry["step"], retry["done"]) == ("", "plan", 1)
    assert client.get(episode_url).json()["archive_partial"] is False
    assert client.get(f"{url}/estimate").json()["requests"] == 0
    assert model.invoke_json.call_count == 4


def test_failed_plan_keeps_concurrent_export(client, session, book, monkeypatch):  # noqa: F811
    """Если сцену уже экспортировали отдельно, отказ модели не затирает готовый план."""
    first = _scene(client, session, book)
    second = splitting.mark_scene(session, book.mill, 4, 4, "Вечер")
    episode = episodes.group_scenes(session, first, [second.id])
    url = f"/api/episodes/{episode.id}"
    plan = Plan.model_validate(PLAN)
    first_id = first.id

    def finish_elsewhere(*args):
        """Другая сессия сохраняет первый план, пока готовится архив."""
        with Session(get_engine()) as other:
            scene = other.get(Scene, first_id)
            if not scene.shot_plan:
                export.keep_plan(other, scene, plan, ExportOptions())
        raise TimeoutError

    model = Mock()
    model.invoke_json.side_effect = finish_elsewhere
    monkeypatch.setattr(export, "TextModel", lambda *args: model)
    assert client.post(f"{url}/archive").status_code == 200
    job = _finished(client, f"{url}/archive")
    assert (job["error"], job["step"]) == ("", "partial")
    session.refresh(first)
    assert first.shot_plan["plan"]["shots"]
    assert client.get(url).json()["archive_partial"] is True
    export.keep_plan(session, second, plan, ExportOptions())
    assert client.get(url).json()["archive_partial"] is False


def test_private_text_stops_export_and_archive_job(client, session, book, monkeypatch):  # noqa: F811
    """Текст из другой, закрытой главы попал в пожелания к доступной сцене."""
    first = _scene(client, session, book)
    second = splitting.mark_scene(session, book.mill, 4, 4, "Финал")
    episode = episodes.group_scenes(session, first, [second.id])
    book.early.set_text("Эту строку нельзя отправлять в модель.")
    book.early.private = True
    second.prompt = book.early.text
    session.commit()
    sent = []

    def local_model(self, own, project_id, task):
        """Оставляет настоящую проверку закрытых глав, без подключения к провайдеру."""
        self._setup(own, project_id, task, Connection(name="test"), "local")

    def answer(self, messages):
        from langchain_core.messages import AIMessage

        sent.append(messages)
        return AIMessage(content=json.dumps(PLAN))

    monkeypatch.setattr(TextModel, "__init__", local_model)
    monkeypatch.setattr(TextModel, "_build", lambda self: None)
    monkeypatch.setattr(TextModel, "_ask", answer)
    response = client.post(f"/api/scenes/{second.id}/export", json={})
    assert (response.status_code, response.json()["detail"]) == (403, "chapter_private")
    assert not sent
    url = f"/api/episodes/{episode.id}/archive"
    assert client.post(url).status_code == 200
    job = _finished(client, url)
    assert (job["error"], job["done"], job["total"]) == ("chapter_private", 1, 2)
    assert len(sent) == 1
    assert client.get(f"{url}/estimate").json()["requests"] == 1
    book.mill.private = True
    session.commit()
    assert client.get(f"{url}/estimate").json()["requests"] == 0
    assert client.get(url).status_code == 200
    assert len(sent) == 1


def test_a_clip_takes_as_many_pictures_as_it_needs():
    """Owner's notes 05.12, item 155: the number of pictures is not asked; a clip takes those
    its shots name, up to what a video service accepts."""
    assert ExportOptions().images_per_clip == export.IMAGE_LIMIT == 9


def test_the_plan_follows_the_wishes_said_in_the_scene_dialogue(client, session, book):  # noqa: F811 (fixtures from test_scenes)
    """Owner's notes 05.12, item 155: effects, palette, mood and wishes are said in the
    dialogue that builds the video prompt; the export plan follows that prompt and them."""
    scene = _scene(client, session, book)
    scene.prompt = "Shot 1 (0-5s): dust in a beam of light, cold blue palette."
    scene.chat = [
        {"role": "user", "kind": "text", "text": "добавь замедление"},
        {"role": "assistant", "kind": "prompt", "text": "", "prompt": scene.prompt},
    ]
    session.commit()
    model = PlanModel()
    export.plan_scene(session, model, book, scene, book.mill, ExportOptions())
    assert "cold blue palette" in model.context
    assert "добавь замедление" in model.context
