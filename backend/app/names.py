"""Names of characters and places as text: one form to compare them by, and a check that a
text names someone with any Slavic case ending. Shared by analysis, scenes and the
illustrations, so that none of them has to import another for it."""

import re


def norm(name: str) -> str:
    """The form two names are compared in: case, "ё", spaces and edge punctuation ignored."""
    return re.sub(r"\s+", " ", name.casefold().replace("ё", "е")).strip(" .,:;!?\"'«»")


def stem(name: str) -> str:
    """Names change their endings in Slavic languages: match on the stem."""
    return re.sub(r"(?<=.{3})[аяоеыиьйуюіaeo]$", "", name.strip().casefold())


def mentions(text: str, name: str) -> bool:
    """The name, with any Slavic ending, in the text."""
    found = stem(name)
    return len(found) >= 3 and bool(
        re.search(rf"(?<!\w){re.escape(found)}\w{{0,3}}(?!\w)", text.casefold())
    )


def word_stem(word: str) -> str:
    """One word of a name without the letters a case ending may change, by length alone:
    three letters stay whole, four or five lose one, longer ones two ("тараса" -> "тара").
    Used where a stem is looked for as a plain substring: card matching and the chat."""
    cut = 0 if len(word) <= 3 else 1 if len(word) <= 5 else 2
    return word[: len(word) - cut]
