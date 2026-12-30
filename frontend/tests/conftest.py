"""Браузерные проверки после npm run build.
Каждый тест получает отдельное хранилище и свои перехватчики запросов.
"""

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def open_browser():
    """Запускает Chromium один раз на процесс pytest."""
    with sync_playwright() as tool:
        browser = tool.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(open_browser):
    """Создаёт чистую страницу и закрывает контекст вместе с ней."""
    with open_browser.new_context(locale="ru-RU") as context:
        yield context.new_page()


DIST = Path(__file__).resolve().parents[1] / "dist"


@pytest.fixture
def app_routes(page):
    """Подменяет запросы приложения для проверки без запущенного сервера."""
    responses = {}

    def serve(route):
        """Отдаёт только файлы сборки и локальные данные."""
        path = urlsplit(route.request.url).path
        if path.startswith("/api/"):
            route.fulfill(json=responses.get(path, {}))
        elif path.startswith("/assets/"):
            route.fulfill(path=DIST / path.lstrip("/"))
        else:
            route.fulfill(path=DIST / "index.html")

    page.route("**/*", serve)
    return responses.update
