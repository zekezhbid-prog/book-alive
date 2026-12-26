"""Finds the author's personal data at the start of a manuscript. `extract` looks at the lines of
a text file before any of them are joined, `private` at the paragraphs of the first chapter."""

import re

# The block must start the book: only the first paragraphs are looked at.
WINDOW = 12
# A title page is short lines; a paragraph of prose ends the block.
LINE_CHARS = 250

_DIGITS = re.compile(r"\d")
_SIGNALS = {
    # Strong: never in a story by chance.
    "phone": re.compile(r"(?<![\w.])\+?\d[\d\s()\-]{7,}\d(?![\w.])"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "id": re.compile(r"\b\d{7}[A-ZА-Я]\d{3}[A-ZА-Я]{2}\d\b"),
    "passport": re.compile(r"\b(паспорт|пашпарт|passport)|\b[A-ZА-Я]{2}\s?\d{7}\b", re.IGNORECASE),
    # Weak: may be in a story, count only next to a strong one.
    "date": re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b"),
    "birth": re.compile(r"\bнар\.|нарадж|рожд|\bborn\b|date of birth", re.IGNORECASE),
    "address": re.compile(
        r"\b\d{6},|\b(вул|ул|пр-т|просп|кв|адрас|адрес|address)\b\.?", re.IGNORECASE
    ),
}
_STRONG = {"phone", "email", "id", "passport"}


def _signals(paragraph: str) -> set[str]:
    found = set()
    for kind, pattern in _SIGNALS.items():
        for match in pattern.finditer(paragraph):
            if kind == "phone" and len(_DIGITS.findall(match.group())) < 9:
                continue
            found.add(kind)
            break
    return found


def personal_block(paragraphs: list[str]) -> int:
    """How many first paragraphs are the author's personal data; 0 when there are none.
    It takes two lines with signs of it, at least one sign that never turns up in a story
    by chance (a phone, an e-mail, an ID or passport number) and another kind of sign."""
    last, lines, kinds = -1, 0, set()
    for index, paragraph in enumerate(paragraphs[:WINDOW]):
        if len(paragraph) > LINE_CHARS:
            break
        found = _signals(paragraph)
        if found:
            last, lines, kinds = index, lines + 1, kinds | found
    if lines >= 2 and kinds & _STRONG and len(kinds) >= 2:
        return last + 1
    return 0


def _contacts_above(group: list[str]) -> int:
    """How many first lines of a long paragraph are contacts: up to the last line with a strong
    sign (any sign when there is no strong one) and the lines with signs right after it."""
    found = [_signals(line) for line in group]
    signed = [n for n, kinds in enumerate(found) if kinds]
    strong = [n for n in signed if found[n] & _STRONG]
    end = max(strong or signed, default=-1) + 1
    while end < len(group) and found[end]:
        end += 1
    return end


def personal_lines(groups: list[list[str]]) -> tuple[list[str], int]:
    """The personal block of a text file by its own lines: its paragraphs, and how many lines
    they take. `groups`: the lines of every future paragraph. Joined first, a phone and an
    e-mail would be one paragraph, and `personal_block` needs two (LOR-25)."""
    lines: list[str] = []
    ends: list[int] = []  # for each line: where the entry it belongs to ends
    for group in groups:
        if len(text := " ".join(group)) <= LINE_CHARS:
            lines += group
            ends += [len(lines)] * len(group)
            continue
        # Prose, but contacts may stand right above it, with no blank line between them.
        found = _signals(text)
        if len(found) < 2 and not found & _STRONG:
            break
        part = _contacts_above(group)
        ends += range(len(lines) + 1, len(lines) + part + 1)
        lines += group[:part]
        if part < len(group):
            break
    count = personal_block(lines)
    if not count:
        return [], 0
    # The rest of an entry that went on to the next line (an address) belongs to it.
    end = ends[count - 1]
    return [*lines[: count - 1], " ".join(lines[count - 1 : end])], end
