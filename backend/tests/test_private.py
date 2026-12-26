import textwrap

import pytest
from sqlalchemy.orm import Session

from app.analysis import runner
from app.api import analysis as analysis_api
from app.db import get_engine
from app.importing.chapters import DetectedChapter
from app.importing.private import PRIVATE_TITLE, personal_block, split_off_personal
from app.models import AnalysisRun, Project

# Made-up data shaped like a manuscript's title page.
TITLE_PAGE = [
    "Аўтар: Пятрова Ганна Іванаўна",
    "01.02.1990 г. нар.",
    "Тэл.: +375-29-123-45-67 (Viber, Telegram)",
    "Адрас: 220000, Мінская вобл., г. Мінск, вул. Лесная, д. 5",
    "Пашпарт выдадзены 03.04.2015 Цэнтральным РУУС г. Мінска",
    "Асабісты нумар: 1234567A001PB1",
]
STORY = [
    "Цуд",
    "Ніхто не бачыў, як гэта здарылася.",
    "Была ноч, і на скрыжаванні нікога не было.",
]


def test_title_page_with_personal_data_is_found():
    assert personal_block(TITLE_PAGE + STORY) == len(TITLE_PAGE)


def test_e_mail_and_passport_number_count_too():
    assert personal_block(["Іван Пятроў", "ivan@example.com", "Паспорт MP1234567", *STORY]) == 3


def test_a_story_with_a_date_or_a_number_is_no_title_page():
    assert personal_block(["Глава 1", "Было это 12.05.1812 года.", *STORY]) == 0
    assert personal_block(["Дом стоял на улице Лесной, д. 5.", *STORY]) == 0
    assert personal_block(STORY) == 0


def test_personal_data_far_into_the_book_is_not_a_title_page():
    filler = [f"Абзац {i}." for i in range(30)]
    assert personal_block(filler + TITLE_PAGE) == 0


def test_the_block_becomes_a_private_chapter_and_the_story_stays():
    chapters = [
        DetectedChapter("", "\n\n".join(TITLE_PAGE + STORY)),
        DetectedChapter("Другая", "Текст."),
    ]
    out = split_off_personal(chapters)
    assert [(c.title, c.private) for c in out] == [
        (PRIVATE_TITLE, True),
        ("", False),
        ("Другая", False),
    ]
    assert out[0].text == "\n\n".join(TITLE_PAGE)
    assert out[1].text == "\n\n".join(STORY)


def test_a_chapter_that_is_only_personal_data_is_marked_private():
    out = split_off_personal([DetectedChapter("Титул", "\n\n".join(TITLE_PAGE))])
    assert [(c.title, c.private) for c in out] == [("Титул", True)]


def test_a_book_without_personal_data_is_untouched():
    chapters = [DetectedChapter("Один", "\n\n".join(STORY))]
    assert split_off_personal(chapters) == chapters


def test_a_request_with_private_text_is_not_sent():
    import pytest
    from langchain_core.messages import HumanMessage

    from app.llm.calls import PrivateTextBlocked, TextModel, _squash

    model = TextModel.__new__(TextModel)
    model.private = [_squash(TITLE_PAGE[2])]
    model._refuse_private("x", [HumanMessage("Глава:\n\n" + "\n\n".join(STORY))])
    with pytest.raises(PrivateTextBlocked):
        model._refuse_private("x", [HumanMessage("Текст:  " + TITLE_PAGE[2].upper())])


def test_import_closes_the_title_page_to_ai_and_the_switch_works(client):
    from tests.conftest import make_book

    data = ("\n\n".join(TITLE_PAGE) + "\n\n").encode("utf-8") + make_book(2)
    project = client.post(
        "/api/projects",
        data={"mode": "reader"},
        files={"file": ("Рукапіс.txt", data, "text/plain")},
    ).json()
    chapters = project["chapters"]
    assert [(c["title"], c["private"]) for c in chapters] == [
        (PRIVATE_TITLE, True),
        ("Глава 1", False),
        ("Глава 2", False),
    ]
    first = chapters[0]["id"]
    assert client.post(f"/api/chapters/{first}/scenes/split").status_code in (403, 409, 422)
    opened = client.patch(f"/api/chapters/{first}", json={"private": False}).json()
    assert opened["private"] is False


# ---------- LOR-25: contacts in a file whose lines were cut at a fixed width ----------

PHONE = "Телефон для связи с автором рукописи: +375 29 123-45-67"
EMAIL = "почта для писем и замечаний редактора: author@example.com"
PROSE = [
    (
        "Настоятель поднялся на башню ещё до рассвета, потому что ветер переменился и волны "
        "стали бить в скалу с другой стороны. Он зажёг лампу, протёр стёкла и долго смотрел "
        "на воду, пока вдали не показался парус. Рождество давно прошло, и "
        "ждать в такую погоду было некого."
    ),
    (
        "Лодка шла тяжело, низко сидела в воде, и человек на корме почти не правил. Когда её "
        "подняло на гребень, стало видно, что вёсел нет совсем, а парус разорван до половины "
        "и держится только на верхней верёвке."
    ),
]
WRAPPED = "\n\n".join(textwrap.fill(text, 70) for text in PROSE)


def upload(client, text: str) -> dict:
    return client.post(
        "/api/projects",
        data={"mode": "writer"},
        files={"file": ("Рукопись.txt", text.encode("utf-8"), "text/plain")},
    ).json()


def sent_by_a_search(project_id: str, monkeypatch) -> str:
    """Everything a search for characters over the whole book sends to the model."""
    sent: list[str] = []

    class Recorder:
        def invoke_json(self, _operation, messages, schema):
            sent.extend(m.content for m in messages)
            return schema.model_validate({"entities": []})

    monkeypatch.setattr(runner, "RESTART_PAUSE", 0)
    with Session(get_engine(), expire_on_commit=False) as session:
        chapters = analysis_api._chapters(session.get(Project, project_id), [])
        run = AnalysisRun(
            project_id=project_id, kind="character", chapter_ids=[c.id for c in chapters]
        )
        session.add(run)
        session.commit()
        runner.execute(session, run, Recorder())
        assert run.status == "done"
    return "\n".join(sent)


@pytest.mark.parametrize("contacts", [f"{PHONE}\n{EMAIL}", "+375 29 123-45-67\na@example.com"])
@pytest.mark.parametrize("gap", ["\n\n", "\n"])
def test_contacts_of_a_wrapped_file_are_closed_and_never_sent(client, monkeypatch, contacts, gap):
    project = upload(client, f"{contacts}{gap}{WRAPPED}")
    closed, story = project["chapters"]
    assert (closed["private"], story["private"]) == (True, False)
    text = client.get(f"/api/chapters/{story['id']}").json()["text"]
    assert text == "\n\n".join(PROSE)  # nothing of the story is closed with the contacts

    sent = sent_by_a_search(project["id"], monkeypatch)
    assert "Настоятель поднялся" in sent
    assert "123-45-67" not in sent and "@example.com" not in sent


def test_an_address_going_on_to_the_next_line_is_closed_whole(client):
    address = "Адрес для писем: 220000, Минская область, город Минск, улица Лесная,\nдом пять"
    closed, story = upload(client, f"{EMAIL}\n{address}\n\n{WRAPPED}")["chapters"]
    assert closed["private"] is True
    text = client.get(f"/api/chapters/{story['id']}").json()["text"]
    assert text == "\n\n".join(PROSE)


def test_short_contacts_before_the_first_chapter_are_not_the_title(client):
    chapters = "\n\n".join(f"Глава {n}\n\n{WRAPPED}" for n in (1, 2))
    project = upload(client, f"+375 29 123-45-67\na@example.com\n\n{chapters}")
    assert project["title"] == "Рукопись"
    assert [(c["title"], c["private"]) for c in project["chapters"]] == [
        (PRIVATE_TITLE, True),
        ("Глава 1", False),
        ("Глава 2", False),
    ]
