"""Checks of the manuscript for the writer: language, editorial polish, contradictions.

Nothing here changes the book: the result is a list of remarks the author reads and decides
on. Only the notes the whole-book contradictions take from each chapter are kept, so an
unchanged chapter is not read twice (see `continuity`). Every quote shown is verified against the text it came from; a remark
whose quote cannot be found is dropped, never displayed."""

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.entities import locate_quote
from app.llm.calls import Estimate, TextModel, estimate_tokens
from app.models import KIND_CHARACTER, Chapter, Entity, EntityFact, Project
from app.review import checks, continuity, prompts, typography
from app.review.checks import LANG_RU, Check
from app.review.remarks import Place, Remark

KIND_GRAMMAR = "grammar"
KIND_EDITORIAL = "editorial"
KIND_CONTRADICTIONS = "contradictions"
KINDS = (KIND_GRAMMAR, KIND_EDITORIAL, KIND_CONTRADICTIONS)

WINDOW_CHARS = 6000  # text sent in one call; remarks come back more precise on short pieces
FACTS_CHARS = 20_000  # facts of several cards sent in one contradictions call
MAX_REMARKS = 200


class _RawRemark(BaseModel):
    paragraph: int
    quote: str
    category: str = ""
    problem: str
    suggestion: str = ""


class _TextAnswer(BaseModel):
    remarks: list[_RawRemark] = Field(default_factory=list)


class _RawContradiction(BaseModel):
    facts: list[int]
    problem: str
    suggestion: str = ""


class _ContradictionAnswer(BaseModel):
    contradictions: list[_RawContradiction] = Field(default_factory=list)


def windows(paragraphs: list[str], limit: int = WINDOW_CHARS) -> list[list[int]]:
    """Paragraph numbers grouped into pieces of about `limit` characters."""
    pieces: list[list[int]] = []
    current: list[int] = []
    size = 0
    for index, paragraph in enumerate(paragraphs):
        if current and size + len(paragraph) > limit:
            pieces.append(current)
            current, size = [], 0
        current.append(index)
        size += len(paragraph)
    return [*pieces, current] if current else pieces


def _place_at(chapter: Chapter, paragraph: int, quote: str) -> Place:
    return Place(
        chapter_id=chapter.id, chapter_title=chapter.title, paragraph=paragraph, quote=quote
    )


def _code_remarks(
    chapter: Chapter, paragraphs: list[str], items: list[Check], language: str, yo: dict[str, str]
) -> list[Remark]:
    """Remarks of the items computed here, without a model. Their quotes are taken from the
    text itself, so they need no checking."""
    ids = {c.id for c in items}
    remarks: list[Remark] = []
    if "typography_ru" in ids:
        for f in typography.typography_findings(paragraphs):
            remarks.append(
                Remark(
                    category="typography",
                    problem=f.problem,
                    suggestion=f.suggestion,
                    places=[_place_at(chapter, f.paragraph, f.quote)],
                    fixable=True,
                )
            )
    if "yo_ru" in ids:
        for target, found in typography.yo_findings(paragraphs, yo):
            remarks.append(
                Remark(
                    category="yo",
                    problem=found[0].problem,
                    suggestion=target,
                    places=[_place_at(chapter, f.paragraph, f.quote) for f in found[:5]],
                )
            )
    if "rhythm" in ids:
        for f in typography.rhythm_findings(paragraphs, language):
            remarks.append(
                Remark(
                    category="rhythm",
                    problem=f.problem,
                    places=[_place_at(chapter, f.paragraph, f.quote)],
                )
            )
    return remarks


def _text_system(kind: str, asked: list[Check]) -> str:
    build = prompts.grammar if kind == KIND_GRAMMAR else prompts.editorial
    return build(
        [c.instruction for c in asked], [*dict.fromkeys(c.category for c in asked), "other"]
    )


def _text_pieces(paragraphs: list[str]) -> list[tuple[list[int], str]]:
    """What each call for a chapter sends: the paragraph numbers and their numbered text."""
    pieces = []
    for piece in windows(paragraphs):
        body = "\n\n".join(f"[{i}] {paragraphs[i]}" for i in piece if paragraphs[i].strip())
        if body:
            pieces.append((piece, body))
    return pieces


def check_text(
    model: TextModel | None,
    chapter: Chapter,
    kind: str,
    items: list[Check] | None = None,
    language: str = LANG_RU,
    yo: dict[str, str] | None = None,
) -> list[Remark]:
    """Remarks of one section for one chapter: the code items first, then what the model
    finds, with verified quotes. `items` defaults to the section's default ticks."""
    if items is None:
        items = checks.chosen(kind, language, None)
    paragraphs = chapter.text.split("\n\n") if chapter.text else []
    remarks = _code_remarks(chapter, paragraphs, items, language, yo or {})
    asked = [c for c in items if c.engine == checks.AI]
    if not asked or model is None:
        return remarks[:MAX_REMARKS]
    system = _text_system(kind, asked)
    for piece, body in _text_pieces(paragraphs):
        answer = model.invoke_json(
            f"review_{kind}", [SystemMessage(system), HumanMessage(body)], _TextAnswer
        )
        for raw in answer.remarks:
            index = raw.paragraph if raw.paragraph in piece else None
            if index is None or locate_quote(raw.quote, [paragraphs[index]]) is None:
                # The model may give a wrong paragraph number: search the whole piece.
                found = locate_quote(raw.quote, [paragraphs[i] for i in piece])
                if found is None:
                    continue
                index = piece[found]
            remarks.append(
                Remark(
                    category=raw.category,
                    problem=raw.problem,
                    suggestion=raw.suggestion,
                    places=[_place_at(chapter, index, raw.quote.strip())],
                )
            )
    return remarks[:MAX_REMARKS]


def check_contradictions(
    session: Session,
    model: TextModel | None,
    project: Project,
    items: list[Check] | None = None,
    language: str = LANG_RU,
) -> list[Remark]:
    """Contradictions across the whole book: the facts of the cards (looks, places), the
    names (name_variants), the notes taken from the chapters (timeline, age, knowledge,
    revived) and, without a model, characters who vanish (missing)."""
    if items is None:
        items = checks.chosen(KIND_CONTRADICTIONS, language, None)
    ids = {c.id for c in items}
    remarks: list[Remark] = []
    if "missing" in ids:
        remarks.extend(continuity.check_missing(session, project, language))
    if model is not None:
        if "name_variants" in ids:
            remarks.extend(
                continuity.check_names(session, model, project, checks.BY_ID["name_variants"])
            )
        remarks.extend(_card_contradictions(session, model, project, items))
        remarks.extend(continuity.check_notes(session, model, project, items))
    return remarks[:MAX_REMARKS]


def _card_contradictions(
    session: Session, model: TextModel, project: Project, items: list[Check]
) -> list[Remark]:
    """Contradictions between what different chapters say about the same card. Works on the
    stored facts, whose quotes were verified when they were found. `looks` covers the
    characters, `places` the locations and objects."""
    items = _card_items(items)
    titles = {c.id: c.title for c in project.chapters}
    system = prompts.contradictions([c.instruction for c in items])
    remarks: list[Remark] = []
    for text, bag in _fact_batches(session, project, items):
        answer = model.invoke_json(
            f"review_{KIND_CONTRADICTIONS}",
            [SystemMessage(system), HumanMessage(text)],
            _ContradictionAnswer,
        )
        for raw in answer.contradictions:
            facts = [bag[n] for n in dict.fromkeys(raw.facts) if n in bag]
            if len(facts) < 2:
                continue
            remarks.append(
                Remark(
                    category="contradiction",
                    problem=raw.problem,
                    suggestion=raw.suggestion,
                    places=[_place(titles, f) for f in facts],
                )
            )
    return remarks


def _card_items(items: list[Check]) -> list[Check]:
    return [c for c in items if c.id in ("looks", "places")]


def _fact_batches(
    session: Session, project: Project, items: list[Check]
) -> list[tuple[str, dict[int, EntityFact]]]:
    """The facts of the cards the items compare, as numbered text for each call."""
    ids = {c.id for c in _card_items(items)}
    if not ids:
        return []
    titles = {c.id: c.title for c in project.chapters}
    order = {c.id: c.position for c in project.chapters}
    entities = session.scalars(select(Entity).where(Entity.project_id == project.id)).all()

    blocks: list[tuple[str, dict[int, EntityFact]]] = []
    counter = 0
    for entity in sorted(entities, key=lambda e: e.name):
        if ("looks" if entity.kind == KIND_CHARACTER else "places") not in ids:
            continue
        facts = sorted(
            (f for f in entity.facts if f.chapter_id in titles),
            key=lambda f: order[f.chapter_id],
        )
        if len(facts) < 2:
            continue
        lines: list[str] = []
        local: dict[int, EntityFact] = {}
        for fact in facts:
            counter += 1
            local[counter] = fact
            lines.append(f"[{counter}] ({titles[fact.chapter_id]}) {fact.text}")
        blocks.append((f"## {entity.name} ({entity.kind})\n" + "\n".join(lines), local))

    batches: list[tuple[str, dict[int, EntityFact]]] = []
    text, bag = "", {}
    for block, local in blocks:
        if text and len(text) + len(block) > FACTS_CHARS:
            batches.append((text, bag))
            text, bag = "", {}
        text = f"{text}\n\n{block}" if text else block
        bag = {**bag, **local}
    if text:
        batches.append((text, bag))
    return batches


# Guesses, on the high side: remarks of about a sixth of the text, a short comparison.
REMARKS_SHARE = 6
MIN_ANSWER_TOKENS = 200
COMPARISON_TOKENS = 600


def estimate(
    session: Session, project: Project, kind: str, chapter_ids: list[str], items: list[Check]
) -> Estimate:
    """What a check would ask of the model, counted from the texts without asking it
    (LOR-39). A closed chapter is never sent, so it is not counted."""
    asked = [c for c in items if c.engine == checks.AI]
    if kind == KIND_CONTRADICTIONS:
        return _contradictions_estimate(session, project, asked)
    wanted = set(chapter_ids)
    chapters = [c for c in project.chapters if c.id in wanted and not c.private]
    result = Estimate(chapters=len(chapters))
    if not asked:
        return result
    system = estimate_tokens(_text_system(kind, asked))
    for chapter in chapters:
        for _, body in _text_pieces(chapter.text.split("\n\n")):
            tokens = estimate_tokens(body)
            result.add(system + tokens, max(MIN_ANSWER_TOKENS, tokens // REMARKS_SHARE))
    return result


def _contradictions_estimate(session: Session, project: Project, asked: list[Check]) -> Estimate:
    chapters = [c for c in project.chapters if not c.private]
    result = Estimate(chapters=len(chapters))
    if any(c.id == "name_variants" for c in asked):
        for listing in continuity.name_listings(session, project):
            system = prompts.name_variants(checks.BY_ID["name_variants"].instruction)
            result.add(estimate_tokens(system + listing), COMPARISON_TOKENS)
    system = estimate_tokens(prompts.contradictions([c.instruction for c in _card_items(asked)]))
    for text, _ in _fact_batches(session, project, asked):
        result.add(system + estimate_tokens(text), COMPARISON_TOKENS)
    if any(c.reads_text for c in asked):
        continuity.add_notes_estimate(session, project, asked, result, COMPARISON_TOKENS)
    return result


def _place(titles: dict[str, str], fact: EntityFact) -> Place:
    return Place(
        chapter_id=fact.chapter_id,
        chapter_title=titles.get(fact.chapter_id, ""),
        paragraph=fact.paragraph,
        quote=fact.quote or fact.text,
    )
