"""Проверка черновика иллюстрации в собранном приложении.
Страница и ответы сервера подставляются прямо в браузере.
"""

import re

from playwright.sync_api import expect


def test_leave_new_illustration_without_saving(page, app_routes):
    """До первого сообщения открытие и закрытие картинки обходятся без записи."""
    responses = {
        "/api/session": {"accounts": False, "authenticated": True, "is_admin": True},
        "/api/projects/book": {
            "id": "book",
            "title": "Демо",
            "mode": "reader",
            "chapters": [],
        },
        "/api/projects/book/illustrations": [],
        "/api/connections": [],
        "/api/settings": {},
    }

    app_routes(responses)
    page.add_init_script("""
        window.calls = []
        const send = window.fetch
        window.fetch = (...args) => {
            const req = new Request(...args)
            window.calls.push([req.method, new URL(req.url).pathname])
            return send(...args)
        }
    """)
    base = "https://local.test/projects/book/images"
    page.goto(base)
    create = page.get_by_text(
        re.compile("Создать новое изображение|Create a new picture")
    )
    create.click()
    expect(page).to_have_url(base + "/new")
    expect(page.locator("textarea")).to_be_visible()
    page.get_by_role("button", name=re.compile("^(Закрыть|Close)$")).click()
    expect(page).to_have_url(base)
    expect(create).to_be_visible()
    calls = page.evaluate("window.calls")
    assert ["GET", "/api/projects/book/illustrations"] in calls
    assert all(
        method == "GET" and "/illustrations/new" not in path for method, path in calls
    )


def test_rename_error_keeps_first_request(page, app_routes):
    """Ошибка имени не мешает отправке, ошибка отправки возвращает набранное."""
    item = {"id": "art", "title": "", "messages": []}
    app_routes(
        {
            "/api/session": {"accounts": False, "authenticated": True},
            "/api/projects/book": {
                "id": "book",
                "title": "Демо",
                "mode": "reader",
                "chapters": [],
            },
            "/api/settings": {},
            "/api/connections": [],
        }
    )
    page.route(
        "**/projects/book/illustrations",
        lambda route: route.fulfill(
            json=item if route.request.method == "POST" else []
        ),
    )
    page.route(
        "**/illustrations/art",
        lambda route: route.fulfill(
            status=500 if route.request.method == "PATCH" else 200, json=item
        ),
    )
    page.route(
        "**/illustrations/art/ask",
        lambda route: route.fulfill(status=503, json={"detail": "unavailable"}),
    )
    page.goto("https://local.test/projects/book/images/new")
    page.locator(".illustration-title").fill("Мост")
    draft = page.locator(".illustration-chat textarea")
    draft.fill("Покажи мост на рассвете")
    with (
        page.expect_request("**/illustrations/art") as rename,
        page.expect_request("**/illustrations/art/ask") as sent,
    ):
        draft.press("Enter")
    assert rename.value.method == "PATCH"
    assert rename.value.post_data_json["title"] == "Мост"
    assert sent.value.post_data_json["text"] == "Покажи мост на рассвете"
    expect(draft).to_have_value("Покажи мост на рассвете")
    expect(draft).to_be_enabled()
