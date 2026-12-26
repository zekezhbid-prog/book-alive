"""Plain text whose lines were cut at a fixed width ("hard-wrapped"): the lines of one
paragraph are joined back (LOR-25). Used by `extract` for TXT and MD files.

A line cut by a program is recognised by one thing: the first word of the next line would
not have fitted into it. Lines of verse, dialogue and headings end earlier, so they stay
lines of their own; long ones are told by how the next line begins."""

import re
from itertools import pairwise

from app.importing.headings import heading_family

# Widths programs wrap at; a longer usual line is a whole paragraph, a shorter one is verse.
MIN_WIDTH, MAX_WIDTH = 45, 120
MIN_PAIRS = 3  # fewer neighbouring lines say nothing about the file
CUT_SHARE = 0.4  # this share of line ends must be cuts; in verse and dialogue it is far lower
# A short file (fewer pairs than this) has to show more: most lines cut, and at least half of
# the next ones going on in lower case.
SHORT_PAIRS = 8
SHORT_CUT_SHARE, SHORT_LOWER_SHARE = 0.7, 0.5
SLACK = 0.9  # lines wrapped by hand stop a little short of the width
RED_LINE = 2  # spaces more than the line above has: a new paragraph
VERSE_EVEN = 0.75  # two lines are verse when the shorter one is at least this part of the longer
HYPHENATED_SHARE = 0.03  # words are split between lines all over the file, not just "кто-то"

_ENDS_SENTENCE = re.compile(r"[.!?…:;»\"”)]$")
_SPEECH = re.compile(r"^[—–-]\s+(?P<first>\S)")
_SPLIT_WORD = re.compile(r"[^\W\d_]-$")


def wrap_width(blocks: list[list[str]]) -> int | None:
    """The width the file's lines were cut at, or None when they were not. `blocks`: lines
    between blank ones."""
    lengths = sorted(len(line.strip()) for block in blocks for line in block)
    if not lengths:
        return None
    width = lengths[int(len(lengths) * 0.95)]  # a few longer lines (an address) do not count
    pairs = [pair for block in blocks for pair in pairwise(block)]
    if not MIN_WIDTH <= width <= MAX_WIDTH or len(pairs) < MIN_PAIRS:
        return None
    share = CUT_SHARE
    if len(pairs) < SHORT_PAIRS:
        share = SHORT_CUT_SHARE
        if sum(_goes_on(after) for _, after in pairs) < SHORT_LOWER_SHARE * len(pairs):
            return None
    cuts = sum(_is_cut(line, after, width) for line, after in pairs)
    return width if cuts >= share * len(pairs) else None


def _is_cut(line: str, after: str, width: float) -> bool:
    return len(line.strip()) + 1 + len(after.split()[0]) > width


def _goes_on(line: str) -> bool:
    """The line starts in lower case: the middle of a sentence."""
    return line.strip()[0].islower()


def group_lines(blocks: list[list[str]], width: int) -> list[list[str]]:
    """The lines of a hard-wrapped file (see `wrap_width`), a list for every paragraph."""
    groups: list[list[str]] = []
    for block in blocks:
        verse = _is_verse(block)
        groups.append([block[0]])
        for line, after in pairwise(block):
            if not verse and _continues(line, after, width):
                groups[-1].append(after)
            else:
                groups.append([after])
    return groups


def join_groups(groups: list[list[str]]) -> list[str]:
    """The paragraphs made of the lines of `group_lines`."""
    lines = [line for group in groups for line in group]
    split_words = sum(bool(_SPLIT_WORD.search(line.strip())) for line in lines)
    hyphenated = split_words > HYPHENATED_SHARE * len(lines)
    paragraphs: list[str] = []
    for group in groups:
        paragraph = group[0].strip()
        for line, after in pairwise(group):
            if not (_SPLIT_WORD.search(line.strip()) and _goes_on(after)):
                paragraph += " "
            elif hyphenated:
                paragraph = paragraph[:-1]
            paragraph += after.strip()
        paragraphs.append(paragraph)
    return paragraphs


def _is_verse(block: list[str]) -> bool:
    """A stanza: no line goes on in lower case. The width of the book says nothing here, a long
    line of verse may reach it. Two lines must also be about equally long: the second line of
    a short paragraph may begin with a capital too."""
    # shortcut: a stanza with a line in lower case that also reaches the width of the book is
    # taken for prose and may be joined; redo when a real book of such verse loses its lines.
    if len(block) < 2 or any(_goes_on(line) for line in block[1:]):
        return False
    lengths = [len(line.strip()) for line in block]
    return len(block) > 2 or min(lengths) >= VERSE_EVEN * max(lengths)


def _continues(line: str, after: str, width: int) -> bool:
    """Whether `after` goes on with the paragraph `line` belongs to."""
    text, following = line.strip(), after.strip()
    if _indent(after) >= _indent(line) + RED_LINE:
        return False
    # A heading and a reply begin a paragraph whatever the line above ends with.
    if _is_heading(following) or (_is_heading(text) and not _is_cut(line, after, width)):
        return False
    # "— это" after an unfinished line is a dash inside a sentence, "— Это" is a reply.
    speech = _SPEECH.match(following)
    if speech and (_ENDS_SENTENCE.search(text) or not speech["first"].islower()):
        return False
    if _is_cut(line, after, width * SLACK):
        return True
    # A line cut early by hand, in the middle of a sentence.
    return _goes_on(after) and len(text) >= width * 0.6


def _is_heading(text: str) -> bool:
    """A chapter line; in lower case it is prose that only begins with such a word."""
    return not text[0].islower() and heading_family(text) is not None


def _indent(line: str) -> int:
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
