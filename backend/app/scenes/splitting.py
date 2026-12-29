"""Scene splitting: the model divides a chapter into proposed scenes, the user picks one or
marks a stretch by hand, and a scene is broken into sub-scenes (blocks) for the screen.
Used by api/scenes.py."""

import re
from typing import NamedTuple

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.calls import ModelNotConfigured, TextModel, estimate_tokens
from app.models import Chapter, Entity, Project, Scene, SceneSplit, now
from app.names import mentions
from app.scenes.episodes import own_episode, spread
from app.scenes.texts import (
    distinct_titles,
    entities_in,
    is_heading,
    paragraphs_of,
    project_title,
    set_subscenes,
    story_text,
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


class SplitCost(NamedTuple):
    """Tokens in and out a split of the chapter would take, and how many scenes it has now."""

    input_tokens: int
    output_tokens: int
    existing: int


def split_estimate(session: Session, chapter: Chapter) -> SplitCost:
    """Tokens in and out a split of the chapter would take, and how many scenes it has now."""
    overhead = 0
    try:
        overhead = TextModel(session, chapter.project_id, "prompts").request_overhead
    except ModelNotConfigured:
        pass
    split = session.get(SceneSplit, chapter.id)
    tokens = estimate_tokens(chapter.text)
    return SplitCost(
        input_tokens=tokens + estimate_tokens(SPLIT_SYSTEM) + overhead,
        output_tokens=max(300, tokens // 8),
        existing=len(split.proposals) if split else 0,
    )


def propose_scenes(session: Session, model: TextModel, chapter: Chapter) -> SceneSplit:
    """Ask the model for scene boundaries and keep them as the chapter's proposals. No card
    is made or removed here: the user picks a proposal (owner's notes 27.11, item 25)."""
    paragraphs = paragraphs_of(chapter)
    book = project_title(session, chapter)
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
        text = story_text(paragraphs[start : end + 1], book, chapter.title)
        # A name the model took from a title line is not someone in the scene either.
        named = [
            n
            for n in [*draft.characters, draft.location]
            if not (mentions(headings, n) and not mentions(text, n))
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


def _proposed_card(session: Session, chapter: Chapter, proposal: dict) -> Scene | None:
    """The card made from this proposal of the chapter's current text, if any."""
    return session.scalars(
        select(Scene).where(
            Scene.chapter_id == chapter.id,
            Scene.chapter_hash == chapter.content_hash,
            Scene.paragraph_from == proposal["from"],
            Scene.paragraph_to == proposal["to"],
            Scene.origin == "auto",
        )
    ).first()


def proposal_cards(session: Session, chapter: Chapter, split: SceneSplit) -> dict:
    """Cards made from the split's proposals, by their (from, to) paragraphs."""
    return {
        (s.paragraph_from, s.paragraph_to): s.id
        for s in session.scalars(
            select(Scene).where(
                Scene.chapter_id == chapter.id,
                Scene.chapter_hash == split.chapter_hash,
                Scene.origin == "auto",
            )
        )
    }


def pick_proposal(session: Session, chapter: Chapter, proposal: dict) -> Scene:
    """One proposed scene becomes a card (or opens the card made from it before). A new card
    is broken down at once (the press that makes it asks for it); one picked again keeps the
    author's changes."""
    same = _proposed_card(session, chapter, proposal)
    if same is not None:
        return same
    scene = scene_from_proposal(session, chapter, proposal)
    break_down_at_once(session, scene, chapter)
    return scene


def break_down_at_once(session: Session, scene: Scene, chapter: Chapter) -> None:
    """Blocks for a card just made, by the light text model; without a model, or when it
    fails, the card stays whole ("Rebuild" later). A private chapter is never sent."""
    if chapter.private:
        return
    try:
        model = TextModel(session, chapter.project_id, "prompts")
        break_down(session, model, session.get(Project, scene.project_id), scene, chapter)
        spread(session, scene)
    except Exception:  # noqa: BLE001 - the card is made either way
        session.rollback()


def scene_from_proposal(session: Session, chapter: Chapter, proposal: dict) -> Scene:
    """The card of a proposal the user picked; picked twice, it is the same card."""
    same = _proposed_card(session, chapter, proposal)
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
        if len(story_text(paragraphs[start : end + 1], book, title)) >= LEAD_IN_CHARS:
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


TITLE_CHARS = 60


def title_from_text(text: str) -> str:
    """The first words of a stretch as its title, never cut inside a word (LOR-28)."""
    line = " ".join(text.split())
    if len(line) <= TITLE_CHARS:
        return line
    # One character more: a word that ends exactly at the limit stays whole.
    words = line[: TITLE_CHARS + 1].rsplit(" ", 1)[0][:TITLE_CHARS]
    return words.rstrip(" ,;:—–-") + "…"


def mark_scene(session: Session, chapter: Chapter, start: int, end: int, title: str) -> Scene:
    """A scene the user marked in the reader. No model involved."""
    picked = paragraphs_of(chapter)[start : end + 1]
    text = "\n\n".join(picked)
    story = story_text(picked, project_title(session, chapter), chapter.title)
    scene = Scene(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        chapter_hash=chapter.content_hash,
        paragraph_from=start,
        paragraph_to=end,
        title=title.strip()[:300] or title_from_text(text),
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

    so_far = story_text(paragraphs[: last + 1], book, title)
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
                "action": story_text(paragraphs[first : last + 1], book, title),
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
