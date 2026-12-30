"""Проверка уведомления о выборе языка.
Время в браузере контролирует тест.
"""

from datetime import UTC, datetime

from playwright.sync_api import expect


def test_language_confirmation_restarts(page, app_routes):
    """Повторный выбор даёт ещё три секунды, потом надпись исчезает."""
    app_routes(
        {
            "/api/session": {"accounts": False, "authenticated": True},
            "/api/connections": [],
            "/api/settings": {},
        }
    )
    page.clock.install(time=datetime(2026, 1, 1, tzinfo=UTC))
    page.goto("https://local.test/settings")
    language = page.locator(".lang-select")
    notice = page.locator(".lang-row [role=status]")
    expect(language).to_be_visible()
    page.clock.pause_at(datetime(2026, 1, 1, 0, 1, tzinfo=UTC))
    language.select_option("en")
    expect(notice).to_have_text("Saved")
    page.clock.fast_forward(2000)
    language.select_option("ru")
    page.clock.fast_forward(1500)
    expect(notice).to_have_text("Сохранено")
    page.clock.fast_forward(1500)
    expect(notice).to_be_empty()
