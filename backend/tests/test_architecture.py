"""Границы модулей Lorebook из docs/arhitektura.md.
Проверяем зависимости без запуска сервера и базы данных.
"""

import ast
from pathlib import Path


def test_routes_do_not_import_other_routes():
    """Общая логика должна оставаться вне файлов маршрутов."""
    api = Path(__file__).parents[1] / "app" / "api"
    for path in api.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules = [name.name for name in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [f"{node.module}.{name.name}" for name in node.names]
                if node.level == 1 or (node.level == 2 and node.module == "api"):
                    raise AssertionError(f"{path.name}:{node.lineno} — импорт из api/")
            else:
                continue
            assert not any(m.startswith("app.api.") for m in modules), (
                f"{path.name}:{node.lineno} — {modules}"
            )
