"""The "Pictures" section: illustrations of the book, each a dialogue with the model."""

from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app import illustrations as service
from app.api.images import EXTENSIONS, _store
from app.config import settings
from app.db import SessionDep
from app.images import angles
from app.images.generate import SIZES, ImageGenerationFailed, ImageModel, ImageModelNotConfigured
from app.images.styles import style_key, style_prompt
from app.llm.calls import BadModelOutput, ModelNotConfigured, TextModel
from app.models import Chapter, Illustration, Image, Project

router = APIRouter(prefix="/api", tags=["illustrations"])


class Missing(BaseModel):
    entity_id: str
    name: str
    kind: str


class CardRefs(BaseModel):
    """A card of the waiting plan and the pictures it is drawn from (owner's notes 03.12,
    item 137): the user removes one with a cross or picks others."""

    entity_id: str
    name: str
    kind: str
    image_ids: list[str]


class ChooseRefsIn(BaseModel):
    entity_id: str = Field(max_length=32)
    image_ids: list[str] = Field(default_factory=list, max_length=20)


class Message(BaseModel):
    role: str
    text: str = ""
    prompt: str = ""
    cast: list[str] = Field(default_factory=list)
    chapter_id: str = ""
    reference_urls: list[str] = Field(default_factory=list)
    # The same pictures by id, so the dialogue can show them and leave one out (item 58).
    reference_ids: list[str] = Field(default_factory=list)
    image_url: str = ""
    image_id: str = ""
    # Cards of a plan with no picture to draw them from, as they are now (owner's notes 27.11).
    missing: list[Missing] = Field(default_factory=list)
    card_refs: list[CardRefs] = Field(default_factory=list)


class IllustrationBrief(BaseModel):
    id: str
    title: str
    cover: str
    created_at: datetime


class IllustrationOut(IllustrationBrief):
    messages: list[Message]


class Source(BaseModel):
    """Where text put in by "Pick from the book" comes from (owner's notes 03.12, item 136)."""

    chapter_id: str = Field(max_length=32)
    paragraph_from: int = Field(ge=0)
    paragraph_to: int = Field(ge=0)


class AskRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    # Set when the text is a moment picked from a split chapter: its place is known, the
    # book is not searched for it.
    source: Source | None = None


def _url(image_id: str) -> str:
    return f"/api/images/{image_id}/file"


def _cover(item: Illustration) -> str:
    drawn = [m["image_id"] for m in item.messages if m.get("image_id")]
    return _url(drawn[-1]) if drawn else ""


def _brief(item: Illustration) -> IllustrationBrief:
    return IllustrationBrief(
        id=item.id, title=item.title, cover=_cover(item), created_at=item.created_at
    )


def _full(session: SessionDep, item: Illustration) -> IllustrationOut:
    project = session.get(Project, item.project_id)
    return IllustrationOut(
        **_brief(item).model_dump(),
        messages=[
            Message(
                role=m["role"],
                text=m.get("text", ""),
                prompt=m.get("prompt", ""),
                cast=m.get("cast", []),
                chapter_id=m.get("chapter_id", ""),
                reference_urls=[_url(i) for i in m.get("reference_ids", [])],
                reference_ids=m.get("reference_ids", []),
                image_url=_url(m["image_id"]) if m.get("image_id") else "",
                image_id=m.get("image_id", ""),
                # Only the last message can be a plan waiting to be drawn.
                missing=[
                    Missing(**c) for c in service.missing(project, service.cast_of(session, m))
                ]
                if m.get("prompt") and n == len(item.messages) - 1
                else [],
                card_refs=_card_refs(session, m)
                if m.get("prompt") and n == len(item.messages) - 1
                else [],
            )
            for n, m in enumerate(item.messages)
        ],
    )


def _card_refs(session: SessionDep, message: dict) -> list[CardRefs]:
    """Each card of a plan with the pictures the plan takes from it; a plan made before the
    record of them is read from its pictures' cards."""
    by_card = message.get("card_ref_ids")
    if by_card is None:
        by_card = {}
        for image_id in message.get("reference_ids", []):
            image = session.get(Image, image_id)
            if image is not None and image.entity_id:
                by_card.setdefault(image.entity_id, []).append(image_id)
    return [
        CardRefs(entity_id=c.id, name=c.name, kind=c.kind, image_ids=by_card.get(c.id, []))
        for c in service.cast_of(session, message)
    ]


def _item(session: SessionDep, illustration_id: str) -> tuple[Illustration, Project]:
    item = session.get(Illustration, illustration_id)
    if item is None:
        raise HTTPException(404, "illustration_not_found")
    return item, session.get(Project, item.project_id)


def _request_title(messages: list[dict]) -> str:
    """The user's words that led to the last picture, or to the coming one while nothing is
    drawn after the previous picture (owner's notes 27.11, item 15)."""
    drawn = [n for n, m in enumerate(messages) if m.get("image_id")]
    end = drawn[-1] if drawn else len(messages)
    start = next((n + 1 for n in reversed(drawn) if n < end), 0)
    words = [m.get("text", "") for m in messages[start:end] if m["role"] == "user"]
    return " ".join(", ".join(w for w in words if w.strip()).split())[:80]


def _say(session: SessionDep, item: Illustration, message: dict) -> None:
    # A JSON list is saved only when a new list is assigned.
    item.messages = [*item.messages, message]
    if not item.title_edited:
        item.title = _request_title(item.messages)
    session.commit()


@router.get("/projects/{project_id}/illustrations")
def list_illustrations(project_id: str, session: SessionDep) -> list[IllustrationBrief]:
    items = session.scalars(
        select(Illustration)
        .where(Illustration.project_id == project_id)
        .order_by(Illustration.created_at.desc())
    ).all()
    return [_brief(item) for item in items]


@router.post("/projects/{project_id}/illustrations")
def create_illustration(project_id: str, session: SessionDep) -> IllustrationOut:
    """Cards are only ever added by the user's own press."""
    if session.get(Project, project_id) is None:
        raise HTTPException(404, "project_not_found")
    item = Illustration(project_id=project_id, messages=[])
    session.add(item)
    session.commit()
    return _full(session, item)


@router.get("/illustrations/{illustration_id}")
def get_illustration(illustration_id: str, session: SessionDep) -> IllustrationOut:
    return _full(session, _item(session, illustration_id)[0])


class RenameRequest(BaseModel):
    title: str = Field(max_length=300)


@router.patch("/illustrations/{illustration_id}")
def rename_illustration(
    illustration_id: str, body: RenameRequest, session: SessionDep
) -> IllustrationOut:
    """The user's own name for the card; an empty one gives the automatic name back."""
    item, _ = _item(session, illustration_id)
    title = " ".join(body.title.split())
    item.title_edited = bool(title)
    item.title = title or _request_title(item.messages)
    session.commit()
    return _full(session, item)


@router.delete("/illustrations/{illustration_id}", status_code=204)
def delete_illustration(illustration_id: str, session: SessionDep) -> None:
    item, _ = _item(session, illustration_id)
    session.delete(item)  # its pictures stay as pictures of the project
    session.commit()


@router.post("/illustrations/{illustration_id}/ask")
def ask(illustration_id: str, body: AskRequest, session: SessionDep) -> IllustrationOut:
    """The user's words; the model answers with a question or a plan of the picture."""
    item, project = _item(session, illustration_id)
    said: dict = {"role": "user", "text": body.text.strip()}
    if body.source is not None:
        chapter = session.get(Chapter, body.source.chapter_id)
        if chapter is None or chapter.project_id != project.id or chapter.private:
            raise HTTPException(404, "chapter_not_found")
        said["source"] = body.source.model_dump()
    _say(session, item, said)
    try:
        model = TextModel(session, project.id, "prompts")
    except ModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    try:
        reply = service.plan(session, model, project, item)
    except BadModelOutput as exc:
        raise HTTPException(502, f"bad_model_output: {exc}") from exc
    except Exception as exc:
        raise HTTPException(502, f"provider_error: {str(exc)[:300]}") from exc
    item = session.get(Illustration, illustration_id)
    _say(session, item, reply)
    return _full(session, item)


class DrawIn(BaseModel):
    # Another drawing model of the connection, picked in the dialogue (item 114).
    image_model: str = Field(default="", max_length=300)
    # A key of SIZES, chosen in the dialogue's field (owner's notes 27.11, item 30);
    # empty means square.
    size: str = ""
    # The picture drawn before, attached to this one so the style and looks carry over;
    # empty when the user removed it. `skip_ids`: card pictures the user removed (item 58).
    previous_id: str = ""
    skip_ids: list[str] = Field(default_factory=list, max_length=200)
    # Pictures of the project the user attached with the paperclip (owner's notes 29.11,
    # item 82): sent after the cards' own.
    reference_ids: list[str] = Field(default_factory=list, max_length=angles.DRAWING_LIMIT)

    @field_validator("size")
    @classmethod
    def known_size(cls, value: str) -> str:
        if value and value not in SIZES:
            raise ValueError("unknown size")
        return value


@router.put("/illustrations/{illustration_id}/references")
def choose_references(
    illustration_id: str, body: ChooseRefsIn, session: SessionDep
) -> IllustrationOut:
    """The pictures one card of the waiting plan is drawn from, picked by the user (owner's
    notes 03.12, item 137); the prompt is written again with them at once. An empty list
    leaves the card without a reference."""
    item, project = _item(session, illustration_id)
    last = item.messages[-1] if item.messages else {}
    if not (last.get("prompt") and last.get("template")):
        raise HTTPException(409, "no_plan_yet")
    if body.entity_id not in last.get("cast_ids", []):
        raise HTTPException(404, "entity_not_found")
    chosen = {**last.get("chosen", {}), body.entity_id: body.image_ids}
    prompt, references, by_card = service.fill_by_card(
        project, last["template"], service.cast_of(session, last), chosen=chosen
    )
    item.messages = [
        *item.messages[:-1],
        {
            **last,
            "prompt": prompt,
            "reference_ids": [r.id for r in references],
            "card_ref_ids": {c: [p.id for p in pics] for c, pics in by_card.items()},
            # Only the pictures actually there are kept as the choice.
            "chosen": {**chosen, body.entity_id: [p.id for p in by_card.get(body.entity_id, [])]},
        },
    ]
    session.commit()
    return _full(session, item)


@router.post("/illustrations/{illustration_id}/draw")
def draw(illustration_id: str, session: SessionDep, body: DrawIn | None = None) -> IllustrationOut:
    """Draws the last plan with its references."""
    body = body or DrawIn()
    size = body.size
    skip = set(body.skip_ids)
    item, project = _item(session, illustration_id)
    previous = session.get(Image, body.previous_id) if body.previous_id else None
    if body.previous_id and (previous is None or previous.project_id != project.id):
        raise HTTPException(404, "image_not_found")
    attached = [session.get(Image, i) for i in dict.fromkeys(body.reference_ids)]
    if any(a is None or a.project_id != project.id for a in attached):
        raise HTTPException(404, "image_not_found")
    # The picture before and the attached ones take places the image model accepts.
    limit = max(angles.DRAWING_LIMIT - (1 if previous else 0) - len(attached), 0)
    last = next((m for m in reversed(item.messages) if m.get("prompt")), None)
    if last is None:
        raise HTTPException(409, "no_plan_yet")
    if not style_prompt(project):
        raise HTTPException(409, "style_not_chosen")
    try:
        model = ImageModel(session, project.id, model_name=body.image_model)
    except ImageModelNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    if last.get("template"):
        # The references are taken again: one made after the plan counts.
        prompt, references, by_card = service.fill_by_card(
            project,
            last["template"],
            service.cast_of(session, last),
            skip,
            limit,
            chosen=last.get("chosen"),
        )
        # A new list of new dicts: a JSON column is saved only when its value changes.
        item.messages = [
            {
                **m,
                "prompt": prompt,
                "reference_ids": [r.id for r in references],
                "card_ref_ids": {c: [p.id for p in pics] for c, pics in by_card.items()},
            }
            if m is last
            else m
            for m in item.messages
        ]
        session.commit()
    else:
        prompt = last["prompt"]
        references = [session.get(Image, i) for i in last.get("reference_ids", [])]
        references = [r for r in references if r is not None and r.id not in skip][:limit]
    # After the cards' pictures: the prompt numbers those from 1.
    extra = [a for a in attached if a not in references]
    if extra:
        start = len(references) + 1
        numbers = ", ".join(str(n) for n in range(start, start + len(extra)))
        references = [*references, *extra]
        prompt = f"{prompt} Use reference {numbers} as the user's own sample for this picture."
    if previous is not None and previous not in references:
        references.append(previous)
        prompt = (
            f"{prompt} Keep the drawing style, the colours and the looks of everyone from "
            f"reference {len(references)}, the previous picture; what happens is as described."
        )
    paths = [settings.files_dir / r.path for r in references]
    key = style_key(project)
    try:
        result = model.generate(prompt, paths, size)
    except ImageGenerationFailed as exc:
        raise HTTPException(502, f"provider_error: {exc}") from exc
    mime = result.mime if result.mime in EXTENSIONS else "image/png"
    image_id, relative = _store(project, result.data, mime)
    item = session.get(Illustration, illustration_id)
    session.add(
        Image(
            id=image_id,
            project_id=project.id,
            illustration_id=item.id,
            origin="generated",
            style_key=key,
            prompt=prompt,
            reference_ids=[r.id for r in references],
            path=relative,
            mime=mime,
        )
    )
    _say(
        session,
        item,
        {"role": "assistant", "image_id": image_id, "reference_ids": [r.id for r in references]},
    )
    return _full(session, item)
