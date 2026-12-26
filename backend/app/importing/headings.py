"""Lines that name a chapter by themselves: "Глава 5", "IV", "12. Дорога". Used by the chapter
detection (`chapters`) and by the joining of hard-wrapped lines (`unwrap`)."""

import re

_KEYWORD = re.compile(
    r"^(глава|раздзел|частка|часть|книга|том|пролог|эпилог|эпілог|интерлюдия|предисловие|"
    r"послесловие|chapter|part|book|prologue|epilogue|interlude|foreword|afterword)\b.{0,70}$",
    re.IGNORECASE,
)
_ROMAN = re.compile(r"^(?=[IVXLCDM])M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})\.?$")
_NUMBER = re.compile(r"^\d{1,3}\.?$")
_NUMBERED_TITLE = re.compile(r"^\d{1,3}\.\s+[A-ZА-ЯЁІЎ][^.!?]{1,60}$")

MAX_HEADING_CHARS = 80
# From the most explicit to the least: ties between them go to the earlier one.
FAMILIES = ("keyword", "roman", "numbered", "number")


def heading_family(text: str) -> str | None:
    """Which kind of chapter line the text is (one of `FAMILIES`), or None."""
    if len(text) > MAX_HEADING_CHARS:
        return None
    if _KEYWORD.match(text) and not _is_sentence(text):
        return "keyword"
    if _ROMAN.match(text):
        return "roman"
    if _NUMBERED_TITLE.match(text):
        return "numbered"
    if _NUMBER.match(text):
        return "number"
    return None


def _is_sentence(text: str) -> bool:
    """ "Книга лежала на столе." starts with a heading word but is prose."""
    return text.endswith((",", ";")) or (
        len(text.split()) > 3 and text.endswith((".", "!", "?", "…"))
    )
