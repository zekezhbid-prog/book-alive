import threading
import time

import pytest
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import (
    Chapter,
    ChapterExtraction,
    Entity,
    EntityFact,
    Project,
    ReviewRun,
    text_hash,
)
from app.review import checks, continuity, prompts, service, typography
from app.review.remarks import Remark

FIRST = "Лана шла по дороге.\n\nУ неё были голубые глаза и красный платок."
SECOND = "Лана вошла в дом.\n\nЕё карие глаза блестели."


class FakeModel:
    def __init__(self, *replies: dict):
        self.replies = list(replies)
        self.operations: list[str] = []

    def invoke_json(self, operation, messages, schema):
        self.operations.append(operation)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return schema.model_validate(reply)


@pytest.fixture
def session(client):
    with Session(get_engine(), expire_on_commit=False) as db:
        yield db


@pytest.fixture
def book(session):
    project = Project(title="Тест", mode="writer")
    for position, (title, text) in enumerate([("Дорога", FIRST), ("Дом", SECOND)]):
        project.chapters.append(
            Chapter(position=position, title=title, text=text, content_hash=text_hash(text))
        )
    session.add(project)
    session.commit()
    return project


def finished(client, path):
    """The job of a page once it has ended."""
    deadline = time.monotonic() + 30
    while (job := client.get(path).json())["running"] and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not job["running"]
    return job


def test_remark_with_unverifiable_quote_is_dropped(book):
    chapter = book.chapters[0]
    model = FakeModel(
        {
            "remarks": [
                {"paragraph": 1, "quote": "голубые глаза", "category": "other", "problem": "p"},
                {"paragraph": 0, "quote": "этого нет в тексте", "problem": "выдумка"},
            ]
        }
    )
    remarks = service.check_text(model, chapter, service.KIND_EDITORIAL)
    assert len(remarks) == 1
    assert remarks[0].places[0].paragraph == 1
    assert model.operations == ["review_editorial"]


def test_wrong_paragraph_number_is_corrected_by_the_quote(book):
    model = FakeModel({"remarks": [{"paragraph": 0, "quote": "красный платок", "problem": "p"}]})
    remarks = service.check_text(model, book.chapters[0], service.KIND_GRAMMAR)
    assert remarks[0].places[0].paragraph == 1


def test_long_chapter_goes_in_several_calls():
    paragraphs = ["слово " * 100] * 30
    pieces = service.windows(paragraphs, limit=6000)
    assert len(pieces) > 1
    assert [i for piece in pieces for i in piece] == list(range(30))


def test_contradictions_cite_both_chapters(session, book):
    hero = Entity(project_id=book.id, kind="character", name="Лана")
    for chapter, text, quote in [
        (book.chapters[0], "голубые глаза", "голубые глаза"),
        (book.chapters[1], "карие глаза", "карие глаза"),
    ]:
        hero.facts.append(
            EntityFact(
                chapter_id=chapter.id,
                chapter_hash=chapter.content_hash,
                category="permanent",
                text=text,
                quote=quote,
                paragraph=1,
            )
        )
    session.add(hero)
    session.commit()
    model = FakeModel(
        {
            "contradictions": [
                {"facts": [1, 2], "problem": "цвет глаз"},
                {"facts": [1], "problem": "x"},
            ]
        }
    )
    remarks = service.check_contradictions(session, model, book)
    assert len(remarks) == 1  # a single-fact "contradiction" is dropped
    assert [p.chapter_title for p in remarks[0].places] == ["Дорога", "Дом"]


def test_review_api_is_for_writer_projects_only(client, session, book):
    book.mode = "reader"
    session.commit()
    answer = client.post(f"/api/projects/{book.id}/review", json={"kind": "contradictions"})
    assert answer.status_code == 409
    assert answer.json()["detail"] == "reader_mode_readonly"


def test_review_api_needs_a_configured_model(client, book):
    answer = client.post(
        f"/api/projects/{book.id}/review",
        json={"kind": "grammar", "chapter_ids": [book.chapters[0].id]},
    )
    assert answer.status_code == 409
    assert answer.json()["detail"] == "text_model_not_configured"


# ---------- ticks, languages, checks without a model ----------


def test_language_is_found_from_the_letters():
    assert checks.detect_language("Лана шла по дороге и щурилась. " * 5) == "ru"
    assert checks.detect_language("Лана ішла па дарозе і ўсміхалася. " * 5) == "be"
    assert checks.detect_language("Lana walked down the road. " * 5) == "en"
    assert checks.detect_language("12345") == "ru"  # too little text: the default


def test_russian_items_are_offered_only_for_russian_books():
    ru = {c.id for c in checks.offered("ru")}
    be = {c.id for c in checks.offered("be")}
    assert {"typography_ru", "participle_ru", "spelling"} <= ru
    assert "spelling" in be and not any(i.endswith("_ru") for i in be)


def test_chosen_falls_back_to_defaults_and_drops_foreign_items():
    defaults = checks.chosen("editorial", "ru", None)
    assert all(c.default for c in defaults) and defaults
    picked = checks.chosen("grammar", "be", ["spelling", "typography_ru", "nonsense"])
    assert [c.id for c in picked] == ["spelling"]


def test_prompt_lists_only_the_ticked_items():
    items = checks.chosen("editorial", "ru", ["participle_ru"])
    text = prompts.editorial([c.instruction for c in items], ["participle"])
    assert "Подъезжая" in text and "clichés" not in text


def test_typography_finds_and_fixes_russian_typesetting():
    text = '- Привет , - сказал он. "Ну..."  Да.\n\nВторой абзац - тоже.'
    found = typography.typography_findings(text.split("\n\n"))
    problems = " ".join(f.problem for f in found)
    for word in ("кавычки", "дефиса", "тире", "многоточия", "пробелы", "Пробел перед"):
        assert word in problems
    for f in found:
        assert f.quote in text.split("\n\n")[f.paragraph]
    assert (
        typography.fix_typography(text)
        == "— Привет, — сказал он. «Ну…» Да.\n\nВторой абзац — тоже."
    )


def test_yo_is_flagged_where_the_book_uses_it_elsewhere():
    known = typography.yo_words(["Он ещё шёл. Всё было тихо."])
    assert "все" not in known  # все/всё are different words
    found = typography.yo_findings(["Он еще шел домой."], known)
    assert {target for target, _ in found} == {"ещё", "шёл"}


def test_rhythm_finds_three_openings_in_a_row():
    found = typography.rhythm_findings(["Он встал. Он вышел. Он закурил. Ночь."], "ru")
    assert len(found) == 1 and "«он»: 3" in found[0].problem


def test_code_checks_run_without_a_model(client, session, book):
    book.chapters[0].text = 'Она сказала: "да".'
    session.commit()
    answer = client.post(
        f"/api/projects/{book.id}/review",
        json={
            "kind": "grammar",
            "chapter_ids": [book.chapters[0].id],
            "checks": ["typography_ru"],
        },
    )
    assert answer.status_code == 200
    job = finished(client, f"/api/projects/{book.id}/review/job")
    assert job["ai"] is False  # the page does not speak of a slow model
    remarks = client.get(f"/api/projects/{book.id}/review/runs/{job['result']}").json()["remarks"]
    assert remarks and all(r["fixable"] for r in remarks)


def test_checks_api_reports_the_language(client, book):
    answer = client.get(f"/api/projects/{book.id}/review/checks").json()
    assert answer["language"] == "ru"
    assert any(c["id"] == "typography_ru" for c in answer["checks"])


def test_fix_saves_a_version_of_unsaved_work_first(client, session, book):
    from app.services import versions

    versions.commit(session, book, "start")
    book.chapters[0].text = 'Она сказала: "да"...'
    book.chapters[0].content_hash = text_hash(book.chapters[0].text)
    session.commit()
    answer = client.post(
        f"/api/projects/{book.id}/review/fix", json={"chapter_ids": [book.chapters[0].id]}
    ).json()
    assert answer["changed"] == [book.chapters[0].id]
    assert answer["version"] == 2
    session.expire_all()
    assert session.get(Chapter, book.chapters[0].id).text == "Она сказала: «да»…"
    saved = versions.latest_version(session, book.id)
    assert saved.label == "typography"
    assert saved.entries[0].revision.text == 'Она сказала: "да"...'


# ---- whole-book contradictions beyond the card facts ----


def _items(*ids):
    return [checks.BY_ID[i] for i in ids]


def test_new_contradiction_items_are_offered():
    ids = {c.id for c in checks.offered("ru") if c.kind == "contradictions"}
    assert {"name_variants", "timeline", "age", "knowledge", "missing", "revived"} <= ids
    assert checks.BY_ID["missing"].engine == checks.CODE
    assert {c.id for c in checks.CHECKS if c.reads_text} == {
        "timeline",
        "age",
        "knowledge",
        "revived",
    }


def test_chapter_notes_are_read_once_and_quotes_verified(session, book):
    chapter = book.chapters[0]
    model = FakeModel(
        {
            "notes": [
                {"paragraph": 0, "quote": "шла по дороге", "type": "time", "note": "утро"},
                {"paragraph": 1, "quote": "нет такого", "type": "time", "note": "выдумка"},
            ]
        }
    )
    assert continuity.read_notes(session, model, book, chapter) is True
    assert continuity.read_notes(session, model, book, chapter) is False  # same text: cached
    assert model.operations == ["review_notes"]
    notes = continuity.stored_notes(session, book)[chapter.id]
    assert [n.note for n in notes] == ["утро"]
    # Changed text: the old notes no longer count.
    chapter.text += "\n\nНаступила ночь."
    chapter.content_hash = text_hash(chapter.text)
    session.commit()
    assert chapter.id not in continuity.stored_notes(session, book)


def test_timeline_compares_notes_of_both_chapters(session, book):
    for chapter, quote, note in [
        (book.chapters[0], "шла по дороге", "через два дня"),
        (book.chapters[1], "вошла в дом", "прошла неделя"),
    ]:
        session.add(
            ChapterExtraction(
                project_id=book.id,
                chapter_id=chapter.id,
                kind=continuity.NOTES_KIND,
                chapter_hash=chapter.content_hash,
                payload={
                    "version": prompts.NOTES_VERSION,
                    "notes": [{"paragraph": 0, "quote": quote, "type": "time", "note": note}],
                },
            )
        )
    session.commit()
    model = FakeModel(
        {"contradictions": [{"check": "timeline", "facts": [1, 2], "problem": "не сходится"}]}
    )
    remarks = service.check_contradictions(session, model, book, _items("timeline"))
    assert len(remarks) == 1
    assert remarks[0].category == "timeline"
    assert [p.quote for p in remarks[0].places] == ["шла по дороге", "вошла в дом"]
    assert model.operations == ["review_continuity"]


def test_name_variants_need_both_spellings_in_the_text(session, book):
    book.chapters[1].text = "Ланa вошла в дом.\n\nЛане было весело. Лана Гельга."
    session.add(Entity(project_id=book.id, kind="character", name="Лана", aliases=["Ланта"]))
    session.commit()
    model = FakeModel(
        {
            "variants": [
                {"names": ["Лана", "Ланта"], "problem": "два написания"},  # Ланта not in text
            ]
        }
    )
    assert service.check_contradictions(session, model, book, _items("name_variants")) == []
    book.chapters[0].text = "Ланта шла по дороге."
    session.commit()
    remarks = service.check_contradictions(session, model, book, _items("name_variants"))
    assert [p.chapter_title for p in remarks[0].places] == ["Дом", "Дорога"]


def test_missing_character_found_without_a_model(session):
    project = Project(title="Длинная", mode="writer")
    for n in range(12):
        text = "Мирон пришёл." if n < 4 else "Пусто."
        project.chapters.append(
            Chapter(position=n, title=f"Глава {n + 1}", text=text, content_hash=text_hash(text))
        )
    session.add(project)
    session.commit()
    session.add(Entity(project_id=project.id, kind="character", name="Мирон"))
    session.commit()
    remarks = service.check_contradictions(session, None, project, _items("missing"))
    assert len(remarks) == 1
    assert "Глава 4" in remarks[0].problem and "8" in remarks[0].problem
    assert remarks[0].places[0].chapter_title == "Глава 4"


def test_contradictions_read_notes_chapter_by_chapter(client, session, book, monkeypatch):
    book.chapters[1].private = True
    session.commit()
    calls = []
    monkeypatch.setattr(continuity, "read_notes", lambda s, m, p, c: calls.append(c.id) or True)
    monkeypatch.setattr(service, "check_contradictions", lambda *a: [])
    monkeypatch.setattr("app.api.review.TextModel", lambda *a, **k: object())
    monkeypatch.setattr("app.review.running.TextModel", lambda *a, **k: object())
    for ticks in (["timeline"], ["looks"]):  # card items alone need no reading at all
        answer = client.post(
            f"/api/projects/{book.id}/review", json={"kind": "contradictions", "checks": ticks}
        )
        assert answer.status_code == 200
        assert finished(client, f"/api/projects/{book.id}/review/job")["error"] == ""
    assert calls == [book.chapters[0].id]  # once, and never the closed chapter


# ---- LOR-19: a check goes on without the page ----


def test_a_check_goes_on_and_is_kept_when_the_page_is_gone(client, session, book, monkeypatch):
    """A reloaded page sees the check, its step and its time; the result is in the history."""
    gate = threading.Event()
    reply = {"remarks": [{"paragraph": 1, "quote": "красный платок", "problem": "p"}]}

    class Slow(FakeModel):
        def invoke_json(self, operation, messages, schema):
            gate.wait(10)
            return super().invoke_json(operation, messages, schema)

    monkeypatch.setattr("app.api.review.TextModel", lambda *a, **k: object())
    monkeypatch.setattr("app.review.running.TextModel", lambda *a, **k: Slow(reply))
    url = f"/api/projects/{book.id}/review"
    body = {
        "kind": "grammar",
        "chapter_ids": [c.id for c in book.chapters],
        "checks": [c.id for c in checks.offered("ru") if c.kind == "grammar" and c.engine == "ai"],
    }
    assert client.get(f"{url}/job").json() is None
    started = client.post(url, json=body).json()
    deadline = time.monotonic() + 10
    while (job := client.get(f"{url}/job").json())["step"] == "" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert (job["id"], job["running"], job["kind"]) == (started["id"], True, "grammar")
    assert (job["step"], job["done"], job["total"], job["detail"]) == ("chapter", 0, 2, "Дорога")
    assert job["seconds"] >= 0
    assert job["ai"] is True
    # The same check is not started twice over.
    again = client.post(url, json=body)
    assert (again.status_code, again.json()["detail"]) == (409, "job_running")

    # A chapter closed for AI while the check goes on is not read.
    session.get(Chapter, book.chapters[1].id).private = True
    session.commit()
    gate.set()
    job = finished(client, f"{url}/job")
    (kept,) = client.get(f"{url}/runs").json()
    assert (kept["id"], kept["count"]) == (job["result"], 1)
    assert kept["chapter_ids"] == [book.chapters[0].id]


def test_a_failed_check_says_why_and_can_be_started_again(client, book, monkeypatch):
    class Broken:
        def invoke_json(self, *args):
            raise RuntimeError("rate limit")

    monkeypatch.setattr("app.api.review.TextModel", lambda *a, **k: object())
    monkeypatch.setattr("app.review.running.TextModel", lambda *a, **k: Broken())
    url = f"/api/projects/{book.id}/review"
    body = {"kind": "editorial", "chapter_ids": [book.chapters[0].id]}
    for _ in range(2):
        assert client.post(url, json=body).status_code == 200
        job = finished(client, f"{url}/job")
        assert (job["error"], job["result"]) == ("provider_error: rate limit", "")
    assert client.get(f"{url}/runs").json() == []


# ---- beta reader ----


class FakeTextModel:
    def __init__(self, reply):
        self.reply = reply
        self.messages = []

    def invoke(self, operation, messages):
        self.messages.append(messages)
        return self.reply


def test_beta_review_is_kept_with_the_chapter(client, session, book, monkeypatch):
    session.add(
        Entity(project_id=book.id, kind="character", name="Лана", summary="Княжна. Смелая.")
    )
    session.commit()
    fake = FakeTextModel("## Что понравилось\n**Платок** запомнился.")
    monkeypatch.setattr("app.api.review.TextModel", lambda *a, **k: fake)
    monkeypatch.setattr("app.review.running.TextModel", lambda *a, **k: fake)
    chapter = book.chapters[1]
    answer = client.post(
        f"/api/projects/{book.id}/beta",
        json={
            "chapter_ids": [chapter.id],
            "reader": "critic",
            "tone": "honest",
            "asks": ["liked", "x"],
        },
    )
    assert answer.status_code == 200
    job = finished(client, f"/api/projects/{book.id}/beta/job")
    (data,) = client.get(f"/api/projects/{book.id}/beta").json()
    assert data["id"] == job["result"]
    assert data["text"] == "Что понравилось\nПлаток запомнился."  # Markdown stripped
    assert data["asks"] == ["liked"] and data["reader"] == "critic" and not data["outdated"]
    system, human = fake.messages[0]
    assert "critic" in system.content and "what you liked" in system.content
    assert "boring" not in system.content
    assert "chapter 2 of 2" in human.content and "Лана: Княжна" in human.content
    assert "Дорога" in human.content  # the title of the chapter before

    chapter.text += "\n\nНовое."
    chapter.content_hash = text_hash(chapter.text)
    session.commit()
    listed = client.get(f"/api/projects/{book.id}/beta").json()
    assert [r["outdated"] for r in listed] == [True]
    assert client.delete(f"/api/projects/{book.id}/beta/{data['id']}").status_code == 204
    assert client.get(f"/api/projects/{book.id}/beta").json() == []


def test_several_chapters_get_one_review_of_the_whole_book(client, session, book, monkeypatch):
    class Reader(FakeTextModel):
        def invoke(self, operation, messages):
            super().invoke(operation, messages)
            whole = "whole read" in messages[0].content
            return "## Общее впечатление\nВ главе 2 платок сработал." if whole else self.reply

    fake = Reader("Заметки: платок, дорога.")
    monkeypatch.setattr("app.api.review.TextModel", lambda *a, **k: fake)
    monkeypatch.setattr("app.review.running.TextModel", lambda *a, **k: fake)
    ids = [c.id for c in book.chapters]
    answer = client.post(
        f"/api/projects/{book.id}/beta",
        json={"chapter_ids": ids, "reader": "fan", "tone": "soft"},
    )
    assert answer.status_code == 200
    job = finished(client, f"/api/projects/{book.id}/beta/job")
    assert (job["error"], job["step"], job["done"], job["total"]) == ("", "writing", 2, 3)
    (data,) = client.get(f"/api/projects/{book.id}/beta").json()
    assert data["text"] == "Общее впечатление\nВ главе 2 платок сработал."
    assert data["chapter_id"] == "" and data["chapter_ids"] == ids and not data["outdated"]
    # Private notes on each chapter, then the review from them.
    assert len(fake.messages) == 3
    system, human = fake.messages[-1]
    assert "whole" in system.content and "Дорога" in human.content and "Дом" in human.content
    assert human.content.count("Заметки: платок") == 2

    book.chapters[0].text += "\n\nНовое."
    book.chapters[0].content_hash = text_hash(book.chapters[0].text)
    session.commit()
    listed = client.get(f"/api/projects/{book.id}/beta").json()
    assert [(r["id"], r["outdated"]) for r in listed] == [(data["id"], True)]


def test_a_chapter_changed_while_the_next_is_read_makes_the_review_outdated(
    client, book, monkeypatch
):
    """LOR-19: the review is of the texts read, not of those there are at its end."""
    first = book.chapters[0].id

    class Reader(FakeTextModel):
        def invoke(self, operation, messages):
            super().invoke(operation, messages)
            if len(self.messages) == 2:  # the second chapter is being read
                with Session(get_engine()) as author:
                    chapter = author.get(Chapter, first)
                    chapter.text += "\n\nНовое."
                    chapter.content_hash = text_hash(chapter.text)
                    author.commit()
            return self.reply

    fake = Reader("Заметки.")
    monkeypatch.setattr("app.api.review.TextModel", lambda *a, **k: fake)
    monkeypatch.setattr("app.review.running.TextModel", lambda *a, **k: fake)
    url = f"/api/projects/{book.id}/beta"
    client.post(url, json={"chapter_ids": [c.id for c in book.chapters]})
    assert finished(client, f"{url}/job")["error"] == ""
    assert [r["outdated"] for r in client.get(url).json()] == [True]


# ---------------------------------------------------------------- numbers by chapter

from app.review import stats


def test_sentences_end_on_marks_with_closing_quotes():
    found = stats.sentences("Он ушёл. «Куда?» — спросила она… И всё!")
    assert found == ["Он ушёл.", "«Куда?» — спросила она…", "И всё!"]


def test_dialogue_counts_the_lines_but_not_the_authors_words():
    line = "— Иду домой, — сказал Пётр. — Жди меня."
    assert stats.dialogue_words(line, "ru") == 4  # «Иду домой» + «Жди меня»
    assert stats.dialogue_words("Он прочёл «Войну и мир» за ночь.", "ru") == 0
    assert stats.dialogue_words("Она сказала: «Я сюда больше не приду».", "ru") == 5
    assert stats.dialogue_words('"I will not come back here," she said.', "en") == 6


def test_chapter_numbers_skip_service_words():
    text = (
        "Лана шла по дороге и думала о доме. Дорога была длинной.\n\n"
        "— Лана, иди сюда, — позвал отец. — Дорога ждёт.\n\n"
        "И она пошла по дороге, потому что дорога вела домой, и Лана это знала давно."
    )
    chapter, _ = stats.chapter_stats("c1", "Дорога", text, "ru")
    assert chapter.paragraphs == 3
    assert chapter.sentences == 5
    assert chapter.longest[0].paragraph == 2
    top = {w.word: w.count for w in chapter.top_words}
    assert top["лана"] == 3
    assert "что" not in top and "она" not in top
    assert 0 < chapter.dialogue < 0.3


def test_stats_api_gives_every_chapter_and_the_book(client, session, book):
    answer = client.get(f"/api/projects/{book.id}/review/stats")
    assert answer.status_code == 200
    data = answer.json()
    assert [c["title"] for c in data["chapters"]] == ["Дорога", "Дом"]
    assert data["words"] == sum(c["words"] for c in data["chapters"])
    assert data["language"] == "ru"
    assert data["chapters"][0]["longest"][0]["paragraph"] == 1


def test_stats_of_an_empty_chapter_are_zero():
    chapter, _ = stats.chapter_stats("c", "", "", "ru")
    assert (chapter.words, chapter.sentences, chapter.avg_sentence, chapter.dialogue) == (
        0,
        0,
        0.0,
        0.0,
    )


# ---------------------------------------------------------------- kept check results


def test_check_results_are_kept_and_can_be_reopened(client, session, book):
    first, second = (c.id for c in book.chapters)
    remark = {
        "category": "typography",
        "problem": "Прямые кавычки",
        "places": [{"chapter_id": first, "chapter_title": "Дорога", "quote": '"да"'}],
        "fixable": True,
    }
    base = f"/api/projects/{book.id}/review/runs"
    kept = ReviewRun(
        project_id=book.id,
        kind="grammar",
        chapter_ids=[first, second],
        checks=["typography_ru"],
        remarks=[Remark(**remark).model_dump()],
    )
    session.add_all([kept, ReviewRun(project_id=book.id, kind="editorial", chapter_ids=[first])])
    session.commit()
    run = client.get(f"{base}/{kept.id}").json()
    assert run["remarks"][0]["problem"] == "Прямые кавычки" and run["created_at"]

    listed = client.get(base, params={"kind": "grammar"}).json()
    assert [(r["id"], r["count"], r["chapter_ids"]) for r in listed] == [
        (run["id"], 1, [first, second])
    ]
    assert "remarks" not in listed[0]  # the list stays light; one run is opened by its id
    assert len(client.get(base).json()) == 2

    opened = client.get(f"{base}/{run['id']}").json()
    assert opened["remarks"] == run["remarks"] and opened["checks"] == ["typography_ru"]

    # "Fix all" corrected the typesetting: the kept result no longer offers it.
    kept = client.put(f"{base}/{run['id']}", json={"remarks": []})
    assert kept.status_code == 200 and kept.json()["remarks"] == []
    assert client.get(base, params={"kind": "grammar"}).json()[0]["count"] == 0

    assert client.delete(f"{base}/{run['id']}").status_code == 204
    assert client.get(f"{base}/{run['id']}").status_code == 404
    assert len(client.get(base).json()) == 1


# ---- LOR-39: what a check would cost, before it starts ----


def test_check_estimate_counts_the_calls_the_check_makes(session, book):
    book.chapters[0].set_text("\n\n".join(["Лана шла по дороге и молчала. " * 60] * 9))
    book.chapters[1].private = True
    session.commit()
    items = _items("spelling", "typography_ru")
    ids = [c.id for c in book.chapters]
    cost = service.estimate(session, book, "grammar", ids, items)
    model = FakeModel({"remarks": []})
    service.check_text(model, book.chapters[0], "grammar", items)
    assert cost.requests == len(model.operations) > 1
    assert (cost.chapters, cost.cached) == (1, 0)  # the closed chapter is not counted
    assert cost.input_tokens > len(book.chapters[0].text) / 4 and cost.output_tokens > 0
    # Items counted here ask nothing of a model.
    assert service.estimate(session, book, "grammar", ids, _items("typography_ru")).requests == 0


def test_contradictions_estimate_skips_chapters_already_read(session, book):
    items = _items("timeline")
    before = service.estimate(session, book, "contradictions", [], items)
    assert (before.requests, before.cached) == (3, 0)  # two chapters and the comparison
    note = {"paragraph": 0, "quote": "Лана шла по дороге.", "type": "time", "note": "утро"}
    continuity.read_notes(session, FakeModel({"notes": [note]}), book, book.chapters[0])
    after = service.estimate(session, book, "contradictions", [], items)
    assert (after.requests, after.cached) == (2, 1)


def test_age_estimate_counts_the_facts_of_the_cards(session, book):
    items = _items("age")
    # Both chapters are read and gave no notes: only the cards have something to compare.
    for chapter in book.chapters:
        continuity.read_notes(session, FakeModel({"notes": []}), book, chapter)
    empty = service.estimate(session, book, "contradictions", [], items)
    assert (empty.requests, empty.cached) == (0, 2)

    hero = Entity(project_id=book.id, kind="character", name="Ира")
    hero.facts.append(
        EntityFact(
            chapter_id=book.chapters[0].id,
            chapter_hash=book.chapters[0].content_hash,
            category="permanent",
            text="Ире 14 лет",
        )
    )
    session.add(hero)
    session.commit()
    cost = service.estimate(session, book, "contradictions", [], items)
    model = FakeModel({"contradictions": []})
    service.check_contradictions(session, model, book, items)
    assert model.operations == ["review_continuity"]
    assert cost.requests == 1 and cost.input_tokens > 0
    # No other item looks at the ages on the cards.
    timeline = service.estimate(session, book, "contradictions", [], _items("timeline"))
    assert timeline.requests == 0


def test_estimates_need_no_model(client, book):
    base = f"/api/projects/{book.id}"
    ids = [c.id for c in book.chapters]
    check = client.post(f"{base}/review/estimate", json={"kind": "editorial", "chapter_ids": ids})
    assert check.status_code == 200 and check.json()["requests"] == 2
    one = client.post(f"{base}/beta/estimate", json={"chapter_ids": ids[:1]}).json()
    both = client.post(f"{base}/beta/estimate", json={"chapter_ids": ids}).json()
    assert one["requests"] == 1
    assert both["requests"] == 3  # notes on each chapter, then the review
    assert both["input_tokens"] > one["input_tokens"] > 0
    nothing = client.post(f"{base}/beta/estimate", json={"chapter_ids": []}).json()
    assert nothing["requests"] == 0
