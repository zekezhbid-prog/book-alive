"""Scenes: a stretch of a chapter, who is in it, and the prompt that brings it to life."""

import io
import json
import re
import zipfile
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.entities import norm
from app.config import settings
from app.images import angles
from app.images.styles import style_key, style_prompt
from app.llm.calls import TextModel
from app.models import (
    FACT_PERMANENT,
    FACT_STATE,
    KIND_CHARACTER,
    KIND_ITEM,
    Chapter,
    Entity,
    Episode,
    Image,
    Project,
    Scene,
    SceneSplit,
    now,
)

SPLIT_SYSTEM = """You divide one chapter of a book into scenes for a screen adaptation. \
The paragraphs are numbered from 0.

A scene is a continuous stretch of the text in one place and time. Rules:
- Cover every paragraph, in order, with no gaps and no overlaps.
- "from" and "to" are paragraph numbers, inclusive.
- "title": a few words, in the language of the chapter. Scenes of one episode never \
share a title: each names what happens in it.
- "summary": one or two sentences in the language of the chapter: what happens in the \
scene. It only tells the scenes apart in a list; the scene's text for the screen is \
written later from the paragraphs.
- A story told or remembered inside a conversation (someone recalls the past, tells what \
happened elsewhere) belongs to the scene of that conversation, however long it is: it is \
filmed as its own sub-scenes later. Do not cut the conversation around it.
- A scene ends after its turn - the moment that changes the situation (a revelation, a \
decision, a vow, an arrival) and the reactions to it - never in the middle of it.
- A paragraph marked [heading] is a title of the book or the chapter, not part of the story.
- Do not make a scene of a passage that only announces, sums up or comments on what a \
neighbouring scene shows: join it to that scene. Two scenes must never tell the same event. \
A short chapter is often a single scene.
- Episodes: decide by the meaning what each piece becomes. A small, whole action is one \
scene and an episode of its own. A whole action too long for one scene (one clip of 5 to 15 \
seconds per moment) is told in several scenes that make one episode. Scenes that belong \
together in sense (one action, one exchange, one chase) share an episode. "episode": the \
episode's number, from 1, the same for every scene of it; an episode's scenes follow each \
other. "episode_title": a few words for an episode of several scenes, on its first scene; \
"" otherwise. Do not join scenes that only happen to be near each other.
- "characters": names of those who take part, as the text writes them. When a scene calls \
someone by a common word only ("the boys", "she", "the old man"), give the name the chapter \
makes clear. "location": the name of the place, or an empty string.

Reply with one JSON object and nothing else:
{"scenes": [{"from": 0, "to": 4, "title": "", "summary": "", "episode": 1, \
"episode_title": "", "characters": [], "location": ""}]}"""

VIDEO_SYSTEM = """You write one prompt for an AI video generator that makes video with \
sound: 5 to 15 seconds that bring a scene from a book to life.

Rules:
- English, except the spoken lines. Under 250 words, no line breaks.
- A scene may take several shots. When the action moves on (someone arrives, then they \
talk, then one leaves) or the camera has to change, write 2 to 4 shots, each beginning with \
its number and time, for example: Shot 1 (0-4s): ... Shot 2 (4-9s): ... Otherwise write one \
shot. Each shot has one clear action.
- Dialogue: when people speak in the scene text, put their lines into the shot where they \
are said, word for word in the language of the book, in quotation marks, with who says \
them and how (for example: the figure from reference 1 says quietly: "..."). Take only \
lines the text gives, the ones that fit the time, about 2.5 words a second. Also name the \
sounds of the place in a few words.
- Video models do not know the book. Never rely on names: describe who is on screen by how \
they look. When you use a reference picture for someone, call them "the figure from \
reference N" and add only what the picture cannot show (action, expression, state).
- Choose the reference pictures the shots need from those listed. For each person or place \
on screen, take the look made for this chapter when there is one; otherwise take only the \
base views the shots need (a face for a close-up, a full-length view for a wide shot). Use \
as few as serve, at most 4 in all, and mention in the prompt only the ones you chose.
- Appearance comes only from the facts given. Do not invent clothes, colours or features.
- A character's "nature" says how it moves, speaks and feels: let it shape the pace and \
manner of its movements, the tone of its lines and its expression, unless the scene shows \
otherwise.
- Say once where it happens, the time of day and the light; for each shot the camera: shot \
size and one movement.
- If the author's note below asks for something, it overrides your own choices.
- End with the style, word for word: {style}

Reply with one JSON object and nothing else:
{{"references": [1, 3], "prompt": ""}}"""

REFINE_SYSTEM = """Below are a scene of a book, who is in it with the reference pictures \
that may go with the video, a prompt for an AI video generator written for it, and a change \
the author wants. Rewrite the prompt with that change and keep everything else as it is, \
including the shots, the spoken lines (in the language of the book) and the style at the end.

- The prompt calls people and places "the figure from reference N"; N are the numbers of \
the list below. Keep the pictures the prompt uses unless the change says otherwise.
- The author may ask to add a picture ("take the full-length view of ...", "we need the \
mill") or to drop one ("no reference for ..."): change the list and the prompt to match. \
Without a picture, describe that person or place by how they look.
- At most 4 pictures in all. English apart from the spoken lines, under 250 words, no line \
breaks.

Reply with one JSON object and nothing else:
{"references": [1, 3], "prompt": ""}"""


class SceneDraft(BaseModel):
    start: int = Field(alias="from")
    end: int = Field(alias="to")
    title: str = ""
    summary: str = ""
    # The model no longer marks "vivid" scenes (owner's notes 30.11, item 118); an old answer
    # may still carry the mark.
    vivid: bool = False
    # Scenes of one episode share its number (owner's notes 30.11, item 103); 0 is unknown.
    episode: int = 0
    episode_title: str = ""
    characters: list[str] = Field(default_factory=list)
    location: str = ""


class SceneDrafts(BaseModel):
    scenes: list[SceneDraft]


class VideoAnswer(BaseModel):
    references: list[int] = Field(default_factory=list)
    prompt: str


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


def _story_text(paragraphs: list[str], project_title: str, chapter_title: str) -> str:
    """The paragraphs without title lines: what the cast of a scene is looked for in."""
    return "\n\n".join(p for p in paragraphs if not is_heading(p, project_title, chapter_title))


def _project_title(session: Session, chapter: Chapter) -> str:
    project = session.get(Project, chapter.project_id)
    return project.title if project else ""


def scene_text(scene: Scene, chapter: Chapter) -> str:
    return "\n\n".join(paragraphs_of(chapter)[scene.paragraph_from : scene.paragraph_to + 1])


def episode_text(session: Session, episode: Episode) -> str:
    """The book's text from the first paragraph of the episode's scenes to the last one
    (owner's notes 30.11, item 121)."""
    chapter = session.get(Chapter, episode.chapter_id)
    if chapter is None or not episode.scenes:
        return ""
    start = min(s.paragraph_from for s in episode.scenes)
    end = max(s.paragraph_to for s in episode.scenes)
    return "\n\n".join(paragraphs_of(chapter)[start : end + 1])


def _stem(name: str) -> str:
    """Names change their endings in Slavic languages: match on the stem."""
    return re.sub(r"(?<=.{3})[аяоеыиьйуюіaeo]$", "", name.strip().casefold())


def _mentions(text: str, name: str) -> bool:
    """The name, with any Slavic ending, in the text."""
    stem = _stem(name)
    return len(stem) >= 3 and bool(
        re.search(rf"(?<!\w){re.escape(stem)}\w{{0,3}}(?!\w)", text.casefold())
    )


def entities_in(session: Session, project_id: str, text: str, named: list[str]) -> list[str]:
    """Cards that belong to a stretch of text: named by the model, or found by name."""
    wanted = {norm(n) for n in named if n.strip()}
    found = []
    for entity in session.scalars(select(Entity).where(Entity.project_id == project_id)):
        names = [entity.name, *entity.aliases]
        by_model = any(norm(n) in wanted for n in names)
        by_text = any(_mentions(text, n) for n in names)
        if by_model or by_text:
            found.append(entity.id)
    return found


def propose_scenes(session: Session, model: TextModel, chapter: Chapter) -> SceneSplit:
    """Ask the model for scene boundaries and keep them as the chapter's proposals. No card
    is made or removed here: the user picks a proposal (owner's notes 27.11, item 25)."""
    paragraphs = paragraphs_of(chapter)
    book = _project_title(session, chapter)
    numbered = "\n\n".join(
        f"[{n}] [heading] {text}" if is_heading(text, book, chapter.title) else f"[{n}] {text}"
        for n, text in enumerate(paragraphs)
    )
    headings = "\n".join(p for p in paragraphs if is_heading(p, book, chapter.title))
    answer = model.invoke_json(
        "split_scenes", [SystemMessage(SPLIT_SYSTEM), HumanMessage(numbered)], SceneDrafts
    )
    drafts = sorted(answer.scenes, key=lambda d: d.start)
    # The model's numbers are a suggestion; the result must tile the chapter exactly.
    spans: list[tuple[int, int, SceneDraft]] = []
    cursor = 0
    last = len(paragraphs) - 1
    for index, draft in enumerate(drafts):
        if cursor > last:
            break
        end = last if index == len(drafts) - 1 else min(max(draft.end, cursor), last)
        spans.append((cursor, end, draft))
        cursor = end + 1
    spans = _join_lead_ins(spans, paragraphs, book, chapter.title)
    proposals = []
    for index, (start, end, draft) in enumerate(spans):
        text = _story_text(paragraphs[start : end + 1], book, chapter.title)
        # A name the model took from a title line is not someone in the scene either.
        named = [
            n
            for n in [*draft.characters, draft.location]
            if not (_mentions(headings, n) and not _mentions(text, n))
        ]
        proposals.append(
            {
                "from": start,
                "to": end,
                "title": draft.title.strip()[:300],
                "summary": draft.summary.strip(),
                "vivid": draft.vivid,
                # Without a number from the model a scene is an episode of its own.
                "episode": draft.episode if draft.episode > 0 else 10_000 + index,
                "episode_title": draft.episode_title.strip()[:300],
                "entity_ids": entities_in(session, chapter.project_id, text, named),
            }
        )
    split = session.get(SceneSplit, chapter.id) or SceneSplit(
        chapter_id=chapter.id, project_id=chapter.project_id
    )
    split.chapter_hash = chapter.content_hash
    split.proposals = proposals
    split.created_at = now()
    session.add(split)
    session.commit()
    return split


def scene_from_proposal(session: Session, chapter: Chapter, proposal: dict) -> Scene:
    """The card of a proposal the user picked; picked twice, it is the same card."""
    same = session.scalars(
        select(Scene).where(
            Scene.chapter_id == chapter.id,
            Scene.chapter_hash == chapter.content_hash,
            Scene.paragraph_from == proposal["from"],
            Scene.paragraph_to == proposal["to"],
            Scene.origin == "auto",
        )
    ).first()
    if same is not None:
        return same
    scene = Scene(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        chapter_hash=chapter.content_hash,
        paragraph_from=proposal["from"],
        paragraph_to=proposal["to"],
        title=proposal["title"],
        summary=proposal["summary"],
        vivid=proposal.get("vivid", False),
        origin="auto",
        entity_ids=list(proposal["entity_ids"]),
    )
    _join_proposed_episode(session, chapter, proposal, scene)
    session.add(scene)
    session.commit()
    return scene


def _join_proposed_episode(
    session: Session, chapter: Chapter, proposal: dict, scene: Scene
) -> None:
    """A card of a proposal joins the episode of the cards already made from proposals of
    the same episode (owner's notes 30.11, item 103), in the chapter's order; the first card
    of an episode makes it."""
    split = session.get(SceneSplit, chapter.id)
    number = proposal.get("episode")
    siblings = [
        p
        for p in (split.proposals if split else [])
        if number is not None and p.get("episode") == number
    ]
    target = None
    for other in siblings:
        if (other["from"], other["to"]) == (proposal["from"], proposal["to"]):
            continue
        card = session.scalars(
            select(Scene).where(
                Scene.chapter_id == chapter.id,
                Scene.chapter_hash == chapter.content_hash,
                Scene.paragraph_from == other["from"],
                Scene.paragraph_to == other["to"],
                Scene.origin == "auto",
            )
        ).first()
        if card is not None and card.episode is not None:
            target = card.episode
            break
    if target is None:
        episode = own_episode(scene)
        titled = next((p["episode_title"] for p in siblings if p.get("episode_title")), "")
        if len(siblings) > 1 and titled:
            episode.title = titled
        return
    members = sorted([*target.scenes, scene], key=lambda s: s.paragraph_from)
    scene.episode = target
    for n, member in enumerate(members):
        member.position = n
    distinct_titles([(m, m.summary) for m in members])


# A stretch marked by hand longer than this is broken into scenes of one episode at once
# (owner's notes 30.11, item 103); a shorter one stays one scene and asks no model.
MARK_SPLIT_CHARS = 1500

# A stretch with less story than this is a line or two of lead-in, not a scene to film.
LEAD_IN_CHARS = 60


def _join_lead_ins(
    spans: list[tuple[int, int, SceneDraft]], paragraphs: list[str], book: str, title: str
) -> list[tuple[int, int, SceneDraft]]:
    """Join a stretch with almost no story to the scene after it (the last one to the scene
    before), keeping that scene's title and description: owner's notes 26.11, a prologue
    line "a miracle happened" became a second card about the same falling star."""
    joined = list(spans)
    n = 0
    while len(joined) > 1 and n < len(joined):
        start, end, _ = joined[n]
        if len(_story_text(paragraphs[start : end + 1], book, title)) >= LEAD_IN_CHARS:
            n += 1
            continue
        if n + 1 < len(joined):
            _, next_end, draft = joined[n + 1]
            joined[n : n + 2] = [(start, next_end, draft)]
            n += 1  # joined once: a run of short lines must not melt into one scene (review)
        else:
            before_start, _, draft = joined[n - 1]
            joined[n - 1 : n + 1] = [(before_start, end, draft)]
            break
    return joined


def mark_scene(session: Session, chapter: Chapter, start: int, end: int, title: str) -> Scene:
    """A scene the user marked in the reader. No model involved."""
    picked = paragraphs_of(chapter)[start : end + 1]
    text = "\n\n".join(picked)
    story = _story_text(picked, _project_title(session, chapter), chapter.title)
    scene = Scene(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        chapter_hash=chapter.content_hash,
        paragraph_from=start,
        paragraph_to=end,
        title=title.strip()[:300] or text[:60].strip(),
        summary="",
        vivid=False,
        origin="manual",
        entity_ids=entities_in(session, chapter.project_id, story, []),
    )
    own_episode(scene)
    session.add(scene)
    session.commit()
    return scene


# ---------- sub-scenes (owner's notes 28.11, items 67, 68) ----------

BREAKDOWN_SYSTEM = """You break one scene of a book into sub-scenes for a screen \
adaptation, the way a screenwriter writes a scene breakdown. The scene's paragraphs are \
numbered; the paragraphs before and after are given for context only.

A sub-scene is one place, one time and one action (or one exchange of lines). Start a new \
sub-scene when the place or the time changes, when someone enters or leaves and that \
changes the situation, or when the goal changes or the situation turns. A story a \
character tells or remembers is not someone talking: show the events of it as sub-scenes \
of their own, in their own place and time, one for each different event, with the telling \
as a voice-over; the return to the present is a new sub-scene. Smaller is better: each \
sub-scene must fit one video clip of 5 to 15 seconds. A scene with a single action is one \
sub-scene.

For each sub-scene, in the language of the book:
- "heading": where and when, as the text says or clearly implies ("" for what is not \
known), and a mark in the language of the book for a remembered or told event, for \
example "a hut by the river - night, remembered".
- "past": true for events a character tells or remembers.
- "cast": who is on screen, by name. When the text calls someone by a common word only \
("the boys", "she", "the old man"), give the name the chapter makes clear (see "Named in \
the chapter so far"); leave out who cannot be told.
- "action": what is seen and heard, in the present tense, one thing after another. Only \
what a camera can show: feelings through face, gesture and pause. Never write "he \
remembers that..." - show the remembered events themselves.
- "lines": the spoken lines copied word for word from the scene's paragraphs, each with \
who says it and how; the telling of a story is a voice-over ("voice": true) over the \
sub-scene of that event. At most about 35 words of lines per sub-scene: give the rest of a \
long speech to the next sub-scenes, in order.
- "goal": one line - who wants what here and what stands in the way; "" if nothing.
- "from", "to": the numbers of the paragraphs it comes from, inclusive; sub-scenes made \
from one long paragraph share it.
Add nothing the book and the neighbouring paragraphs do not give.

Reply with one JSON object and nothing else:
{"subscenes": [{"from": 0, "to": 0, "heading": "", "past": false, "cast": [], \
"action": "", "lines": [{"who": "", "how": "", "text": "", "voice": false}], "goal": ""}]}"""


class SpokenLine(BaseModel):
    who: str = ""
    how: str = ""
    text: str = ""
    voice: bool = False


class SubsceneDraft(BaseModel):
    start: int = Field(default=0, alias="from")
    end: int = Field(default=0, alias="to")
    heading: str = ""
    past: bool = False
    cast: list[str] = Field(default_factory=list)
    action: str = ""
    lines: list[SpokenLine] = Field(default_factory=list)
    goal: str = ""


class Breakdown(BaseModel):
    subscenes: list[SubsceneDraft] = Field(default_factory=list)


def _words(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def is_quoted(line: str, source: str) -> bool:
    """The book's own words: every piece of the line between "…" stands in the source."""
    pieces = [_words(p) for p in re.split(r"…|\.\.\.", line)]
    pieces = [p for p in pieces if p]
    return bool(pieces) and all(p in _words(source) for p in pieces)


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


def break_down(
    session: Session, model: TextModel, project: Project, scene: Scene, chapter: Chapter
) -> None:
    """The scene's text for the screen, block by block, written anew from the book's text
    ("Rebuild" and a new card); the author's changes to it are replaced."""
    paragraphs = paragraphs_of(chapter)
    book, title = project.title, chapter.title
    first, last = scene.paragraph_from, scene.paragraph_to

    def numbered(start: int, end: int) -> str:
        return "\n\n".join(
            f"[{n}] {paragraphs[n]}"
            for n in range(max(start, 0), min(end, len(paragraphs) - 1) + 1)
            if not is_heading(paragraphs[n], book, title)
        )

    so_far = _story_text(paragraphs[: last + 1], book, title)
    named_in_chapter = ", ".join(
        entity.name
        for entity in (session.get(Entity, i) for i in entities_in(session, project.id, so_far, []))
        if entity is not None
    )
    message = "\n".join(
        [
            "Before the scene (context only):",
            numbered(first - 3, first - 1) or "(start of the chapter)",
            "",
            "The scene:",
            numbered(first, last),
            "",
            "After the scene (context only):",
            numbered(last + 1, last + 3) or "(end of the chapter)",
            "",
            # The scene may say only "the boys" or "she": the chapter tells who they are
            # (owner's notes 05.12, item 152).
            "Named in the chapter so far: " + (named_in_chapter or "nobody"),
        ]
    )
    answer = model.invoke_json(
        "break_down_scene", [SystemMessage(BREAKDOWN_SYSTEM), HumanMessage(message)], Breakdown
    )
    source = "\n\n".join(paragraphs[first : last + 1])
    subscenes = []
    for draft in sorted(answer.subscenes, key=lambda d: d.start):
        start = min(max(draft.start, first), last)
        end = min(max(draft.end, start), last)
        lines = [
            {
                "who": ln.who.strip(),
                "how": ln.how.strip(),
                "text": ln.text.strip(),
                "voice": ln.voice,
            }
            for ln in draft.lines
            if is_quoted(ln.text, source)  # an unverified line is dropped, never shown
        ]
        if not (draft.action.strip() or lines):
            continue
        cast = [c.strip() for c in draft.cast if c.strip()]
        subscenes.append(
            {
                "from": start,
                "to": end,
                "heading": draft.heading.strip()[:300],
                "past": draft.past,
                "cast": cast,
                # Only who the model put on screen: a long paragraph names many more.
                "entity_ids": entities_in(session, project.id, " ".join(cast), cast),
                "action": draft.action.strip(),
                "lines": lines,
                "goal": draft.goal.strip(),
            }
        )
    if not subscenes:
        # Nothing usable: the scene stays one block made of its book text.
        subscenes = [
            {
                "from": first,
                "to": last,
                "heading": "",
                "past": False,
                "cast": [],
                "entity_ids": list(scene.entity_ids),
                "action": _story_text(paragraphs[first : last + 1], book, title),
                "lines": [],
                "goal": "",
            }
        ]
    set_subscenes(scene, subscenes)
    # Who the blocks put on screen is in the scene, even when its text only says "she".
    scene.entity_ids = list(
        dict.fromkeys([*scene.entity_ids, *(i for sub in subscenes for i in sub["entity_ids"])])
    )
    session.commit()


# ---------- episodes (owner's notes 29.11, items 69 to 73) ----------


def own_episode(scene: Scene) -> Episode:
    """A new scene is an episode of one scene until scenes are added to it."""
    scene.episode = Episode(
        project_id=scene.project_id,
        chapter_id=scene.chapter_id,
        title=scene.title,
        summary=scene.summary,
    )
    scene.position = 0
    return scene.episode


def spread(session: Session, scene: Scene) -> list[Scene]:
    """The blocks of a broken-down scene become scenes of its episode, in order (item 67 as
    decided on 29.11.2026). The scene keeps the first block and its prompt, dialogue and
    references; the others are new scenes after it. Returns the scenes made of the blocks."""
    episode = scene.episode or own_episode(scene)
    blocks = [dict(b) for b in scene.subscenes or []]
    if len(blocks) < 2:
        return [scene]
    if len(episode.scenes) <= 1:
        # The scene was the whole episode: its text before the split is the episode's.
        episode.title = scene.title
        episode.summary = render_subscenes(blocks)
    for later in episode.scenes:
        if later is not scene and later.position > scene.position:
            later.position += len(blocks) - 1
    made = [scene]
    for n, block in enumerate(blocks):
        target = scene
        if n:
            target = Scene(
                project_id=scene.project_id,
                chapter_id=scene.chapter_id,
                chapter_hash=scene.chapter_hash,
                origin=scene.origin,
                vivid=False,
                episode=episode,
                position=scene.position + n,
            )
            session.add(target)
            made.append(target)
        target.paragraph_from, target.paragraph_to = block["from"], block["to"]
        target.title = (block["heading"] or f"{episode.title} {n + 1}")[:300]
        target.entity_ids = list(block.get("entity_ids") or scene.entity_ids)
        set_subscenes(target, [block])
    distinct_titles(
        [(s, s.summary) for s in episode.scenes if s not in made]
        + [(target, block.get("action", "")) for target, block in zip(made, blocks)]
    )
    session.commit()
    return made


def episode_references(session: Session, project: Project, episode: Episode | None) -> list[Image]:
    """The pictures chosen once for every scene of the episode (item 72), those still there
    and in the project's current style."""
    if episode is None:
        return []
    key = style_key(project)
    pictures = [session.get(Image, i) for i in episode.reference_ids or []]
    return [p for p in pictures if p is not None and p.style_key == key]


def choose_episode_references(
    session: Session, project: Project, episode: Episode, image_ids: list[str]
) -> None:
    """The user's choice: pictures of this project in its current style, in the given order."""
    key = style_key(project)
    allowed = set(
        session.scalars(
            select(Image.id).where(
                Image.project_id == project.id,
                Image.id.in_(image_ids),
                Image.style_key == key,
            )
        ).all()
    )
    episode.reference_ids = [i for i in dict.fromkeys(image_ids) if i in allowed]


class BadMerge(ValueError):
    """Fewer than two scenes, a scene of another episode, or scenes not side by side."""


def merge_scenes(session: Session, episode: Episode, scene_ids: list[str]) -> Scene:
    """Neighbouring scenes of an episode made one (owner's notes 29.11, item 83), no model:
    their texts joined in order, their references put together; the dialogue, the prompt and
    the title stay the first one's, the others' first frames move to it."""
    wanted = set(scene_ids)
    picked = [s for s in episode.scenes if s.id in wanted]
    if len(picked) < 2 or len(picked) != len(wanted):
        raise BadMerge("bad_merge")
    positions = [s.position for s in picked]
    if positions != list(range(positions[0], positions[0] + len(picked))):
        raise BadMerge("scenes_not_side_by_side")
    first, rest = picked[0], picked[1:]
    first.paragraph_from = min(s.paragraph_from for s in picked)
    first.paragraph_to = max(s.paragraph_to for s in picked)
    first.summary = "\n\n".join(s.summary.strip() for s in picked if s.summary.strip())
    first.subscenes = [dict(b) for s in picked for b in s.subscenes or []]
    first.entity_ids = list(dict.fromkeys(i for s in picked for i in s.entity_ids))
    first.reference_ids = list(dict.fromkeys(i for s in picked for i in s.reference_ids))
    first.vivid = any(s.vivid for s in picked)
    gone = {s.id for s in rest}
    for frame in session.scalars(select(Image).where(Image.scene_id.in_(gone))):
        frame.scene_id = first.id
    for scene in rest:
        session.delete(scene)
    for n, scene in enumerate(s for s in episode.scenes if s.id not in gone):
        scene.position = n
    session.commit()
    session.expire(episode, ["scenes"])  # the list still holds the deleted ones
    return first


def group_scenes(session: Session, scene: Scene, scene_ids: list[str]) -> Episode:
    """The scene and the ticked scenes of its chapter made one episode (owner's notes 30.11,
    items 122, 124), no model: each stays a scene of its own, in the chapter's order. The
    episode of several scenes one of them already had is kept, otherwise a new one is made;
    episodes left empty go, the others close their gaps."""
    wanted = {scene.id, *scene_ids}
    picked = sorted(
        session.scalars(
            select(Scene).where(
                Scene.project_id == scene.project_id,
                Scene.chapter_id == scene.chapter_id,
                Scene.id.in_(wanted),
            )
        ).all(),
        key=lambda s: (s.paragraph_from, s.position),
    )
    if len(picked) < 2 or len(picked) != len(wanted):
        raise BadMerge("bad_merge")
    shared = [s.episode for s in picked if s.episode and len(s.episode.scenes) > 1]
    target = shared[0] if shared else None
    if target is None:
        target = Episode(
            project_id=scene.project_id, chapter_id=scene.chapter_id, title=picked[0].title
        )
        session.add(target)
    left = {s.episode for s in picked if s.episode and s.episode is not target}
    for item in picked:
        item.episode = target
    session.flush()
    for episode in left:
        session.expire(episode, ["scenes"])
        if not episode.scenes:
            session.delete(episode)
        for n, other in enumerate(episode.scenes):
            other.position = n
    session.expire(target, ["scenes"])
    members = sorted(target.scenes, key=lambda s: (s.paragraph_from, s.position))
    for n, member in enumerate(members):
        member.position = n
    session.commit()
    return target


def drop_from_episode(session: Session, scene: Scene) -> None:
    """Before a scene is deleted: an episode left without scenes goes too, the others
    close the gap."""
    episode = scene.episode
    if episode is None:
        return
    rest = [s for s in episode.scenes if s is not scene]
    for n, other in enumerate(rest):
        other.position = n
    if not rest:
        session.delete(episode)


# ---------- references ----------


@dataclass
class Reference:
    number: int
    image: Image
    entity: Entity
    role: str  # main | look


def pick_images(project: Project, entity: Entity, chapter: Chapter) -> list[tuple[Image, str]]:
    """The best main pictures (a face and a full-length view), and the look whose chapter
    range covers this chapter. Only pictures in the project's current style count."""
    key = style_key(project)
    positions = {c.id: c.position for c in project.chapters}
    current = [i for i in entity.images if i.style_key == key]
    picked = [(i, "main") for i in angles.for_scene(current, key)]

    def span(image: Image) -> tuple[int, int]:
        return (
            positions.get(image.chapter_from_id, 0),
            positions.get(image.chapter_to_id, len(positions)),
        )

    looks = [
        i
        for i in current
        if not i.is_main
        and (i.look_label or i.chapter_from_id or i.chapter_to_id)
        and span(i)[0] <= chapter.position <= span(i)[1]
    ]
    if looks:
        # The narrowest range is the most specific statement about this chapter.
        picked.append((min(looks, key=lambda i: span(i)[1] - span(i)[0]), "look"))
    return picked


def _cast(session: Session, scene: Scene) -> list[Entity]:
    entities = [session.get(Entity, entity_id) for entity_id in scene.entity_ids]
    # Characters first: they matter most for consistency, and models take few pictures.
    return sorted((e for e in entities if e), key=lambda e: (e.kind != KIND_CHARACTER, e.name))


def _covers(project: Project, image: Image, chapter: Chapter) -> bool:
    positions = {c.id: c.position for c in project.chapters}
    start = positions.get(image.chapter_from_id, 0)
    end = positions.get(image.chapter_to_id, len(positions))
    return start <= chapter.position <= end


def candidates(
    session: Session, project: Project, scene: Scene, chapter: Chapter
) -> list[Reference]:
    """Everything the model may choose from: every base view in the current style and every
    look whose chapters cover this one."""
    key = style_key(project)
    result: list[Reference] = []
    for entity in _cast(session, scene):
        for image in angles.mains(entity.images, key):
            result.append(Reference(len(result) + 1, image, entity, "main"))
        for image in entity.images:
            if (
                image.style_key == key
                and not image.is_main
                and (image.look_label or image.chapter_from_id or image.chapter_to_id)
                and _covers(project, image, chapter)
            ):
                result.append(Reference(len(result) + 1, image, entity, "look"))
    return result


def references(
    session: Session, project: Project, scene: Scene, chapter: Chapter
) -> list[Reference]:
    """The pictures that go with the video prompt: those the model chose when it wrote it,
    or, before that (or when they are gone or out of style), a choice by fixed rules."""
    by_id = {r.image.id: r for r in candidates(session, project, scene, chapter)}
    chosen = [by_id[i] for i in scene.reference_ids if i in by_id]
    # Ticked by hand, the choice holds even when it is empty (owner's notes 30.11, item 127).
    if not chosen and not scene.references_chosen:
        chosen = [
            Reference(0, image, entity, role)
            for entity in _cast(session, scene)
            for image, role in pick_images(project, entity, chapter)
        ]
    return [Reference(n, r.image, r.entity, r.role) for n, r in enumerate(chosen, 1)]


def shared_cards(
    session: Session, project: Project, episode: Episode
) -> list[tuple[Entity, Image | None]]:
    """Cards met in more than one scene of the episode (owner's notes 03.12, item 143), in the
    order of `_cast`, each with its main picture in the project's current style, if any."""
    seen: dict[str, int] = {}
    for scene in episode.scenes:
        for entity_id in dict.fromkeys(scene.entity_ids):
            seen[entity_id] = seen.get(entity_id, 0) + 1
    entities = [session.get(Entity, i) for i, n in seen.items() if n > 1]
    key = style_key(project)
    ordered = sorted((e for e in entities if e), key=lambda e: (e.kind != KIND_CHARACTER, e.name))
    return [(e, next(iter(angles.mains(e.images, key)), None)) for e in ordered]


def episode_pictures(
    session: Session, project: Project, episode: Episode
) -> tuple[list[Reference], list[dict]]:
    """Every picture the episode's scenes take, each once, and every card of its scenes that
    still lacks one, each once (owner's notes 05.12, item 153), in the scenes' order."""
    pictures: dict[str, Reference] = {}
    missing: dict[str, dict] = {}
    for scene in sorted(episode.scenes, key=lambda s: s.position):
        chapter = session.get(Chapter, scene.chapter_id)
        if chapter is None:
            continue
        for ref in references(session, project, scene, chapter):
            pictures.setdefault(ref.image.id, ref)
        for need in missing_references(session, project, scene):
            missing.setdefault(need["entity_id"], need)
    return list(pictures.values()), list(missing.values())


def missing_references(session: Session, project: Project, scene: Scene) -> list[dict]:
    """The pictures a scene would want and its cards do not have yet, by fixed rules and
    no model (owner's notes 26.11): a character's face and full-length view, one base
    picture of a place or object. Only pictures in the project's current style count."""
    key = style_key(project)
    missing = []
    chosen = set(scene.reference_ids)
    for entity in _cast(session, scene):
        # Owner's notes 30.11, item 127: a card whose pictures were all unticked by hand has
        # no reference in the video; the user is asked to tick or add one.
        usable = [i for i in entity.images if i.style_key == key]
        if scene.references_chosen and usable and not chosen & {i.id for i in usable}:
            missing.append(
                {"entity_id": entity.id, "name": entity.name, "kind": entity.kind, "need": "none"}
            )
            continue
        taken = {i.angle for i in angles.mains(entity.images, key)}
        has_main = bool(angles.mains(entity.images, key))
        if entity.kind == KIND_CHARACTER:
            needs = [
                need
                for need, views in (("face", angles.FACES), ("figure", angles.FIGURES))
                if not taken & set(views)
            ]
            # An animal or a bird has no face portraits, only views of its whole body.
            looks = entity.variants or []
            if looks and all(v.get("shape") == "creature" for v in looks):
                needs = [need for need in needs if need != "face"]
        else:
            needs = [] if has_main else ["base"]
        missing += [
            {"entity_id": entity.id, "name": entity.name, "kind": entity.kind, "need": need}
            for need in needs
        ]
    return missing


def choose_references(
    session: Session, project: Project, scene: Scene, chapter: Chapter, image_ids: list[str]
) -> None:
    """The user's own choice of the pictures that go with the scene (owner's notes 26.11),
    in the given order. Only pictures the scene may use count."""
    allowed = {r.image.id for r in candidates(session, project, scene, chapter)}
    scene.reference_ids = [i for i in dict.fromkeys(image_ids) if i in allowed]
    scene.references_chosen = True


def refresh_references(session: Session, project: Project, scene: Scene, chapter: Chapter) -> None:
    """ "Refresh" beside the scene's references (owner's notes 30.11, item 125), no model:
    the scene's cards found again by the names in its text, cards that are gone dropped
    (merged ones are already replaced, see `cards`), pictures that are gone or out of style
    dropped from the choice. The pictures the user ticked by hand stay."""
    alive = set(session.scalars(select(Entity.id).where(Entity.project_id == project.id)).all())
    text = scene_text(scene, chapter)
    found = entities_in(session, project.id, text, [])
    scene.entity_ids = list(dict.fromkeys([*(i for i in scene.entity_ids if i in alive), *found]))
    if scene.subscenes:
        scene.subscenes = [
            {**sub, "entity_ids": [i for i in sub.get("entity_ids") or [] if i in alive]}
            for sub in scene.subscenes
        ]
    allowed = {r.image.id for r in candidates(session, project, scene, chapter)}
    scene.reference_ids = [i for i in scene.reference_ids if i in allowed]


# ---------- prompt ----------


def _facts_at(project: Project, entity: Entity, chapter: Chapter) -> tuple[list[str], list[str]]:
    """Permanent traits, and the state as of this chapter: its own state facts, or
    those of the nearest earlier chapter that has any."""
    positions = {c.id: c.position for c in project.chapters}
    # The card's coherent appearance first (the user's own wins), then the separate traits.
    appearance = entity.appearance_own.strip() or entity.appearance.strip()
    permanent = [
        *([appearance] if appearance else []),
        *(f.text for f in entity.facts if f.category == FACT_PERMANENT),
    ]
    earlier = [
        f
        for f in entity.facts
        if f.category == FACT_STATE and positions.get(f.chapter_id, -1) <= chapter.position
    ]
    if not earlier:
        return permanent, []
    latest = max(positions.get(f.chapter_id, -1) for f in earlier)
    return permanent, [f.text for f in earlier if positions.get(f.chapter_id) == latest]


def _label(ref: Reference) -> str:
    if ref.role == "look":
        return f"look: {ref.image.look_label}" if ref.image.look_label else "look for this chapter"
    return ", ".join(filter(None, ["base", ref.image.angle]))


def scene_context(
    session: Session,
    project: Project,
    scene: Scene,
    chapter: Chapter,
    note: str,
    refs: list[Reference],
) -> str:
    # The scene's own text is what gets filmed; the book's text stays for the spoken lines
    # and small details (owner's notes 28.11, item 51). No scene text yet: the book's text.
    if scene.summary.strip():
        lines = [
            "Scene text (film this; where the book differs, follow this):",
            scene.summary.strip(),
            "",
            "The book's text of the scene (for the spoken lines and details only):",
            scene_text(scene, chapter),
            "",
        ]
    else:
        lines = ["Scene text:", scene_text(scene, chapter), ""]
    for entity_id in scene.entity_ids:
        entity = session.get(Entity, entity_id)
        if entity is None:
            continue
        permanent, state = _facts_at(project, entity, chapter)
        numbers = [f"reference {r.number} ({_label(r)})" for r in refs if r.entity.id == entity.id]
        kind = {KIND_CHARACTER: "Character", KIND_ITEM: "Item"}.get(entity.kind, "Location")
        lines.append(f"{kind}: {entity.name} - {', '.join(numbers) or 'no reference picture'}")
        lines += [f"  permanent: {t}" for t in permanent]
        lines += [f"  at this point: {t}" for t in state]
        # How it behaves, speaks and moves: for the acting in the video (owner's notes, item 28).
        if entity.temper.strip():
            lines.append(f"  nature: {' '.join(entity.temper.split())}")
    if note.strip():
        lines += ["", f"Author's note: {note.strip()}"]
    return "\n".join(lines)


_REFERENCE = re.compile(r"\b(references?\s+)(\d+)\b", re.IGNORECASE)


def _renumbered(prompt: str, numbers: list[int], pool: list[Reference]) -> tuple[str, list[str]]:
    """The prompt with the pool's numbers turned into 1, 2... in the order the pictures go
    into the archive, and their ids. A picture the prompt names counts as chosen even if the
    list forgot it."""
    named = {int(m.group(2)) for m in _REFERENCE.finditer(prompt)}
    chosen = [r for r in pool if r.number in {*numbers, *named}]
    new_number = {r.number: n for n, r in enumerate(chosen, 1)}
    prompt = _REFERENCE.sub(
        lambda m: m.group(1) + str(new_number.get(int(m.group(2)), m.group(2))), prompt
    )
    return prompt, [r.image.id for r in chosen]


_THING = {KIND_CHARACTER: "a character", KIND_ITEM: "an object"}


def _mention_all(prompt: str, refs: list[Reference]) -> str:
    """Every picture that goes with the video is named in its prompt (owner's notes 05.12,
    item 151): those the model left out are listed at the end by what they show, without
    names, which video models do not know. `refs` are numbered as in the archive."""
    named = {int(m.group(2)) for m in _REFERENCE.finditer(prompt)}
    missing = [r for r in refs if r.number not in named]
    if not missing:
        return prompt

    def shows(ref: Reference) -> str:
        thing = _THING.get(ref.entity.kind, "the place")
        if ref.role == "look":
            return f"{thing}, its look in this scene"
        view = ref.image.angle.replace("_", " ")
        return f"{thing}, {view} view" if view else thing

    listed = "; ".join(f"reference {r.number} - {shows(r)}" for r in missing)
    return f"{prompt.rstrip()} Reference pictures: {listed}."


def video_prompt(
    session: Session, model: TextModel, project: Project, scene: Scene, note: str
) -> tuple[str, list[str]]:
    """The prompt and the ids of the pictures it refers to, renumbered from 1 in the
    order they go into the archive."""
    chapter = session.get(Chapter, scene.chapter_id)
    pool = candidates(session, project, scene, chapter)
    system = VIDEO_SYSTEM.format(style=style_prompt(project) or "(no style chosen: omit this part)")
    context = scene_context(session, project, scene, chapter, note, pool)
    answer = model.invoke_json(
        "video_prompt", [SystemMessage(system), HumanMessage(context)], VideoAnswer
    )
    prompt, ids = _renumbered(answer.prompt.strip(), answer.references, pool)
    if not ids:
        # The model chose none: the pictures the scene has go with the video all the same.
        ids = [r.image.id for r in references(session, project, scene, chapter)]
    prompt = _mention_all(prompt, _numbered(ids, pool))
    return with_episode_line(session, project, scene, prompt), ids


def _numbered(ids: list[str], pool: list[Reference]) -> list[Reference]:
    by_id = {r.image.id: r for r in pool}
    return [
        Reference(n, by_id[i].image, by_id[i].entity, by_id[i].role)
        for n, i in enumerate((i for i in ids if i in by_id), 1)
    ]


def refine_prompt(
    session: Session, model: TextModel, project: Project, scene: Scene, change: str
) -> tuple[str, list[str]]:
    """The author's change to the video prompt, said in the scene's dialogue: it may also
    take a reference picture in or leave one out (owner's notes 27.11, scene dialogue)."""
    chapter = session.get(Chapter, scene.chapter_id)
    pool = candidates(session, project, scene, chapter)
    by_id = {r.image.id: r for r in pool}
    # The prompt counts its pictures from 1 in the scene's order; the model sees the pool's.
    current = [by_id[i] for i in scene.reference_ids if i in by_id]
    to_pool = {n: r.number for n, r in enumerate(current, 1)}
    prompt = _REFERENCE.sub(
        lambda m: m.group(1) + str(to_pool.get(int(m.group(2)), m.group(2))), scene.prompt
    )
    used = ", ".join(str(r.number) for r in current) or "none"
    request = "\n".join(
        [
            scene_context(session, project, scene, chapter, "", pool),
            "",
            f"Pictures the prompt uses now: {used}",
            "",
            f"Prompt:\n{prompt}",
            "",
            f"Change wanted:\n{change}",
        ]
    )
    answer = model.invoke_json(
        "refine_prompt", [SystemMessage(REFINE_SYSTEM), HumanMessage(request)], VideoAnswer
    )
    prompt, ids = _renumbered(answer.prompt.strip(), answer.references, pool)
    prompt = _mention_all(prompt, _numbered(ids, pool))
    return with_episode_line(session, project, scene, prompt), ids


# ---------- length ----------

# Spoken words a second, as the video prompt counts them; an action takes about two seconds.
WORDS_PER_SECOND = 2.5
ACTION_SECONDS = 2.0
_QUOTED = re.compile(r"«([^»]*)»|\"([^\"]*)\"|“([^”]*)”|„([^“”]*)[“”]")
_SENTENCE = re.compile(r"[^.!?…]+[.!?…]*")
_SHOT_TIME = re.compile(r"(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*s(?:ec)?\b", re.IGNORECASE)


def _spoken_and_rest(text: str) -> tuple[list[str], str]:
    """The spoken lines of a text and the rest of it. A paragraph that opens with a dash is
    a line of dialogue up to the author's words between dashes."""
    spoken: list[str] = []
    rest: list[str] = []
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if paragraph[:1] in "—–-" and paragraph[1:2] == " ":
            pieces = re.split(r"\s[—–]\s", paragraph[2:])
            spoken += pieces[0::2]
            rest += pieces[1::2]
            continue
        spoken += ["".join(m.groups(default="")) for m in _QUOTED.finditer(paragraph)]
        rest.append(_QUOTED.sub(" ", paragraph))
    return spoken, " ".join(rest)


def estimate_seconds(text: str) -> int:
    """About how long a scene runs on screen, from its text alone and with no model (owner's
    notes 05.12, item 154): the spoken words at their pace and a couple of seconds for each
    action told around them."""
    spoken, rest = _spoken_and_rest(text)
    words = sum(len(line.split()) for line in spoken)
    actions = sum(1 for s in _SENTENCE.findall(rest) if len(s.split()) >= 2)
    total = words / WORDS_PER_SECOND + actions * ACTION_SECONDS
    return max(5, round(total)) if total else 0


def prompt_seconds(prompt: str) -> int:
    """About how long a video prompt runs: the end of its last timed shot, or an estimate of
    one clip (5 to 15 seconds) from its spoken lines and actions."""
    ends = [float(m.group(2)) for m in _SHOT_TIME.finditer(prompt)]
    if ends:
        return round(max(ends))
    return min(15, max(5, estimate_seconds(prompt))) if prompt.strip() else 0


EPISODE_LINE = "Episode references"
_EPISODE_LINE = re.compile(rf"\s*{EPISODE_LINE} \(.*$", re.DOTALL)
_KINDS = {"character": "character", "location": "place", "item": "object"}


def with_episode_line(session: Session, project: Project, scene: Scene, prompt: str) -> str:
    """The prompt with one closing sentence about the episode's shared pictures (owner's
    notes 30.11, item 104): who or what each shows and that their look stays the same in
    every scene; an earlier such sentence is replaced, none is added without them."""
    prompt = _EPISODE_LINE.sub("", prompt).rstrip()
    shared = episode_references(session, project, scene.episode)
    if not shared:
        return prompt
    shown = "; ".join(
        f"episode reference {n} - "
        + (
            f"{image.entity.name} ({_KINDS.get(image.entity.kind, image.entity.kind)})"
            if image.entity
            else "a picture"
        )
        for n, image in enumerate(shared, 1)
    )
    return (
        f"{prompt} {EPISODE_LINE} (pictures shared by every scene of this episode): {shown}. "
        "Keep their look exactly the same in every shot."
    )


ENRICH_SYSTEM = """You help an author turn a scene of their book into a film scene. Below \
are the scene's current description, its text in the book, the paragraphs around it and \
who is in it.

Write the description again, keeping everything it already says, and add what the book \
does not say but what fits naturally: what the characters present do with their hands and \
bodies, small actions between the lines, details of the place, light and sound, what \
happens in the background. Every addition must agree with the book and the surrounding \
paragraphs; add no new characters, no new events that change the story and nothing about \
later chapters. Write in the language of the book, as plain prose, at most 10 sentences. \
When the author's wishes are given at the end, add above all what they ask for.

Reply with one JSON object and nothing else:
{"text": "the whole new description", "added": ["each added fragment, copied exactly as it \
stands in text"], "why": "one or two sentences: what you added and why it fits"}"""


class EnrichAnswer(BaseModel):
    text: str
    added: list[str] = Field(default_factory=list)
    why: str = ""


def enrich_scene(
    session: Session,
    model: TextModel,
    project: Project,
    scene: Scene,
    chapter: Chapter,
    wishes: str = "",
    sub: int | None = None,
) -> EnrichAnswer:
    """Suggested additions to the scene's description, or to the action of one of its
    sub-scenes (`sub`); nothing is saved here: the author sees them marked and applies them
    or not (owner's notes 25.11)."""
    paragraphs = paragraphs_of(chapter)
    book, title = project.title, chapter.title
    first, last = scene.paragraph_from, scene.paragraph_to
    current, entity_ids = scene.summary, scene.entity_ids
    if sub is not None:
        block = scene.subscenes[sub]
        first, last = block["from"], block["to"]
        current, entity_ids = block["action"], block["entity_ids"]

    def around(start: int, end: int) -> str:
        return _story_text(paragraphs[max(start, 0) : max(end, 0)], book, title)

    cast = [session.get(Entity, entity_id) for entity_id in entity_ids]
    lines = [
        "Current description:",
        current.strip() or "(none yet)",
        "",
        "Scene text:",
        _story_text(paragraphs[first : last + 1], book, title),
        "",
        "Before the scene:",
        around(first - 4, first) or "(start of the chapter)",
        "",
        "After the scene:",
        around(last + 1, last + 5) or "(end of the chapter)",
        "",
        "In the scene:",
    ]
    for entity in cast:
        if entity is None:
            continue
        permanent, state = _facts_at(project, entity, chapter)
        lines.append(f"- {entity.name}: " + "; ".join([*permanent, *state][:6]))
    if wishes.strip():
        lines += ["", f"Author's wishes: {wishes.strip()}"]
    answer = model.invoke_json(
        "enrich_scene",
        [SystemMessage(ENRICH_SYSTEM), HumanMessage("\n".join(lines))],
        EnrichAnswer,
    )
    text = answer.text.strip()
    # Only fragments really in the text can be marked.
    added = [a.strip() for a in answer.added if a.strip() and a.strip() in text]
    return EnrichAnswer(text=text, added=added, why=answer.why.strip())


def frame_prompt(prompt: str) -> str:
    """The still that a video model animates from: the same shot, frozen at its start."""
    return (
        "A single still frame, the opening moment of the first shot, no motion blur, "
        f"no text: {prompt}"
    )


# ---------- archive ----------

_LATIN = dict(
    zip(
        "абвгдеёжзийклмнопрстуфхцчшщъыьэюяіўїє",
        [
            "a",
            "b",
            "v",
            "g",
            "d",
            "e",
            "yo",
            "zh",
            "z",
            "i",
            "y",
            "k",
            "l",
            "m",
            "n",
            "o",
            "p",
            "r",
            "s",
            "t",
            "u",
            "f",
            "kh",
            "ts",
            "ch",
            "sh",
            "sch",
            "_",
            "y",
            "_",
            "e",
            "yu",
            "ya",
            "i",
            "u",
            "yi",
            "ye",
        ],
        strict=True,
    )
)


def slug(text: str) -> str:
    """File names in plain Latin: other services and scripts choke on Cyrillic paths."""
    latin = "".join(_LATIN.get(ch, ch) for ch in text.casefold())
    return re.sub(r"[^a-z0-9]+", "_", latin).strip("_")[:40] or "x"


def _scene_files(
    session: Session, project: Project, scene: Scene, bundle: zipfile.ZipFile, folder: str = ""
) -> list[str]:
    """The scene's prompt, first frame and references written under `folder`; returns the
    lines of the note saying which file is what."""
    chapter = session.get(Chapter, scene.chapter_id)
    refs = references(session, project, scene, chapter) if chapter else []
    frame = session.scalars(
        select(Image).where(Image.scene_id == scene.id).order_by(Image.created_at.desc())
    ).first()
    notes = [f"{folder}prompt.txt: the video prompt"]
    bundle.writestr(f"{folder}prompt.txt", scene.prompt)
    if frame is not None:
        name = f"{folder}frame{_extension(frame)}"
        bundle.write(settings.files_dir / frame.path, name)
        notes.append(f"{name}: first frame of the scene (use as the start image)")
    for ref in refs:
        label = (
            slug(ref.image.look_label)
            if ref.role == "look"
            else "_".join(filter(None, ["main", ref.image.angle]))
        )
        name = f"{folder}ref{ref.number:02d}_{slug(ref.entity.name)}_{label}{_extension(ref.image)}"
        bundle.write(settings.files_dir / ref.image.path, name)
        detail = f" ({ref.image.look_label})" if ref.role == "look" and ref.image.look_label else ""
        notes.append(f"{name}: reference {ref.number} - {ref.entity.name}, {ref.role}{detail}")
    return notes


def archive(session: Session, project: Project, scene: Scene) -> bytes:
    """Everything to take to a video service: the prompt, the pictures under readable
    names, and a note saying which picture is who."""
    chapter = session.get(Chapter, scene.chapter_id)
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer, "w", zipfile.ZIP_STORED
    ) as bundle:  # pictures are compressed already
        notes = [f"{project.title} - {chapter.title} - {scene.title}", ""]
        notes += _scene_files(session, project, scene, bundle)
        bundle.writestr("README.txt", "\n".join(notes))
    return buffer.getvalue()


def episode_archive(session: Session, project: Project, episode: Episode) -> bytes:
    """An episode for a video service (owner's notes 29.11, item 84): a folder per scene in
    order, each with its prompt and pictures, one video each; the episode's references,
    which go with every scene, in a folder of their own (the owner's choice)."""
    chapter = session.get(Chapter, episode.chapter_id)
    notes = [f"{project.title} - {chapter.title if chapter else ''} - {episode.title}", ""]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
        for n, scene in enumerate(episode.scenes, 1):
            folder = f"scene_{n:02d}_{slug(scene.title)}/"
            notes.append(f"Scene {n}: {scene.title}")
            notes += _scene_files(session, project, scene, bundle, folder)
            # The shot plan of every scene (owner's notes 30.11, item 105).
            plan = (scene.shot_plan or {}).get("plan")
            if plan:
                bundle.writestr(
                    f"{folder}shot_plan.json", json.dumps(plan, ensure_ascii=False, indent=2)
                )
                notes.append(f"{folder}shot_plan.json: the shot plan of the scene")
            else:
                notes.append(f"{folder}: no shot plan (no text model, or a private chapter)")
            notes.append("")
        shared = episode_references(session, project, episode)
        if shared:
            notes.append("episode_references/: pictures for every scene of the episode")
        for n, image in enumerate(shared, 1):
            name = f"episode_references/ref{n:02d}{_extension(image)}"
            bundle.write(settings.files_dir / image.path, name)
            who = f" - {image.entity.name}" if image.entity else ""
            notes.append(f"{name}: episode reference {n}{who}")
        bundle.writestr("README.txt", "\n".join(notes))
    return buffer.getvalue()


def _extension(image: Image) -> str:
    return {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(
        image.mime, ".png"
    )
