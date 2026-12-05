from pathlib import PurePath
from typing import Literal

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.images import EXTENSIONS, MAX_IMAGE_BYTES, ImageOut, _sniff, _store
from app.api.images import _out as image_out
from app.config import settings
from app.db import SessionDep
from app.images import angles
from app.images.generate import SIZES, ImageGenerationFailed, ImageModel, ImageModelNotConfigured
from app.images.prompts import refine_image_prompt
from app.images.styles import style_key, style_prompt
from app.llm.calls import BadModelOutput, ModelNotConfigured, TextModel, estimate_tokens
from app.models import Chapter, Entity, Episode, Image, Project, Scene, SceneSplit
from app.scenes import export, service

router = APIRouter(prefix="/api", tags=["scenes"])


class SceneBrief(BaseModel):
    id: str
    chapter_id: str
    chapter_title: str
    chapter_position: int
    paragraph_from: int
    paragraph_to: int
    title: str
    summary: str
    vivid: bool
    starred: bool
    origin: str
    stale: bool
    has_prompt: bool
    # The latest first frame, for the scene's card on the section's page.
    cover: str = ""
    # Its episode (owner's notes 29.11, items 69 to 73): one of one scene is not shown.
    episode_id: str = ""
    episode_title: str = ""
    episode_summary: str = ""
    episode_size: int = 1
    position: int = 0


class EpisodeRefOut(BaseModel):
    image_id: str
    url: str
    # Whose picture it is, when it is a card's.
    title: str = ""


class SharedCardOut(BaseModel):
    """A card in more than one scene of the episode (owner's notes 03.12, item 143)."""

    entity_id: str
    kind: str
    name: str
    # Its main picture in the current style; empty, and `missing`, when it has none.
    image_url: str = ""
    missing: bool = False


class MissingOut(BaseModel):
    """A card of the episode's scenes without the pictures it needs (item 153)."""

    entity_id: str
    name: str
    kind: str
    need: str


class EpisodeOut(BaseModel):
    id: str
    chapter_id: str
    title: str
    summary: str
    scene_ids: list[str]
    references: list[EpisodeRefOut]
    # The book's text of the whole episode (owner's notes 30.11, item 121).
    text: str = ""
    shared: list[SharedCardOut] = Field(default_factory=list)
    # All the pictures its scenes take, each once, and who in them has none yet (item 153).
    scene_pictures: list[EpisodeRefOut] = Field(default_factory=list)
    scene_missing: list[MissingOut] = Field(default_factory=list)


class EpisodeReferencesRequest(BaseModel):
    image_ids: list[str] = Field(default_factory=list, max_length=20)


class Participant(BaseModel):
    id: str
    kind: str
    name: str
    # All of the card's pictures, to page through; `references` says which go to the video.
    images: list[ImageOut]


class ReferenceOut(BaseModel):
    number: int
    image_id: str
    entity_id: str
    entity_name: str
    role: str
    angle: str
    look_label: str
    url: str


class Missing(BaseModel):
    entity_id: str
    name: str
    kind: str
    # face | figure for a character, base for a place or object; none: every picture unticked
    need: str


class SpokenLineOut(BaseModel):
    who: str
    how: str
    text: str
    voice: bool


class SubsceneOut(BaseModel):
    paragraph_from: int
    paragraph_to: int
    heading: str
    past: bool
    cast: list[str]
    entity_ids: list[str]
    action: str
    lines: list[SpokenLineOut]
    goal: str


class SceneOut(SceneBrief):
    text: str
    prompt: str
    # About how long the scene runs, from the book's text (owner's notes 05.12, item 154).
    seconds: int = 0
    # The video prompt turned into one for the first frame; the frame window starts from it.
    frame_prompt: str
    participants: list[Participant]
    references: list[ReferenceOut]
    frames: list[ImageOut]
    # Pictures the scene would want and its cards do not have yet.
    missing: list[Missing] = Field(default_factory=list)
    # The dialogue that leads to the video prompt (owner's notes 27.11).
    chat: list["SceneLineOut"] = Field(default_factory=list)
    # The scene block by block, like a screenplay (owner's notes 28.11, items 67, 68).
    subscenes: list[SubsceneOut] = Field(default_factory=list)
    # The pictures chosen for the whole episode; they go with this scene too (item 72).
    episode_references: list[EpisodeRefOut] = Field(default_factory=list)


class SceneLine(BaseModel):
    role: Literal["user", "assistant"]
    # text | prompt (a version of the video prompt) | frame (a first frame drawn) |
    # enrich (a fuller description offered, `added` marks what is new) |
    # frame_prompt (the first frame's prompt shown before drawing, owner's notes 28.11, item 46)
    kind: Literal["text", "prompt", "frame", "enrich", "frame_prompt"] = "text"
    text: str = Field(default="", max_length=6000)
    prompt: str = Field(default="", max_length=8000)
    image_id: str = Field(default="", max_length=32)
    added: list[str] = Field(default_factory=list, max_length=40)
    # The sub-scene an `enrich` offer is for; -1 is the whole scene.
    sub: int = -1


class SceneLineOut(SceneLine):
    # Empty once the picture was deleted: the line stays, the picture is gone.
    image_url: str = ""
    # A video prompt's line: about how long the video runs (item 154).
    seconds: int = 0


SceneOut.model_rebuild()

SCENE_CHAT_KEPT = 200


class ReferencesRequest(BaseModel):
    image_ids: list[str] = Field(max_length=12)


class MarkRequest(BaseModel):
    paragraph_from: int
    paragraph_to: int
    title: str = Field(default="", max_length=300)


class SplitEstimate(BaseModel):
    input_tokens: int
    output_tokens: int
    existing: int  # scenes already proposed for the chapter: shown instead of a new split


class ProposalOut(BaseModel):
    number: int
    paragraph_from: int
    paragraph_to: int
    title: str
    summary: str
    vivid: bool
    scene_id: str = ""  # the card made from it, if the user picked it already


class ProposalsOut(BaseModel):
    chapter_id: str
    # False until the chapter is split once.
    exists: bool
    # The chapter text changed since: the paragraph numbers no longer fit, split again.
    stale: bool
    items: list[ProposalOut]


class PromptRequest(BaseModel):
    note: str = Field(default="", max_length=2000)


class RefineRequest(BaseModel):
    change: str = Field(min_length=1, max_length=2000)


class PromptPatch(BaseModel):
    prompt: str = Field(max_length=6000)


class SummaryPatch(BaseModel):
    text: str = Field(max_length=6000)


class FrameRequest(BaseModel):
    # The user's edit of the frame prompt; empty draws from the video prompt as it is.
    prompt: str = Field(default="", max_length=6000)
    # A key of SIZES, chosen in the dialogue's field; empty means square.
    size: str = ""
    # Pictures of the project put on the dialogue's paperclip: samples of look, style and
    # pose that go first (owner's notes 30.11, item 106).
    extra_image_ids: list[str] = Field(default_factory=list, max_length=4)
    # Another drawing model of the connection, picked in the dialogue (item 114).
    image_model: str = Field(default="", max_length=300)

    @field_validator("size")
    @classmethod
    def known_size(cls, value: str) -> str:
        if value and value not in SIZES:
            raise ValueError("unknown size")
        return value


def _scene(session: SessionDep, scene_id: str) -> tuple[Scene, Chapter | None, Project]:
    scene = session.get(Scene, scene_id)
    if scene is None:
        raise HTTPException(404, "scene_not_found")
    return scene, session.get(Chapter, scene.chapter_id), session.get(Project, scene.project_id)


def _chapter(session: SessionDep, chapter_id: str) -> Chapter:
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(404, "chapter_not_found")
    return chapter


def _text_model(session: SessionDep, project_id: str, task: str) -> TextModel:
    try:
        return TextModel(session, project_id, task)
    except ModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc


def _brief(scene: Scene, chapter: Chapter | None, cover: str = "") -> SceneBrief:
    return SceneBrief(
        id=scene.id,
        chapter_id=scene.chapter_id,
        chapter_title=chapter.title if chapter else "",
        chapter_position=chapter.position if chapter else -1,
        paragraph_from=scene.paragraph_from,
        paragraph_to=scene.paragraph_to,
        title=scene.title,
        summary=scene.summary,
        vivid=scene.vivid,
        starred=scene.starred,
        origin=scene.origin,
        # The paragraph numbers were counted in a text that has since changed.
        stale=chapter is None or chapter.content_hash != scene.chapter_hash,
        has_prompt=bool(scene.prompt),
        cover=cover,
        episode_id=scene.episode_id or "",
        episode_title=scene.episode.title if scene.episode else "",
        episode_summary=scene.episode.summary if scene.episode else "",
        episode_size=len(scene.episode.scenes) if scene.episode else 1,
        position=scene.position,
    )


def _episode_refs(session: SessionDep, project: Project, episode: Episode | None) -> list:
    return [
        EpisodeRefOut(
            image_id=image.id,
            url=f"/api/images/{image.id}/file",
            title=image.entity.name if image.entity else "",
        )
        for image in service.episode_references(session, project, episode)
    ]


def _full(session: SessionDep, scene: Scene, chapter: Chapter | None, project: Project) -> SceneOut:
    participants = [session.get(Entity, entity_id) for entity_id in scene.entity_ids]
    refs = service.references(session, project, scene, chapter) if chapter else []
    frames = session.scalars(
        select(Image).where(Image.scene_id == scene.id).order_by(Image.created_at.desc())
    ).all()
    return SceneOut(
        **_brief(scene, chapter, f"/api/images/{frames[0].id}/file" if frames else "").model_dump(),
        text=service.scene_text(scene, chapter) if chapter else "",
        seconds=service.estimate_seconds(service.scene_text(scene, chapter)) if chapter else 0,
        prompt=scene.prompt,
        frame_prompt=service.frame_prompt(scene.prompt) if scene.prompt else "",
        participants=[
            Participant(
                id=e.id,
                kind=e.kind,
                name=e.name,
                images=[
                    image_out(i, project) for i in sorted(e.images, key=lambda i: i.created_at)
                ],
            )
            for e in participants
            if e
        ],
        references=[
            ReferenceOut(
                number=r.number,
                image_id=r.image.id,
                entity_id=r.entity.id,
                entity_name=r.entity.name,
                role=r.role,
                angle=r.image.angle,
                look_label=r.image.look_label,
                url=f"/api/images/{r.image.id}/file",
            )
            for r in refs
        ],
        frames=[image_out(frame, project) for frame in frames],
        missing=[Missing(**m) for m in service.missing_references(session, project, scene)],
        chat=_chat(session, scene),
        subscenes=[
            SubsceneOut(
                paragraph_from=sub["from"],
                paragraph_to=sub["to"],
                **{k: sub[k] for k in ("heading", "past", "cast", "entity_ids", "action", "goal")},
                lines=[SpokenLineOut(**line) for line in sub["lines"]],
            )
            for sub in scene.subscenes or []
        ],
        episode_references=_episode_refs(session, project, scene.episode),
    )


def _chat(session: SessionDep, scene: Scene) -> list[SceneLineOut]:
    ids = {m.get("image_id") for m in scene.chat or [] if m.get("image_id")}
    alive = set(session.scalars(select(Image.id).where(Image.id.in_(ids))).all()) if ids else set()
    return [
        SceneLineOut(
            **m,
            image_url=f"/api/images/{m['image_id']}/file" if m.get("image_id") in alive else "",
            seconds=service.prompt_seconds(m.get("prompt", "")) if m.get("kind") == "prompt" else 0,
        )
        for m in scene.chat or []
    ]


@router.get("/projects/{project_id}/scenes")
def list_scenes(project_id: str, session: SessionDep) -> list[SceneBrief]:
    chapters = {
        c.id: c for c in session.scalars(select(Chapter).where(Chapter.project_id == project_id))
    }
    scenes = session.scalars(select(Scene).where(Scene.project_id == project_id)).all()
    # Oldest first, so the latest frame of each scene wins.
    frames = session.scalars(
        select(Image)
        .where(Image.project_id == project_id, Image.scene_id.is_not(None))
        .order_by(Image.created_at)
    ).all()
    covers = {frame.scene_id: f"/api/images/{frame.id}/file" for frame in frames}
    briefs = [
        _brief(scene, chapters.get(scene.chapter_id), covers.get(scene.id, "")) for scene in scenes
    ]
    # Chapter by chapter; in a chapter, episodes by where they start; in one, by its order.
    starts: dict[str, int] = {}
    for brief in briefs:
        key = brief.episode_id or brief.id
        starts[key] = min(starts.get(key, brief.paragraph_from), brief.paragraph_from)
    return sorted(
        briefs,
        key=lambda b: (
            b.chapter_position,
            starts[b.episode_id or b.id],
            b.episode_id,
            b.position,
            b.paragraph_from,
        ),
    )


@router.get("/episodes/{episode_id}")
def get_episode(episode_id: str, session: SessionDep) -> EpisodeOut:
    episode = session.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(404, "episode_not_found")
    return _episode_out(session, episode)


def _episode_out(session: SessionDep, episode: Episode) -> EpisodeOut:
    project = session.get(Project, episode.project_id)
    pictures, missing = service.episode_pictures(session, project, episode)
    return EpisodeOut(
        scene_pictures=[
            EpisodeRefOut(
                image_id=r.image.id, url=f"/api/images/{r.image.id}/file", title=r.entity.name
            )
            for r in pictures
        ],
        scene_missing=[MissingOut(**m) for m in missing],
        id=episode.id,
        chapter_id=episode.chapter_id,
        title=episode.title,
        summary=episode.summary,
        scene_ids=[s.id for s in episode.scenes],
        text=service.episode_text(session, episode),
        references=_episode_refs(session, project, episode),
        shared=[
            SharedCardOut(
                entity_id=entity.id,
                kind=entity.kind,
                name=entity.name,
                image_url=f"/api/images/{image.id}/file" if image else "",
                missing=image is None,
            )
            for entity, image in service.shared_cards(session, project, episode)
        ],
    )


class MergeRequest(BaseModel):
    scene_ids: list[str] = Field(max_length=200)


@router.post("/episodes/{episode_id}/merge")
def merge_scenes(episode_id: str, body: MergeRequest, session: SessionDep) -> SceneOut:
    """ "Merge": neighbouring scenes of the episode made one, no model (item 83)."""
    episode = session.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(404, "episode_not_found")
    try:
        scene = service.merge_scenes(session, episode, body.scene_ids)
    except service.BadMerge as exc:
        raise HTTPException(422, str(exc)) from exc
    chapter = session.get(Chapter, scene.chapter_id)
    return _full(session, scene, chapter, session.get(Project, scene.project_id))


class StarRequest(BaseModel):
    on: bool


@router.put("/scenes/{scene_id}/star")
def star_scene(scene_id: str, body: StarRequest, session: SessionDep) -> SceneOut:
    """The owner's own star on a scene (owner's notes 30.11, item 118)."""
    scene, chapter, project = _scene(session, scene_id)
    scene.starred = body.on
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/group")
def group_scenes(scene_id: str, body: MergeRequest, session: SessionDep) -> SceneOut:
    """The scene and the ticked scenes of its chapter made one episode, no model (owner's
    notes 30.11, items 122, 124)."""
    scene, chapter, project = _scene(session, scene_id)
    try:
        service.group_scenes(session, scene, body.scene_ids)
    except service.BadMerge as exc:
        raise HTTPException(422, str(exc)) from exc
    session.refresh(scene)
    return _full(session, scene, chapter, project)


def _plan_missing(session: SessionDep, project: Project, episode: Episode) -> None:
    """Every scene of the episode gets a shot plan before its archive is made (owner's notes
    30.11, item 105): one from the scene's own export is taken as it is, the others are
    written by the text model now (slower, tokens are spent: the owner accepted it). Without
    a model, or for a private chapter, a scene goes without one and the note says so."""
    missing = [s for s in episode.scenes if not (s.shot_plan or {}).get("plan")]
    if not missing:
        return
    try:
        model = TextModel(session, project.id, "prompts")
    except ModelNotConfigured:
        return
    options = export.ExportOptions()
    for scene in missing:
        chapter = session.get(Chapter, scene.chapter_id)
        if chapter is None or chapter.private:
            continue
        try:
            plan, _ = export.plan_scene(session, model, project, scene, chapter, options)
        except Exception:  # noqa: BLE001 - the archive is made either way
            session.rollback()
            continue
        if plan.shots:
            scene.shot_plan = {"plan": plan.model_dump(), "options": options.model_dump()}
            session.commit()


@router.get("/episodes/{episode_id}/archive")
def download_episode(episode_id: str, session: SessionDep) -> Response:
    """The episode as a zip: a folder per scene and the episode's references (item 84)."""
    episode = session.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(404, "episode_not_found")
    project = session.get(Project, episode.project_id)
    _plan_missing(session, project, episode)
    data = service.episode_archive(session, project, episode)
    name = f"{service.slug(episode.title)}.zip"
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.put("/episodes/{episode_id}/references")
def choose_episode_references(
    episode_id: str, body: EpisodeReferencesRequest, session: SessionDep
) -> EpisodeOut:
    """The pictures that go with every scene of the episode (owner's notes 29.11, item 72)."""
    episode = session.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(404, "episode_not_found")
    project = session.get(Project, episode.project_id)
    service.choose_episode_references(session, project, episode, body.image_ids)
    session.commit()
    return _episode_out(session, episode)


@router.get("/chapters/{chapter_id}/scenes/estimate")
def split_estimate(chapter_id: str, session: SessionDep) -> SplitEstimate:
    chapter = _chapter(session, chapter_id)
    overhead = 0
    try:
        overhead = TextModel(session, chapter.project_id, "prompts").request_overhead
    except ModelNotConfigured:
        pass
    split = session.get(SceneSplit, chapter.id)
    tokens = estimate_tokens(chapter.text)
    return SplitEstimate(
        input_tokens=tokens + estimate_tokens(service.SPLIT_SYSTEM) + overhead,
        output_tokens=max(300, tokens // 8),
        existing=len(split.proposals) if split else 0,
    )


def _proposals(session: SessionDep, chapter: Chapter) -> ProposalsOut:
    split = session.get(SceneSplit, chapter.id)
    if split is None:
        return ProposalsOut(chapter_id=chapter.id, exists=False, stale=False, items=[])
    stale = split.chapter_hash != chapter.content_hash
    cards = {
        (s.paragraph_from, s.paragraph_to): s.id
        for s in session.scalars(
            select(Scene).where(
                Scene.chapter_id == chapter.id,
                Scene.chapter_hash == split.chapter_hash,
                Scene.origin == "auto",
            )
        )
    }
    items = [
        ProposalOut(
            number=n,
            paragraph_from=p["from"],
            paragraph_to=p["to"],
            title=p["title"],
            summary=p["summary"],
            vivid=p.get("vivid", False),
            scene_id="" if stale else cards.get((p["from"], p["to"]), ""),
        )
        for n, p in enumerate(split.proposals)
    ]
    return ProposalsOut(chapter_id=chapter.id, exists=True, stale=stale, items=items)


@router.get("/chapters/{chapter_id}/scenes/proposals")
def proposals(chapter_id: str, session: SessionDep) -> ProposalsOut:
    return _proposals(session, _chapter(session, chapter_id))


@router.post("/chapters/{chapter_id}/scenes/split")
def split(chapter_id: str, session: SessionDep, again: bool = False) -> ProposalsOut:
    """The scenes of a chapter are proposed once and kept: a later press shows them, and the
    model is asked again only when the user confirmed it (`again`; owner's notes 27.11,
    items 14 and 25). Cards already made from earlier proposals stay."""
    chapter = _chapter(session, chapter_id)
    if not chapter.text.strip():
        raise HTTPException(422, "empty_chapter")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    if not again and session.get(SceneSplit, chapter.id) is not None:
        return _proposals(session, chapter)
    # Scenes are the light model's work, like their prompts (owner's notes 25.11).
    model = _text_model(session, chapter.project_id, "prompts")
    try:
        service.propose_scenes(session, model, chapter)
    except BadModelOutput as exc:
        raise HTTPException(502, f"bad_model_output: {exc}") from exc
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return _proposals(session, chapter)


@router.post("/chapters/{chapter_id}/scenes/proposals/{number}")
def pick_proposal(chapter_id: str, number: int, session: SessionDep) -> SceneBrief:
    """One proposed scene becomes a card (or opens the card made from it before)."""
    chapter = _chapter(session, chapter_id)
    split = session.get(SceneSplit, chapter.id)
    if split is None or not 0 <= number < len(split.proposals):
        raise HTTPException(404, "proposal_not_found")
    if split.chapter_hash != chapter.content_hash:
        raise HTTPException(409, "proposals_stale")
    proposal = split.proposals[number]
    before = session.scalar(
        select(Scene.id).where(
            Scene.chapter_id == chapter.id,
            Scene.chapter_hash == chapter.content_hash,
            Scene.paragraph_from == proposal["from"],
            Scene.paragraph_to == proposal["to"],
            Scene.origin == "auto",
        )
    )
    scene = service.scene_from_proposal(session, chapter, proposal)
    # A new card is broken down at once (the press that makes it asks for it); one picked
    # again keeps the author's changes. Without a model it stays whole: "Rebuild" later.
    if before is None and not chapter.private:
        try:
            model = TextModel(session, chapter.project_id, "prompts")
            service.break_down(
                session, model, session.get(Project, scene.project_id), scene, chapter
            )
            service.spread(session, scene)
        except Exception:  # noqa: BLE001 - the card is made either way
            session.rollback()
    return _brief(scene, chapter)


@router.post("/chapters/{chapter_id}/scenes")
def mark(chapter_id: str, body: MarkRequest, session: SessionDep) -> SceneBrief:
    chapter = _chapter(session, chapter_id)
    count = len(service.paragraphs_of(chapter))
    if not 0 <= body.paragraph_from <= body.paragraph_to < count:
        raise HTTPException(422, "bad_scene_range")
    scene = service.mark_scene(session, chapter, body.paragraph_from, body.paragraph_to, body.title)
    # Too long for one scene (owner's notes 30.11, item 103): broken into scenes of one
    # episode at once, as a picked proposal is; without a model it stays whole.
    long = len(service.scene_text(scene, chapter)) > service.MARK_SPLIT_CHARS
    if long and not chapter.private:
        try:
            model = TextModel(session, chapter.project_id, "prompts")
            service.break_down(
                session, model, session.get(Project, scene.project_id), scene, chapter
            )
            service.spread(session, scene)
        except Exception:  # noqa: BLE001 - the card is made either way
            session.rollback()
    return _brief(scene, chapter)


@router.get("/scenes/{scene_id}")
def get_scene(scene_id: str, session: SessionDep) -> SceneOut:
    return _full(session, *_scene(session, scene_id))


@router.delete("/scenes/{scene_id}", status_code=204)
def delete_scene(scene_id: str, session: SessionDep) -> None:
    scene, _, _ = _scene(session, scene_id)
    service.drop_from_episode(session, scene)
    session.delete(scene)  # its frames stay as pictures without a scene
    session.commit()


@router.post("/scenes/{scene_id}/prompt")
def build_prompt(scene_id: str, body: PromptRequest, session: SessionDep) -> SceneOut:
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    model = _text_model(session, project.id, "prompts")
    try:
        scene.prompt, scene.reference_ids = service.video_prompt(
            session, model, project, scene, body.note
        )
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/prompt/refine")
def refine(scene_id: str, body: RefineRequest, session: SessionDep) -> SceneOut:
    scene, chapter, project = _scene(session, scene_id)
    if not scene.prompt:
        raise HTTPException(409, "no_prompt_yet")
    model = _text_model(session, project.id, "prompts")
    try:
        scene.prompt, scene.reference_ids = service.refine_prompt(
            session, model, project, scene, body.change
        )
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    session.commit()
    return _full(session, scene, chapter, project)


class FramePromptChange(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    change: str = Field(min_length=1, max_length=2000)


class FramePromptOut(BaseModel):
    text: str


@router.post("/scenes/{scene_id}/frame-prompt/refine")
def refine_frame_prompt(
    scene_id: str, body: FramePromptChange, session: SessionDep
) -> FramePromptOut:
    """Words typed under the first frame's prompt, shown before drawing, change it
    (owner's notes 28.11, item 47); the frame is drawn from the result."""
    _, _, project = _scene(session, scene_id)
    model = _text_model(session, project.id, "prompts")
    try:
        return FramePromptOut(text=refine_image_prompt(model, body.prompt, body.change))
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc


@router.post("/scenes/{scene_id}/chat")
def add_chat(scene_id: str, body: list[SceneLine], session: SessionDep) -> SceneOut:
    """Lines said in the scene's dialogue are appended; only the latest ones are kept."""
    scene, chapter, project = _scene(session, scene_id)
    lines = [{**line.model_dump(), "text": line.text.strip()} for line in body]
    # A JSON list is saved only when a new list is assigned.
    scene.chat = [*(scene.chat or []), *lines][-SCENE_CHAT_KEPT:]
    session.commit()
    return _full(session, scene, chapter, project)


@router.put("/scenes/{scene_id}/prompt")
def save_prompt(scene_id: str, body: PromptPatch, session: SessionDep) -> SceneOut:
    """The user's own edit. Only the latest text is kept."""
    scene, chapter, project = _scene(session, scene_id)
    scene.prompt = body.prompt.strip()
    session.commit()
    return _full(session, scene, chapter, project)


class EnrichOut(BaseModel):
    text: str
    added: list[str]
    why: str


class EnrichRequest(BaseModel):
    wishes: str = Field(default="", max_length=2000)
    # A sub-scene's number: only its action is enriched.
    sub: int | None = None


@router.post("/scenes/{scene_id}/enrich")
def enrich(scene_id: str, session: SessionDep, body: EnrichRequest | None = None) -> EnrichOut:
    """What could be added to the description; saved only by the author's "Apply"."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    sub = body.sub if body else None
    if sub is not None and not 0 <= sub < len(scene.subscenes or []):
        raise HTTPException(404, "subscene_not_found")
    model = _text_model(session, project.id, "prompts")
    try:
        wishes = body.wishes if body else ""
        answer = service.enrich_scene(session, model, project, scene, chapter, wishes, sub)
    except BadModelOutput as exc:
        raise HTTPException(502, f"bad_model_output: {exc}") from exc
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return EnrichOut(text=answer.text, added=answer.added, why=answer.why)


@router.post("/scenes/{scene_id}/rebuild")
def rebuild(scene_id: str, session: SessionDep) -> SceneOut:
    """ "Rebuild": the scene's blocks written anew from the book's text (item 67); the author
    confirmed that changes to them are lost."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    model = _text_model(session, project.id, "prompts")
    try:
        service.break_down(session, model, project, scene, chapter)
        service.spread(session, scene)
    except BadModelOutput as exc:
        raise HTTPException(502, f"bad_model_output: {exc}") from exc
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    return _full(session, scene, chapter, project)


class SubscenePatch(BaseModel):
    action: str = Field(max_length=6000)


@router.put("/scenes/{scene_id}/subscenes/{number}")
def save_subscene(scene_id: str, number: int, body: SubscenePatch, session: SessionDep) -> SceneOut:
    """The author's own action of one block ("Apply" of "Add more", or typed)."""
    scene, chapter, project = _scene(session, scene_id)
    subs = [dict(s) for s in scene.subscenes or []]
    if not 0 <= number < len(subs):
        raise HTTPException(404, "subscene_not_found")
    subs[number]["action"] = body.action.strip()
    service.set_subscenes(scene, subs)
    session.commit()
    return _full(session, scene, chapter, project)


@router.put("/scenes/{scene_id}/summary")
def save_summary(scene_id: str, body: SummaryPatch, session: SessionDep) -> SceneOut:
    """The author's own description of the scene."""
    scene, chapter, project = _scene(session, scene_id)
    scene.summary = body.text.strip()
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/frame")
def generate_frame(
    scene_id: str, session: SessionDep, body: FrameRequest | None = None
) -> SceneOut:
    scene, chapter, project = _scene(session, scene_id)
    if not scene.prompt:
        raise HTTPException(409, "no_prompt_yet")
    prompt = (body.prompt.strip() if body else "") or service.frame_prompt(scene.prompt)
    if not style_prompt(project):
        raise HTTPException(409, "style_not_chosen")
    try:
        model = ImageModel(session, project.id, model_name=body.image_model if body else "")
    except ImageModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    refs = service.references(session, project, scene, chapter) if chapter else []
    shared = [
        i
        for i in service.episode_references(session, project, scene.episode)
        if i.id not in {r.image.id for r in refs}
    ]
    attached = [
        image
        for image in (session.get(Image, i) for i in (body.extra_image_ids if body else []))
        if image is not None and image.project_id == project.id
    ]
    taken = {i.id for i in attached}
    pictures = [
        *attached,
        *(r.image for r in refs if r.image.id not in taken),
        *(i for i in shared if i.id not in taken),
    ][: angles.DRAWING_LIMIT]
    try:
        size = body.size if body else ""
        result = model.generate(prompt, [settings.files_dir / p.path for p in pictures], size)
    except ImageGenerationFailed as exc:
        raise HTTPException(502, f"provider_error: {exc}") from exc
    mime = result.mime if result.mime in EXTENSIONS else "image/png"
    image_id, relative = _store(project, result.data, mime)
    session.add(
        Image(
            id=image_id,
            project_id=project.id,
            scene_id=scene.id,
            origin="generated",
            style_key=style_key(project),
            prompt=prompt,
            # Kept so that a changed prompt redraws the frame from the same pictures.
            reference_ids=[p.id for p in pictures],
            filename="",
            path=relative,
            mime=mime,
        )
    )
    session.commit()
    return _full(session, scene, chapter, project)


@router.put("/scenes/{scene_id}/references")
def choose_references(scene_id: str, body: ReferencesRequest, session: SessionDep) -> SceneOut:
    """The user picks the pictures that go with the scene by hand (owner's notes 26.11).
    An empty list means none (owner's notes 30.11, item 127)."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    service.choose_references(session, project, scene, chapter, body.image_ids)
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/references/refresh")
def refresh_references(scene_id: str, session: SessionDep) -> SceneOut:
    """The scene's cards and pictures brought up to date, no model (owner's notes 30.11,
    item 125)."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    service.refresh_references(session, project, scene, chapter)
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/frame/upload")
def upload_frame(scene_id: str, file: UploadFile, session: SessionDep) -> SceneOut:
    """The user's own first frame; it needs no prompt and, like a drawn one, the newest
    frame goes into the archive."""
    scene, chapter, project = _scene(session, scene_id)
    data = file.file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "file_too_large")
    mime = _sniff(data)
    if mime is None:
        raise HTTPException(422, "not_an_image")
    image_id, relative = _store(project, data, mime)
    session.add(
        Image(
            id=image_id,
            project_id=project.id,
            scene_id=scene.id,
            origin="upload",
            style_key=style_key(project),
            filename=PurePath(file.filename or "frame").name[:300],
            path=relative,
            mime=mime,
        )
    )
    session.commit()
    return _full(session, scene, chapter, project)


@router.get("/scenes/{scene_id}/archive")
def download(scene_id: str, session: SessionDep) -> Response:
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None or not scene.prompt:
        raise HTTPException(409, "no_prompt_yet")
    name = f"{service.slug(project.title)}_{service.slug(scene.title)}.zip"
    return Response(
        service.archive(session, project, scene),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/scenes/{scene_id}/export")
def export_scene(scene_id: str, body: export.ExportOptions, session: SessionDep) -> Response:
    """Everything to make the scene into a video, in one archive: a shot plan by the text
    model, a prompt per generation, the reference pictures, the lines to voice."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    model = _text_model(session, project.id, "prompts")
    try:
        plan, pool = export.plan_scene(session, model, project, scene, chapter, body)
    except BadModelOutput as exc:
        raise HTTPException(502, "bad_model_output") from exc
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    if not plan.shots:
        raise HTTPException(502, "bad_model_output")
    # Kept for the episode's archive (owner's notes 30.11, item 105).
    scene.shot_plan = {"plan": plan.model_dump(), "options": body.model_dump()}
    session.commit()
    name = f"{service.slug(project.title)}_{service.slug(scene.title)}_video.zip"
    return Response(
        export.export_archive(session, project, scene, chapter, plan, pool, body),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
