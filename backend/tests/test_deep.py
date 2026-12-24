import pytest
from sqlalchemy.orm import Session

from app.analysis import deep, runner
from app.analysis import entities as analysis
from app.db import get_engine
from app.models import AnalysisRun, Chapter, ChapterExtraction, Entity, Project, text_hash
from tests.test_analysis import FakeModel

CHAPTER_1 = (
    "Ростан вошёл в мельницу. На нём был чёрный плащ.\n\n"
    "У старика была длинная седая борода и шрам через левую бровь."
)
CHAPTER_2 = (
    "Дед снял плащ и надел кольчугу.\n\n"
    "Лана стояла у окна в красном платье. «Нелечка, внучка моя», — соврал дед стражнику."
)

MENTIONS = {
    "Мельница": [
        {"name": "Ростан", "paragraphs": [0, 1]},
        {"name": "старик", "named": False, "paragraphs": [1, 7]},  # 7 does not exist
    ],
    "Дорога": [
        {"name": "Дед", "named": False, "paragraphs": [0, 1]},
        {"name": "Лана", "paragraphs": [1]},
        {"name": "Нелечка", "paragraphs": [1]},
    ],
}

CAST = {
    "beings": [
        {
            "name": "Ростан",
            "sources": [
                {"name": "Ростан"},
                {"name": "старик", "chapters": [1]},
                {"name": "Дед", "chapters": [2]},
            ],
        },
        {"name": "Лана", "sources": [{"name": "Лана"}]},
    ],
    "false_names": [{"name": "Нелечка", "belongs_to": "Лана", "reason": "ложь деда"}],
}

CARDS = {
    "Ростан": {
        "age": "около 70 (оценка)",
        "facts": [
            {
                "category": "permanent",
                "text": "длинная седая борода",
                "quote": "длинная седая борода",
                "chapter": 1,
            },
            {
                "category": "state",
                "text": "чёрный плащ",
                "quote": "На нём был чёрный плащ",
                "chapter": 1,
            },
            {"category": "permanent", "text": "хромает", "quote": "Он сильно хромал", "chapter": 1},
            {
                "category": "profile",
                "text": "дед Ланы",
                "quote": "Нелечка, внучка моя",
                "chapter": 2,
                "doubtful": True,
            },
            {"category": "state", "text": "кольчуга", "quote": "надел кольчугу", "chapter": 1},
        ],
    },
    "Лана": {
        "age": "",
        "facts": [
            {
                "category": "state",
                "text": "красное платье",
                "quote": "в красном платье",
                "chapter": 2,
            }
        ],
    },
}


class DeepModel(FakeModel):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.prompts: list[str] = []

    def invoke_json(self, operation, messages, schema):
        self.calls.append(operation)
        text = messages[-1].content
        self.prompts.append(text)
        if schema is deep.ChapterMentions:
            title = next(t for t in MENTIONS if f'Chapter "{t}"' in text)
            return deep.ChapterMentions.model_validate({"mentions": MENTIONS[title]})
        if schema is deep.Cast:
            return deep.Cast.model_validate(CAST)
        if schema is deep.CardDraft:
            name = text.split("\n")[0].removeprefix("Character: ")
            return deep.CardDraft.model_validate(CARDS[name])
        if schema is deep.Wrong:
            # The cloak is taken off in chapter 2 by the "grandad": say the cloak is wrong.
            numbers = [
                int(line[1 : line.index("]")])
                for line in text.split("\n")
                if line.startswith("[") and "чёрный плащ" in line
            ]
            return deep.Wrong(wrong=numbers)
        self.calls.pop()
        return super().invoke_json(operation, messages, schema)


@pytest.fixture
def session(client):
    with Session(get_engine(), expire_on_commit=False) as db:
        yield db


@pytest.fixture
def project(session):
    book = Project(title="Тест", mode="writer")
    for position, (title, text) in enumerate([("Мельница", CHAPTER_1), ("Дорога", CHAPTER_2)]):
        book.chapters.append(
            Chapter(position=position, title=title, text=text, content_hash=text_hash(text))
        )
    session.add(book)
    session.commit()
    return book


@pytest.fixture(autouse=True)
def small_book(monkeypatch):
    monkeypatch.setattr(runner, "RESTART_PAUSE", 0)
    monkeypatch.setattr(deep, "MAIN_MIN_CHAPTERS", 2)  # Ростан (2 chapters) is main here


def run_deep(session, project, light, strong):
    record = AnalysisRun(
        project_id=project.id,
        kind="character",
        chapter_ids=[c.id for c in project.chapters],
        mode=deep.MODE_DEEP,
    )
    session.add(record)
    session.commit()
    runner.execute(session, record, light, strong)
    return record


def cast(session, project):
    session.expire_all()
    rows = session.query(Entity).filter_by(project_id=project.id, kind="character").all()
    return {e.name: e for e in rows}


def test_cast_merges_names_and_drops_false_ones(session, project):
    record = run_deep(session, project, DeepModel("light"), DeepModel("strong"))
    assert record.status == "done", record.error
    cards = cast(session, project)
    assert set(cards) == {"Ростан", "Лана"}
    # "старик" and "Дед" are words, not names; "Нелечка" is a lie, not Лана's name.
    assert cards["Ростан"].aliases == []
    assert cards["Лана"].aliases == []
    assert not cards["Ростан"].uncertain


def test_card_keeps_only_quoted_sure_facts_of_this_character(session, project):
    run_deep(session, project, DeepModel("light"), DeepModel("strong"))
    facts = {f.text: f for f in cast(session, project)["Ростан"].facts if f.text}
    # Made up quote, doubtful claim, quote from another chapter, and the cloak the check
    # found wrong are all gone.
    assert set(facts) == {"длинная седая борода"}
    assert facts["длинная седая борода"].paragraph == 1


def test_mentions_cover_both_chapters(session, project):
    run_deep(session, project, DeepModel("light"), DeepModel("strong"))
    rostan = cast(session, project)["Ростан"]
    chapters = {f.chapter_id for f in rostan.facts if f.category == analysis.FACT_MENTION}
    assert chapters == {c.id for c in project.chapters}


def test_strong_model_only_for_cast_and_main_cards(session, project):
    light, strong = DeepModel("light"), DeepModel("strong")
    run_deep(session, project, light, strong)
    assert strong.calls.count("cast_characters") == 1
    assert strong.calls.count("card_characters") == 1  # Ростан only
    assert light.calls.count("card_characters") == 1  # Лана
    assert light.calls.count("index_characters") == 2
    assert "index_characters" not in strong.calls


def test_no_main_characters_leaves_strong_model_only_the_cast(session, project, monkeypatch):
    monkeypatch.setattr(deep.settings, "deep_main_limit", 0)
    light, strong = DeepModel("light"), DeepModel("strong")
    record = run_deep(session, project, light, strong)
    assert record.status == "done", record.error
    assert strong.calls == ["cast_characters"]
    assert light.calls.count("card_characters") == 2  # Ростан and Лана


def test_ages_of_main_characters_reach_the_others(session, project):
    light = DeepModel("light")
    run_deep(session, project, light, DeepModel("strong"))
    lana = next(p for p in light.prompts if p.startswith("Character: Лана"))
    assert "Ростан: около 70 (оценка)" in lana


def test_index_is_kept_and_not_read_again(session, project):
    run_deep(session, project, DeepModel("light"), DeepModel("strong"))
    again = DeepModel("light")
    run_deep(session, project, again, DeepModel("strong"))
    assert "index_characters" not in again.calls
    stored = (
        session.query(ChapterExtraction)
        .filter_by(kind=deep.index_kind("character"), project_id=project.id)
        .all()
    )
    assert len(stored) == 2
    # Paragraph 7 of a two-paragraph chapter was dropped.
    first = next(s for s in stored if s.chapter_id == project.chapters[0].id)
    starik = next(m for m in first.payload["mentions"] if m["name"] == "старик")
    assert starik["paragraphs"] == [1]


def test_deep_search_over_chosen_chapters_reads_only_them(session, project):
    # A trial run over a part of the book: the other chapters are neither read nor used.
    record = AnalysisRun(
        project_id=project.id,
        kind="character",
        chapter_ids=[project.chapters[0].id],
        mode=deep.MODE_DEEP,
    )
    session.add(record)
    session.commit()
    light = DeepModel("light")
    runner.execute(session, record, light, DeepModel("strong"))
    assert record.status == "done", record.error
    assert light.calls.count("index_characters") == 1
    rostan = cast(session, project)["Ростан"]
    assert {f.chapter_id for f in rostan.facts} == {project.chapters[0].id}


def test_from_scratch_reads_the_chapters_again(session, project):
    run_deep(session, project, DeepModel("light"), DeepModel("strong"))
    analysis.start_fresh(session, project.id, project.chapters, "character")
    session.commit()
    again = DeepModel("light")
    run_deep(session, project, again, DeepModel("strong"))
    assert again.calls.count("index_characters") == 2


def test_user_card_with_pictures_or_split_stays(session, project):
    session.add(Entity(project_id=project.id, kind="character", name="Призрак", standalone=True))
    session.commit()
    run_deep(session, project, DeepModel("light"), DeepModel("strong"))
    assert "Призрак" in cast(session, project)


def test_namesakes_split_by_chapters():
    names = deep.gather(
        [
            [deep.Mention(name="Цирон", paragraphs=[0])],
            [deep.Mention(name="Цирон", paragraphs=[2])],
        ]
    )
    plans = deep.plan_cards(
        names,
        deep.Cast(
            beings=[
                deep.Being(name="Цирон", sources=[deep.Source(name="Цирон", chapters=[1])]),
                deep.Being(
                    name="Маленький Цирон", sources=[deep.Source(name="Цирон", chapters=[2])]
                ),
            ]
        ),
    )
    places = {p.name: p.places for p in plans}
    assert places == {"Цирон": {0: {0}}, "Маленький Цирон": {1: {2}}}


def test_case_forms_of_one_name_are_one_name():
    names = deep.gather(
        [
            [
                deep.Mention(name="Цирон", paragraphs=[0, 1]),
                deep.Mention(name="Ўзей", paragraphs=[2]),
            ],
            [
                deep.Mention(name="Цирона", paragraphs=[3]),
                deep.Mention(name="Узею", paragraphs=[0]),
            ],
            [
                deep.Mention(name="Цирон", paragraphs=[1]),
                deep.Mention(name="Узей", paragraphs=[3]),
                deep.Mention(name="Ваяводу Зана", paragraphs=[4]),
                deep.Mention(name="бацьку", named=False, paragraphs=[5]),
            ],
            [
                # The model wrote one being twice: one form's paragraphs inside the other's.
                deep.Mention(name="Цирон", paragraphs=[1, 2, 3]),
                deep.Mention(name="Цирона", paragraphs=[2]),
                deep.Mention(name="Узей", paragraphs=[2]),
                deep.Mention(name="Ваявода Зан", paragraphs=[1]),
                deep.Mention(name="бацька", named=False, paragraphs=[0, 2]),
            ],
        ]
    )
    assert {n.name: n.places for n in names.values()} == {
        "Цирон": {0: [0, 1], 1: [3], 2: [1], 3: [1, 2, 3]},
        "Узей": {0: [2], 1: [0], 2: [3], 3: [2]},
        "Ваявода Зан": {2: [4], 3: [1]},
        "бацька": {2: [5], 3: [0, 2]},
    }


def test_case_folding_keeps_apart_what_may_be_two_beings():
    names = deep.gather(
        [
            # Together in one paragraph, each with paragraphs of its own: two beings.
            [
                deep.Mention(name="Аляксандр", paragraphs=[0, 1]),
                deep.Mention(name="Аляксандра", paragraphs=[1, 2]),
            ],
            # A name and a common word are never folded; short stems are never folded.
            [
                deep.Mention(name="Грач", paragraphs=[0]),
                deep.Mention(name="грача", named=False, paragraphs=[1]),
                deep.Mention(name="Ян", paragraphs=[2]),
                deep.Mention(name="Яна", paragraphs=[3]),
            ],
            # A diminutive is another name, not a case: left to the cast.
            [deep.Mention(name="Узейка", paragraphs=[0])],
        ]
    )
    assert {n.name for n in names.values()} == {
        "Аляксандр",
        "Аляксандра",
        "Грач",
        "грача",
        "Ян",
        "Яна",
        "Узейка",
    }


def test_dossier_is_in_story_order_with_neighbours():
    chapter = Chapter(position=0, title="Один", text="а\n\nб\n\nв\n\nг", content_hash="x")
    book = deep.Book([chapter])
    plan = deep.Plan("Х", [], {0: {2}}, True)
    assert deep.dossier(book, plan) == "=== Chapter 1 «Один» ===\n[1] б\n\n[2] в\n\n[3] г"
    # Too long with the neighbours: only the paragraph itself.
    assert deep.dossier(book, plan, limit=30) == "=== Chapter 1 «Один» ===\n[2] в"


def plans_of(mentions, cast):
    return {p.name: p for p in deep.plan_cards(deep.gather(mentions), cast)}


def test_word_given_for_the_whole_book_means_the_being_only_where_it_is_named():
    plans = plans_of(
        [
            [
                deep.Mention(name="Узей", paragraphs=[0]),
                deep.Mention(name="стары", named=False, paragraphs=[1]),
            ],
            [deep.Mention(name="стары", named=False, paragraphs=[3])],
            [deep.Mention(name="стары", named=False, paragraphs=[5, 6])],
        ],
        deep.Cast(
            beings=[
                deep.Being(
                    name="Узей", sources=[deep.Source(name="Узей"), deep.Source(name="стары")]
                )
            ]
        ),
    )
    assert plans["Узей"].places == {0: {0, 1}}
    # Nobody was found for "стары" elsewhere: in chapter 3 he is more than a passing word,
    # so a card in question of that chapter only; in chapter 2 he is mentioned once.
    assert set(plans) == {"Узей", "стары (гл. 3)"}
    assert plans["стары (гл. 3)"].places == {2: {5, 6}}
    assert not plans["стары (гл. 3)"].named


def test_name_given_in_some_chapters_is_no_card_of_its_own_there():
    plans = plans_of(
        [
            [
                deep.Mention(name="Цирон", paragraphs=[0]),
                deep.Mention(name="Урман", paragraphs=[1]),
            ],
            [
                deep.Mention(name="Цирон", paragraphs=[2]),
                deep.Mention(name="Урман", paragraphs=[4]),
            ],
        ],
        deep.Cast(
            beings=[
                deep.Being(
                    name="Цирон",
                    sources=[deep.Source(name="Цирон"), deep.Source(name="Урман", chapters=[1, 2])],
                )
            ]
        ),
    )
    assert set(plans) == {"Цирон"}


def test_crowds_headings_and_lone_words_get_no_card():
    plans = plans_of(
        [
            [
                deep.Mention(name="людзі", named=False, paragraphs=[0]),
                deep.Mention(name="ПИЛИГРИМЫ", paragraphs=[0]),
                deep.Mention(name="маці", named=False, paragraphs=[1]),
                deep.Mention(name="Аўтар Кнігі", paragraphs=[0]),
            ],
            [deep.Mention(name="людзі", named=False, paragraphs=[2])],
        ],
        deep.Cast(not_characters=["людзі"], titles=["Аўтар Кнігі"]),
    )
    assert plans == {}


def test_proper_name_put_among_not_characters_keeps_a_card_in_question():
    # The model is free with not_characters; a proper name that is no title or heading
    # never vanishes, it stays a card marked uncertain.
    plans = plans_of(
        [
            [
                deep.Mention(name="Жук", paragraphs=[0, 1]),
                deep.Mention(name="Аўтар Кнігі", paragraphs=[0]),
                deep.Mention(name="людзі", named=False, paragraphs=[1]),
            ],
        ],
        deep.Cast(not_characters=["Жук", "людзі"], titles=["Аўтар Кнігі"]),
    )
    assert set(plans) == {"Жук"}
    assert plans["Жук"].doubtful
    assert plans["Жук"].named


def test_a_doubtful_card_is_never_a_main_one():
    plan = deep.Plan("Жук", [], {c: {0} for c in range(9)}, True, doubtful=True)
    assert deep.pick_main([plan]) == set()


def test_main_and_other_cards_are_written_side_by_side(session, project, monkeypatch):
    import threading

    seen: set[str] = set()
    light = DeepModel("light")
    original = light.invoke_json

    def spy(operation, messages, schema):
        seen.add(threading.current_thread().name)
        return original(operation, messages, schema)

    monkeypatch.setattr(light, "invoke_json", spy)
    record = run_deep(session, project, light, DeepModel("strong"))
    assert record.status == "done", record.error
    assert any(name.startswith("model") for name in seen)


def test_stop_during_the_final_passes_sends_no_more_requests(session, project):
    from app.llm import parallel

    light, strong = DeepModel("light"), DeepModel("strong")
    original = strong.invoke_json

    def stop_after_first_summary(operation, messages, schema):
        answer = original(operation, messages, schema)
        if operation == "summarize_characters":
            with Session(get_engine()) as other:
                other.get(AnalysisRun, record_id[0]).cancel_requested = True
                other.commit()
            calls_at_stop.extend([len(light.calls), len(strong.calls)])
        return answer

    strong.invoke_json = stop_after_first_summary
    record_id: list[str] = []
    calls_at_stop: list[int] = []
    record = AnalysisRun(
        project_id=project.id,
        kind="character",
        chapter_ids=[c.id for c in project.chapters],
        mode=deep.MODE_DEEP,
    )
    session.add(record)
    session.commit()
    record_id.append(record.id)
    runner.execute(session, record, light, strong)

    assert record.status == "cancelled", record.error
    # Not one request after the stop, from either model.
    assert [len(light.calls), len(strong.calls)] == calls_at_stop
    # What was written before the stop stays, and the shared limit is given back whole.
    assert cast(session, project)["Ростан"].summary
    assert parallel.slots._value == parallel.LIMIT


@pytest.mark.parametrize("stage,field", [("looks", "appearance"), ("temper", "temper")])
@pytest.mark.parametrize("limit", [1, 2])
def test_stop_before_next_parallel_card(session, project, monkeypatch, stage, field, limit):
    """Две карточки одной модели, одно место. Остановка приходит во время первого ответа."""
    import threading

    from app.llm import parallel

    monkeypatch.setattr(deep.settings, "deep_main_limit", 0)
    monkeypatch.setattr(parallel, "LIMIT", limit)
    monkeypatch.setattr(parallel, "slots", threading.BoundedSemaphore(limit))
    for name, quote, chapter in [("Ростан", "вошёл в мельницу", 1), ("Лана", "стояла у окна", 2)]:
        facts = CARDS[name]["facts"]
        profile = {"category": "profile", "text": quote, "quote": quote, "chapter": chapter}
        monkeypatch.setitem(CARDS[name], "facts", [*facts, profile])

    light = DeepModel("light")
    original = light.invoke_json
    operation = f"{stage}_characters"
    project_id = project.id

    def cancel_in_flight(task, messages, schema):
        with parallel.slots:
            answer = original(task, messages, schema)
            if task == operation and light.calls.count(task) == 1:
                with Session(get_engine()) as other:
                    run = other.query(AnalysisRun).filter_by(project_id=project_id).one()
                    assert run.stage_total == 2
                    run.cancel_requested = True
                    other.commit()
            return answer

    light.invoke_json = cancel_in_flight
    if limit == 2:
        parallel.slots.acquire()  # второе место уже занято другим проектом
    try:
        record = run_deep(session, project, light, DeepModel("strong"))
    finally:
        if limit == 2:
            parallel.slots.release()
    assert record.status == "cancelled", record.error
    assert light.calls[light.calls.index(operation) :] == [operation]
    assert sum(bool(getattr(card, field)) for card in cast(session, project).values()) == 1
    for _ in range(limit):
        assert parallel.slots.acquire(blocking=False)
    for _ in range(limit):
        parallel.slots.release()


PLACES = {
    "Мельница": [{"name": "мельница", "named": False, "paragraphs": [0, 1]}],
    "Дорога": [{"name": "окно", "named": False, "paragraphs": [1]}],
}


class PlaceModel(DeepModel):
    def invoke_json(self, operation, messages, schema):
        self.calls.append(operation)
        self.prompts.append(messages[0].content + "\n" + messages[-1].content)
        text = messages[-1].content
        if schema is deep.ChapterMentions:
            title = next(t for t in PLACES if f'Chapter "{t}"' in text)
            return deep.ChapterMentions.model_validate({"mentions": PLACES[title]})
        if schema is deep.Cast:
            # Places answer with "entries" and "dropped", not "beings" and "not_characters".
            return deep.Cast.model_validate(
                {
                    "entries": [{"name": "Мельница", "sources": [{"name": "мельница"}]}],
                    "dropped": ["окно"],
                }
            )
        if schema is deep.CardDraft:
            assert text.startswith("Place: Мельница")
            return deep.CardDraft.model_validate(
                {
                    "facts": [
                        {
                            "category": "permanent",
                            "text": "мельница",
                            "quote": "вошёл в мельницу",
                            "chapter": 1,
                        }
                    ]
                }
            )
        if schema is deep.Wrong:
            return deep.Wrong()
        self.calls.pop()
        return FakeModel.invoke_json(self, operation, messages, schema)


def test_places_get_the_deep_search_with_their_own_prompts(session, project):
    light, strong = PlaceModel("light"), PlaceModel("strong")
    record = AnalysisRun(
        project_id=project.id,
        kind="location",
        chapter_ids=[c.id for c in project.chapters],
        mode=deep.MODE_DEEP,
    )
    session.add(record)
    session.commit()
    runner.execute(session, record, light, strong)
    assert record.status == "done", record.error
    assert light.calls.count("index_locations") == 2
    assert strong.calls.count("cast_locations") == 1
    assert all("characters" not in c for c in light.calls + strong.calls)
    assert all("Characters are living" not in p for p in light.prompts + strong.prompts)
    session.expire_all()
    places = session.query(Entity).filter_by(project_id=project.id, kind="location").all()
    assert [p.name for p in places] == ["Мельница"]
    assert places[0].uncertain  # no proper name: in question, as in the ordinary search
    assert {f.text for f in places[0].facts if f.text} == {"мельница"}
    assert session.query(Entity).filter_by(project_id=project.id, kind="character").count() == 0
    stored = session.query(ChapterExtraction).filter_by(kind="location_index").count()
    assert stored == 2


def test_place_and_object_prompts_speak_of_their_kind():
    from app.analysis import prompts

    for kind, word in (("location", "place"), ("item", "object")):
        for build in (
            prompts.index_system,
            prompts.cast_system,
            prompts.dossier_system,
            prompts.check_system,
        ):
            assert word in build(kind)
    assert prompts.index_system("character") == prompts.INDEX_SYSTEM
    assert prompts.check_system("character") == prompts.CHECK_SYSTEM
