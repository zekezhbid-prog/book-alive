"""The text of scenes: paragraphs of a chapter, headings, the text of a scene and of its
blocks, titles, whose cards are named in it. Used by the other files of `scenes`, by
`illustrations` and the chat; depends on none of them."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chapter, Entity, Project, Scene
from app.names import mentions, norm


def paragraphs_of(chapter: Chapter) -> list[str]:
    return chapter.text.split("\n\n") if chapter.text else []


def _folded(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text).casefold().split())


def _clue(hint: str, words: int = 5) -> str:
    """The first words of a scene's first sentence: what tells it apart from a namesake."""
    sentence = re.split(r"[.!?…\n]", hint.strip(), maxsplit=1)[0]
    return " ".join(sentence.split()[:words]).strip(" ,;:—-")


def distinct_titles(pairs: list) -> None:
    """Scenes of one episode never share a title (owner's notes 05.12, item 150): a repeated
    title gets the first words of what happens in the scene (`hint`: its action or summary),
    and titles the words cannot tell apart get a number. `pairs`: (scene, hint), in order."""
    counts: dict[str, int] = {}
    for scene, _ in pairs:
        counts[_folded(scene.title)] = counts.get(_folded(scene.title), 0) + 1
    for scene, hint in pairs:
        clue = _clue(hint)
        if counts[_folded(scene.title)] > 1 and clue and _folded(clue) not in _folded(scene.title):
            scene.title = f"{scene.title}: {clue}"[:300]
    totals: dict[str, int] = {}
    for scene, _ in pairs:
        totals[_folded(scene.title)] = totals.get(_folded(scene.title), 0) + 1
    seen: dict[str, int] = {}
    for scene, _ in pairs:
        key = _folded(scene.title)
        if totals[key] > 1:
            seen[key] = seen.get(key, 0) + 1
            scene.title = f"{scene.title[:290]} ({seen[key]})"


def is_heading(paragraph: str, project_title: str, chapter_title: str) -> bool:
    """A title line inside the chapter text ("THE BOOK TITLE"): the book's or the chapter's
    name, or a short line in capitals without a sentence end. Names in it are not the
    scene's cast (owner's notes 25.11: a name was taken from the book title)."""
    line = paragraph.strip()
    if not line or "\n" in line or len(line.split()) > 10:
        return False
    folded = _folded(line)
    if not folded:
        return True
    if folded == _folded(chapter_title) or folded == _folded(project_title):
        return True
    # The book's title with a working mark ("… MAIN"): two words or more of it, in order.
    if len(folded.split()) >= 2 and f" {folded} " in f" {_folded(project_title)} ":
        return True
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 3 and line.upper() == line and line[-1] not in ".!?…"


def story_text(paragraphs: list[str], project_title: str, chapter_title: str) -> str:
    """The paragraphs without title lines: what the cast of a scene is looked for in."""
    return "\n\n".join(p for p in paragraphs if not is_heading(p, project_title, chapter_title))


def project_title(session: Session, chapter: Chapter) -> str:
    project = session.get(Project, chapter.project_id)
    return project.title if project else ""


def scene_text(scene: Scene, chapter: Chapter) -> str:
    return "\n\n".join(paragraphs_of(chapter)[scene.paragraph_from : scene.paragraph_to + 1])


def entities_in(session: Session, project_id: str, text: str, named: list[str]) -> list[str]:
    """Cards that belong to a stretch of text: named by the model, or found by name."""
    wanted = {norm(n) for n in named if n.strip()}
    found = []
    for entity in session.scalars(select(Entity).where(Entity.project_id == project_id)):
        names = [entity.name, *entity.aliases]
        by_model = any(norm(n) in wanted for n in names)
        by_text = any(mentions(text, n) for n in names)
        if by_model or by_text:
            found.append(entity.id)
    return found


def render_subscenes(subscenes: list[dict]) -> str:
    """The scene's text made of its blocks: what the video prompt and the export read."""
    blocks = []
    for n, sub in enumerate(subscenes, 1):
        if len(subscenes) == 1:  # a scene of one block (an episode's scene) has no number
            rows = [sub["heading"]] if sub["heading"] else []
        else:
            rows = [f"{n}. {sub['heading']}".rstrip(". ") if sub["heading"] else f"{n}."]
        if sub["action"]:
            rows.append(sub["action"])
        for line in sub["lines"]:
            who = ", ".join(p for p in (line["who"], line["how"]) if p)
            rows.append(f'{who}: "{line["text"]}"' if who else f'"{line["text"]}"')
        if sub["goal"]:
            rows.append(sub["goal"])
        blocks.append("\n".join(rows))
    return "\n\n".join(blocks)


def set_subscenes(scene: Scene, subscenes: list[dict]) -> None:
    # A JSON list is saved only when a new list is assigned.
    scene.subscenes = [dict(s) for s in subscenes]
    scene.summary = render_subscenes(scene.subscenes)
