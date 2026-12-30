"""Регистрация в браузере с тестовыми ответами.
Проверяем оба шага без настоящих писем.
"""

import re

from playwright.sync_api import expect


def test_registration(page, app_routes):
    """Пароль задают при переходе из письма."""
    app_routes(
        {
            "/api/session": {"accounts": True, "authenticated": False},
            "/api/register": {"ok": True},
            "/api/password/reset": {"accounts": True, "authenticated": True},
            "/api/projects": [],
        }
    )
    page.goto("https://local.test/")
    page.get_by_role("button", name=re.compile("Зарегистрироваться|Register")).click()
    expect(page.locator('input[type="password"]')).to_have_count(0)
    page.locator('input[type="email"]').fill("reader@example.test")
    with page.expect_request("**/api/register") as registration:
        page.locator("form .primary").click()
    assert registration.value.post_data_json == {"email": "reader@example.test"}
    expect(page.locator(".notice")).to_be_visible()
    expect(page.locator("form .primary")).to_be_disabled()
    page.locator('input[type="email"]').fill("other@example.test")
    expect(page.locator(".notice")).to_have_count(0)
    expect(page.locator("form .primary")).to_be_enabled()
    page.goto("https://local.test/reset#token=demo")
    page.locator('input[type="password"]').fill("example password")
    with page.expect_request("**/api/password/reset") as confirm:
        page.locator("form .primary").click()
    assert confirm.value.post_data_json == {
        "token": "demo",
        "password": "example password",
    }
    expect(page).to_have_url("https://local.test/")


def test_link_pending_and_retry(page, app_routes):
    """Пока письмо в пути, повтор закрыт. После ошибки его можно отправить снова."""
    app_routes({"/api/session": {"accounts": True, "authenticated": False}})
    requests = []
    page.route("**/api/register", lambda route: requests.append(route))
    page.goto("https://local.test/")
    page.get_by_role("button", name=re.compile("Зарегистрироваться|Register")).click()
    email = page.locator('input[type="email"]')
    email.fill("reader@example.test")
    submit = page.locator("form .primary")
    submit.click()
    expect(submit).to_be_disabled()
    expect(email).to_be_disabled()
    page.locator("form").evaluate("form => form.requestSubmit()")
    assert len(requests) == 1
    requests[0].fulfill(status=503, json={"detail": "unavailable"})
    expect(submit).to_be_enabled()
    expect(email).to_be_enabled()
