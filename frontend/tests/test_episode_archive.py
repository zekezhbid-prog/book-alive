"""Скачивание эпизода из собранного приложения.
Сервер и модель не нужны, все ответы локальные.
"""

import re

import pytest
from playwright.sync_api import expect

URL = "https://local.test/projects/book/scenes?episode=ep"
ARCHIVE = "/api/episodes/ep/archive"
EPISODE = {
    "id": "ep",
    "references": [],
    "scene_pictures": [],
    "scene_missing": [],
    "archive_partial": False,
}
RUNNING = {
    "id": "job",
    "running": True,
    "done": 1,
    "total": 2,
    "detail": "Письмо",
    "seconds": 3,
    "ai": True,
}


@pytest.fixture
def episode(page, app_routes):
    """Эпизод с двумя сценами и журналом запросов на создание плана."""
    chapter = {"id": "ch", "title": "У реки", "position": 0}
    scenes = [
        {
            "id": f"s{i}",
            "chapter_id": "ch",
            "chapter_title": chapter["title"],
            "title": title,
            "episode_id": "ep",
            "episode_title": "Переправа",
            "position": i,
            "episode_size": 2,
            "summary": "",
        }
        for i, title in enumerate(["Разлука", "Письмо"])
    ]
    app_routes(
        {
            "/api/session": {"accounts": False, "authenticated": True},
            "/api/projects/book": {
                "id": "book",
                "title": "Дорога",
                "mode": "reader",
                "chapters": [chapter],
            },
            "/api/projects/book/scenes": scenes,
            "/api/projects/book/entities": [],
            "/api/episodes/ep": EPISODE,
            f"{ARCHIVE}/estimate": {
                "requests": 2,
                "input_tokens": 800,
                "output_tokens": 3000,
            },
            f"{ARCHIVE}/job": None,
            ARCHIVE: RUNNING,
        }
    )
    posts = []

    def archive(route):
        """Отличает запуск от получения самого файла."""
        if route.request.method == "POST":
            posts.append(route.request.url)
            route.fulfill(json=RUNNING)
        else:
            route.fulfill(
                body=b"zip",
                headers={"Content-Disposition": 'attachment; filename="test.zip"'},
            )

    page.route(f"**{ARCHIVE}*", archive)
    page.clock.install()
    return page.get_by_role("button", name=re.compile("^Скачать эпизод")), posts


def test_ready_episode_downloads_immediately(page, app_routes, episode):
    """Готовые планы не требуют ни подтверждения, ни повторного расхода."""
    button, posts = episode
    app_routes({f"{ARCHIVE}/estimate": {"requests": 0}})
    page.goto(URL)
    with page.expect_download() as downloaded:
        button.click()
        page.clock.run_for(400)
    assert downloaded.value.suggested_filename == "test.zip"
    assert not posts


def test_confirm_progress_and_download(page, app_routes, episode):
    """До подтверждения расходов нет. По завершении скачивание начинается само."""
    button, posts = episode
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(URL)
    button.click()
    page.clock.run_for(400)
    expect(page.get_by_text(re.compile("800"))).to_be_visible()
    assert not posts
    page.get_by_role("button", name="Подготовить с ИИ и скачать").click()
    expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "50")
    assert len(posts) == 1 and posts[0].endswith("?max_requests=2")
    app_routes({f"{ARCHIVE}/job": dict(RUNNING, running=False, result="ep", error="")})
    with page.expect_download() as downloaded:
        page.clock.run_for(2100)
    assert downloaded.value.suggested_filename == "test.zip"


def test_download_with_missing_plan(page, app_routes, episode):
    """При пропуске плана скачивается архив с предупреждением, без повторного запуска."""
    button, posts = episode
    page.goto(URL)
    button.click()
    page.clock.run_for(400)
    page.get_by_role("button", name="Подготовить с ИИ и скачать").click()
    expect(page.get_by_role("progressbar")).to_be_visible()
    app_routes(
        {f"{ARCHIVE}/job": dict(RUNNING, running=False, step="partial", result="ep", error="")}
    )
    with page.expect_download():
        page.clock.run_for(2100)
    expect(page.get_by_text("Не все планы кадров готовы.", exact=False)).to_be_visible()
    assert len(posts) == 1


def test_missing_plan_survives_reload_and_cancel(page, app_routes, episode):
    """Без истории работ виден пропуск, повторный вход сам ничего не скачивает."""
    button, posts = episode
    downloads = []
    page.on("download", downloads.append)
    app_routes({"/api/episodes/ep": dict(EPISODE, archive_partial=True)})
    page.goto(URL)
    notice = page.get_by_text("Не все планы кадров готовы.", exact=False)
    expect(notice).to_be_visible()
    page.reload()
    expect(notice).to_be_visible()
    button.click()
    page.clock.run_for(400)
    page.get_by_role("button", name="Отмена", exact=True).click()
    expect(notice).to_be_visible()
    # В другой вкладке план успешно подготовили.
    app_routes({"/api/episodes/ep": EPISODE})
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(notice).to_have_count(0)
    assert not posts and not downloads


def test_reopen_and_report_private_chapter(page, app_routes, episode):
    """При возврате видна работа, при отказе защиты — причина и доступ к готовому."""
    _, posts = episode
    app_routes({f"{ARCHIVE}/job": RUNNING})
    page.goto(URL)
    expect(page.get_by_role("progressbar")).to_be_visible()
    app_routes(
        {f"{ARCHIVE}/job": dict(RUNNING, running=False, error="chapter_private")}
    )
    page.clock.run_for(2100)
    expect(page.get_by_role("alert")).to_contain_text("Глава закрыта для ИИ")
    with page.expect_download():
        page.get_by_role("button", name="Скачать готовые материалы без ИИ").click()
    assert not posts
