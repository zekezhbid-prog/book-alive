"""The author's personal data at the start of a manuscript (a title page with a phone, an
address, a passport or ID number) never goes to a model.

Manuscripts sent to publishers often open with such a page, and the chapter split may glue it
to the beginning of the story. On import the block becomes a chapter of its own marked
`private`; every AI feature skips private chapters and `TextModel` refuses any request that
carries their text.
"""

from dataclasses import replace

from app.importing.chapters import DetectedChapter
from app.importing.personal import personal_block

PRIVATE_TITLE = "Личные данные автора"


def split_off_personal(chapters: list[DetectedChapter]) -> list[DetectedChapter]:
    """The personal block at the start of the first chapter as a private chapter of its own."""
    if not chapters:
        return chapters
    first = chapters[0]
    paragraphs = first.text.split("\n\n")
    count = personal_block(paragraphs)
    if not count:
        return chapters
    if count == len(paragraphs):
        return [replace(first, private=True, title=first.title or PRIVATE_TITLE), *chapters[1:]]
    block = DetectedChapter(PRIVATE_TITLE, "\n\n".join(paragraphs[:count]), private=True)
    rest = replace(first, text="\n\n".join(paragraphs[count:]))
    return [block, rest, *chapters[1:]]
