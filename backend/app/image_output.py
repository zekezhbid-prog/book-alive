"""Общий формат картинки для HTTP-ответов галереи и сцен.
Здесь формируется ссылка на файл, хранение от адресов API не зависит.
"""

from datetime import datetime
from pathlib import PurePath

from pydantic import BaseModel, Field

from app.images.styles import style_key
from app.models import Image, Project


class ImageOut(BaseModel):
    """Публичные данные изображения без пути на диске."""

    id: str
    entity_id: str | None
    origin: str
    style_key: str
    # Offered as a reference only while it matches the project's current style.
    current_style: bool
    is_main: bool
    angle: str
    variant: str = ""
    look_label: str
    chapter_from_id: str
    chapter_to_id: str
    prompt: str
    # What a generated picture was drawn from (ids of pictures, some may be deleted since).
    reference_ids: list[str] = Field(default_factory=list)
    url: str
    created_at: datetime


def file_url(image: Image) -> str:
    """После перерисовки id тот же, но смена адреса обновляет кеш браузера."""
    stem = PurePath(image.path).stem
    suffix = "" if stem == image.id else f"?v={stem[:12]}"
    return f"/api/images/{image.id}/file{suffix}"


def image_out(image: Image, project: Project) -> ImageOut:
    """Собирает ответ для галереи или сцены с учётом текущего стиля."""
    return ImageOut(
        id=image.id,
        entity_id=image.entity_id,
        origin=image.origin,
        style_key=image.style_key,
        current_style=image.style_key == style_key(project),
        is_main=image.is_main,
        angle=image.angle,
        variant=image.variant or "",
        look_label=image.look_label,
        chapter_from_id=image.chapter_from_id,
        chapter_to_id=image.chapter_to_id,
        prompt=image.prompt,
        reference_ids=list(image.reference_ids or []),
        url=file_url(image),
        created_at=image.created_at,
    )
