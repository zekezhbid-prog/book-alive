"""Design review 29.11, item 100: the usage page shows every operation translated, never
its raw key (`illustration_plan`)."""

import re
from pathlib import Path

from app.config import BACKEND_DIR

FRONTEND = BACKEND_DIR.parent / "frontend" / "src"


def _operations() -> set[str]:
    found: set[str] = set()
    for path in (BACKEND_DIR / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found |= set(re.findall(r'invoke(?:_json)?\(\s*"([a-z_]+)"', text))
        found |= set(re.findall(r'operation\s*=\s*"([a-z_]+)"', text))
    # Names made of a prefix and the kind (`find_characters`) are checked by their full form.
    return {op for op in found if not op.endswith("_")}


def test_every_operation_of_the_usage_journal_has_a_label_in_each_language():
    ru_en = (FRONTEND / "i18n.tsx").read_text(encoding="utf-8")
    by = (FRONTEND / "i18n.by.ts").read_text(encoding="utf-8")
    operations = _operations()
    assert "illustration_plan" in operations
    missing = [
        op
        for op in sorted(operations)
        if ru_en.count(f"'usage.op.{op}'") < 2 or f"'usage.op.{op}'" not in by
    ]
    assert missing == []
