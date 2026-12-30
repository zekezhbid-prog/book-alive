"""Вход в рукопись и проверка отдельной сцены на собранном сайте.
Все ответы локальные, без подключения к модели.
"""

import pytest
from playwright.sync_api import expect

BOOK = "https://local.test/projects/book"


@pytest.fixture
def manuscript(app_routes):
    """Рукопись с одной главой, без начатых проверок."""
    chapter = {"id": "ch", "title": "У реки", "position": 0, "text": "Мост опустел."}
    app_routes(
        {
            "/api/session": {"accounts": False, "authenticated": True},
            "/api/projects/book": {
                "id": "book",
                "title": "Переправа",
                "mode": "writer",
                "chapters": [chapter],
            },
            "/api/projects/book/entities": [],
            "/api/projects/book/scenes": [],
            "/api/projects/book/versions": [],
            "/api/projects/book/review/job": None,
            "/api/projects/book/review/checks": {"language": "ru", "checks": []},
            "/api/chapters/ch": chapter,
            "/api/settings": {"text_connection_id": "test", "text_model": "local"},
        }
    )


@pytest.mark.parametrize("width, visible", [(390, False), (900, False), (1280, True)])
def test_saved_panel_on_return(page, manuscript, width, visible):
    """На телефоне панель не закрывает текст при входе и перезагрузке."""
    page.set_viewport_size({"width": width, "height": 844})
    page.add_init_script("localStorage.setItem('side:book', 'review')")
    page.goto(BOOK)
    expect(page.locator(".editor")).to_be_visible()
    panel = page.locator("aside.side")
    if visible:
        expect(panel).to_be_visible()
        return
    expect(panel).to_have_count(0)
    page.locator(".tool-tab").first.click()
    expect(panel).to_be_visible()
    page.reload()
    expect(page.locator(".editor")).to_be_visible()
    expect(panel).to_have_count(0)


def test_scene_review_and_curve(page, manuscript, app_routes):
    """Оценка по кнопке, пропуск в графике и переход из списка сцен без действия."""
    page.set_viewport_size({"width": 390, "height": 844})
    scenes = [
        {
            "id": f"s{i}",
            "chapter_id": "ch",
            "chapter_title": "У реки",
            "title": title,
            "summary": "",
            "episode_size": 1,
            "score": None,
        }
        for i, title in enumerate(["Разлука", "Письмо", "Мост"])
    ]
    scenes[0]["score"] = {"tension": 4, "has_action": False}
    detail = dict(
        scenes[2], participants=[], subscenes=[], text="Мост опустел.", critique=None
    )
    score = {"tension": 2, "has_action": False}
    review = dict(
        score,
        viewpoint="Рассказчик",
        goal="Неясна",
        conflict="Нет",
        change="Улица опустела.",
        hook="Кто вернётся?",
    )
    app_routes(
        {
            "/api/projects/book/scenes": scenes,
            "/api/scenes/s2": detail,
            "/api/scenes/s2/critique/estimate": {
                "requests": 1,
                "input_tokens": 200,
                "output_tokens": 550,
                "cached": 0,
            },
            "/api/scenes/s2/critique": dict(detail, score=score, critique=review),
        }
    )
    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    page.goto(BOOK)
    page.locator(".tool-tab").first.click()
    page.get_by_text("Сцены и напряжение", exact=True).click()
    page.locator(".tension-plot a").last.click()
    page.locator(".scene-review .fold").click()
    run = page.locator(".scene-review button.btn")
    expect(run).to_be_enabled()
    expect(page.locator(".scene-review .notice.estimate")).to_be_visible()
    assert not sent
    scenes[2]["score"] = score
    run.click()
    expect(page.locator(".critique-result dd")).to_have_count(5)
    expect(page.locator(".critique-result")).to_contain_text(review["hook"])
    # После разбора от плашки остаётся одна строка с расходом (LOR-107).
    expect(page.locator(".scene-review .notice.estimate")).to_have_count(0)
    # Одной фразой, без второго двоеточия (LOR-108).
    expect(page.locator(".estimate-line")).to_have_text(
        "Расход: запросов — 1, примерно 200 токенов на вход и 550 на выход."
    )
    expect(run).to_have_text("Повторить разбор с ИИ")
    expect(run).to_be_enabled()
    page.locator(".card-close").click()
    expect(page.locator(".tension-plot b")).to_have_text(["4", "2"])
    expect(page.locator(".tension-plot line")).to_have_count(0)
    # Каждая сцена без действия на своей строке, с одинаковым отступом (LOR-106).
    quiet = page.locator(".tension-quiet a")
    expect(quiet).to_have_text(["У реки · Разлука", "У реки · Мост"])
    first, last = quiet.first.bounding_box(), quiet.last.bounding_box()
    assert first["x"] == last["x"] and last["y"] >= first["y"] + first["height"]
    quiet.last.click()
    expect(page).to_have_url(BOOK + "/scenes/s2")
    assert sent == ["https://local.test/api/scenes/s2/critique"]
