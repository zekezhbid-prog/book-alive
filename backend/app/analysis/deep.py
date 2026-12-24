"""Deep search for characters, places and objects: a light model indexes, a strong one decides and writes.

    index (light, per chapter)  ->  cast (strong, once)  ->  cards (strong for the main
    characters, light for the rest)  ->  check (light)  ->  summaries and looks

The ordinary search asks one model to do everything chapter by chapter, so it never sees
the whole story: a lie told in one chapter, a grandfather who is only called "grandad", a
mermaid in someone's mother's shape all end up in the cards as facts. Here the cheap model
only marks who is mentioned in which paragraphs. The strong model then sees the whole cast
once (who is the same being under another name or form, who are two beings under one name,
which names are only lies) and writes each main character's card from every paragraph about
them across the book. Every fact still needs a quote that is really in its chapter.
"""

import re
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.analysis import prompts
from app.analysis.entities import (
    CHUNK_CHARS,
    FACT_MENTION,
    _is_proper,
    describe_looks,
    describe_temper,
    drop_faceless_places,
    keep_general,
    locate_quote,
    norm,
    show_stage,
    write_summaries,
)
from app.config import settings
from app.llm import parallel
from app.llm.calls import BadModelOutput, TextModel
from app.models import (
    FACT_PERMANENT,
    FACT_PROFILE,
    FACT_STATE,
    KIND_CHARACTER,
    KIND_ITEM,
    KIND_LOCATION,
    AnalysisRun,
    Chapter,
    ChapterExtraction,
    Entity,
    EntityFact,
    Project,
)

MODE_DEEP = "deep"
# Bump when `prompts.INDEX_SYSTEM` changes: chapters indexed by an older prompt are read again.
INDEX_VERSION = 3
# A kind whose index prompt changed alone; the other kinds keep what they have read.
INDEX_KIND_VERSIONS = {KIND_LOCATION: 4}
# A main character is written by the strong model: seen in this many chapters at least,
# and no more than `settings.deep_main_limit` of them (the strong model costs several
# times more).
MAIN_MIN_CHAPTERS = 5
# A word for a person nobody was found for gets a card of its own in a chapter only when
# that chapter speaks of it in this many paragraphs.
UNNAMED_MIN_PARAGRAPHS = 2
DOSSIER_CHARS = 120_000
SAMPLE_CHARS = 350
CATEGORIES = {FACT_PERMANENT, FACT_STATE, FACT_PROFILE}


# ---------- what the models return ----------


class Mention(BaseModel):
    name: str
    named: bool = True
    paragraphs: list[int] = []


class ChapterMentions(BaseModel):
    mentions: list[Mention] = []


class Source(BaseModel):
    name: str
    # Chapter numbers (1-based) where this name means this being; empty means everywhere.
    chapters: list[int] = []


class Being(BaseModel):
    name: str
    sources: list[Source] = []
    forms: list[str] = []


class FalseName(BaseModel):
    name: str
    belongs_to: str = ""
    reason: str = ""


class Cast(BaseModel):
    # Places and objects are asked for "entries" and "dropped": "beings" reads oddly there.
    beings: list[Being] = Field([], validation_alias=AliasChoices("beings", "entries"))
    false_names: list[FalseName] = []
    # Crowds and roles of ordinary people: no card, and no being's paragraphs either. A
    # proper name here still keeps a card in question: the model drops minor beings too.
    not_characters: list[str] = Field(
        [], validation_alias=AliasChoices("not_characters", "dropped")
    )
    # The book's title, headings, the author's name: no card at all.
    titles: list[str] = []


class DeepFact(BaseModel):
    category: str
    text: str
    quote: str = ""
    chapter: int = 0
    doubtful: bool = False


class CardDraft(BaseModel):
    aliases: list[str] = []
    age: str = ""
    facts: list[DeepFact] = []


class Wrong(BaseModel):
    wrong: list[int] = []


# ---------- the book as numbered paragraphs ----------


@dataclass
class Book:
    chapters: list[Chapter]
    paragraphs: list[list[str]] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)

    def __post_init__(self):
        # Plain copies: the model calls run in other threads and must not touch the ORM.
        self.paragraphs = [c.text.split("\n\n") for c in self.chapters]
        self.titles = [c.title for c in self.chapters]


def numbered_parts(paragraphs: list[str], limit: int = CHUNK_CHARS) -> list[str]:
    """A chapter as "[n] paragraph" lines, cut into requests of about `limit` characters;
    the numbers run across the parts so every answer points into the same chapter."""
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for index, paragraph in enumerate(paragraphs):
        line = f"[{index}] {paragraph}"
        if current and size + len(line) > limit:
            parts.append("\n\n".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line)
    if current:
        parts.append("\n\n".join(current))
    return parts


# ---------- step A: who is mentioned where ----------


# The names of the model calls in the usage journal: "index_characters", "cast_items".
OPERATION_NOUN = {KIND_CHARACTER: "characters", KIND_LOCATION: "locations", KIND_ITEM: "items"}


def operation(step: str, kind: str) -> str:
    return f"{step}_{OPERATION_NOUN[kind]}"


def index_kind(kind: str) -> str:
    """`entities.start_fresh` drops the stored reading by this name."""
    return f"{kind}_index"


def index_version(kind: str) -> int:
    return INDEX_KIND_VERSIONS.get(kind, INDEX_VERSION)


def stored_index(session: Session, chapter: Chapter, kind: str) -> list[Mention] | None:
    """The mentions read before from this very text, or None."""
    stored = session.scalars(
        select(ChapterExtraction).where(
            ChapterExtraction.chapter_id == chapter.id,
            ChapterExtraction.kind == index_kind(kind),
        )
    ).first()
    if (
        stored is not None
        and stored.chapter_hash == chapter.content_hash
        and stored.payload.get("version") == index_version(kind)
    ):
        return ChapterMentions.model_validate(stored.payload).mentions
    return None


def read_chapter(model: TextModel, kind: str, title: str, paragraphs: list[str]) -> list[Mention]:
    """Who is mentioned in which paragraphs: the model only, safe in another thread."""
    found: list[Mention] = []
    for part in numbered_parts(paragraphs):
        answer = model.invoke_json(
            operation("index", kind),
            [
                SystemMessage(prompts.index_system(kind)),
                HumanMessage(f'Chapter "{title}":\n\n{part}'),
            ],
            ChapterMentions,
        )
        found.extend(answer.mentions)
    return clean_mentions(found, len(paragraphs))


def keep_index(
    session: Session, project_id: str, chapter: Chapter, kind: str, mentions: list[Mention]
) -> None:
    """Kept with the chapter's hash: the same text is never read again."""
    session.execute(
        delete(ChapterExtraction).where(
            ChapterExtraction.chapter_id == chapter.id,
            ChapterExtraction.kind == index_kind(kind),
        )
    )
    session.add(
        ChapterExtraction(
            project_id=project_id,
            chapter_id=chapter.id,
            kind=index_kind(kind),
            chapter_hash=chapter.content_hash,
            payload={
                "version": index_version(kind),
                "mentions": [m.model_dump() for m in mentions],
            },
        )
    )
    session.commit()


def clean_mentions(found: list[Mention], count: int) -> list[Mention]:
    """One entry per name, paragraphs that exist, nothing empty."""
    merged: dict[str, Mention] = {}
    for item in found:
        name = item.name.strip()
        places = sorted({p for p in item.paragraphs if 0 <= p < count})
        if not name or not places:
            continue
        key = norm(name)
        if key in merged:
            merged[key].paragraphs = sorted({*merged[key].paragraphs, *places})
            merged[key].named = merged[key].named or item.named
        else:
            merged[key] = Mention(
                name=name, named=item.named and _is_proper(name), paragraphs=places
            )
    return list(merged.values())


@dataclass
class Name:
    """One name across the book: where it occurs, chapter index -> paragraph numbers."""

    name: str
    named: bool
    places: dict[int, list[int]] = field(default_factory=dict)


def gather(index: list[list[Mention]]) -> dict[str, Name]:
    names: dict[str, Name] = {}
    for chapter, mentions in enumerate(index):
        for mention in mentions:
            entry = names.setdefault(norm(mention.name), Name(mention.name, mention.named))
            entry.named = entry.named or mention.named
            entry.places[chapter] = sorted({*entry.places.get(chapter, []), *mention.paragraphs})
    return fold_cases(names)


# Endings that only mark a grammatical case (Belarusian and Russian, nouns and adjectives).
# A light model often writes the name as it stands in the text ("Тараса", "Андрэю"); every such
# form would become a card of its own and burden the cast.
CASE_ENDINGS = (  # noqa: SIM905 - one string reads better than 38 quoted items
    "а я у ю ы і и е э о ой ай ей эй яй ою аю ам ом ем эм ым ім им ах ях оў аў "
    "ога ага ому аму ую ая ыя ые ых іх"
).split()
CASE_STEM_MIN = 3


def _stems(word: str) -> set[str]:
    stems = {word}
    if word.endswith("й") and len(word) - 1 >= CASE_STEM_MIN:
        stems.add(word[:-1])  # Андрэй -> Андрэя, Андрэю
    stems.update(
        word[: -len(e)]
        for e in CASE_ENDINGS
        if word.endswith(e) and len(word) - len(e) >= CASE_STEM_MIN
    )
    return stems


def _case_words(name: str) -> list[set[str]]:
    return [_stems(w) for w in norm(name).replace("ў", "у").split()]


def _same_word(a: list[set[str]], b: list[set[str]]) -> bool:
    return len(a) == len(b) and all(x & y for x, y in zip(a, b, strict=True))


def _side_by_side(a: Name, b: Name) -> bool:
    """Both forms in one paragraph while each also has paragraphs of its own: two beings
    acting together. One form's paragraphs inside the other's is one being the model wrote
    twice ("Тарас" and "Тараса" in the same paragraphs)."""
    for c in a.places.keys() & b.places.keys():
        x, y = set(a.places[c]), set(b.places[c])
        if x & y and not (x <= y or y <= x):
            return True
    return False


def fold_cases(names: dict[str, Name]) -> dict[str, Name]:
    """Forms of one name that differ only by a case ending become one name, written in the
    form the book uses most. A proper name and a common word are never folded, nor two
    forms acting side by side ("Аляксандр і Аляксандра")."""
    keys = list(names)
    words = {k: _case_words(names[k].name) for k in keys}
    parent = {k: k for k in keys}

    def root(k: str) -> str:
        while parent[k] != k:
            k = parent[k]
        return k

    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            x, y = names[a], names[b]
            if x.named == y.named and _same_word(words[a], words[b]) and not _side_by_side(x, y):
                parent[root(b)] = root(a)
    groups: dict[str, list[Name]] = {}
    for k in keys:
        groups.setdefault(root(k), []).append(names[k])
    folded: dict[str, Name] = {}
    for group in groups.values():
        main = max(
            group,
            key=lambda n: (
                len(n.places),
                sum(len(p) for p in n.places.values()),
                -len(n.name),
                not n.name.lower().startswith("ў"),
            ),
        )
        places: dict[int, list[int]] = {}
        for n in group:
            for c, p in n.places.items():
                places[c] = sorted({*places.get(c, []), *p})
        folded[norm(main.name)] = Name(main.name, main.named, dict(sorted(places.items())))
    return folded


# ---------- step B: who is who ----------


def cast_listing(
    book: Book, names: dict[str, Name], pinned: list[list[str]], same: str = "being"
) -> str:
    """Every name with its chapters and its first appearances, for one look at the cast."""
    lines = []
    for entry in sorted(names.values(), key=lambda n: (-len(n.places), n.name)):
        chapters = sorted(entry.places)
        lines.append(
            f"## {entry.name} — chapters {', '.join(str(c + 1) for c in chapters)}"
            + ("" if entry.named else " (not a proper name)")
        )
        samples = 3 if len(chapters) >= 3 else 1
        # The first appearances and the last one: a namesake or a new form shows up late.
        picks = chapters[:samples] + ([chapters[-1]] if len(chapters) > samples else [])
        for chapter in picks:
            paragraph = entry.places[chapter][0]
            text = " ".join(book.paragraphs[chapter][paragraph].split())[:SAMPLE_CHARS]
            lines.append(f"- ch. {chapter + 1} ¶{paragraph}: {text}")
    if pinned:
        lines.append("\n## Decided by the user (always keep)")
        lines.extend(f"- the same {same}: {', '.join(group)}" for group in pinned)
    return "\n".join(lines)


def decide_cast(
    model: TextModel, kind: str, book: Book, names: dict[str, Name], pinned: list[list[str]]
) -> Cast:
    same = "being" if kind == KIND_CHARACTER else prompts.card_label(kind).lower()
    try:
        return model.invoke_json(
            operation("cast", kind),
            [
                SystemMessage(prompts.cast_system(kind)),
                HumanMessage(cast_listing(book, names, pinned, same)),
            ],
            Cast,
        )
    except BadModelOutput:
        return Cast()  # every name stays its own card: no worse than the ordinary search


@dataclass
class Plan:
    """One card to write: its name, other names and where the book speaks of it."""

    name: str
    aliases: list[str]
    places: dict[int, set[int]]
    named: bool
    forms: list[str] = field(default_factory=list)
    # A proper name the model called no character: kept, but as a card in question.
    doubtful: bool = False

    @property
    def chapter_count(self) -> int:
        return len(self.places)


def plan_cards(names: dict[str, Name], cast: Cast) -> list[Plan]:
    """Cards from the model's cast; a name it left out is a card of its own. A false name
    is no card and no alias, but its paragraphs go to the being it was said about."""
    false = {norm(f.name): f for f in cast.false_names}
    titles = {norm(n) for n in cast.titles}
    dropped = {norm(n) for n in cast.not_characters} - titles
    # A proper name is never dropped by the model alone: only a title or a heading is.
    used: set[str] = titles | {k for k in dropped if not (k in names and names[k].named)}
    # Chapters where a name was given to some being: elsewhere it may still be someone else.
    claimed: dict[str, set[int]] = {}
    plans: list[Plan] = []
    for being in cast.beings:
        if not being.name.strip() or any(norm(p.name) == norm(being.name) for p in plans):
            continue
        places: dict[int, set[int]] = {}
        aliases: list[str] = []
        named = False
        sources = [(s, names.get(norm(s.name))) for s in being.sources]
        sources = [(s, entry) for s, entry in sources if entry is not None]
        # Where the being is called by a name: a word ("the old man") the model gave to it
        # for the whole book still means it only there, as the same word may be anyone else.
        own = {c for s, entry in sources if entry.named for c in entry.places}
        for source, entry in sources:
            wanted = {c - 1 for c in source.chapters}
            if not wanted and not entry.named and own:
                wanted = own
            for chapter, paragraphs in entry.places.items():
                if wanted and chapter not in wanted:
                    continue
                places.setdefault(chapter, set()).update(paragraphs)
            if wanted:
                claimed.setdefault(norm(source.name), set()).update(wanted)
            else:
                used.add(norm(source.name))
            named = named or entry.named
            # Only real names become other names: "the old man" is no name.
            if (
                entry.named
                and norm(source.name) != norm(being.name)
                and norm(source.name) not in false
            ):
                aliases.append(entry.name)
        if not places:
            continue
        plans.append(
            Plan(being.name.strip(), list(dict.fromkeys(aliases)), places, named, being.forms)
        )
    by_name = {norm(p.name): p for p in plans}
    for key, wrong in false.items():
        entry, owner = names.get(key), by_name.get(norm(wrong.belongs_to))
        used.add(key)
        if entry is not None and owner is not None:
            for chapter, paragraphs in entry.places.items():
                owner.places.setdefault(chapter, set()).update(paragraphs)
    for key, entry in names.items():
        if key in used or key in by_name or entry.name.isupper():  # a heading in capitals
            continue
        rest = {c: set(p) for c, p in entry.places.items() if c not in claimed.get(key, ())}
        if entry.named:
            if rest:
                plan = Plan(entry.name, [], rest, True, doubtful=key in dropped)
                plans.append(plan)
                by_name[key] = plan
            continue
        # A word nobody was found for may be someone else in every chapter ("the warriors"
        # of one battle and of another): a card in question (`uncertain`) per chapter, and
        # only where the chapter speaks of it more than in passing.
        for chapter, paragraphs in sorted(rest.items()):
            if len(paragraphs) >= UNNAMED_MIN_PARAGRAPHS:
                name = f"{entry.name} (гл. {chapter + 1})"
                plan = Plan(name, [], {chapter: paragraphs}, False)
                plans.append(plan)
                by_name[norm(name)] = plan
    return plans


def pick_main(plans: list[Plan]) -> set[str]:
    ranked = sorted(
        (p for p in plans if p.named and not p.doubtful and p.chapter_count >= MAIN_MIN_CHAPTERS),
        key=lambda p: -p.chapter_count,
    )
    return {norm(p.name) for p in ranked[: settings.deep_main_limit]}


# ---------- step C: the card from every paragraph about it ----------


def dossier(book: Book, plan: Plan, limit: int = DOSSIER_CHARS) -> str:
    """Every paragraph about the being in story order, with its neighbours for context;
    without the neighbours when that is too long, and thinned evenly if still too long."""

    def build(spread: int) -> list[tuple[int, str]]:
        blocks = []
        for chapter in sorted(plan.places):
            paragraphs = book.paragraphs[chapter]
            wanted = sorted(
                {
                    j
                    for p in plan.places[chapter]
                    for j in range(p - spread, p + spread + 1)
                    if 0 <= j < len(paragraphs)
                }
            )
            lines = [f"[{j}] {paragraphs[j]}" for j in wanted]
            title = book.titles[chapter] or f"#{chapter + 1}"
            blocks.append(
                (chapter, f"=== Chapter {chapter + 1} «{title}» ===\n" + "\n\n".join(lines))
            )
        return blocks

    blocks = build(1)
    if sum(len(b) for _, b in blocks) > limit:
        blocks = build(0)
    total = sum(len(b) for _, b in blocks)
    if total > limit:
        step = total / limit
        blocks = [b for i, b in enumerate(blocks) if int(i % step) == 0] or blocks[:1]
    return "\n\n".join(b for _, b in blocks)


def write_card(
    model: TextModel, kind: str, book: Book, plan: Plan, known_ages: dict[str, str]
) -> CardDraft:
    others = "\n".join(f"- {name}: {age}" for name, age in known_ages.items() if name != plan.name)
    head = [f"{prompts.card_label(kind)}: {plan.name}"]
    if plan.aliases:
        head.append(f"Also called: {', '.join(plan.aliases)}")
    if plan.forms:
        head.append(f"Forms: {', '.join(plan.forms)}")
    if others:
        head.append(f"Ages already worked out for others:\n{others}")
    try:
        return model.invoke_json(
            operation("card", kind),
            [
                SystemMessage(prompts.dossier_system(kind)),
                HumanMessage("\n".join(head) + "\n\n" + dossier(book, plan)),
            ],
            CardDraft,
        )
    except BadModelOutput:
        return CardDraft()


@dataclass
class Kept:
    """A fact of a draft whose quote was found: its chapter index and paragraph."""

    chapter: int
    paragraph: int
    category: str
    text: str
    quote: str


def keep_facts(book: Book, draft: CardDraft) -> list[Kept]:
    """Facts with a quote that is in the chapter it names; doubtful ones are left out."""
    kept: list[Kept] = []
    seen: set[str] = set()
    for item in draft.facts:
        chapter = item.chapter - 1
        if item.doubtful or item.category not in CATEGORIES or not item.text.strip():
            continue
        if not 0 <= chapter < len(book.chapters):
            continue
        paragraph = (
            locate_quote(item.quote.strip(), book.paragraphs[chapter]) if item.quote else None
        )
        if paragraph is None:
            continue
        key = norm(item.text)
        if key in seen:
            continue
        seen.add(key)
        kept.append(Kept(chapter, paragraph, item.category, item.text.strip(), item.quote.strip()))
    return kept


def store_card(book: Book, entity: Entity, plan: Plan, kept: list[Kept]) -> None:
    for chapter in sorted(plan.places):
        entity.facts.append(_fact(book, chapter, FACT_MENTION))
    for item in kept:
        entity.facts.append(
            _fact(book, item.chapter, item.category, item.text, item.quote, item.paragraph)
        )


def _fact(
    book: Book, chapter: int, category: str, text: str = "", quote: str = "", paragraph=None
) -> EntityFact:
    source = book.chapters[chapter]
    return EntityFact(
        chapter_id=source.id,
        chapter_hash=source.content_hash,
        category=category,
        text=text,
        quote=quote,
        paragraph=paragraph,
    )


# ---------- step D: does each quote speak of this card ----------


def check_facts(
    model: TextModel, kind: str, book: Book, plan: Plan, facts: list[Kept]
) -> list[Kept]:
    """The facts whose quote the model finds to be about this character, place or object."""
    if not facts:
        return facts
    also = f" (also: {', '.join(plan.aliases)})" if plan.aliases else ""
    lines = [f"{prompts.card_label(kind)}: {plan.name}{also}"]
    for number, fact in enumerate(facts, 1):
        context = " ".join(book.paragraphs[fact.chapter][fact.paragraph].split())[:600]
        lines.append(f"[{number}] {fact.text}\n    quote: «{fact.quote}»\n    paragraph: {context}")
    try:
        answer = model.invoke_json(
            operation("check", kind),
            [SystemMessage(prompts.check_system(kind)), HumanMessage("\n".join(lines))],
            Wrong,
        )
    except BadModelOutput:
        return facts
    wrong = set(answer.wrong)
    return [f for number, f in enumerate(facts, 1) if number not in wrong]


# ---------- the whole run ----------


AGE_FACT = re.compile(r"\d")


def execute(session: Session, run: AnalysisRun, light: TextModel, strong: TextModel) -> None:
    """Steps A-D and the descriptions. Chapters indexed before a failure are kept."""
    project = session.get(Project, run.project_id)
    # The chapters the user chose, usually the whole book; a part of it for a trial run.
    chosen = set(run.chapter_ids)
    book = Book(
        sorted(
            (c for c in project.chapters if not c.private and c.id in chosen),
            key=lambda c: c.position,
        )
    )
    index: list[list[Mention] | None] = [stored_index(session, c, run.kind) for c in book.chapters]
    for number, mentions in enumerate(index):
        if mentions is not None:
            _done(run, book.chapters[number])
    session.commit()  # the chapters are read in other threads: nothing may stay open
    pending = [n for n, mentions in enumerate(index) if mentions is None]
    reading = parallel.each(
        pending, lambda n: read_chapter(light, run.kind, book.titles[n], book.paragraphs[n])
    )
    for number, mentions in reading:
        keep_index(session, run.project_id, book.chapters[number], run.kind, mentions)
        index[number] = mentions
        _done(run, book.chapters[number])
        session.commit()
        if _cancelled(session, run):
            reading.close()
            return
    names = gather([m or [] for m in index])
    existing = list(
        session.scalars(
            select(Entity).where(Entity.project_id == project.id, Entity.kind == run.kind)
        )
    )
    pinned = [[e.name, *e.pinned_names] for e in existing if e.pinned_names]
    show_stage(session, run, "reconcile", 0, 1)
    if _cancelled(session, run):
        return
    cast = decide_cast(strong, run.kind, book, names, pinned)
    plans = plan_cards(names, cast)
    main = pick_main(plans)
    entities = _bind(session, project.id, run.kind, existing, plans)
    run.report = {
        "merged": [[a, p.name] for p in plans for a in p.aliases],
        "adopted": [],
        # The model's whole answer: what it dropped is seen only here.
        "cast": cast.model_dump(),
    }
    session.commit()
    # Main characters first: their ages help to work out the others' ("as old as Uts").
    order = sorted(plans, key=lambda p: (norm(p.name) not in main, -p.chapter_count))
    known_ages: dict[str, str] = {}
    done = 0
    show_stage(session, run, "cards", 0, len(order))
    for group in (
        [p for p in order if norm(p.name) in main],
        [p for p in order if norm(p.name) not in main],
    ):
        ages = dict(known_ages)

        def card(plan: Plan, ages: dict[str, str] = ages) -> tuple[CardDraft, list[Kept]]:
            model = strong if norm(plan.name) in main else light
            draft = write_card(model, run.kind, book, plan, ages)
            kept = keep_facts(book, draft)
            return draft, check_facts(light, run.kind, book, plan, kept)

        writing = parallel.each(group, card)
        for plan, (draft, kept) in writing:
            if draft.age.strip() and AGE_FACT.search(draft.age):
                known_ages[plan.name] = draft.age.strip()
            store_card(book, entities[norm(plan.name)], plan, kept)
            done += 1
            show_stage(session, run, "cards", done, len(order))  # commits
            if _cancelled(session, run):
                writing.close()
                return
    every = drop_faceless_places(session, [entities[norm(p.name)] for p in order])
    cards = [e for e in every if any(f.text.strip() for f in e.facts)]
    main_cards = [c for c in cards if norm(c.name) in main]
    rest = [c for c in cards if norm(c.name) not in main]

    # A stop here ends the run between batches; what is written so far stays.
    def stop() -> bool:
        return _cancelled(session, run)

    write_summaries(session, strong, main_cards, run.kind, run, stop)
    write_summaries(session, light, rest, run.kind, run, stop)
    keep_general(session, light, cards, run.kind, run, stop)
    describe_looks(session, strong, main_cards, run.kind, run, stop)
    describe_looks(session, light, rest, run.kind, run, stop)
    describe_temper(session, strong, main_cards, run, stop)
    describe_temper(session, light, rest, run, stop)


def _bind(
    session: Session, project_id: str, kind: str, existing: list[Entity], plans: list[Plan]
) -> dict[str, Entity]:
    """A card for every plan, reusing the old one of the same name (its pictures, the
    user's own texts stay). Old facts go; old cards nothing points to are removed unless
    the user made or illustrated them."""
    by_key: dict[str, Entity] = {}
    for entity in existing:
        for key in {norm(entity.name), *map(norm, entity.pinned_names)}:
            by_key.setdefault(key, entity)
    bound: dict[str, Entity] = {}
    for plan in plans:
        free = [
            by_key[norm(n)]
            for n in (plan.name, *plan.aliases)
            if norm(n) in by_key and by_key[norm(n)] not in bound.values()
        ]
        entity = free[0] if free else None
        if entity is None:
            entity = Entity(project_id=project_id, kind=kind, name=plan.name)
            session.add(entity)
        entity.name = plan.name
        entity.aliases = list(dict.fromkeys([*plan.aliases, *(entity.pinned_names or [])]))
        entity.uncertain = (
            not plan.named or plan.doubtful
            if entity.uncertain_own is None
            else entity.uncertain_own  # the user's call wins
        )
        entity.facts.clear()
        bound[norm(plan.name)] = entity
    for entity in existing:
        if entity not in bound.values() and not entity.standalone and not entity.images:
            session.delete(entity)
    session.flush()
    return bound


def _done(run: AnalysisRun, chapter: Chapter) -> None:
    if chapter.id not in run.done_chapter_ids:
        run.done_chapter_ids = [*run.done_chapter_ids, chapter.id]


def _cancelled(session: Session, run: AnalysisRun) -> bool:
    session.refresh(run)
    return run.cancel_requested
