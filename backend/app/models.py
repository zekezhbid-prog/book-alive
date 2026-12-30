import hashlib
import uuid
from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

MODE_READER = "reader"  # finished book: illustrator tools only, text is read-only
MODE_WRITER = "writer"  # book in progress: editor, versions, plus illustrator tools

KIND_OPENAI = "openai"  # any OpenAI-compatible endpoint (OpenRouter, OmniRoute, ...)


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> datetime:
    return datetime.now(UTC)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True)  # lower case
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Registration(Base):
    """Заявка на регистрацию до подтверждения адреса."""

    __tablename__ = "registrations"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    expires_at: Mapped[datetime]


class RevokedSession(Base):
    """Отозванный при выходе сеанс до окончания его срока."""

    __tablename__ = "revoked_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class PasswordReset(Base):
    """A one-time link sent by mail. Only the hash of the token is stored."""

    __tablename__ = "password_resets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=now)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(300))
    author: Mapped[str] = mapped_column(String(300), default="")
    mode: Mapped[str] = mapped_column(String(10))
    # Whose book it is. Empty on a machine without accounts, and for books made before
    # accounts existed: the owner's e-mail claims those when they register.
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, default=None
    )
    source_filename: Mapped[str] = mapped_column(String(300), default="")
    # How chapters were found on import: headings | pattern | sections | manual
    split_method: Mapped[str] = mapped_column(String(20), default="manual")
    # Visual style of every picture in the project: a preset id, "custom" or "" (not chosen).
    style_id: Mapped[str] = mapped_column(String(30), default="")
    style_text: Mapped[str] = mapped_column(Text, default="")
    # Pictures that show one's own style; they go with every drawing while that style is
    # chosen (owner's notes 30.11, item 116).
    style_sample_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Writer mode: the version the working copy is based on ("" - the latest one), and
    # what was done with versions, oldest first: {"kind": "commit" | "switch", "number",
    # "label", "at"} (owner's notes 05.12, items 163, 165).
    current_version_id: Mapped[str] = mapped_column(String(32), default="")
    version_history: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)

    chapters: Mapped[list["Chapter"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Chapter.position"
    )
    versions: Mapped[list["BookVersion"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="BookVersion.number"
    )


class Chapter(Base):
    """Working copy of a chapter. Analysis results reference `content_hash`
    of the text they were computed from, which is how staleness is detected."""

    __tablename__ = "chapters"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64))
    # Never sent to a model (the author's personal data): see app.importing.private.
    private: Mapped[bool] = mapped_column(default=False)

    project: Mapped[Project] = relationship(back_populates="chapters")

    def set_text(self, text: str) -> None:
        """Change the text and its hash together, so derived data sees the change as stale."""
        self.text = text
        self.content_hash = text_hash(text)


class ChapterRevision(Base):
    """Immutable chapter text, stored once per distinct content."""

    __tablename__ = "chapter_revisions"
    __table_args__ = (UniqueConstraint("project_id", "content_hash"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    content_hash: Mapped[str] = mapped_column(String(64))
    # Read only when a version is restored.
    text: Mapped[str] = mapped_column(Text, deferred=True)


class BookVersion(Base):
    """Snapshot of the whole book, like a commit."""

    __tablename__ = "book_versions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    number: Mapped[int]
    label: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(default=now)

    project: Mapped[Project] = relationship(back_populates="versions")
    entries: Mapped[list["VersionChapter"]] = relationship(
        back_populates="version", cascade="all, delete-orphan", order_by="VersionChapter.position"
    )


class VersionChapter(Base):
    __tablename__ = "version_chapters"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("book_versions.id", ondelete="CASCADE"))
    # Not a foreign key: the working chapter may be deleted while the snapshot keeps it.
    chapter_id: Mapped[str] = mapped_column(String(32))
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(300))
    revision_id: Mapped[str] = mapped_column(ForeignKey("chapter_revisions.id"))

    version: Mapped[BookVersion] = relationship(back_populates="entries")
    # In the same query: comparing with a version asks for every chapter's hash (LOR-37).
    revision: Mapped[ChapterRevision] = relationship(lazy="joined")


class Connection(Base):
    __tablename__ = "connections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default=KIND_OPENAI)
    base_url: Mapped[str] = mapped_column(String(500), default="")
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=now)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


KIND_CHARACTER = "character"
KIND_LOCATION = "location"
KIND_ITEM = "item"

FACT_PERMANENT = "permanent"  # face, build, age, scars: true for the whole book
FACT_STATE = "state"  # clothes, wounds, carried objects: true in one chapter
FACT_PROFILE = "profile"  # who they are, what they do, likes: the general description

RUN_RUNNING = "running"
RUN_DONE = "done"
RUN_FAILED = "failed"
RUN_CANCELLED = "cancelled"


class Entity(Base):
    """A character, a location or an item. Everything known about it lives in `facts`."""

    __tablename__ = "entities"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    # The user's own decisions, which later runs must respect:
    # names the user attached to this card by merging,
    pinned_names: Mapped[list[str]] = mapped_column(JSON, default=list)
    # and a card the user split off, which is never merged away again.
    standalone: Mapped[bool] = mapped_column(default=False)
    # Found without a proper name (an old man, the merchants) or as a group: probably someone
    # already known, shown apart "in question" until the user merges it or a chapter names it.
    uncertain: Mapped[bool] = mapped_column(default=False)
    # The user's own call (confirmed: False, sent back into question: True); runs keep it.
    uncertain_own: Mapped[bool | None] = mapped_column(default=None)
    # The author's own words about the card (a writer describes people and places in text
    # only); the facts below are what a search read out of the chapters.
    description: Mapped[str] = mapped_column(Text, default="")
    # A coherent description (who it is, its role, what is known), written by the model at
    # the end of a run from the card's facts. Empty until a run has finished or was cancelled.
    summary: Mapped[str] = mapped_column(Text, default="")
    # How it looks as a whole (a character's age, build, face, hair, usual clothes; a place's
    # kind, size, materials, colours), written by the model with the summary. Pictures are
    # drawn from it. `appearance_own` is the user's version: when set, it wins and runs
    # never touch it.
    appearance: Mapped[str] = mapped_column(Text, default="")
    appearance_own: Mapped[str] = mapped_column(Text, default="")
    # A character's nature as it shows: behaviour, speech, movement, usual mood (owner's
    # notes 27.11, item 28). Written by the model with the appearance; the video prompt uses it.
    temper: Mapped[str] = mapped_column(Text, default="")
    # A character's outward looks, each drawn as its own set of base pictures (in a kerchief
    # and without; one being under several names and shapes): [{key, label, description,
    # shape}], shape "human" (six views) or "object" (two). Found on the user's press.
    variants: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # The looks were searched for once (on the first drawing or by the button): the first
    # drawing does not search again (owner's notes 26.11).
    variants_checked: Mapped[bool] = mapped_column(default=False)
    # Views of a place or object, proposed by the model and kept by the user (from above,
    # from the front...): [{key, label, framing}], `framing` is the English camera line put
    # in front of the prompt; a base picture of a view has it as `Image.angle`.
    views: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # The references window is a dialogue (owner's notes 27.11, item 19); its lines:
    # [{role, kind: text | offer | prompt | image | upload, text, prompt, image_id, view}].
    ref_chat: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # What the author told about the card in "Improve" and the book does not say: true
    # without a quote, heard by every later run. A note the text confirms becomes a fact.
    author_notes: Mapped[list[str]] = mapped_column(JSON, default=list)

    facts: Mapped[list["EntityFact"]] = relationship(
        back_populates="entity", cascade="all, delete-orphan"
    )
    # No delete cascade: pictures are never removed as a side effect.
    images: Mapped[list["Image"]] = relationship(back_populates="entity", passive_deletes=True)


class EntityFact(Base):
    """One statement about an entity, tied to the chapter text it came from."""

    __tablename__ = "entity_facts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"))
    # Not a foreign key: facts outlive a deleted chapter until the user refreshes.
    chapter_id: Mapped[str] = mapped_column(String(32))
    # Hash of the chapter text the fact was read from; a different hash now means stale.
    chapter_hash: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    # Verbatim quote and its paragraph; empty/None when the model's quote is not in the text.
    quote: Mapped[str] = mapped_column(Text, default="")
    paragraph: Mapped[int | None] = mapped_column(default=None)

    entity: Mapped[Entity] = relationship(back_populates="facts")


class ChapterExtraction(Base):
    """Raw model output for one chapter. Makes runs resumable and re-runs free."""

    __tablename__ = "chapter_extractions"
    __table_args__ = (UniqueConstraint("chapter_id", "kind"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    chapter_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(20))
    chapter_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)


ONE_RUNNING_RUN = "uq_analysis_runs_one_running"


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    # One run per project at a time, held by the database: two quick clicks can both pass
    # the "already running?" check before either run is written.
    __table_args__ = (
        Index(
            ONE_RUNNING_RUN,
            "project_id",
            unique=True,
            postgresql_where=text(f"status = '{RUN_RUNNING}'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=RUN_RUNNING)
    chapter_ids: Mapped[list[str]] = mapped_column(JSON)
    done_chapter_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str] = mapped_column(Text, default="")
    # What the reconciliation did, shown when the run ends: {"merged": [[name, into]],
    # "adopted": [[unnamed, into]]}.
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=now)
    # When it ended (done, stopped or failed): how long a run takes is shown to the user.
    finished_at: Mapped[datetime | None] = mapped_column(default=None)
    # Once the chapters are read: the final step it is on ("reconcile", "adopt",
    # "summarize", "general", "looks") and how many of its items are done.
    stage: Mapped[str] = mapped_column(String(20), default="")
    stage_done: Mapped[int] = mapped_column(default=0)
    stage_total: Mapped[int] = mapped_column(default=0)
    # A run over one card only ("rebuild this character"): which card and what to rebuild
    # ("facts", "summary", "appearance").
    entity_id: Mapped[str | None] = mapped_column(String(32), default=None)
    parts: Mapped[list[str]] = mapped_column(JSON, default=list)
    # The author's wishes for one "Improve" run of a card.
    wishes: Mapped[str] = mapped_column(Text, default="")
    # "deep": the deep search of characters (app.analysis.deep); empty: the ordinary one.
    mode: Mapped[str] = mapped_column(String(20), default="")


class UsageEvent(Base):
    """One model call: the journal of where tokens went."""

    __tablename__ = "usage_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), default=None
    )
    operation: Mapped[str] = mapped_column(String(50))
    connection_name: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    # One user action (a whole search, one chat question, one picture) may take many calls:
    # they share this id, and the usage page shows them as one line.
    action_id: Mapped[str | None] = mapped_column(String(32), default=None, index=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


EMBEDDING_DIMENSIONS = 384


class Chunk(Base):
    """A few sentences of a chapter with their embedding: the search index."""

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    chapter_id: Mapped[str] = mapped_column(String(32), index=True)
    chapter_hash: Mapped[str] = mapped_column(String(64))
    position: Mapped[int]  # order inside the chapter
    paragraph: Mapped[int]  # first paragraph of the chapter covered by the chunk
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))


class ChatThread(Base):
    """One conversation about the book. Each keeps its own history (the agent sees only
    this thread's earlier messages) and its own scope: the whole book or chosen chapters."""

    __tablename__ = "chat_threads"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Empty until the first question, which then names the thread.
    title: Mapped[str] = mapped_column(String(200), default="")
    # Chapters the agent may search and read; empty means the whole book.
    chapter_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)
    # Last question asked: the list shows the most recent conversations first.
    updated_at: Mapped[datetime] = mapped_column(default=now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("chat_threads.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(10))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    # For assistant messages: [{"n", "chapter_id", "chapter_title", "paragraph", "quote"}]
    citations: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Image(Base):
    """A reference picture: of a character, of a location, or of the project in general."""

    __tablename__ = "images"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    entity_id: Mapped[str | None] = mapped_column(
        ForeignKey("entities.id", ondelete="SET NULL"), default=None
    )
    # Set for a picture of the "Pictures" section: drawn in that illustration's dialogue.
    illustration_id: Mapped[str | None] = mapped_column(
        ForeignKey("illustrations.id", ondelete="SET NULL"), default=None
    )
    # Set for a generated first frame of a scene; such a picture belongs to no card.
    scene_id: Mapped[str | None] = mapped_column(
        ForeignKey("scenes.id", ondelete="SET NULL"), default=None
    )
    origin: Mapped[str] = mapped_column(String(20))  # upload | generated
    # The project style the picture was made in; see app/images/styles.py.
    style_key: Mapped[str] = mapped_column(String(40), default="")
    # Main pictures define face and build, one view each; the others are looks drawn from them.
    is_main: Mapped[bool] = mapped_column(default=False)
    angle: Mapped[str] = mapped_column(String(20), default="")  # see app/images/angles.py
    # The key of the card's outward look this base picture belongs to; empty: the only one.
    variant: Mapped[str] = mapped_column(String(40), default="")
    look_label: Mapped[str] = mapped_column(String(200), default="")
    # Part of the story the look belongs to; empty means an open end.
    chapter_from_id: Mapped[str] = mapped_column(String(32), default="")
    chapter_to_id: Mapped[str] = mapped_column(String(32), default="")
    prompt: Mapped[str] = mapped_column(Text, default="")
    # A generated picture: the pictures sent to the model with the prompt, shown with it.
    reference_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    filename: Mapped[str] = mapped_column(String(300), default="")
    path: Mapped[str] = mapped_column(String(300))  # relative to the files directory
    mime: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(default=now)

    entity: Mapped[Entity | None] = relationship(back_populates="images")


class Episode(Base):
    """Scenes close in sense that make one action together (owner's notes 29.11, items 69 to
    73): a chapter holds episodes, an episode holds scenes in order. An episode of one scene
    is not shown as a level of its own. Its references go with every scene of it."""

    __tablename__ = "episodes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    chapter_id: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    # Pictures of the project chosen once for every scene of the episode (item 72).
    reference_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)
    scenes: Mapped[list["Scene"]] = relationship(
        back_populates="episode", order_by="Scene.position", passive_deletes=True
    )


class Scene(Base):
    """A stretch of one chapter to bring to life. Read-only for the user, except the prompt."""

    __tablename__ = "scenes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    chapter_id: Mapped[str] = mapped_column(String(32), index=True)
    # Paragraph numbers refer to the chapter text with this hash.
    chapter_hash: Mapped[str] = mapped_column(String(64))
    paragraph_from: Mapped[int]
    paragraph_to: Mapped[int]  # inclusive
    title: Mapped[str] = mapped_column(String(300), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    # The model's old "vivid" mark, kept but no longer shown (owner's notes 30.11, item 118).
    vivid: Mapped[bool] = mapped_column(default=False)
    # The owner's own star: liked or confirmed (owner's notes 30.11, item 118).
    starred: Mapped[bool] = mapped_column(default=False)
    # The shot plan of the scene's last export, {"plan": ..., "options": ...}; the episode's
    # archive takes it as it is (owner's notes 30.11, item 105).
    shot_plan: Mapped[dict] = mapped_column(JSON, default=dict)
    # Последний разбор для писателя вместе с границами сцены и хешем главы.
    critique: Mapped[dict | None] = mapped_column(JSON)
    origin: Mapped[str] = mapped_column(String(10))  # auto | manual
    entity_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # The video prompt: only the latest version is kept.
    prompt: Mapped[str] = mapped_column(Text, default="")
    # The pictures the model chose for that prompt, in order; empty until it is built.
    reference_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # The user ticked the pictures by hand (owner's notes 30.11, item 127): `reference_ids`
    # is then the whole truth, even empty, and a card with nothing ticked lacks a reference.
    references_chosen: Mapped[bool] = mapped_column(default=False)
    # The scene's dialogue that leads to the video prompt (owner's notes 27.11): its lines.
    chat: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # The scene broken down like a screenplay (owner's notes 28.11, items 67, 68): one place,
    # one time, one action each, a remembered event its own block; empty for older scenes.
    subscenes: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)
    # Its episode and its place in it (owner's notes 29.11, items 69 to 73).
    episode_id: Mapped[str | None] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), index=True, default=None
    )
    position: Mapped[int] = mapped_column(default=0)
    episode: Mapped[Episode | None] = relationship(back_populates="scenes")


class SceneSplit(Base):
    """The scenes the model proposed for a chapter, kept so neither "Split into scenes" nor
    "Pick from the book" asks the model twice (owner's notes 27.11, items 14 and 25). A
    proposal becomes a card only when the user picks it."""

    __tablename__ = "scene_splits"

    # Not a foreign key, like EntityFact: a chapter rolled back from a version keeps its id.
    chapter_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Paragraph numbers refer to the chapter text with this hash.
    chapter_hash: Mapped[str] = mapped_column(String(64))
    # [{"from", "to", "title", "summary", "vivid", "entity_ids"}], in the chapter's order
    proposals: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)


class BetaReview(Base):
    """A beta reader's response to one chapter: a living review, not a list of mistakes.
    Kept with the chapter so the author can come back to it; the chapter's hash tells
    whether the text changed since."""

    __tablename__ = "beta_reviews"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Not a foreign key, like EntityFact: a chapter rolled back from a version keeps its id.
    chapter_id: Mapped[str] = mapped_column(String(32), index=True)
    chapter_hash: Mapped[str] = mapped_column(String(64))
    reader: Mapped[str] = mapped_column(String(20))  # fan | casual | critic
    tone: Mapped[str] = mapped_column(String(20))  # soft | honest
    asks: Mapped[list[str]] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    # One review of several chapters (the whole book): `chapter_id` is empty, these are the
    # chapters read and `chapter_hash` is `beta.chapters_hash` of them.
    chapter_ids: Mapped[list[str]] = mapped_column(JSON, default=list)


class ReviewRun(Base):
    """One finished check of the manuscript (grammar, editorial or contradictions) as the
    author saw it: which chapters and items, and the remarks found. Kept so the author can
    come back to it; nothing is recomputed."""

    __tablename__ = "review_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # grammar | editorial | contradictions
    chapter_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    checks: Mapped[list[str]] = mapped_column(JSON, default=list)
    remarks: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Illustration(Base):
    """A picture of the book in the "Pictures" section, made in a dialogue: the user says
    what to draw, the model finds the place in the book and the references and draws it."""

    __tablename__ = "illustrations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300), default="")
    # The user wrote the name: it is no longer taken from the requests (owner's notes 27.11).
    title_edited: Mapped[bool] = mapped_column(default=False)
    # [{role: user | assistant, text, image_id?, reference_ids?, chapter_id?, prompt?}]
    messages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=now)
