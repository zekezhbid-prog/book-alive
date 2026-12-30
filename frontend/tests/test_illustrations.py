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
