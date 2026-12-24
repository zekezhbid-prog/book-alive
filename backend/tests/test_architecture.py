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


APP = Path(__file__).parents[1] / "app"
# Modules that reach the network themselves; everything else asks one of them.
NETWORK = {"llm/registry.py", "images/generate.py", "mail.py"}
NETWORK_LIBS = (
    "httpx",
    "requests",
    "aiohttp",
    "urllib.request",
    "smtplib",
    "socket",
    "http.client",
)
# Provider SDKs: only the registry builds models (CLAUDE.md, "All model access").
PROVIDER_SDKS = ("openai", "anthropic", "langchain_openai", "langchain_anthropic", "google")
# A chat model is built for a call only inside TextModel, so the call lands in the usage
# journal (the connection check in Settings too, through `TextModel.for_connection`).
CHAT_MODEL_CALLERS = {"llm/calls.py"}


def _modules():
    for path in sorted(APP.rglob("*.py")):
        yield path.relative_to(APP).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def _dotted(node: ast.expr) -> str:
    """`httpx.Client` for the call `httpx.Client(...)`; empty for anything but a dotted name."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _network(module: str) -> bool:
    return any(module == lib or module.startswith(lib + ".") for lib in NETWORK_LIBS)


def test_only_known_modules_reach_the_network():
    """Others may import a network library for its error types, but call nothing in it."""
    found = []
    for name, tree in _modules():
        if name in NETWORK:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                if _network(node.module):
                    found.append(f"{name}:{node.lineno} from {node.module}")
            elif isinstance(node, ast.Call) and _network(_dotted(node.func)):
                found.append(f"{name}:{node.lineno} {_dotted(node.func)}()")
    assert found == []


def test_models_are_built_only_by_the_registry_and_text_model():
    found = []
    for name, tree in _modules():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "chat_model" and name not in CHAT_MODEL_CALLERS:
                    found.append(f"{name}:{node.lineno} chat_model()")
                continue
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules = [node.module]
            else:
                continue
            if name != "llm/registry.py":
                sdks = [m for m in modules if m.split(".")[0] in PROVIDER_SDKS]
                found += [f"{name}:{node.lineno} {m}" for m in sdks]
    assert found == []


def _package(module: str) -> str:
    """`app.scenes.service` -> `app.scenes`; a top-level module is its own package."""
    return ".".join(module.split(".")[:2])


def _package_imports() -> dict[str, set[str]]:
    """Package -> the other app packages it imports, at any depth of the module."""
    graph: dict[str, set[str]] = {}
    for name, tree in _modules():
        own = _package("app." + name.removesuffix(".py").replace("/", "."))
        uses = graph.setdefault(own, set())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue
            uses.update(_package(m) for m in modules if m.startswith("app."))
        uses.discard(own)
    return graph


def test_packages_do_not_import_each_other_in_a_circle():
    """LOR-9: a circle (analysis -> scenes -> analysis) ties two packages into one; what both
    need goes into a module of its own, as the names did into app/names.py."""
    graph = _package_imports()
    circles = []

    def walk(package: str, path: list[str]) -> None:
        for used in sorted(graph.get(package, ())):
            if used == path[0]:
                circles.append(" -> ".join([*path, used]))
            elif used not in path and used > path[0]:  # each circle once, from its least name
                walk(used, [*path, used])

    for start in sorted(graph):
        walk(start, [start])
    assert circles == []


def test_no_private_names_from_other_modules():
    """A `_name` belongs to its file: other files, even of the same package, use only
    public names (LOR-9)."""
    found = []
    for name, tree in _modules():
        own = "app." + name.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
        modules = {}  # local name -> module of another package, for `module._name`
        dotted_app = False  # `import app.x.y` binds `app`; uses read `app.x.y._name`
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname and alias.name.startswith("app."):
                        modules[alias.asname] = alias.name
                    elif alias.name.startswith("app."):
                        dotted_app = True
            if not isinstance(node, ast.ImportFrom) or node.level != 0:
                continue
            if not node.module.startswith("app"):
                continue
            for alias in node.names:
                modules[alias.asname or alias.name] = f"{node.module}.{alias.name}"
            if node.module == own:
                continue
            private = [alias.name for alias in node.names if alias.name.startswith("_")]
            found += [f"{name}:{node.lineno} {node.module}.{p}" for p in private]
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in modules
                and node.attr.startswith("_")
                and not node.attr.startswith("__")
                and modules[node.value.id] != own
            ):
                found.append(f"{name}:{node.lineno} {modules[node.value.id]}.{node.attr}")
            elif (
                dotted_app
                and isinstance(node, ast.Attribute)
                and node.attr.startswith("_")
                and not node.attr.startswith("__")
            ):
                module = _dotted(node.value)
                if module.startswith("app.") and module != own:
                    found.append(f"{name}:{node.lineno} {module}.{node.attr}")
    assert found == []
