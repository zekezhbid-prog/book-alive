from pathlib import PurePath
from typing import Literal

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app import jobs
from app.db import SessionDep
from app.image_output import ImageOut, image_out
from app.images import store
from app.images.generate import SIZES, ImageGenerationFailed, ImageModel, ImageModelNotConfigured
from app.images.prompts import refine_image_prompt
from app.images.styles import style_key, style_prompt
from app.jobs import JobState
from app.llm.calls import Estimate, TextModel
from app.lookups import chapter_or_404
from app.model_http import model_request
from app.models import MODE_WRITER, Chapter, Entity, Episode, Image, Project, Scene, SceneSplit
from app.scenes import (
    archive,
    critique,
    episodes,
    export,
    prompt_job,
    references,
    service,
    splitting,
    texts,
    video,
)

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
    score: critique.SceneScore | None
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
    archive_partial: bool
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
    critique: critique.SceneCritique | None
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


class PromptWords(BaseModel):
    """The lines of the scene's dialogue around a new prompt, in the reader's language: they
    are kept together with it, whether or not the page is still open."""

    said: str = Field(default="", max_length=2000)
    reply: str = Field(default="", max_length=200)
    # Said after the prompt if the pictures were changed by hand while it was being written.
    refs_changed: str = Field(default="", max_length=300)


class PromptRequest(PromptWords):
    note: str = Field(default="", max_length=2000)


class RefineRequest(PromptWords):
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


def _model_scene(session: SessionDep, scene_id: str) -> tuple[Scene, Chapter, Project]:
    """Загружает сцену для действий с моделью."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    return scene, chapter, project


def _text_model(session: SessionDep, project_id: str, task: str) -> TextModel:
    with model_request():
        return TextModel(session, project_id, task)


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
        score=critique.current(scene, chapter),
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
        for image in episodes.episode_references(session, project, episode)
    ]


def _full(session: SessionDep, scene: Scene, chapter: Chapter | None, project: Project) -> SceneOut:
    participants = [session.get(Entity, entity_id) for entity_id in scene.entity_ids]
    refs = references.references(session, project, scene, chapter) if chapter else []
    frames = service.frames(session, scene)
    return SceneOut(
        **_brief(scene, chapter, f"/api/images/{frames[0].id}/file" if frames else "").model_dump(),
        critique=critique.current(scene, chapter),
        text=texts.scene_text(scene, chapter) if chapter else "",
        seconds=video.estimate_seconds(texts.scene_text(scene, chapter)) if chapter else 0,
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
        missing=[Missing(**m) for m in references.missing_references(session, project, scene)],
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
            seconds=video.prompt_seconds(m.get("prompt", "")) if m.get("kind") == "prompt" else 0,
        )
        for m in scene.chat or []
    ]


@router.get("/projects/{project_id}/scenes")
def list_scenes(project_id: str, session: SessionDep) -> list[SceneBrief]:
    return [
        _brief(scene, chapter, f"/api/images/{cover}/file" if cover else "")
        for scene, chapter, cover in service.scenes_in_order(session, project_id)
    ]


def _episode(session: SessionDep, episode_id: str) -> Episode:
    """Находит эпизод после проверки прав на проект."""
    episode = session.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(404, "episode_not_found")
    return episode


@router.get("/episodes/{episode_id}")
def get_episode(episode_id: str, session: SessionDep) -> EpisodeOut:
    return _episode_out(session, _episode(session, episode_id))


def _episode_out(session: SessionDep, episode: Episode) -> EpisodeOut:
    project = session.get(Project, episode.project_id)
    pictures, missing = episodes.episode_pictures(session, project, episode)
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
        archive_partial=export.archive_partial(session, episode),
        text=episodes.episode_text(session, episode),
        references=_episode_refs(session, project, episode),
        shared=[
            SharedCardOut(
                entity_id=entity.id,
                kind=entity.kind,
                name=entity.name,
                image_url=f"/api/images/{image.id}/file" if image else "",
                missing=image is None,
            )
            for entity, image in episodes.shared_cards(session, project, episode)
        ],
    )


class MergeRequest(BaseModel):
    scene_ids: list[str] = Field(max_length=200)


@router.post("/episodes/{episode_id}/merge")
def merge_scenes(episode_id: str, body: MergeRequest, session: SessionDep) -> SceneOut:
    """ "Merge": neighbouring scenes of the episode made one, no model (item 83)."""
    episode = _episode(session, episode_id)
    try:
        scene = episodes.merge_scenes(session, episode, body.scene_ids)
    except episodes.BadMerge as exc:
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
        episodes.group_scenes(session, scene, body.scene_ids)
    except episodes.BadMerge as exc:
        raise HTTPException(422, str(exc)) from exc
    session.refresh(scene)
    return _full(session, scene, chapter, project)


@router.get("/episodes/{episode_id}/archive/estimate")
def archive_estimate(episode_id: str, session: SessionDep) -> Estimate:
    """Сколько планов нужно запросить перед скачиванием."""
    return export.archive_estimate(session, _episode(session, episode_id))


@router.post("/episodes/{episode_id}/archive")
def prepare_archive(
    episode_id: str, session: SessionDep, max_requests: int | None = None
) -> JobState:
    """Фиксирует список сцен на момент подтверждения и запускает подготовку."""
    episode = _episode(session, episode_id)
    ids = [scene.id for scene in export.missing_plans(session, episode)]
    if max_requests is not None and len(ids) > max_requests:
        raise HTTPException(409, "archive_changed")
    try:
        return jobs.start(
            f"archive:{episode_id}",
            jobs.Job("archive", total=len(ids)),
            lambda own, job: export.plan_missing(own, job, episode_id, ids),
        )
    except jobs.Busy as exc:
        raise HTTPException(409, "job_running") from exc


@router.get("/episodes/{episode_id}/archive/job")
def archive_state(episode_id: str, session: SessionDep) -> JobState | None:
    """Ход подготовки доступен и после повторного открытия эпизода."""
    _episode(session, episode_id)
    return jobs.state(f"archive:{episode_id}")


@router.get("/episodes/{episode_id}/archive")
def download_episode(episode_id: str, session: SessionDep) -> Response:
    """Собирает архив из сохранённых данных без вызова модели."""
    episode = _episode(session, episode_id)
    project = session.get(Project, episode.project_id)
    data = archive.episode_archive(session, project, episode)
    name = f"{archive.slug(episode.title)}.zip"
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
    episode = _episode(session, episode_id)
    project = session.get(Project, episode.project_id)
    episodes.choose_episode_references(session, project, episode, body.image_ids)
    session.commit()
    return _episode_out(session, episode)


@router.get("/chapters/{chapter_id}/scenes/estimate")
def split_estimate(chapter_id: str, session: SessionDep) -> SplitEstimate:
    chapter = chapter_or_404(session, chapter_id)
    return SplitEstimate(**splitting.split_estimate(session, chapter)._asdict())


def _proposals(session: SessionDep, chapter: Chapter) -> ProposalsOut:
    split = session.get(SceneSplit, chapter.id)
    if split is None:
        return ProposalsOut(chapter_id=chapter.id, exists=False, stale=False, items=[])
    stale = split.chapter_hash != chapter.content_hash
    cards = splitting.proposal_cards(session, chapter, split)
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
    return _proposals(session, chapter_or_404(session, chapter_id))


@router.post("/chapters/{chapter_id}/scenes/split")
def split(chapter_id: str, session: SessionDep, again: bool = False) -> ProposalsOut:
    """The scenes of a chapter are proposed once and kept: a later press shows them, and the
    model is asked again only when the user confirmed it (`again`; owner's notes 27.11,
    items 14 and 25). Cards already made from earlier proposals stay."""
    chapter = chapter_or_404(session, chapter_id)
    if not chapter.text.strip():
        raise HTTPException(422, "empty_chapter")
    if chapter.private:
        raise HTTPException(403, "chapter_private")
    if not again and session.get(SceneSplit, chapter.id) is not None:
        return _proposals(session, chapter)
    # Scenes are the light model's work, like their prompts (owner's notes 25.11).
    model = _text_model(session, chapter.project_id, "prompts")
    with model_request():
        splitting.propose_scenes(session, model, chapter)
    return _proposals(session, chapter)


@router.post("/chapters/{chapter_id}/scenes/proposals/{number}")
def pick_proposal(chapter_id: str, number: int, session: SessionDep) -> SceneBrief:
    """One proposed scene becomes a card (or opens the card made from it before)."""
    chapter = chapter_or_404(session, chapter_id)
    split = session.get(SceneSplit, chapter.id)
    if split is None or not 0 <= number < len(split.proposals):
        raise HTTPException(404, "proposal_not_found")
    if split.chapter_hash != chapter.content_hash:
        raise HTTPException(409, "proposals_stale")
    scene = splitting.pick_proposal(session, chapter, split.proposals[number])
    return _brief(scene, chapter)


@router.post("/chapters/{chapter_id}/scenes")
def mark(chapter_id: str, body: MarkRequest, session: SessionDep) -> SceneBrief:
    chapter = chapter_or_404(session, chapter_id)
    count = len(texts.paragraphs_of(chapter))
    if not 0 <= body.paragraph_from <= body.paragraph_to < count:
        raise HTTPException(422, "bad_scene_range")
    scene = splitting.mark_scene(
        session, chapter, body.paragraph_from, body.paragraph_to, body.title
    )
    # Too long for one scene (owner's notes 30.11, item 103): broken into scenes of one
    # episode at once, as a picked proposal is; without a model it stays whole.
    if len(texts.scene_text(scene, chapter)) > splitting.MARK_SPLIT_CHARS:
        splitting.break_down_at_once(session, scene, chapter)
    return _brief(scene, chapter)


@router.get("/scenes/{scene_id}")
def get_scene(scene_id: str, session: SessionDep) -> SceneOut:
    return _full(session, *_scene(session, scene_id))


@router.delete("/scenes/{scene_id}", status_code=204)
def delete_scene(scene_id: str, session: SessionDep) -> None:
    scene, _, _ = _scene(session, scene_id)
    episodes.drop_from_episode(session, scene)
    session.delete(scene)  # its frames stay as pictures without a scene
    session.commit()


def _start_prompt(scene_id: str, words: str, body: PromptWords, change: bool) -> JobState:
    try:
        return jobs.start(
            f"scene:{scene_id}",
            jobs.Job("prompt", detail=body.said),
            lambda own, _: prompt_job.write(
                own, scene_id, words, change, body.said, body.reply, body.refs_changed
            ),
        )
    except jobs.Busy as exc:
        raise HTTPException(409, "job_running") from exc


@router.post("/scenes/{scene_id}/prompt")
def build_prompt(scene_id: str, body: PromptRequest, session: SessionDep) -> JobState:
    """Starts writing the video prompt in the background (LOR-19)."""
    _, _, project = _model_scene(session, scene_id)
    _text_model(session, project.id, "prompts")  # not configured: said at once
    return _start_prompt(scene_id, body.note, body, change=False)


@router.get("/scenes/{scene_id}/job")
def prompt_state(scene_id: str, session: SessionDep) -> JobState | None:
    """The video prompt being written, or the one that ended not long ago."""
    _scene(session, scene_id)
    return jobs.state(f"scene:{scene_id}")


@router.get("/scenes/{scene_id}/prompt/estimate")
def prompt_estimate(scene_id: str, session: SessionDep) -> Estimate:
    """What the next video prompt of the scene would cost; no model is asked."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    return video.video_prompt_estimate(session, project, scene, chapter)


@router.post("/scenes/{scene_id}/prompt/refine")
def refine(scene_id: str, body: RefineRequest, session: SessionDep) -> JobState:
    """Starts changing the video prompt by the author's words, in the background."""
    scene, _, project = _model_scene(session, scene_id)
    if not scene.prompt:
        raise HTTPException(409, "no_prompt_yet")
    _text_model(session, project.id, "prompts")
    return _start_prompt(scene_id, body.change, body, change=True)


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
    _, _, project = _model_scene(session, scene_id)
    model = _text_model(session, project.id, "prompts")
    with model_request():
        return FramePromptOut(text=refine_image_prompt(model, body.prompt, body.change))


@router.post("/scenes/{scene_id}/chat")
def add_chat(scene_id: str, body: list[SceneLine], session: SessionDep) -> SceneOut:
    """Lines said in the scene's dialogue are appended; only the latest ones are kept."""
    scene, chapter, project = _scene(session, scene_id)
    service.add_chat(scene, [{**line.model_dump(), "text": line.text.strip()} for line in body])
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


def _writer_scene(session: SessionDep, scene_id: str) -> tuple[Scene, Chapter, Project]:
    """Проверка и расчёт расхода доступны только для актуальной сцены рукописи."""
    scene, chapter, project = _model_scene(session, scene_id)
    if project.mode != MODE_WRITER:
        raise HTTPException(409, "reader_mode_readonly")
    if chapter.content_hash != scene.chapter_hash:
        raise HTTPException(409, "scene_changed")
    return scene, chapter, project


@router.get("/scenes/{scene_id}/critique/estimate")
def critique_estimate(scene_id: str, session: SessionDep) -> Estimate:
    """Считает расход до запуска разбора."""
    scene, chapter, _ = _writer_scene(session, scene_id)
    return critique.estimate(scene, chapter)


@router.post("/scenes/{scene_id}/critique")
def critique_scene(scene_id: str, session: SessionDep) -> SceneOut:
    """Проверяет сцену по кнопке. Не заменяет прежний разбор при ошибке."""
    scene, chapter, project = _writer_scene(session, scene_id)
    source = critique.source(scene)
    model = _text_model(session, project.id, "analysis")
    with model_request(details=False):
        result = critique.analyze(model, scene, chapter)

    # Пока модель отвечала, автор мог закрыть главу или объединить сцены.
    session.expire_all()
    scene, chapter, project = _writer_scene(session, scene_id)
    if critique.source(scene) != source:
        raise HTTPException(409, "scene_changed")
    scene.critique = {"source": source, "result": result.model_dump()}
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/enrich")
def enrich(scene_id: str, session: SessionDep, body: EnrichRequest | None = None) -> EnrichOut:
    """What could be added to the description; saved only by the author's "Apply"."""
    scene, chapter, project = _model_scene(session, scene_id)
    sub = body.sub if body else None
    if sub is not None and not 0 <= sub < len(scene.subscenes or []):
        raise HTTPException(404, "subscene_not_found")
    model = _text_model(session, project.id, "prompts")
    with model_request():
        wishes = body.wishes if body else ""
        answer = service.enrich_scene(session, model, project, scene, chapter, wishes, sub)
    return EnrichOut(text=answer.text, added=answer.added, why=answer.why)


@router.post("/scenes/{scene_id}/rebuild")
def rebuild(scene_id: str, session: SessionDep) -> SceneOut:
    """ "Rebuild": the scene's blocks written anew from the book's text (item 67); the author
    confirmed that changes to them are lost."""
    scene, chapter, project = _model_scene(session, scene_id)
    model = _text_model(session, project.id, "prompts")
    with model_request():
        splitting.break_down(session, model, project, scene, chapter)
        episodes.spread(session, scene)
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
    texts.set_subscenes(scene, subs)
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
    scene, chapter, project = _model_scene(session, scene_id)
    if not scene.prompt:
        raise HTTPException(409, "no_prompt_yet")
    prompt = (body.prompt.strip() if body else "") or service.frame_prompt(scene.prompt)
    if not style_prompt(project):
        raise HTTPException(409, "style_not_chosen")
    try:
        model = ImageModel(session, project.id, model_name=body.image_model if body else "")
    except ImageModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    extra = body.extra_image_ids if body else []
    size = body.size if body else ""
    try:
        service.draw_frame(session, model, project, scene, chapter, prompt, extra, size)
    except ImageGenerationFailed as exc:
        raise HTTPException(502, f"provider_error: {exc}") from exc
    session.commit()
    return _full(session, scene, chapter, project)


@router.put("/scenes/{scene_id}/references")
def choose_references(scene_id: str, body: ReferencesRequest, session: SessionDep) -> SceneOut:
    """The user picks the pictures that go with the scene by hand (owner's notes 26.11).
    An empty list means none (owner's notes 30.11, item 127)."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    references.choose_references(session, project, scene, chapter, body.image_ids)
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/references/refresh")
def refresh_references(scene_id: str, session: SessionDep) -> SceneOut:
    """The scene's cards and pictures brought up to date, no model (owner's notes 30.11,
    item 125)."""
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None:
        raise HTTPException(409, "chapter_not_found")
    references.refresh_references(session, project, scene, chapter)
    session.commit()
    return _full(session, scene, chapter, project)


@router.post("/scenes/{scene_id}/frame/upload")
def upload_frame(scene_id: str, file: UploadFile, session: SessionDep) -> SceneOut:
    """The user's own first frame; it needs no prompt and, like a drawn one, the newest
    frame goes into the archive."""
    scene, chapter, project = _scene(session, scene_id)
    data = file.file.read(store.MAX_IMAGE_BYTES + 1)
    if len(data) > store.MAX_IMAGE_BYTES:
        raise HTTPException(413, "file_too_large")
    mime = store.sniff(data)
    if mime is None:
        raise HTTPException(422, "not_an_image")
    store.add(
        session,
        project,
        data,
        mime,
        scene_id=scene.id,
        origin="upload",
        style_key=style_key(project),
        filename=PurePath(file.filename or "frame").name[:300],
    )
    session.commit()
    return _full(session, scene, chapter, project)


@router.get("/scenes/{scene_id}/archive")
def download(scene_id: str, session: SessionDep) -> Response:
    scene, chapter, project = _scene(session, scene_id)
    if chapter is None or not scene.prompt:
        raise HTTPException(409, "no_prompt_yet")
    name = f"{archive.slug(project.title)}_{archive.slug(scene.title)}.zip"
    return Response(
        archive.archive(session, project, scene),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/scenes/{scene_id}/export")
def export_scene(scene_id: str, body: export.ExportOptions, session: SessionDep) -> Response:
    """Everything to make the scene into a video, in one archive: a shot plan by the text
    model, a prompt per generation, the reference pictures, the lines to voice."""
    scene, chapter, project = _model_scene(session, scene_id)
    model = _text_model(session, project.id, "prompts")
    with model_request(details=False):
        plan, pool = export.plan_scene(session, model, project, scene, chapter, body)
    if not plan.shots:
        raise HTTPException(502, "bad_model_output")
    export.keep_plan(session, scene, plan, body)
    name = f"{archive.slug(project.title)}_{archive.slug(scene.title)}_video.zip"
    return Response(
        export.export_archive(session, project, scene, chapter, plan, pool, body),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
