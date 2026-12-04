"""The "Pictures" section: an illustration of the book made in a dialogue.

The user says what to draw (typed or spoken). The text model, given passages the search
found for it, picks the moment of the book, who and what is in it and writes the image
prompt, or asks back when the request is unclear. The cards it names lend their base
pictures as references. Drawing is a separate press, so the user sees the plan first."""

import re

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.entities import norm
from app.images import angles
from app.images.styles import style_key, style_prompt
from app.llm.calls import TextModel
from app.models import KIND_CHARACTER, Entity, Illustration, Image, Project
from app.rag.index import index_project, search
from app.scenes.service import _mentions, is_heading, paragraphs_of

PLAN_SYSTEM = """You help an author make an illustration of their book. You get the \
conversation so far, passages of the book found for the request and the cards of those \
who may be in it.

Decide what to draw:
- Find the moment of the book the user means, using the passages. Never refuse to draw.
- When the request names anything of the book (a person, a place, a thing from the cards \
or the passages), draw it: build the picture from what the book says of those and from the \
rest of the request, even if the book has no such moment.
- When nothing of the request is in the book, do not refuse: in "question" say in the \
user's language that you did not find this in the book and ask if you should draw it \
anyway, and leave "prompt" empty. When the user then agrees, draw exactly what they asked.
- Only when the request can be read in several ways, ask one short question instead and \
leave "prompt" empty.
- "chapter": the title of that moment's chapter, exactly as given, or "".
- "cast": names of cards, exactly as listed, of those really in the picture: people, \
places, things. Never take a name from a title of the book or a chapter.
- "say": one or two sentences to the user, in the user's language: which moment you found \
and who and what you will draw.
- "prompt": an English prompt for an image generator, one paragraph under 140 words: the \
moment, the place, the light, the composition. Write [[Name]] for a card marked \
"has pictures" (its pictures are sent along); describe everyone else by how they look. \
A later message of the user changes the last picture: keep what they did not ask to change.
- End the prompt with the style, word for word: {style}

Reply with one JSON object and nothing else:
{{"question": "", "chapter": "", "cast": [], "say": "", "prompt": ""}}"""


class Plan(BaseModel):
    question: str = ""
    chapter: str = ""
    cast: list[str] = Field(default_factory=list)
    say: str = ""
    prompt: str = ""


def _cards(session: Session, project: Project, text: str) -> list[Entity]:
    """Cards named in the request or the passages: the only ones offered to the model."""
    cards = session.scalars(select(Entity).where(Entity.project_id == project.id)).all()
    return [c for c in cards if any(_mentions(text, n) for n in [c.name, *c.aliases])][:30]


def _pictures(entity: Entity, key: str) -> list[Image]:
    return angles.for_scene(entity.images, key)[:1]


# What the prompt shows of a figure (owner's notes 03.12, item 137), in English (the prompt's
# language) and in the languages of the interface, for a prompt the user wrote by hand.
FULL_LENGTH = re.compile(
    r"full[- ]?(body|length|figure)|whole (body|figure)|head to toe|standing|walking|running"
    r"|в (полный|весь) рост|во весь рост|у (поўны|увесь) рост|на ўвесь рост",
    re.IGNORECASE,
)
CLOSE_UP = re.compile(
    r"close[- ]?up|portrait|headshot|крупн(ым|ый) план|портрет|буйн(ым|ы) план", re.IGNORECASE
)


def _for_prompt(entity: Entity, key: str, prompt: str) -> list[Image]:
    """The card's main pictures in the order the prompt wants them: a full-length picture
    takes the full-length view and then the face, a close-up the face only, anything else
    the face and then the full-length view."""
    ranked = angles.mains(entity.images, key)
    face = next((i for i in ranked if i.angle in angles.FACES), None)
    figure = next((i for i in ranked if i.angle in angles.FIGURES), None)
    if FULL_LENGTH.search(prompt):
        order = [figure, face]
    elif CLOSE_UP.search(prompt):
        return [face] if face else ranked[:1]
    else:
        order = [face, figure]
    picked = [i for i in order if i is not None]
    return picked + [i for i in ranked if i not in picked]


def _chosen(entity: Entity, key: str, ids: list[str]) -> list[Image]:
    """The pictures the user picked for the card (item 137), in that order: the card's own
    and in the current style only."""
    own = {i.id: i for i in entity.images if i.style_key == key}
    return [own[i] for i in dict.fromkeys(ids) if i in own]


# A plain request to look in the book again, in the languages of the interface.
SEARCH_ASKED = re.compile(
    r"(найд|найти|поищ|ищи|искать|пошука|шукай|знайд|search|find|look\s+(up|for))", re.IGNORECASE
)


def searches_book(messages: list[dict]) -> bool:
    """Item 81: the book is searched while the picture is being found; once a prompt is
    planned, a remark only changes it, unless it asks plainly to search the book."""
    if not any(m["role"] == "assistant" and m.get("prompt") for m in messages):
        return True
    return bool(SEARCH_ASKED.search(messages[-1]["text"]))


def _query(messages: list[dict]) -> str:
    """What the book is searched for: the requests up to the first plan, or the new one."""
    planned = any(m["role"] == "assistant" and m.get("prompt") for m in messages)
    return messages[-1]["text"] if planned and searches_book(messages) else _opening(messages)


def _opening(messages: list[dict]) -> str:
    asked = []
    for m in messages:
        if m["role"] == "assistant" and m.get("prompt"):
            break
        if m["role"] == "user":
            asked.append(m["text"])
    return " ".join(asked)


def _picked_passage(project: Project, messages: list[dict]) -> str | None:
    """The passage of a moment picked from a split chapter (owner's notes 03.12, item 136):
    its place came with it, so the book is not searched for it, nor for later remarks; a
    plain request to search the book (item 81) looks again."""
    last = messages[-1] if messages else {}
    planned = any(m["role"] == "assistant" and m.get("prompt") for m in messages)
    if not last.get("source") and planned and SEARCH_ASKED.search(last.get("text", "")):
        return None
    source = next(
        (m["source"] for m in reversed(messages) if m["role"] == "user" and m.get("source")), None
    )
    chapter = next((c for c in project.chapters if source and c.id == source["chapter_id"]), None)
    if chapter is None or chapter.private:
        return None
    rows = paragraphs_of(chapter)[source["paragraph_from"] : source["paragraph_to"] + 1]
    text = "\n".join(r for r in rows if not is_heading(r, project.title, chapter.title))
    return f"[{chapter.title}]\n{text}"


def plan(session: Session, model: TextModel, project: Project, item: Illustration) -> dict:
    """The next assistant message: a question, or a plan with the prompt and references."""
    asked = " ".join(m["text"] for m in item.messages if m["role"] == "user")
    picked = _picked_passage(project, item.messages)
    if picked is not None:
        found = picked
    else:
        index_project(session, project)
        passages = search(session, project.id, _query(item.messages), limit=6)
        titles = {c.id: c.title for c in project.chapters}
        found = "\n\n".join(
            f"[{p.chapter_title or titles.get(p.chapter_id, '')}]\n"
            + "\n".join(
                line
                for line in p.text.split("\n\n")
                if not is_heading(line, project.title, p.chapter_title)
            )
            for p in passages
        )
    key = style_key(project)
    cards = _cards(session, project, f"{asked}\n{found}")
    card_lines = [
        f"- {c.name} ({c.kind}{', has pictures' if _pictures(c, key) else ''}): "
        + " ".join((c.appearance_own or c.appearance or c.summary).split())[:300]
        for c in cards
    ]
    talk = [
        f"{'User' if m['role'] == 'user' else 'You'}: {m.get('text') or '(picture drawn)'}"
        + (f"\n  prompt used: {m['prompt']}" if m.get("prompt") else "")
        for m in item.messages
    ]
    request = "\n".join(
        [
            "Conversation:",
            *talk,
            "",
            "Passages:",
            found or "(nothing found)",
            "",
            "Cards:",
            *(card_lines or ["(none)"]),
        ]
    )
    system = PLAN_SYSTEM.format(style=style_prompt(project) or "(no style chosen: omit it)")
    answer = model.invoke_json(
        "illustration_plan", [SystemMessage(system), HumanMessage(request)], Plan
    )
    if answer.question.strip() or not answer.prompt.strip():
        return {"role": "assistant", "text": answer.question.strip() or answer.say.strip()}
    by_name = {norm(n): c for c in cards for n in [c.name, *c.aliases]}
    cast = list(dict.fromkeys(by_name[norm(n)] for n in answer.cast if norm(n) in by_name))
    template = answer.prompt.strip()
    prompt, references, by_card = fill_by_card(project, template, cast)
    chapter = next((c for c in project.chapters if c.title == answer.chapter.strip()), None)
    return {
        "role": "assistant",
        "text": answer.say.strip(),
        "prompt": prompt,
        # The prompt with [[names]] and the cards, to take the references again at drawing:
        # a reference made after the plan counts (owner's notes 27.11).
        "template": template,
        "cast_ids": [c.id for c in cast],
        "chapter_id": chapter.id if chapter and not chapter.private else "",
        "cast": [c.name for c in cast],
        "reference_ids": [r.id for r in references],
        "card_ref_ids": {card: [p.id for p in pictures] for card, pictures in by_card.items()},
    }


def fill(
    project: Project,
    template: str,
    cast: list[Entity],
    skip: frozenset[str] | set[str] = frozenset(),
    limit: int = angles.DRAWING_LIMIT,
    chosen: dict[str, list[str]] | None = None,
) -> tuple[str, list[Image]]:
    """The prompt with each [[name]] turned into "the figure from reference N", and the
    pictures it refers to. A card's pictures are the user's own choice when there is one
    (`chosen`, item 137), otherwise picked by what the prompt shows; every card gets its first
    picture before any card gets a second, up to `limit`. A picture the user removed (`skip`,
    owner's notes 28.11, item 58) is not used; a card left without one is plain text."""
    prompt, references, _ = fill_by_card(project, template, cast, skip, limit, chosen)
    return prompt, references


def fill_by_card(
    project: Project,
    template: str,
    cast: list[Entity],
    skip: frozenset[str] | set[str] = frozenset(),
    limit: int = angles.DRAWING_LIMIT,
    chosen: dict[str, list[str]] | None = None,
) -> tuple[str, list[Image], dict[str, list[Image]]]:
    """`fill`, and the pictures of each card of the cast."""
    key = style_key(project)
    chosen = chosen or {}
    wanted = {
        card.id: [
            p
            for p in (
                _chosen(card, key, chosen[card.id])
                if card.id in chosen
                else _for_prompt(card, key, template)
            )
            if p.id not in skip
        ]
        for card in cast
    }
    by_card: dict[str, list[Image]] = {card.id: [] for card in cast}
    references: list[Image] = []
    depth = max((len(w) for w in wanted.values()), default=0)
    for round_ in range(depth):
        for card in cast:
            pictures = wanted[card.id]
            if (
                round_ < len(pictures)
                and len(references) < limit
                and pictures[round_] not in references
            ):
                references.append(pictures[round_])
                by_card[card.id].append(pictures[round_])
    prompt = template
    for card in cast:
        numbers = [str(references.index(p) + 1) for p in by_card[card.id]]
        if not numbers:
            continue
        what = "figure" if card.kind == KIND_CHARACTER else "place or thing"
        where = (
            f"reference {numbers[0]}"
            if len(numbers) == 1
            else f"references {', '.join(numbers[:-1])} and {numbers[-1]}"
        )
        prompt = prompt.replace(f"[[{card.name}]]", f"the {what} from {where}")
    # A name left in brackets (no picture, or over the limit) is just the name.
    return re.sub(r"\[\[([^\]]+)\]\]", r"\1", prompt), references, by_card


def cast_of(session: Session, message: dict) -> list[Entity]:
    """The cards of a plan, as they are now; a deleted card is left out."""
    cards = [session.get(Entity, i) for i in message.get("cast_ids", [])]
    return [c for c in cards if c is not None]


def missing(project: Project, cast: list[Entity]) -> list[dict]:
    """Cards of the cast with no picture in the current style to draw them from: the
    picture would come out without them looking like themselves (owner's notes 27.11)."""
    key = style_key(project)
    return [
        {"entity_id": c.id, "name": c.name, "kind": c.kind} for c in cast if not _pictures(c, key)
    ]
